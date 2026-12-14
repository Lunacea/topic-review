"""実験に提示する商品ページの固定．元の素材と採用した設定を記録する．"""

from __future__ import annotations

import sqlite3
from typing import Any

from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import checksum, content_id
from review_study.materials import digest as digest_mod
from review_study.studies.study2.design import normalize_ui


def _existing_for_items(
    conn: sqlite3.Connection, material_id: str, item_ids: list[str]
) -> dict[str, dict[str, Any]]:
    """質問項目ごとの自動判定と，その根拠の文．判定のない項目があれば止める.

    画面に出すのは自動判定そのものであり，研究者が直したものではない．実際の
    ECサイトで出すものと同じ条件にするためである．判定の精度は参照判定と
    比べて別に求める（`study analyze judge`）．
    """
    from review_study.legacy.assessment import latest_assessment
    from review_study.materials.ingest import base_corpus

    corpus = base_corpus(material_id)
    out: dict[str, dict[str, Any]] = {}
    missing = []
    for item_id in item_ids:
        a = latest_assessment(conn, item_id, corpus)
        if a is None:
            missing.append(item_id)
            continue
        quotes = []
        for ev in db.jload(a["evidence"], []):
            row = conn.execute(
                'SELECT s.start, s."end" AS "end", d.kind, d.external_id, d.text FROM span s '
                "JOIN document d ON d.id = s.document_id WHERE s.id = ?",
                (ev["span_id"],),
            ).fetchone()
            if row is None or any(q["span_id"] == ev["span_id"] for q in quotes):
                continue
            quotes.append(
                {
                    "span_id": ev["span_id"],
                    "source": "review" if row["kind"] == "review" else "product_info",
                    "label": row["external_id"] or "",
                    "text": row["text"][row["start"] : row["end"]],
                }
            )
        out[item_id] = {
            "assessment_id": a["id"],
            "status": a["status"],
            "quotes": quotes,
        }
    if missing:
        raise TrialError(
            f"既存の記述を出す設定だが，判定のない質問項目が{len(missing)}件ある（study assess で判定する）"
        )
    return out


def freeze_page(
    conn: sqlite3.Connection,
    *,
    experiment_id: str,
    material_id: str,
    item_set_id: str,
    label: str = "",
    digest_id: str | None = None,
    ui: dict[str, Any] | None = None,
) -> str:
    """商品ページの内容（商品説明，レビュー，要約，公開済みの質問項目）を固定する."""
    ui = normalize_ui(ui)
    material = conn.execute(
        "SELECT * FROM material WHERE id = ?", (material_id,)
    ).fetchone()
    if material is None:
        raise TrialError(f"商品がない: {material_id}")
    item_set = conn.execute(
        "SELECT * FROM item_set WHERE id = ?", (item_set_id,)
    ).fetchone()
    if item_set is None or item_set["material_id"] != material_id:
        raise TrialError("質問項目の集合が，その商品のものではない")
    documents = [
        dict(d)
        for d in conn.execute(
            "SELECT id, kind, external_id, rating, posted_at, text, ord FROM document "
            "WHERE material_id = ? AND scope = '' AND kind = 'review' ORDER BY ord",
            (material_id,),
        )
    ]
    spans = [
        dict(s)
        for s in conn.execute(
            'SELECT s.id, s.document_id, s.ord, s.start, s."end" AS "end" FROM span s '
            "JOIN document d ON d.id = s.document_id "
            "WHERE d.material_id = ? AND d.scope = '' AND d.kind = 'review' "
            "ORDER BY d.ord, s.ord",
            (material_id,),
        )
    ]
    topics = [
        {"id": r["id"], "name": r["name"], "ord": r["ord"]}
        for r in conn.execute(
            "SELECT * FROM aspect WHERE item_set_id = ? ORDER BY ord", (item_set_id,)
        )
    ]
    items = [
        {"id": r["id"], "topic_id": r["aspect_id"], "ord": r["ord"], "text": r["text"]}
        for r in conn.execute(
            "SELECT * FROM item_current WHERE item_set_id = ? AND published = 1 ORDER BY ord",
            (item_set_id,),
        )
    ]
    if not items:
        raise TrialError("公開済みの質問項目がない")
    digest = None
    if ui["show_digest"] and digest_id:
        loaded = digest_mod.load(conn, digest_id)
        if loaded["material_id"] != material_id:
            raise TrialError("要約が，その商品のものではない")
        digest = {
            "id": loaded["id"],
            "origin": loaded["origin"],
            "summary": loaded["summary"],
            "features": loaded["features"],
        }
    existing = (
        _existing_for_items(conn, material_id, [i["id"] for i in items])
        if ui["show_existing"]
        else {}
    )
    from review_study.materials.targets import absent_topics_of, mentions_of, vocab_of

    mentions = mentions_of(conn, material_id) if ui["target_unit"] == "mention" else []
    if ui["target_unit"] == "mention" and not mentions:
        raise TrialError(
            "言及を反応の対象にする設定だが，商品に言及がない（study mentions で取り込む）"
        )
    if ui["target_unit"] == "mention":
        from review_study.materials.targets import require_full_coverage

        require_full_coverage(conn, material_id)
    if mentions and ui["show_digest"] and digest is not None:
        names = {f["name"] for f in digest["features"]}
        loose = sorted({m["topic"] for m in mentions} - names)
        if loose:
            raise TrialError(
                "言及のトピックは要約のトピックの名前にそろえる（同じボタンで言及を選ぶため）．"
                f"要約にないトピック: {'，'.join(loose)}"
            )
        empty = [
            f["name"]
            for f in digest["features"]
            if f["name"] not in {m["topic"] for m in mentions}
        ]
        if ui["target_unit"] == "mention" and empty:
            raise TrialError(
                "言及を反応の対象にする計画では，要約のどのトピックにも言及が要る（押しても反応できる記述がないため）．"
                f"言及のない要約のトピック: {'，'.join(empty)}"
            )
    absent = absent_topics_of(conn, material_id)
    unknown = sorted(set(absent) - {t["name"] for t in topics})
    if unknown:
        raise TrialError(
            f"記述のないトピックが，質問項目のトピックにない: {'，'.join(unknown)}"
        )
    vocab = vocab_of(conn, material_id)
    if ui["detail_fields"] == "cases_forms" and not vocab:
        raise TrialError(
            "「どの場合について」を使う設定だが，商品に条件の語彙がない（study vocab で取り込む）"
        )
    payload = {
        "kind": "trial_page",
        "experiment_id": experiment_id,
        "item_set_id": item_set_id,
        "material": {
            "id": material["id"],
            "name": material["name"],
            "category": material["category"],
            "spec_text": material["spec_text"],
            "description": material["description"],
            "source": material["source"],
            "edited": bool(material["edited"]),
        },
        "reviews": documents,
        "spans": spans,
        "topics": topics,
        "items": items,
        "digest": digest,
        "existing": existing,
        "mentions": mentions,
        "absent_topics": absent,
        "vocab": vocab,
        "ui": ui,
    }
    body = db.jdump(payload)
    snapshot_id = content_id("snp", experiment_id, material_id, checksum(body))
    with db.transaction(conn):
        if not conn.execute(
            "SELECT 1 FROM snapshot WHERE id = ?", (snapshot_id,)
        ).fetchone():
            db.insert(
                conn,
                "snapshot",
                {
                    "id": snapshot_id,
                    "experiment_id": experiment_id,
                    "material_id": material_id,
                    "label": label,
                    "payload": body,
                    "checksum": checksum(body),
                    "created_at": db.now(),
                },
            )
    return snapshot_id
