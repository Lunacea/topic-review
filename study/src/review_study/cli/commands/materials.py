"""materials のコマンド処理．"""

from __future__ import annotations

import json
from pathlib import Path

from review_study.cli.common import _caller, _conn, _out, _read_json
from review_study.core.config import Settings
from review_study.materials import digest, targets
from review_study.materials.ingest import base_corpus, import_material_file


def cmd_import(args, settings: Settings) -> int:
    conn = _conn(settings)
    material_id = import_material_file(
        conn, args.path, max_span_chars=settings.max_span_chars
    )
    spans = conn.execute(
        "SELECT COUNT(*) AS n FROM span s JOIN document d ON d.id = s.document_id "
        "WHERE d.material_id = ?",
        (material_id,),
    ).fetchone()["n"]
    _out(
        {"material_id": material_id, "spans": spans, "corpus": base_corpus(material_id)}
    )
    return 0


def cmd_materials(args, settings: Settings) -> int:
    conn = _conn(settings)
    _out(
        [
            dict(r)
            for r in conn.execute(
                "SELECT id, product_id, version, name, category, edited, source, created_at "
                "FROM material ORDER BY created_at"
            )
        ]
    )
    return 0


def cmd_digest_generate(args, settings: Settings) -> int:
    conn = _conn(settings)
    digest_id = digest.generate(
        conn, _caller(conn, settings, offline=args.offline), args.material
    )
    _out({"digest_id": digest_id, **digest.load(conn, digest_id)})
    return 0


def cmd_digest_import(args, settings: Settings) -> int:
    conn = _conn(settings)
    data = json.loads(Path(args.path).read_text(encoding="utf-8"))
    digest_id = digest.import_digest(
        conn, args.material, data, origin="manual", note=args.note
    )
    _out({"digest_id": digest_id, **digest.load(conn, digest_id)})
    return 0


def cmd_digest_show(args, settings: Settings) -> int:
    conn = _conn(settings)
    spans = {s["id"]: s for s in digest.review_spans(conn, args.material)}
    out = []
    for d in digest.for_material(conn, args.material):
        for f in d["features"]:
            f["evidence"] = [
                {"review": spans[i]["review"], "quote": spans[i]["text"]}
                for i in f["span_ids"]
                if i in spans
            ]
        out.append(d)
    _out({"latest": digest.latest(conn, args.material), "digests": out})
    return 0


def cmd_mentions(args, settings: Settings) -> int:
    conn = _conn(settings)
    data = _read_json(args.path)
    created = targets.import_mentions(conn, data)
    material_id = (
        conn.execute(
            "SELECT material_id FROM mention WHERE id = ?", (created[0],)
        ).fetchone()[0]
        if created
        else ""
    )
    _out(
        {
            "created": len(created),
            "reviews_without_mentions": targets.reviews_without_mentions(
                conn, material_id
            )
            if material_id
            else [],
        }
    )
    return 0


def cmd_vocab(args, settings: Settings) -> int:
    conn = _conn(settings)
    _out({"vocab_id": targets.import_vocab(conn, _read_json(args.path))})
    return 0
