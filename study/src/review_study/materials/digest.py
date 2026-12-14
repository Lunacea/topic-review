"""レビューの要約と特徴（ECサイトの「お客様のご意見」にあたるもの）.

実験2では，どの方式の商品ページにも同じ要約と特徴のボタンを出す．実際の
ECサイトにはすでにこの機能があり，参加者はそれを見たうえで確かめたいことを
決める．方式の違いだけを比べるため，内容は計画を作った時点で固定する．

要約はレビューの本文だけから作る．商品説明を混ぜると，「レビューに書かれて
いないこと」を扱う本研究の前提が崩れる．特徴には根拠の文を必ず付け，
特徴のボタンを押すと，その文を含むレビューだけを表示する．

モデルが作ったもの（origin=model）は，研究者が確かめてから使う．直したものは
新しい行（origin=manual）として取り込む．元の出力は消さない．
"""

from __future__ import annotations

import sqlite3
from typing import Any

from review_study.core import db
from review_study.core.ids import checksum, content_id
from review_study.llm import prompts
from review_study.llm.client import StructuredCaller
from review_study.llm.schemas import SCHEMA_VERSION, SENTIMENT_LABELS_JA, ReviewDigest

ORIGINS = ("model", "manual", "demo")


class DigestError(ValueError):
    pass


def review_spans(conn: sqlite3.Connection, material_id: str) -> list[dict[str, Any]]:
    """その商品のレビューの文．並びは商品ページと同じ."""
    rows = conn.execute(
        'SELECT s.id, s.ord, s.start, s."end" AS "end", d.id AS document_id, '
        "d.external_id, d.rating, d.text AS doc_text FROM span s "
        "JOIN document d ON d.id = s.document_id "
        "WHERE d.material_id = ? AND d.scope = '' AND d.kind = 'review' ORDER BY d.ord, s.ord",
        (material_id,),
    )
    return [
        {
            "id": r["id"],
            "document_id": r["document_id"],
            "review": r["external_id"],
            "rating": r["rating"],
            "text": r["doc_text"][r["start"] : r["end"]],
        }
        for r in rows
    ]


def _store(
    conn: sqlite3.Connection,
    *,
    material_id: str,
    origin: str,
    summary: str,
    features: list[dict[str, Any]],
    model: str = "",
    prompt_version: str = "",
    run_id: str = "",
    note: str = "",
) -> str:
    if origin not in ORIGINS:
        raise DigestError(f"origin が不正: {origin}")
    known = {s["id"] for s in review_spans(conn, material_id)}
    cleaned = []
    for i, f in enumerate(features, start=1):
        span_ids = [s for s in dict.fromkeys(f.get("span_ids") or []) if s in known]
        if not span_ids:
            raise DigestError(f"特徴「{f.get('name', '')}」に根拠の文がない")
        if f.get("sentiment") not in SENTIMENT_LABELS_JA:
            raise DigestError(f"評価の傾向が不正: {f.get('sentiment')}")
        cleaned.append(
            {
                "key": f"f{i}",
                "name": str(f["name"]).strip(),
                "sentiment": f["sentiment"],
                "summary": str(f.get("summary", "")).strip(),
                "span_ids": span_ids,
            }
        )
    if not summary.strip():
        raise DigestError("要約が空である")
    body = db.jdump({"summary": summary.strip(), "features": cleaned})
    digest_id = content_id("dig", material_id, origin, checksum(body))
    with db.transaction(conn):
        if not conn.execute(
            "SELECT 1 FROM review_digest WHERE id = ?", (digest_id,)
        ).fetchone():
            db.insert(
                conn,
                "review_digest",
                {
                    "id": digest_id,
                    "material_id": material_id,
                    "origin": origin,
                    "model": model,
                    "prompt_version": prompt_version,
                    "run_id": run_id,
                    "summary": summary.strip(),
                    "features": db.jdump(cleaned),
                    "note": note,
                    "created_at": db.now(),
                },
            )
    return digest_id


def generate(
    conn: sqlite3.Connection, caller: StructuredCaller, material_id: str
) -> str:
    """モデルに要約と特徴を作らせて保存する．戻り値は要約の識別子."""
    material = conn.execute(
        "SELECT * FROM material WHERE id = ?", (material_id,)
    ).fetchone()
    if material is None:
        raise DigestError(f"商品がない: {material_id}")
    spans = review_spans(conn, material_id)
    if not spans:
        raise DigestError("レビューがない")
    label_of = {}
    lines = []
    for i, s in enumerate(spans, start=1):
        label = f"S{i}"
        label_of[label] = s["id"]
        lines.append(
            f"[{label}]（レビュー{s['review']}／評価{s['rating']}）{s['text']}"
        )
    value, run_id, _ = caller.call(
        kind="digest",
        prompt_version=prompts.DIGEST_VERSION,
        schema_version=SCHEMA_VERSION,
        model_cls=ReviewDigest,
        system=prompts.DIGEST_SYSTEM,
        user=prompts.digest_user(
            product_name=material["name"], passages="\n".join(lines)
        ),
    )
    features = []
    dropped = []
    for f in value.features:
        span_ids = [label_of[e.strip()] for e in f.evidence if e.strip() in label_of]
        if not span_ids:
            # 実在する根拠のない特徴は採らない．ボタンを押しても何も出せないため．
            dropped.append(f.name)
            continue
        features.append(
            {
                "name": f.name,
                "sentiment": f.sentiment,
                "summary": f.summary,
                "span_ids": span_ids,
            }
        )
    note = f"根拠がないため外した特徴: {'，'.join(dropped)}" if dropped else ""
    return _store(
        conn,
        material_id=material_id,
        origin="model",
        summary=value.summary,
        features=features,
        model=caller.chat.model,
        prompt_version=prompts.DIGEST_VERSION,
        run_id=run_id,
        note=note,
    )


def _resolve_quote(spans: list[dict[str, Any]], review: str, quote: str) -> str:
    """レビューの番号と引用から，文の識別子を求める.

    取り込みのたびに文の識別子が変わっても使えるように，手で書く要約は
    識別子ではなく引用で根拠を示す．
    """
    quote = quote.strip()
    for s in spans:
        if s["review"] == review and (quote in s["text"] or s["text"] in quote):
            return s["id"]
    raise DigestError(f"レビュー{review}に「{quote}」を含む文がない")


def import_digest(
    conn: sqlite3.Connection,
    material_id: str,
    data: dict[str, Any],
    *,
    origin: str = "manual",
    note: str = "",
) -> str:
    """手で書いたか直した要約を取り込む.

    特徴の根拠は `span_ids`（文の識別子）か `evidence`（{review, quote} の並び）で示す．
    """
    spans = review_spans(conn, material_id)
    features = []
    for f in data.get("features") or []:
        span_ids = list(f.get("span_ids") or [])
        for ev in f.get("evidence") or []:
            span_ids.append(_resolve_quote(spans, str(ev["review"]), str(ev["quote"])))
        features.append({**f, "span_ids": span_ids})
    return _store(
        conn,
        material_id=material_id,
        origin=origin,
        summary=str(data.get("summary", "")),
        features=features,
        model=str(data.get("model", "")),
        prompt_version=str(data.get("prompt_version", "")),
        note=note or str(data.get("note", "")),
    )


def load(conn: sqlite3.Connection, digest_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM review_digest WHERE id = ?", (digest_id,)
    ).fetchone()
    if row is None:
        raise DigestError(f"要約がない: {digest_id}")
    return {**dict(row), "features": db.jload(row["features"], [])}


def latest(conn: sqlite3.Connection, material_id: str) -> str | None:
    """その商品の最新の要約．研究者が直したもの（manual）があれば，それを優先する."""
    row = conn.execute(
        "SELECT id FROM review_digest WHERE material_id = ? "
        "ORDER BY CASE origin WHEN 'manual' THEN 0 WHEN 'demo' THEN 1 ELSE 2 END, rowid DESC LIMIT 1",
        (material_id,),
    ).fetchone()
    return row["id"] if row else None


def for_material(conn: sqlite3.Connection, material_id: str) -> list[dict[str, Any]]:
    return [
        {**dict(r), "features": db.jload(r["features"], [])}
        for r in conn.execute(
            "SELECT * FROM review_digest WHERE material_id = ? ORDER BY rowid DESC",
            (material_id,),
        )
    ]
