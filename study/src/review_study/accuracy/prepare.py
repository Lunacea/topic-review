"""精度確認の生成（study accuracy prepare）.

質問の候補（kind = questions）は，参加者の画面と同じ関数（`studies.study2.pages` の入力の組み立てと
`llm.requests.candidates_for`）で，同じ指示文（prompts.REQUEST_VERSION）を使って作る．起点は，商品の
手作業で定めた記述箇所のすべてと，商品属性の一覧のすべて（レビューに記述のない商品属性を含む）である．
書き添えた内容（任意の自由記述）は入力しない．候補の数と試行回数は計画の既定値（3件，1回）にそろえ，
生成できなかった起点は規則の候補に切り替えず，候補なしの失敗として残す．

記述箇所の分類（kind = mentions）は，レビュー1件ずつ，記述箇所の範囲と商品属性をモデルに提案させる
（prompts.MENTION_VERSION）．商品属性は商品属性の一覧から選び，どれにも当たらなければ「その他」とする．
範囲はモデルが本文から抜き出した引用で受け取り，本文の位置に直して保存する．本文にない引用は捨て，
その数を残す．手作業で定めた記述箇所（mention）は変えない．

どちらも，接続先・モデル名・指示文の版・開始と終了の時刻を課題に残す．生成が途中で接続に失敗した
場合は何も保存しない（モデルの呼び出しの記録 llm_run は残る）．
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import random_id
from review_study.llm import prompts
from review_study.llm.adapters.base import AdapterError, ChatResult
from review_study.llm.endpoint import EndpointNotAllowed, host_of
from review_study.llm.schemas import SCHEMA_VERSION
from review_study.materials import digest as digest_mod
from review_study.materials.targets import absent_topics_of, mentions_of, vocab_of

KINDS = ("questions", "mentions")
KIND_LABELS_JA = {"questions": "質問の候補", "mentions": "記述箇所の分類"}
OTHER_ATTRIBUTE = "その他"
START_LABELS_JA = {"passage": "記述箇所", "attribute": "商品属性", "review": "レビュー"}


def attributes_of(conn: sqlite3.Connection, material_id: str) -> list[str]:
    """商品属性の一覧．要約の特徴（研究者が修正したものを優先），記述箇所の商品属性，記述がないと確認した商品属性の順."""
    names: list[str] = []
    digest_id = digest_mod.latest(conn, material_id)
    if digest_id:
        names += [f["name"] for f in digest_mod.load(conn, digest_id)["features"]]
    names += [m["topic"] for m in mentions_of(conn, material_id)]
    names += absent_topics_of(conn, material_id)
    return list(dict.fromkeys(n.strip() for n in names if n and n.strip()))


def _material(conn: sqlite3.Connection, material_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM material WHERE id = ?", (material_id,)).fetchone()
    if row is None:
        raise TrialError(f"商品がない: {material_id}（study materials で確認する）")
    return row


def reviews_of(conn: sqlite3.Connection, material_id: str) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in conn.execute(
            "SELECT id, external_id, rating, text, ord FROM document "
            "WHERE material_id = ? AND scope = '' AND kind = 'review' ORDER BY ord",
            (material_id,),
        )
    ]


def material_view(
    conn: sqlite3.Connection, material_id: str, attributes: list[str]
) -> dict[str, Any]:
    """生成の入力の組み立て（studies.study2.pages）に渡す，商品ページの情報.

    参加者の画面では計画を作った時点の内容（snapshot）から組み立てる．精度確認では計画によらず，
    商品の現在の記述箇所・商品属性の一覧・条件の語彙から同じ形に組み立てる．
    """
    material = _material(conn, material_id)
    mentions = {
        m["id"]: {
            **m,
            "target_text": "…".join(r["text"] for r in m["targets"]),
            "context_text": "…".join(r["text"] for r in m["contexts"]),
        }
        for m in mentions_of(conn, material_id)
    }
    return {
        "material": {
            "id": material["id"],
            "name": material["name"],
            "spec_text": material["spec_text"],
            "description": material["description"],
        },
        "reviews": reviews_of(conn, material_id),
        "mentions": mentions,
        "mention_topics": list(dict.fromkeys(m["topic"] for m in mentions.values())),
        "topics": [{"name": n} for n in attributes],
        "vocab": vocab_of(conn, material_id) or {},
    }


def attribute_spec(view: dict[str, Any], attribute: str) -> dict[str, Any]:
    """商品属性を起点にした生成の入力（共通入力を除く）．参加者の画面（tasks.set_topic）と同じ形."""
    return {
        "kind": "detail",
        "start": "attribute",
        "product": view["material"]["name"],
        "target_id": "",
        "target_text": "",
        "context_text": "",
        "topic": attribute,
        "cases": {},
        "forms": [],
        "note": "",
        "lack_types": [],
    }


@dataclass
class _Unit:
    start_kind: str
    status: str
    mention_id: str = ""
    attribute: str = ""
    document_id: str = ""
    run_id: str = ""
    wait_ms: int = 0
    payload: dict[str, Any] = field(default_factory=dict)
    items: list[dict[str, Any]] = field(default_factory=list)


def _check_endpoint(caller: Any) -> None:
    check = getattr(getattr(caller, "chat", None), "check_endpoint", None)
    if check is None:
        return
    try:
        check()
    except EndpointNotAllowed as exc:
        raise TrialError(f"精度確認の生成を止めた：{exc}") from exc


def _run_facts(conn: sqlite3.Connection, run_ids: list[str]) -> dict[str, Any]:
    """呼び出しの記録から，モデルの実体（digest）と待ち時間の合計を集める."""
    ids = [r for r in run_ids if r]
    if not ids:
        return {"model_digest": "", "calls": 0, "duration_ms": 0}
    marks = ",".join("?" for _ in ids)
    rows = list(
        conn.execute(
            f"SELECT model_digest, duration_ms FROM llm_run WHERE id IN ({marks})", ids
        )
    )
    digests = sorted({r["model_digest"] for r in rows if r["model_digest"]})
    return {
        "model_digest": ",".join(digests),
        "calls": len(rows),
        "duration_ms": sum(int(r["duration_ms"] or 0) for r in rows),
    }


def _store(
    conn: sqlite3.Connection,
    *,
    material_id: str,
    kind: str,
    caller: Any,
    prompt_version: str,
    label: str,
    settings: dict[str, Any],
    started_at: str,
    units: list[_Unit],
) -> str:
    chat = caller.chat
    facts = _run_facts(conn, [u.run_id for u in units])
    task_id = random_id("acc")
    endpoint = str(getattr(chat, "endpoint", "") or "")
    created = db.now()
    with db.transaction(conn):
        db.insert(
            conn,
            "accuracy_task",
            {
                "id": task_id,
                "material_id": material_id,
                "kind": kind,
                "label": label,
                "provider": str(getattr(chat, "provider", "")),
                "model": str(getattr(chat, "model", "")),
                "endpoint": "offline" if endpoint == "offline" else host_of(endpoint),
                "prompt_version": prompt_version,
                "settings": db.jdump(
                    {
                        **settings,
                        "schema_version": SCHEMA_VERSION,
                        "returned_models": sorted(getattr(chat, "returned_models", ())),
                        "options": caller.effective_options(None),
                        **facts,
                    }
                ),
                "started_at": started_at,
                "finished_at": created,
                "created_at": created,
            },
        )
        item_ord = 0
        for unit_ord, u in enumerate(units):
            unit_id = random_id("acu")
            db.insert(
                conn,
                "accuracy_unit",
                {
                    "id": unit_id,
                    "task_id": task_id,
                    "ord": unit_ord,
                    "start_kind": u.start_kind,
                    "mention_id": u.mention_id,
                    "attribute": u.attribute,
                    "document_id": u.document_id,
                    "status": u.status,
                    "run_id": u.run_id,
                    "wait_ms": u.wait_ms,
                    "payload": db.jdump(u.payload),
                    "created_at": created,
                },
            )
            for item in u.items:
                db.insert(
                    conn,
                    "accuracy_item",
                    {
                        "id": random_id("aci"),
                        "task_id": task_id,
                        "unit_id": unit_id,
                        "ord": item_ord,
                        "text": item["text"],
                        "attribute": item.get("attribute", ""),
                        "ranges": db.jdump(item.get("ranges", [])),
                        "payload": db.jdump(item.get("payload", {})),
                        "created_at": created,
                    },
                )
                item_ord += 1
    return task_id


# --- 質問の候補 ----------------------------------------------------------------------


def prepare_questions(
    conn: sqlite3.Connection,
    caller: Any,
    material_id: str,
    *,
    candidates: int = 3,
    attempts: int = 1,
    label: str = "",
    attributes: list[str] | None = None,
    progress: Any = None,
) -> str:
    """すべての起点から質問の候補を生成して保存する．戻り値は課題の識別子."""
    from review_study.llm.requests import MAX_CANDIDATES, candidates_for
    from review_study.studies.study2 import pages as study2_pages

    if not 1 <= candidates <= MAX_CANDIDATES:
        raise TrialError(f"候補の数は1〜{MAX_CANDIDATES}にする")
    if not 1 <= attempts <= 3:
        raise TrialError("試行回数は1〜3にする")
    _material(conn, material_id)
    names = attributes if attributes is not None else attributes_of(conn, material_id)
    view = material_view(conn, material_id, names)
    if not view["mentions"]:
        raise TrialError(
            "商品に記述箇所がない（study mentions で手作業の記述箇所を取り込んでから実行する）"
        )
    if not names:
        raise TrialError(
            "商品属性の一覧が空である（study mentions か study digest で用意する）"
        )
    _check_endpoint(caller)
    confirmed_absent = set(absent_topics_of(conn, material_id))
    starts: list[tuple[str, Any]] = [("passage", mid) for mid in view["mentions"]] + [
        ("attribute", name) for name in names
    ]
    started_at = db.now()
    units: list[_Unit] = []
    for i, (start_kind, target) in enumerate(starts, start=1):
        if start_kind == "passage":
            mention = view["mentions"][target]
            spec = study2_pages.passage_spec(view, "mention_id", target, [], {})
            unit = _Unit(
                start_kind="passage",
                status="",
                mention_id=target,
                attribute=mention["topic"],
                document_id=mention["document_id"],
                payload={
                    "mention_key": mention["key"],
                    "target_text": spec["target_text"],
                },
            )
        else:
            spec = attribute_spec(view, target)
            unit = _Unit(
                start_kind="attribute",
                status="",
                attribute=target,
                payload={
                    "in_reviews": target in view["mention_topics"],
                    "confirmed_absent": target in confirmed_absent,
                },
            )
        began = time.monotonic()
        found, method, run_id = candidates_for(
            study2_pages.generation_input(view, spec, "role"),
            "model",
            caller=caller,
            vocab=view["vocab"],
            n=candidates,
            attempts=attempts,
            on_failure="fail",
        )
        unit.wait_ms = int((time.monotonic() - began) * 1000)
        if method == "failed:error":
            raise TrialError(
                f"生成の接続に失敗した（{i}件目の起点）．何も保存していない．接続を確認してもう一度実行する"
                "（study llm check --connect）"
            )
        unit.status = method
        unit.run_id = run_id or ""
        unit.items = [
            {
                "text": c["text"],
                "attribute": unit.attribute,
                "payload": {"options": c.get("options", []), "rank": k},
            }
            for k, c in enumerate(found, start=1)
        ]
        units.append(unit)
        if progress is not None:
            progress(i, len(starts), unit)
    return _store(
        conn,
        material_id=material_id,
        kind="questions",
        caller=caller,
        prompt_version=prompts.REQUEST_VERSION,
        label=label,
        settings={
            "candidates": candidates,
            "attempts": attempts,
            "on_failure": "fail",
            "condition": "role",
            "note": "書き添えた内容なし",
            "attributes": names,
            "mentions": len(view["mentions"]),
        },
        started_at=started_at,
        units=units,
    )


# --- 記述箇所の分類 ------------------------------------------------------------------


class ProposedMention(BaseModel):
    focus: str = Field(description="本文にある1種類の商品属性の具体的な名前")
    attribute: str = Field(description="一覧の商品属性または「その他」")
    quotes: list[str] = Field(
        description="focus のみについて述べた，本文からの正確な引用"
    )


class MentionProposal(BaseModel):
    mentions: list[ProposedMention]


_TRIM = "。．.、，, 　\n"


def _find(
    text: str, quote: str, taken: list[tuple[int, int]]
) -> tuple[int, int] | None:
    """引用の本文での位置．すでに使った範囲と重ならない最初の出現を優先する."""
    for q in dict.fromkeys([quote.strip(), quote.strip().strip(_TRIM)]):
        if not q:
            continue
        hits = []
        start = text.find(q)
        while start >= 0:
            hits.append((start, start + len(q)))
            start = text.find(q, start + 1)
        if hits:
            free = [h for h in hits if not any(h[0] < e and s < h[1] for s, e in taken)]
            return (free or hits)[0]
    return None


def _merge(ranges: list[tuple[int, int]]) -> list[list[int]]:
    out: list[list[int]] = []
    for s, e in sorted(ranges):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def locate(
    text: str, proposal: MentionProposal, attributes: list[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """提案を本文の位置に直す．項目の一覧と，本文に位置づけられなかった提案の一覧を返す."""
    known = set(attributes) | {OTHER_ATTRIBUTE}
    taken: list[tuple[int, int]] = []
    items: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    for m in proposal.mentions:
        attribute = " ".join(m.attribute.split())
        found, missing = [], []
        for q in m.quotes:
            if not q.strip():
                continue
            hit = _find(text, q, taken)
            if hit is None:
                missing.append(q)
            else:
                found.append(hit)
        if not found:
            dropped.append(
                {"attribute": attribute, "quotes": m.quotes, "reason": "本文にない引用"}
            )
            continue
        taken += found
        ranges = _merge(found)
        # 記述箇所は1つの商品属性についての1つの主張なので，同じ商品属性の提案でもまとめない
        item = {
            "attribute": attribute or OTHER_ATTRIBUTE,
            "ranges": ranges,
            "payload": {
                "focus": m.focus,
                "in_list": attribute in known,
                "missing_quotes": missing,
            },
        }
        items.append(item)
    for item in items:
        item["text"] = "…".join(text[s:e] for s, e in item["ranges"])
    items.sort(key=lambda i: i["ranges"][0][0])
    return items, dropped


def prepare_mentions(
    conn: sqlite3.Connection,
    caller: Any,
    material_id: str,
    *,
    label: str = "",
    attributes: list[str] | None = None,
    progress: Any = None,
) -> str:
    """レビューごとに記述箇所の範囲と商品属性をモデルに提案させて保存する．戻り値は課題の識別子."""
    from review_study.llm.client import BudgetExceeded, OutputRejected

    material = _material(conn, material_id)
    names = attributes if attributes is not None else attributes_of(conn, material_id)
    if not names:
        raise TrialError(
            "商品属性の一覧が空である（study mentions か study digest で用意する）"
        )
    reviews = reviews_of(conn, material_id)
    if not reviews:
        raise TrialError("商品にレビューがない")
    _check_endpoint(caller)
    started_at = db.now()
    units: list[_Unit] = []
    for i, review in enumerate(reviews, start=1):
        unit = _Unit(
            start_kind="review",
            status="",
            document_id=review["id"],
            payload={"review": review["external_id"] or review["id"]},
        )
        began = time.monotonic()
        try:
            value, run_id, _ = caller.call(
                kind="mention_proposal",
                prompt_version=prompts.MENTION_VERSION,
                schema_version=SCHEMA_VERSION,
                model_cls=MentionProposal,
                system=prompts.MENTION_SYSTEM,
                user=prompts.mention_user(
                    product_name=material["name"],
                    attributes=names,
                    review=review["text"],
                ),
                use_cache=False,
            )
        except OutputRejected as exc:
            unit.status, unit.run_id = "failed:rejected", exc.run_id
        except EndpointNotAllowed as exc:
            raise TrialError(f"精度確認の生成を止めた：{exc}") from exc
        except (AdapterError, BudgetExceeded) as exc:
            raise TrialError(
                f"生成の接続に失敗した（{i}件目のレビュー）．何も保存していない：{exc}"
            ) from exc
        else:
            unit.run_id = run_id
            unit.items, dropped = locate(review["text"], value, names)
            unit.status = "model"
            unit.payload["dropped"] = dropped
        unit.wait_ms = int((time.monotonic() - began) * 1000)
        units.append(unit)
        if progress is not None:
            progress(i, len(reviews), unit)
    return _store(
        conn,
        material_id=material_id,
        kind="mentions",
        caller=caller,
        prompt_version=prompts.MENTION_VERSION,
        label=label,
        settings={"attributes": names, "reviews": len(reviews)},
        started_at=started_at,
        units=units,
    )


# --- 動作確認用の接続 ------------------------------------------------------------------


class OfflineAccuracyChat:
    """モデルサーバを使わずに，形だけ整った出力を返す（--offline）．内容に意味はない.

    記録には provider を offline として残し，画面でも動作確認用と示す．精度の結果として集計しない．
    """

    provider = "offline"
    endpoint = "offline"

    def __init__(self, *, model: str = "offline-accuracy") -> None:
        self.model = model

    def chat(
        self,
        *,
        system: str,
        user: str,
        json_schema: dict[str, Any],
        options: dict[str, Any] | None = None,
    ) -> ChatResult:
        properties = json_schema.get("properties", {})
        if "candidates" in properties:
            n = int((re.search(r"候補の数: (\d+)", user) or [None, "3"])[1])
            topic = (re.search(r"指定したトピック: (.+)", user) or [None, ""])[1]
            text = json.dumps(
                {
                    "candidates": [
                        {
                            "text": f"動作確認用の候補{k}：{topic}について（内容に意味はない）"[
                                :80
                            ],
                            "options": [],
                        }
                        for k in range(1, n + 1)
                    ]
                },
                ensure_ascii=False,
            )
        elif "mentions" in properties:
            body = user.split("--- レビュー ここから ---\n", 1)[-1]
            body = body.rsplit("\n--- レビュー ここまで ---", 1)[0]
            names = (
                re.search(r"商品属性の一覧: (.+)", user) or [None, OTHER_ATTRIBUTE]
            )[1]
            choices = names.split("，")
            sentences = [
                s for s in re.findall(r"[^。．！？!?]+[。．！？!?]?", body) if s.strip()
            ]
            text = json.dumps(
                {
                    "mentions": [
                        {
                            "focus": choices[k % len(choices)],
                            "attribute": choices[k % len(choices)],
                            "quotes": [s.strip()],
                        }
                        for k, s in enumerate(sentences)
                    ]
                },
                ensure_ascii=False,
            )
        else:
            raise AdapterError("この形の出力には対応していない")
        return ChatResult(text=text, model=self.model, model_digest="offline")

    def describe(self) -> dict[str, Any]:
        return {"provider": self.provider, "model": self.model, "note": "動作確認用"}
