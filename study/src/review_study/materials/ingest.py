"""素材の取り込み.

取り込んだ素材は書き換えない．同じ製品の内容を直す場合は版を上げて別の
素材として取り込む．参加者に見せた内容と，後で集計する内容が食い違わない
ようにするためである．

出典と，実験用に手を入れたかどうかを必ず持たせる．編集した素材で得た結果を
自然な素材の結果と混ぜて集計しないための目印になる．
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from review_study.core import db
from review_study.core.ids import checksum, content_id
from review_study.materials.textseg import (
    Segment,
    check_coverage,
    normalize_for_storage,
    segment,
)


class IngestError(ValueError):
    pass


@dataclass
class MaterialInput:
    product_id: str
    name: str
    category: str
    spec_text: str = ""
    description: str = ""
    source: str = ""
    edited: bool = False
    note: str = ""
    reviews: list[dict[str, Any]] | None = None

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> MaterialInput:
        missing = [k for k in ("productId", "name", "category") if not data.get(k)]
        if missing:
            raise IngestError(f"必須の項目が足りない: {', '.join(missing)}")
        reviews = data.get("reviews") or []
        if not isinstance(reviews, list):
            raise IngestError("reviews は配列にする")
        for i, r in enumerate(reviews):
            if not isinstance(r, dict) or not str(r.get("text", "")).strip():
                raise IngestError(f"reviews[{i}] に本文がない")
        return cls(
            product_id=str(data["productId"]),
            name=str(data["name"]),
            category=str(data["category"]),
            spec_text=str(data.get("spec", "")),
            description=str(data.get("description", "")),
            source=str(data.get("source", "")),
            edited=bool(data.get("edited", False)),
            note=str(data.get("note", "")),
            reviews=reviews,
        )


def product_info_text(m: MaterialInput) -> str:
    parts = [f"商品名: {m.name}", f"カテゴリ: {m.category}"]
    if m.spec_text.strip():
        parts.append(f"仕様:\n{m.spec_text.strip()}")
    if m.description.strip():
        parts.append(f"商品説明:\n{m.description.strip()}")
    return "\n\n".join(parts)


def product_info_text_from_row(row: Any) -> str:
    """保存済みの素材から商品情報の本文を組み立てる."""
    parts = [f"商品名: {row['name']}", f"カテゴリ: {row['category']}"]
    if (row["spec_text"] or "").strip():
        parts.append(f"仕様:\n{row['spec_text'].strip()}")
    if (row["description"] or "").strip():
        parts.append(f"商品説明:\n{row['description'].strip()}")
    return "\n\n".join(parts)


def _next_version(conn: sqlite3.Connection, product_id: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(version), 0) AS v FROM material WHERE product_id = ?",
        (product_id,),
    ).fetchone()
    return int(row["v"]) + 1


def add_document(
    conn: sqlite3.Connection,
    *,
    material_id: str,
    kind: str,
    text: str,
    external_id: str = "",
    source: str = "",
    author_kind: str = "",
    rating: int | None = None,
    posted_at: str | None = None,
    scope: str = "",
    ord_: int = 0,
    max_span_chars: int = 120,
) -> tuple[str, list[Segment]]:
    """原文を一件保存し，区間に分けて保存する.

    区間が原文と食い違っていれば例外を送出して保存しない．引用がずれた
    まま実験を進めるより，取り込みで止めるほうがよい．
    """
    body = normalize_for_storage(text)
    if not body.strip():
        raise IngestError("本文が空である")
    segments = segment(body, max_chars=max_span_chars)
    check_coverage(body, segments)

    doc_id = content_id(
        "doc", material_id, kind, scope, external_id or body[:200], ord_
    )
    db.insert(
        conn,
        "document",
        {
            "id": doc_id,
            "material_id": material_id,
            "kind": kind,
            "external_id": external_id,
            "source": source,
            "author_kind": author_kind,
            "rating": rating,
            "posted_at": posted_at,
            "scope": scope,
            "ord": ord_,
            "text": body,
            "created_at": db.now(),
        },
    )
    db.insert_many(
        conn,
        "span",
        [
            {
                "id": content_id("sp", doc_id, i),
                "document_id": doc_id,
                "ord": i,
                "start": s.start,
                "end": s.end,
                "text": s.text,
            }
            for i, s in enumerate(segments)
        ],
    )
    return doc_id, segments


def import_material(
    conn: sqlite3.Connection,
    data: dict[str, Any],
    *,
    max_span_chars: int = 120,
) -> str:
    m = MaterialInput.from_json(data)
    version = int(data.get("version") or _next_version(conn, m.product_id))
    material_id = content_id("mat", m.product_id, version)

    info = product_info_text(m)
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True)

    with db.transaction(conn):
        if conn.execute(
            "SELECT 1 FROM material WHERE id = ?", (material_id,)
        ).fetchone():
            raise IngestError(
                f"同じ製品・版の素材が既にある: {m.product_id} v{version}"
            )
        db.insert(
            conn,
            "material",
            {
                "id": material_id,
                "product_id": m.product_id,
                "version": version,
                "name": m.name,
                "category": m.category,
                "spec_text": m.spec_text,
                "description": m.description,
                "source": m.source,
                "edited": int(m.edited),
                "note": m.note,
                "checksum": checksum(payload),
                "created_at": db.now(),
            },
        )
        add_document(
            conn,
            material_id=material_id,
            kind="product_info",
            text=info,
            external_id="product_info",
            source=m.source,
            max_span_chars=max_span_chars,
        )
        for i, review in enumerate(m.reviews or []):
            add_document(
                conn,
                material_id=material_id,
                kind="review",
                text=str(review["text"]),
                external_id=str(review.get("id", f"r{i + 1}")),
                source=str(review.get("source", m.source)),
                author_kind=str(review.get("authorKind", "")),
                rating=review.get("rating"),
                posted_at=review.get("postedAt"),
                ord_=i,
                max_span_chars=max_span_chars,
            )
        db.insert(
            conn,
            "corpus",
            {
                "key": base_corpus(material_id),
                "material_id": material_id,
                "revision": 1,
                "updated_at": db.now(),
            },
        )
    return material_id


def import_material_file(
    conn: sqlite3.Connection, path: Path | str, *, max_span_chars: int = 120
) -> str:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return import_material(conn, data, max_span_chars=max_span_chars)


def base_corpus(material_id: str) -> str:
    """共通の素材を指す対象集合の鍵."""
    return f"base:{material_id}"


def session_corpus(session_id: str) -> str:
    """一人の参加者にだけ見える投稿を含む対象集合の鍵."""
    return f"session:{session_id}"


def corpus_revision(conn: sqlite3.Connection, corpus_key: str) -> int:
    row = conn.execute(
        "SELECT revision FROM corpus WHERE key = ?", (corpus_key,)
    ).fetchone()
    if row is None:
        raise IngestError(f"対象集合がない: {corpus_key}")
    return int(row["revision"])


def ensure_corpus(conn: sqlite3.Connection, corpus_key: str, material_id: str) -> int:
    row = conn.execute(
        "SELECT revision FROM corpus WHERE key = ?", (corpus_key,)
    ).fetchone()
    if row is not None:
        return int(row["revision"])
    db.insert(
        conn,
        "corpus",
        {
            "key": corpus_key,
            "material_id": material_id,
            "revision": 1,
            "updated_at": db.now(),
        },
    )
    return 1


def bump_corpus(conn: sqlite3.Connection, corpus_key: str) -> int:
    conn.execute(
        "UPDATE corpus SET revision = revision + 1, updated_at = ? WHERE key = ?",
        (db.now(), corpus_key),
    )
    return corpus_revision(conn, corpus_key)


def corpus_scopes(corpus_key: str) -> tuple[str, ...]:
    """その対象集合で読める原文の範囲．共通素材は常に含む."""
    if corpus_key.startswith("base:"):
        return ("",)
    return ("", corpus_key)


def corpus_documents(
    conn: sqlite3.Connection,
    material_id: str,
    corpus_key: str,
    *,
    kinds: tuple[str, ...] = ("product_info", "review", "supplement"),
) -> list[sqlite3.Row]:
    scopes = corpus_scopes(corpus_key)
    marks_scope = ", ".join("?" for _ in scopes)
    marks_kind = ", ".join("?" for _ in kinds)
    return list(
        conn.execute(
            f"SELECT * FROM document WHERE material_id = ? AND scope IN ({marks_scope}) "
            f"AND kind IN ({marks_kind}) ORDER BY kind, ord, rowid",
            (material_id, *scopes, *kinds),
        )
    )


def corpus_spans(
    conn: sqlite3.Connection,
    material_id: str,
    corpus_key: str,
    *,
    kinds: tuple[str, ...] = ("product_info", "review", "supplement"),
) -> list[sqlite3.Row]:
    scopes = corpus_scopes(corpus_key)
    marks_scope = ", ".join("?" for _ in scopes)
    marks_kind = ", ".join("?" for _ in kinds)
    return list(
        conn.execute(
            "SELECT s.*, d.kind AS doc_kind, d.external_id AS doc_external_id "
            "FROM span s JOIN document d ON d.id = s.document_id "
            f"WHERE d.material_id = ? AND d.scope IN ({marks_scope}) AND d.kind IN ({marks_kind}) "
            "ORDER BY d.kind, d.ord, d.rowid, s.ord",
            (material_id, *scopes, *kinds),
        )
    )
