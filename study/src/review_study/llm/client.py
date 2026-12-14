"""生成の呼び出しと，その記録.

呼び出しは必ず `llm_run` に残す．成功したものだけでなく，形が崩れて採用
しなかったものも残す．どの入力にどのモデルがどう答えたかを後から確かめ
られないと，判定精度の議論ができない．

記録には接続先（方式://名前:ポート．利用者名とパスワードは含めない）とモデル名を残す．許可していない
接続先（endpoint.py）には何も送らず，送らなかったことを記録して止める（EndpointNotAllowed）．

同じ入力・同じモデル・同じプロンプト版に対しては，保存済みの出力を使う．
閲覧や集計のたびにモデルを呼ぶと，同じ実験のなかで結果が変わってしまう．
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from review_study.core import db
from review_study.core.config import Settings
from review_study.core.ids import hash_payload, random_id
from review_study.llm.adapters.base import AdapterError, ChatAdapter
from review_study.llm.endpoint import EndpointNotAllowed
from review_study.llm.schemas import inference_schema

T = TypeVar("T", bound=BaseModel)


class OutputRejected(RuntimeError):
    """形または中身が条件を満たさず，採用しなかった出力."""

    def __init__(self, message: str, run_id: str) -> None:
        super().__init__(message)
        self.run_id = run_id


class BudgetExceeded(RuntimeError):
    """その日の呼び出し上限に達した."""


@dataclass
class CallOutcome:
    value: BaseModel
    run_id: str
    cached: bool


def _extract_json(text: str) -> Any:
    """応答からJSONを取り出す．前後に説明が付いた場合に備える."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```")[1] if "```" in text[3:] else text[3:]
        if text.lstrip().startswith("json"):
            text = text.lstrip()[4:]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return json.loads(text[start : end + 1])
    raise ValueError("応答からJSONを取り出せなかった")


class StructuredCaller:
    def __init__(
        self, conn: sqlite3.Connection, settings: Settings, chat: ChatAdapter
    ) -> None:
        self.conn = conn
        self.settings = settings
        self.chat = chat

    def _today_calls(self) -> int:
        today = db.now()[:10]
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM llm_run WHERE substr(created_at,1,10) = ?",
            (today,),
        ).fetchone()
        return int(row["n"])

    def effective_options(self, options: dict[str, Any] | None) -> dict[str, Any]:
        """実際にモデルへ渡す設定．接続側の既定値も含める.

        キャッシュの鍵と記録の両方にこれを使う。渡した差分だけを鍵にすると，
        seed や温度を変えても前の出力が返ってしまう。
        """
        base = self.chat.options() if hasattr(self.chat, "options") else {}
        return {**base, **(options or {})}

    def _cached(
        self, kind: str, prompt_version: str, schema_version: str, input_hash: str
    ) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM llm_run WHERE kind=? AND model=? AND prompt_version=? "
            "AND schema_version=? AND input_hash=? AND valid=1 ORDER BY rowid DESC LIMIT 1",
            (kind, self.chat.model, prompt_version, schema_version, input_hash),
        ).fetchone()

    def _record(self, row: dict[str, object]) -> None:
        db.insert(self.conn, "llm_run", row)

    def call(
        self,
        *,
        kind: str,
        prompt_version: str,
        schema_version: str,
        model_cls: type[T],
        system: str,
        user: str,
        options: dict[str, Any] | None = None,
        use_cache: bool = True,
    ) -> tuple[T, str, bool]:
        """検証済みの出力，記録の識別子，保存済み出力を使ったかどうかを返す."""
        effective = self.effective_options(options)
        provider = getattr(self.chat, "provider", "")
        endpoint = str(getattr(self.chat, "endpoint", "") or "")
        check = getattr(self.chat, "check_endpoint", None)
        if check is not None:
            try:
                check()
            except EndpointNotAllowed as exc:
                # 何も送っていない．送らなかったことだけを残す（入力の中身は残さない）．
                self._record(
                    {
                        "id": random_id("run"),
                        "kind": kind,
                        "provider": provider,
                        "model": self.chat.model,
                        "endpoint": endpoint,
                        "prompt_version": prompt_version,
                        "schema_version": schema_version,
                        "input_hash": hash_payload(
                            provider,
                            self.chat.model,
                            prompt_version,
                            schema_version,
                            system,
                            user,
                        ),
                        "params": db.jdump(effective),
                        "output": None,
                        "valid": 0,
                        "error": str(exc)[:1000],
                        "created_at": db.now(),
                    }
                )
                raise
        digest = self.chat.digest() if hasattr(self.chat, "digest") else ""
        # 生成設定・接続先・モデルの実体まで鍵に含める。設定だけ変えたのに
        # 前の出力が返ることを防ぐ。
        input_hash = hash_payload(
            provider,
            self.chat.model,
            digest,
            prompt_version,
            schema_version,
            db.jdump(dict(sorted(effective.items()))),
            system,
            user,
        )

        if use_cache:
            hit = self._cached(kind, prompt_version, schema_version, input_hash)
            if hit is not None:
                return model_cls.model_validate_json(hit["output"]), hit["id"], True

        if self._today_calls() >= self.settings.daily_call_limit:
            raise BudgetExceeded(
                f"その日の呼び出し上限 {self.settings.daily_call_limit} に達した"
            )

        run_id = random_id("run")
        base = {
            "id": run_id,
            "kind": kind,
            "provider": provider,
            "model": self.chat.model,
            "endpoint": endpoint,
            "prompt_version": prompt_version,
            "schema_version": schema_version,
            "input_hash": input_hash,
            "params": db.jdump(effective),
            "created_at": db.now(),
        }

        try:
            result = self.chat.chat(
                system=system,
                user=user,
                json_schema=inference_schema(model_cls),
                options=options,
            )
        except AdapterError as exc:
            self._record({**base, "output": None, "valid": 0, "error": str(exc)[:1000]})
            raise

        base |= {
            "model_digest": result.model_digest,
            "duration_ms": result.duration_ms,
            "prompt_tokens": result.prompt_tokens,
            "completion_tokens": result.completion_tokens,
        }

        try:
            parsed = _extract_json(result.text)
            value = model_cls.model_validate(parsed)
        except (ValueError, ValidationError) as exc:
            self._record(
                {
                    **base,
                    "output": result.text[:20000],
                    "valid": 0,
                    "error": str(exc)[:1000],
                }
            )
            raise OutputRejected(
                f"{kind} の出力を採用しなかった: {exc}", run_id
            ) from exc

        self._record(
            {**base, "output": value.model_dump_json(), "valid": 1, "error": ""}
        )
        return value, run_id, False
