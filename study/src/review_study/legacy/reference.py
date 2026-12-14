"""既存の記述の参照判定（人手）.

質問項目ごとに，商品の説明とレビューのなかに答えがあるかを，人が判断する．
自動判定（`assess.py`）の精度は，この判断と比べて求める（`analysis.rq2_summary`）．

判断する人には自動判定を見せない．見せると，その判断に引きずられて一致が
高く出る．質問項目の出所（どの作り方で作ったか）も見せない．

判断の基準は自動判定の指示文と同じにする．書かれているかどうかを見て，
正しいかどうかは見ない．別々の人の記述を組み合わせて答えとしない．
質問の条件（使う場面，使った期間など）と合わない記述は答えとしない．
"""

from __future__ import annotations

import hashlib
import random
import sqlite3
from typing import Any

from review_study.core import db
from review_study.core.ids import random_id
from review_study.materials.ingest import base_corpus, corpus_revision, corpus_spans

STATUS_CHOICES = {
    "answerable": "答えられる（質問の条件に合う記述がある）",
    "partial": "一部だけ答えられる（条件が合うか分からない，または答えの一部しかない）",
    "not_found": "答えられない（関係する記述がない）",
    "undetermined": "判断できない（記述が食い違っているなど）",
}

GUIDE = (
    "質問への答えが，商品の説明かレビューに書かれているかを判断してください．"
    "書かれている内容が正しいかどうかは判断しません．"
    "別々のレビューの記述を組み合わせて答えとはしません．"
    "質問の条件（使う場面，使った期間など）と合わない記述は答えとしません．"
    "答えの根拠にした文に印を付けてください．"
)


class JudgeError(ValueError):
    pass


def _seed(text: str) -> int:
    return int(hashlib.blake2b(text.encode("utf-8"), digest_size=8).hexdigest(), 16)


def queue(conn: sqlite3.Connection, judge: str, item_set_ids: list[str]) -> list[str]:
    """判断する質問項目．判断する人ごとに決まった順に並べ，判断済みのものは除く."""
    judge = judge.strip()
    if not judge:
        raise JudgeError("判断する人の名前が要る")
    ids = [
        r["id"]
        for s in item_set_ids
        for r in conn.execute(
            "SELECT id FROM item WHERE item_set_id = ? ORDER BY ord", (s,)
        )
    ]
    done = {
        r["item_id"]
        for r in conn.execute(
            "SELECT DISTINCT item_id FROM reference_judgment WHERE judge = ?", (judge,)
        )
    }
    random.Random(_seed(f"{judge}:{','.join(item_set_ids)}")).shuffle(ids)
    return [i for i in ids if i not in done]


def material_for(conn: sqlite3.Connection, item_id: str) -> dict[str, Any]:
    """判断の材料．商品の説明とレビューを文に分けて返す."""
    item = conn.execute(
        "SELECT i.*, s.material_id FROM item i JOIN item_set s ON s.id = i.item_set_id WHERE i.id = ?",
        (item_id,),
    ).fetchone()
    if item is None:
        raise JudgeError(f"質問項目がない: {item_id}")
    material = conn.execute(
        "SELECT * FROM material WHERE id = ?", (item["material_id"],)
    ).fetchone()
    corpus = base_corpus(item["material_id"])
    groups: dict[str, dict[str, Any]] = {}
    for span in corpus_spans(
        conn, item["material_id"], corpus, kinds=("product_info", "review")
    ):
        key = span["document_id"]
        if key not in groups:
            label = (
                "商品の説明"
                if span["doc_kind"] == "product_info"
                else span["doc_external_id"]
            )
            groups[key] = {"label": label, "kind": span["doc_kind"], "sentences": []}
        groups[key]["sentences"].append({"id": span["id"], "text": span["text"]})
    documents = sorted(
        groups.values(), key=lambda g: 0 if g["kind"] == "product_info" else 1
    )
    return {
        "item": dict(item),
        "material": dict(material),
        "corpus_key": corpus,
        "documents": documents,
    }


def save(
    conn: sqlite3.Connection,
    *,
    judge: str,
    item_id: str,
    status: str,
    evidence: list[str],
    note: str = "",
    duration_ms: int | None = None,
) -> str:
    judge = judge.strip()
    if not judge:
        raise JudgeError("判断する人の名前が要る")
    if status not in STATUS_CHOICES:
        raise JudgeError(f"判断が不正: {status}")
    material = material_for(conn, item_id)
    known = {s["id"] for d in material["documents"] for s in d["sentences"]}
    evidence = [e for e in dict.fromkeys(evidence) if e]
    if any(e not in known for e in evidence):
        raise JudgeError("この商品の文ではない根拠がある")
    if status in ("answerable", "partial") and not evidence:
        raise JudgeError("答えられると判断したときは，根拠の文に印を付ける")
    reference_id = random_id("ref")
    with db.transaction(conn):
        db.insert(
            conn,
            "reference_judgment",
            {
                "id": reference_id,
                "item_id": item_id,
                "corpus_key": material["corpus_key"],
                "corpus_revision": corpus_revision(conn, material["corpus_key"]),
                "judge": judge,
                "status": status,
                "evidence": db.jdump(evidence),
                "missing": "[]",
                "note": note.strip(),
                "duration_ms": duration_ms,
                "created_at": db.now(),
            },
        )
    return reference_id
