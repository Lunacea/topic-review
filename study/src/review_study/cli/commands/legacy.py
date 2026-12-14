"""legacy のコマンド処理．"""

from __future__ import annotations

import sys

from review_study.cli.common import _caller, _conn, _embed, _out, _read_json
from review_study.core.config import Settings
from review_study.legacy import analysis
from review_study.legacy import assessment as assess
from review_study.legacy import generation as generate
from review_study.legacy import owner_judging as legacy_owner_judging
from review_study.llm.diagnostics import llm_report
from review_study.materials.ingest import base_corpus
from review_study.studies.study1 import service as owner


def cmd_generate(args, settings: Settings) -> int:
    conn = _conn(settings)
    result = generate.build_items(
        conn,
        _caller(conn, settings, offline=args.offline),
        args.material,
        source=args.source,
        embed=_embed(settings, offline=args.offline),
        aspect_count=args.aspects,
        items_per_aspect=args.items,
        max_chars=settings.max_material_chars,
        label=args.label,
    )
    _out(
        {
            "item_set_id": result.item_set_id,
            "渡した内容": generate.SOURCE_LABELS_JA[result.source],
            "aspects": result.aspect_count,
            "items": result.item_count,
            "experience_items": result.experience_count,
            "reused_stored_output": result.cached,
        }
    )
    return 0


def cmd_publish(args, settings: Settings) -> int:
    conn = _conn(settings)
    ids = args.items or [
        r["id"]
        for r in conn.execute(
            "SELECT id FROM item WHERE item_set_id = ?", (args.item_set,)
        )
    ]
    count = generate.publish(conn, ids, actor=args.actor)
    _out({"published": count})
    return 0


def cmd_assess(args, settings: Settings) -> int:
    conn = _conn(settings)
    caller = _caller(conn, settings, offline=args.offline)
    embed = _embed(settings, offline=args.offline)
    item_set = conn.execute(
        "SELECT * FROM item_set WHERE id = ?", (args.item_set,)
    ).fetchone()
    if item_set is None:
        print(f"質問項目の集合がない: {args.item_set}", file=sys.stderr)
        return 2
    corpus_key = args.corpus or base_corpus(item_set["material_id"])
    outcomes = assess.assess_item_set(
        conn,
        caller,
        embed,
        item_set_id=args.item_set,
        corpus_key=corpus_key,
        top_k=args.top_k,
        sweep_batch=args.batch,
        only_published=args.published_only,
        stop_on_answerable=not args.full_sweep,
    )
    summary: dict[str, int] = {}
    for outcome in outcomes:
        summary[outcome.status] = summary.get(outcome.status, 0) + 1
    _out(
        {
            "corpus": corpus_key,
            "assessed": len(outcomes),
            "status_counts": summary,
            "with_failure": sum(1 for o in outcomes if o.failure),
            "stopped_early": sum(1 for o in outcomes if o.stopped_early),
        }
    )
    return 0


def cmd_analyze(args, settings: Settings) -> int:
    conn = _conn(settings)
    if args.what == "exp1":
        _out(
            analysis.rq0_summary(
                conn,
                _embed(settings, offline=args.offline),
                item_set_ids=args.item_sets,
                corpus_key=args.corpus,
            )
        )
    else:
        if not args.corpus:
            if not args.item_set:
                raise SystemExit("judge には --item-set か --corpus を指定する")
            row = conn.execute(
                "SELECT material_id FROM item_set WHERE id = ?", (args.item_set,)
            ).fetchone()
            if row is None:
                raise SystemExit(f"質問項目の集合がない: {args.item_set}")
            args.corpus = base_corpus(row["material_id"])
        item_ids = args.items or [
            r["id"]
            for r in conn.execute(
                "SELECT i.id AS id FROM item i JOIN item_set s ON s.id = i.item_set_id "
                "WHERE s.id = ? ORDER BY i.ord",
                (args.item_set,),
            )
        ]
        _out(analysis.rq2_summary(conn, item_ids=item_ids, corpus_key=args.corpus))
    return 0


def cmd_owner_h1(args, settings: Settings) -> int:
    conn = _conn(settings)
    result = owner.h1_analysis(
        conn, args.experiment, bootstrap=args.bootstrap, seed=args.seed
    )
    _out({**result, "groups": owner.group_counts(conn, args.experiment)})
    return 0


def cmd_judge_create(args, settings: Settings) -> int:
    conn = _conn(settings)
    experiment_id = legacy_owner_judging.create_judge_plan(
        conn,
        name=args.name,
        owner_experiment_id=args.owner_experiment,
        situations=_read_json(args.situations),
        span_ids=args.spans or None,
        helpful=_read_json(args.helpful) if args.helpful else None,
        min_n=args.min_n,
        share=args.share,
        note=args.note,
    )
    _out(
        {
            "experiment_id": experiment_id,
            "settings": legacy_owner_judging.judge_plan(conn, experiment_id)[
                "settings"
            ],
        }
    )
    return 0


def cmd_judge_invites(args, settings: Settings) -> int:
    conn = _conn(settings)
    _out(
        legacy_owner_judging.create_judge_invites(
            conn, args.experiment, blocks=args.blocks
        )
    )
    return 0


def cmd_judge_summary(args, settings: Settings) -> int:
    conn = _conn(settings)
    _out(legacy_owner_judging.judge_summary(conn, args.experiment))
    return 0


def cmd_diagnose(args, settings: Settings) -> int:
    """以前の名前．study llm check --connect と同じ（許可していない接続先には接続しない）."""
    report = llm_report(settings, connect=True)
    _out(report)
    return 0 if report["chat"]["allowed"] and report["embed"]["allowed"] else 2
