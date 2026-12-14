"""反応の対象（言及）と，条件の語彙の取り込み.

言及は，一つのレビューの中で一つの属性について述べた範囲である．文の境界とは独立に
決め，連続しない複数の範囲を一つの言及にしてもよい．解釈に必要な文脈（元のレビューに
書かれた条件など）は，対象とは別の範囲として持つ．異なるレビューの記述は一つの言及に
まとめない．書き手と使用条件が異なるためである．

予備調査では，人が確かめた範囲を JSON で取り込む．範囲は位置ではなく引用で書き，
レビューの本文の中で一つにだけ当てはまることを確かめる．取り込みのたびに位置が
ずれても同じ範囲を指せるようにするためである．

条件の語彙は，購入検討者が知りたい場合（scene，usage，period，person）と，使用経験者の
使用条件（scene，usage，period）に共通に使う．同じ語彙を使うが，欄は別に持つ．
"""

from __future__ import annotations

import sqlite3
from typing import Any

from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import checksum, content_id

CASE_FIELDS = {
    "scene": "場面・環境",
    "usage": "使い方・設定",
    "period": "使用した期間",
    "person": "使う人",
}
"""「どの場合について」の欄．購入検討者が知りたい場合として選ぶ."""

OWNER_FIELDS = ("scene", "usage", "period")
"""使用経験者が自分の使用条件として入力する欄．個人を特定しない粒度にするため，使う人の特性は尋ねない."""


def _locate(text: str, quote: str, label: str) -> tuple[int, int]:
    quote = quote.strip()
    if not quote:
        raise TrialError(f"{label}：引用が空である")
    first = text.find(quote)
    if first < 0:
        raise TrialError(f"{label}：引用「{quote}」がレビューの本文にない")
    if text.find(quote, first + 1) >= 0:
        raise TrialError(
            f"{label}：引用「{quote}」がレビューの本文に複数ある．もっと長く引用する"
        )
    return first, first + len(quote)


def import_mentions(conn: sqlite3.Connection, data: dict[str, Any]) -> list[str]:
    """言及を取り込む．すでにある key の言及は作り直さない.

    `mentions` の各要素は key，topic，review（レビューの id），target（引用の一覧），
    context（引用の一覧．任意）を持つ．同じトピックで対象の範囲が重なる言及は取り込まない．

    `absent_topics`（任意）は，すべてのレビューの原文を確かめて記述がないと判断したトピックの
    一覧である．トピックの名前か，topic と note を持つ要素で書く．購入検討者の画面で
    「レビューに記述なし」と示すのは，この一覧にあるトピックだけである．言及のあるトピックは
    記述がないとは扱えないので，取り込まない．
    """
    material_id = str(data.get("material_id") or "")
    if not material_id and data.get("productId"):
        row = conn.execute(
            "SELECT id FROM material WHERE product_id = ? ORDER BY version DESC LIMIT 1",
            (data["productId"],),
        ).fetchone()
        material_id = row["id"] if row else ""
    if not conn.execute(
        "SELECT 1 FROM material WHERE id = ?", (material_id,)
    ).fetchone():
        raise TrialError(
            "言及の商品が見つからない（material_id か productId を指定する）"
        )
    docs = {
        r["external_id"]: r
        for r in conn.execute(
            "SELECT id, external_id, text FROM document WHERE material_id = ? AND scope = '' AND kind = 'review'",
            (material_id,),
        )
    }
    planned = []
    keys = set()
    for i, m in enumerate(data.get("mentions") or []):
        key = str(m.get("key", "")).strip()
        topic = str(m.get("topic", "")).strip()
        if not key or key in keys:
            raise TrialError("言及の key は空にせず，重複させない")
        keys.add(key)
        if not topic:
            raise TrialError(f"{key}：topic が空である")
        doc = docs.get(str(m.get("review", "")))
        if doc is None:
            raise TrialError(f"{key}：レビュー {m.get('review')} がない")
        targets = [_locate(doc["text"], q, key) for q in m.get("target") or []]
        if not targets:
            raise TrialError(f"{key}：target（反応の対象の引用）が一つもない")
        contexts = [_locate(doc["text"], q, key) for q in m.get("context") or []]
        planned.append(
            {
                "key": key,
                "topic": topic,
                "doc": doc,
                "ord": i,
                "targets": targets,
                "contexts": contexts,
                "note": str(m.get("note", "")),
            }
        )
    absent = []
    for a in data.get("absent_topics") or []:
        entry = (
            {"topic": a, "note": ""}
            if isinstance(a, str)
            else {"topic": a.get("topic", ""), "note": a.get("note", "")}
        )
        name = str(entry["topic"]).strip()
        if not name:
            raise TrialError("absent_topics のトピックが空である")
        absent.append({"topic": name, "note": str(entry["note"])})
    mentioned = {p["topic"] for p in planned} | {
        r["topic"]
        for r in conn.execute(
            "SELECT topic FROM mention WHERE material_id = ?", (material_id,)
        )
    }
    clash = sorted({a["topic"] for a in absent} & mentioned)
    if clash:
        raise TrialError(
            f"言及のあるトピックを，記述のないトピックにはできない: {'，'.join(clash)}"
        )
    by_topic: dict[tuple[str, str], list[tuple[int, int, str]]] = {}
    for p in planned:
        for start, end in p["targets"]:
            for s2, e2, k2 in by_topic.get((p["topic"], p["doc"]["id"]), []):
                if start < e2 and s2 < end:
                    raise TrialError(
                        f"{p['key']} と {k2}：同じトピックで対象の範囲が重なっている"
                    )
            by_topic.setdefault((p["topic"], p["doc"]["id"]), []).append(
                (start, end, p["key"])
            )
    created = []
    with db.transaction(conn):
        for p in planned:
            mention_id = content_id("mnt", material_id, p["key"])
            if conn.execute(
                "SELECT 1 FROM mention WHERE id = ?", (mention_id,)
            ).fetchone():
                continue
            db.insert(
                conn,
                "mention",
                {
                    "id": mention_id,
                    "material_id": material_id,
                    "key": p["key"],
                    "topic": p["topic"],
                    "document_id": p["doc"]["id"],
                    "ord": p["ord"],
                    "note": p["note"],
                    "created_at": db.now(),
                },
            )
            for role, ranges in (("target", p["targets"]), ("context", p["contexts"])):
                for k, (start, end) in enumerate(ranges):
                    db.insert(
                        conn,
                        "mention_range",
                        {
                            "id": content_id("mrg", mention_id, role, k),
                            "mention_id": mention_id,
                            "role": role,
                            "start": start,
                            "end": end,
                            "text": p["doc"]["text"][start:end],
                        },
                    )
            created.append(mention_id)
        for a in absent:
            topic_id = content_id("abt", material_id, a["topic"])
            if conn.execute(
                "SELECT 1 FROM absent_topic WHERE id = ?", (topic_id,)
            ).fetchone():
                continue
            db.insert(
                conn,
                "absent_topic",
                {
                    "id": topic_id,
                    "material_id": material_id,
                    "topic": a["topic"],
                    "note": a["note"],
                    "created_at": db.now(),
                },
            )
    return created


def absent_topics_of(conn: sqlite3.Connection, material_id: str) -> list[str]:
    """研究者が原文を確かめて，レビューに記述がないと判断したトピック."""
    return [
        r["topic"]
        for r in conn.execute(
            "SELECT topic FROM absent_topic WHERE material_id = ? ORDER BY rowid",
            (material_id,),
        )
    ]


def reviews_without_mentions(conn: sqlite3.Connection, material_id: str) -> list[str]:
    """言及が一つもないレビュー（外部ID）．言及を対象にする画面では，このレビューに反応できない."""
    rows = conn.execute(
        "SELECT d.id, d.external_id FROM document d WHERE d.material_id = ? AND d.scope = '' AND d.kind = 'review' "
        "AND NOT EXISTS (SELECT 1 FROM mention m WHERE m.document_id = d.id) ORDER BY d.ord",
        (material_id,),
    )
    return [r["external_id"] or r["id"] for r in rows]


def require_full_coverage(conn: sqlite3.Connection, material_id: str) -> None:
    """どのレビューにも言及があることを確かめる．ないレビューがあれば計画を作らない."""
    missing = reviews_without_mentions(conn, material_id)
    if missing:
        raise TrialError(
            "言及を反応の対象にする計画では，どのレビューにも一つ以上の言及（トピックの記述）が要る．"
            f"言及のないレビュー: {'，'.join(missing)}（study mentions で追加する）"
        )


def mentions_of(conn: sqlite3.Connection, material_id: str) -> list[dict[str, Any]]:
    out = []
    for m in conn.execute(
        "SELECT * FROM mention WHERE material_id = ? ORDER BY ord", (material_id,)
    ):
        ranges = [
            dict(r)
            for r in conn.execute(
                'SELECT role, start, "end" AS "end", text FROM mention_range WHERE mention_id = ? ORDER BY role DESC, start',
                (m["id"],),
            )
        ]
        out.append(
            {
                "id": m["id"],
                "key": m["key"],
                "topic": m["topic"],
                "document_id": m["document_id"],
                "targets": [r for r in ranges if r["role"] == "target"],
                "contexts": [r for r in ranges if r["role"] == "context"],
            }
        )
    return out


def import_vocab(conn: sqlite3.Connection, data: dict[str, Any]) -> str:
    """条件の語彙を取り込む．`vocab` は CASE_FIELDS の各欄の選択肢の一覧."""
    material_id = str(data.get("material_id") or "")
    if not material_id and data.get("productId"):
        row = conn.execute(
            "SELECT id FROM material WHERE product_id = ? ORDER BY version DESC LIMIT 1",
            (data["productId"],),
        ).fetchone()
        material_id = row["id"] if row else ""
    if not conn.execute(
        "SELECT 1 FROM material WHERE id = ?", (material_id,)
    ).fetchone():
        raise TrialError(
            "語彙の商品が見つからない（material_id か productId を指定する）"
        )
    raw = data.get("vocab") or {}
    if set(raw) - set(CASE_FIELDS):
        raise TrialError(f"語彙にない欄: {sorted(set(raw) - set(CASE_FIELDS))}")
    vocab = {}
    for field in CASE_FIELDS:
        values = [str(v).strip() for v in raw.get(field, [])]
        if any(not v for v in values) or len(set(values)) != len(values):
            raise TrialError(f"{CASE_FIELDS[field]}の選択肢は，空にせず重複させない")
        vocab[field] = values
    for field in OWNER_FIELDS:
        if not vocab[field]:
            raise TrialError(
                f"{CASE_FIELDS[field]}の選択肢が要る（使用経験者の使用条件にも使う）"
            )
    body = db.jdump(vocab)
    vocab_id = content_id("voc", material_id, checksum(body))
    with db.transaction(conn):
        if not conn.execute(
            "SELECT 1 FROM condition_vocab WHERE id = ?", (vocab_id,)
        ).fetchone():
            db.insert(
                conn,
                "condition_vocab",
                {
                    "id": vocab_id,
                    "material_id": material_id,
                    "vocab": body,
                    "created_at": db.now(),
                },
            )
    return vocab_id


def vocab_of(conn: sqlite3.Connection, material_id: str) -> dict[str, list[str]] | None:
    row = conn.execute(
        "SELECT vocab FROM condition_vocab WHERE material_id = ? ORDER BY rowid DESC LIMIT 1",
        (material_id,),
    ).fetchone()
    return db.jload(row["vocab"], {}) if row else None
