"""モデルサーバを使わない接続.

試験と，画面の動作確認に使う．生成は呼び出し側が与えた応答をそのまま返し，
埋め込みは文字bigramをハッシュして作る．意味を捉えるものではないが，
同じ入力からは必ず同じ値が出るため，処理の流れを確かめられる．

この接続を実験の結果として扱わないよう，provider に offline と記録する．
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable
from typing import Any

import numpy as np

from review_study.llm.adapters.base import AdapterError, ChatResult
from review_study.materials.textseg import char_bigrams


class ScriptedChat:
    """あらかじめ用意した応答を順に返す."""

    provider = "offline"
    endpoint = "offline"

    def __init__(
        self,
        responses: Iterable[str] | Callable[[str, str], str],
        *,
        model: str = "offline-scripted",
    ) -> None:
        self.model = model
        self.calls: list[tuple[str, str]] = []
        if callable(responses):
            self._handler = responses
            self._queue: list[str] = []
        else:
            self._handler = None
            self._queue = list(responses)

    def chat(
        self,
        *,
        system: str,
        user: str,
        json_schema: dict[str, Any],
        options: dict[str, Any] | None = None,
    ) -> ChatResult:
        self.calls.append((system, user))
        if self._handler is not None:
            text = self._handler(system, user)
        elif self._queue:
            text = self._queue.pop(0)
        else:
            raise AdapterError("用意した応答が尽きた")
        return ChatResult(
            text=text, model=self.model, model_digest="offline", duration_ms=0
        )

    def describe(self) -> dict[str, Any]:
        return {"provider": self.provider, "model": self.model}


class HashEmbed:
    """文字bigramをハッシュした埋め込み．語の重なりだけを反映する."""

    provider = "offline"
    endpoint = "offline"

    def __init__(self, *, dim: int = 256, model: str = "offline-bigram") -> None:
        self.dim = dim
        self.model = model

    def _vector(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        grams = char_bigrams(text)
        if not grams:
            return vec
        for gram in grams:
            digest = hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[index] += sign
        norm = float(np.linalg.norm(vec))
        return vec / norm if norm else vec

    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.vstack([self._vector(t) for t in texts])

    def describe(self) -> dict[str, Any]:
        return {"provider": self.provider, "model": self.model, "dim": self.dim}


class PlaceholderChat:
    """形だけ整った応答を返す．画面と処理の流れを確かめるために使う.

    中身に意味はない．応答には動作確認用であることを書き込み，記録には
    provider を offline として残す．実験の結果として集計してはならない．
    """

    provider = "offline"
    endpoint = "offline"

    def __init__(self, *, model: str = "offline-placeholder") -> None:
        self.model = model

    @staticmethod
    def _bucket(text: str, buckets: int) -> int:
        digest = hashlib.blake2b(text.encode("utf-8"), digest_size=4).digest()
        return int.from_bytes(digest, "big") % buckets

    def _generation(self, user: str) -> str:
        aspects = []
        for i in range(1, 4):
            aspects.append(
                {
                    "name": f"動作確認用の側面{i}",
                    "description": "動作確認のために作った側面である",
                    "items": [
                        {
                            "text": f"動作確認用の質問項目 {i}-{j}（内容に意味はない）",
                            "required_elements": ["動作確認用の要素"],
                            "attribute_type": "experience" if j == 1 else "search",
                            "rationale": "動作確認用",
                        }
                        for j in (1, 2)
                    ],
                }
            )
        return json.dumps({"aspects": aspects}, ensure_ascii=False)

    def _assessment(self, user: str) -> str:
        labels = re.findall(r"^\[(S\d+)\]", user, flags=re.MULTILINE)
        status = ("answerable", "partial", "not_found")[self._bucket(user, 3)]
        evidence = (
            [{"span_id": labels[0], "element": "動作確認用の要素"}]
            if labels and status != "not_found"
            else []
        )
        if not evidence:
            status = "not_found"
        return json.dumps(
            {
                "status": status,
                "evidence": evidence,
                "missing": [] if status == "answerable" else ["動作確認用の要素"],
                "conflicts": [],
                "explanation": "動作確認用の固定応答であり，判定の内容に意味はない",
            },
            ensure_ascii=False,
        )

    def chat(
        self,
        *,
        system: str,
        user: str,
        json_schema: dict[str, Any],
        options: dict[str, Any] | None = None,
    ) -> ChatResult:
        properties = json_schema.get("properties", {})
        if "aspects" in properties:
            text = self._generation(user)
        elif "status" in properties:
            text = self._assessment(user)
        elif "question" in properties:
            text = json.dumps(
                {
                    "question": "動作確認用に整えた質問文",
                    "ambiguous": True,
                    "note": "動作確認用",
                },
                ensure_ascii=False,
            )
        else:
            raise AdapterError("この形の出力には対応していない")
        return ChatResult(
            text=text, model=self.model, model_digest="offline", duration_ms=0
        )

    def describe(self) -> dict[str, Any]:
        return {"provider": self.provider, "model": self.model, "note": "動作確認用"}
