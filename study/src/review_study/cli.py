"""コマンド行の入口.

処理はすべてここから実行できる．画面からしか行えない操作を作らないのは，
実験の準備を手順として書き残せるようにするためである．
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from . import (
    analysis,
    answer,
    assess,
    db,
    demo,
    digest,
    export,
    generate,
    owner,
    participation,
    power,
    regeneration,
    scoring,
    stats,
    study1,
    study2,
    survey,
    targets,
    trial,
    withdrawal,
)
from . import endpoint as endpoint_mod
from .adapters import build_chat, build_embed
from .adapters.base import AdapterError
from .adapters.offline import HashEmbed, PlaceholderChat
from .config import Settings, load_settings
from .ingest import base_corpus, import_material_file
from .llm import StructuredCaller


def _out(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def _conn(settings: Settings) -> sqlite3.Connection:
    return db.open_db(settings.db_path)


def _caller(conn: sqlite3.Connection, settings: Settings, *, offline: bool) -> StructuredCaller:
    """生成の接続．許可していない接続先なら，組み立てる前に理由を示して止める（endpoint.py）."""
    if not offline:
        endpoint_mod.require(settings.base_url, settings.llm_allowed, what="生成")
    chat = PlaceholderChat() if offline else build_chat(settings)
    return StructuredCaller(conn, settings, chat)


def _embed(settings: Settings, *, offline: bool):
    if not offline and settings.embed_provider != "hash":
        endpoint_mod.require(settings.embed_base_url, settings.llm_allowed, what="埋め込み")
    return HashEmbed() if offline else build_embed(settings)


def cmd_init(args, settings: Settings) -> int:
    conn = _conn(settings)
    _out({"db": str(settings.db_path), "schema": db.SCHEMA_VERSION})
    conn.close()
    return 0


def cmd_import(args, settings: Settings) -> int:
    conn = _conn(settings)
    material_id = import_material_file(conn, args.path, max_span_chars=settings.max_span_chars)
    spans = conn.execute(
        "SELECT COUNT(*) AS n FROM span s JOIN document d ON d.id = s.document_id "
        "WHERE d.material_id = ?",
        (material_id,),
    ).fetchone()["n"]
    _out({"material_id": material_id, "spans": spans, "corpus": base_corpus(material_id)})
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
        for r in conn.execute("SELECT id FROM item WHERE item_set_id = ?", (args.item_set,))
    ]
    count = generate.publish(conn, ids, actor=args.actor)
    _out({"published": count})
    return 0


def cmd_assess(args, settings: Settings) -> int:
    conn = _conn(settings)
    caller = _caller(conn, settings, offline=args.offline)
    embed = _embed(settings, offline=args.offline)
    item_set = conn.execute("SELECT * FROM item_set WHERE id = ?", (args.item_set,)).fetchone()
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


def cmd_scenario(args, settings: Settings) -> int:
    conn = _conn(settings)
    data = json.loads(Path(args.path).read_text(encoding="utf-8"))
    scenario_id = trial.import_scenario(conn, data)
    _out({"scenario_id": scenario_id, "scenario": trial.load_scenario(conn, scenario_id)})
    return 0


def cmd_digest_generate(args, settings: Settings) -> int:
    conn = _conn(settings)
    digest_id = digest.generate(conn, _caller(conn, settings, offline=args.offline), args.material)
    _out({"digest_id": digest_id, **digest.load(conn, digest_id)})
    return 0


def cmd_digest_import(args, settings: Settings) -> int:
    conn = _conn(settings)
    data = json.loads(Path(args.path).read_text(encoding="utf-8"))
    digest_id = digest.import_digest(conn, args.material, data, origin="manual", note=args.note)
    _out({"digest_id": digest_id, **digest.load(conn, digest_id)})
    return 0


def cmd_digest_show(args, settings: Settings) -> int:
    conn = _conn(settings)
    spans = {s["id"]: s for s in digest.review_spans(conn, args.material)}
    out = []
    for d in digest.for_material(conn, args.material):
        for f in d["features"]:
            f["evidence"] = [
                {"review": spans[i]["review"], "quote": spans[i]["text"]} for i in f["span_ids"] if i in spans
            ]
        out.append(d)
    _out({"latest": digest.latest(conn, args.material), "digests": out})
    return 0


def _slot(text: str) -> trial.SlotSpec:
    parts = text.split(":")
    if len(parts) not in (3, 4):
        raise SystemExit("--slot は 商品ID:質問項目の集合ID:状況の文のID[:要約ID] の形で指定する")
    return trial.SlotSpec(*parts)


def cmd_plan_create(args, settings: Settings) -> int:
    conn = _conn(settings)
    methods = args.methods
    if args.design == "within" and methods == list(trial.DEFAULT_METHODS):
        methods = list(trial.PRIMARY_CONTRAST)
    experiment_id = trial.create_plan(
        conn,
        name=args.name,
        slots=[_slot(s) for s in args.slot],
        methods=methods,
        disabled=args.disable,
        time_limit_minutes=args.time_limit,
        recall_max=args.recall_max,
        note=args.note,
        ui={
            "topic_layout": args.topic_layout,
            "show_digest": not args.no_digest,
            "show_existing": args.show_existing,
            "target_unit": args.target_unit,
            "detail_fields": args.detail_fields,
            "confirm": True,
            "inference": args.inference,
            "design": args.design,
            "on_failure": args.on_failure,
            "candidates": args.candidates,
            "attempts": args.attempts,
            "answer_max": args.answer_max,
        },
    )
    _out(trial.plan(conn, experiment_id))
    return 0


def cmd_mentions(args, settings: Settings) -> int:
    conn = _conn(settings)
    data = _read_json(args.path)
    created = targets.import_mentions(conn, data)
    material_id = conn.execute("SELECT material_id FROM mention WHERE id = ?", (created[0],)).fetchone()[0] if created else ""
    _out({"created": len(created),
          "reviews_without_mentions": targets.reviews_without_mentions(conn, material_id) if material_id else []})
    return 0


def cmd_vocab(args, settings: Settings) -> int:
    conn = _conn(settings)
    _out({"vocab_id": targets.import_vocab(conn, _read_json(args.path))})
    return 0


def cmd_answer_invites(args, settings: Settings) -> int:
    conn = _conn(settings)
    codes = [
        answer.create_answer_invite(conn, args.experiment, slot_ord=args.slot, label=args.label)
        for _ in range(args.count)
    ]
    _out({"experiment_id": args.experiment, "slot": args.slot, "codes": codes})
    return 0


def cmd_plan_show(args, settings: Settings) -> int:
    _out(trial.plan(_conn(settings), args.experiment))
    return 0


def cmd_plan_arm(args, settings: Settings) -> int:
    conn = _conn(settings)
    trial.set_arm_enabled(conn, args.experiment, args.method, args.state == "on")
    _out({"arms": trial.plan(conn, args.experiment)["arms"]})
    return 0


def cmd_plan_invites(args, settings: Settings) -> int:
    conn = _conn(settings)
    created = trial.create_invites(conn, args.experiment, stratum=args.stratum, blocks=args.blocks, seed=args.seed)
    _out(
        {
            "invites": created,
            "note": "招待コードはここにしか表示されない．同じ層の参加者には番号の小さいものから順に渡す．",
        }
    )
    return 0


def _write_csv(path: str, columns: list[str], rows: list[dict[str, Any]]) -> None:
    import csv

    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        for row in rows:
            writer.writerow(["" if row.get(k) is None else row.get(k) for k in columns])


def _read_rows(path: str) -> list[dict[str, Any]]:
    import csv

    if path.endswith(".json"):
        return list(_read_json(path))
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def cmd_score_table(args, settings: Settings) -> int:
    conn = _conn(settings)
    if args.name.endswith("sheet") and args.name in scoring.TABLES:
        rows_of, columns = scoring.TABLES[args.name]
        trial.plan(conn, args.experiment)
        rows = rows_of(conn, args.experiment, seed=args.seed)
    else:
        columns, rows = scoring.table(conn, args.experiment, args.name, seed=args.seed)
    _write_csv(args.out, columns, rows)
    _out({"out": args.out, "rows": len(rows)})
    return 0


def cmd_score_import(args, settings: Settings) -> int:
    conn = _conn(settings)
    saved = scoring.import_scores(
        conn, args.experiment, coder=args.coder, unit=args.unit, rows=_read_rows(args.path)
    )
    _out({"saved": saved, "agreement": scoring.agreement(conn, args.experiment, args.unit)})
    return 0


def cmd_score_mapping(args, settings: Settings) -> int:
    conn = _conn(settings)
    saved = scoring.import_mapping(conn, args.experiment, args.pass_, _read_rows(args.path))
    _out({"saved": saved, "mapping": scoring.mapping_agreement(conn, args.experiment),
          "presentation": scoring.presentation_counts(conn, args.experiment)})
    return 0


def cmd_score_rubric(args, settings: Settings) -> int:
    conn = _conn(settings)
    saved = scoring.import_rubric(conn, args.experiment, _read_rows(args.path))
    rows = scoring.rubric_rows(conn, args.experiment)
    _out({"saved": saved, "needs": len(rows), "registered": sum(bool(r["required"]) for r in rows)})
    return 0


def cmd_score_freeze(args, settings: Settings) -> int:
    _out(scoring.freeze_rubric(_conn(settings), args.experiment, args.note))
    return 0


def cmd_score_answers(args, settings: Settings) -> int:
    conn = _conn(settings)
    saved = scoring.import_answer_scores(conn, args.experiment, args.pass_, _read_rows(args.path))
    _out({"saved": saved, "answers": scoring.answer_agreement(conn, args.experiment)})
    return 0


def cmd_score_adequacy(args, settings: Settings) -> int:
    conn = _conn(settings)
    saved = scoring.import_adequacy(conn, args.experiment, _read_rows(args.path))
    classes: dict[str, int] = {}
    for r in scoring.adequacy_rows(conn, args.experiment):
        if r["adequacy_class"]:
            classes[r["adequacy_class"]] = classes.get(r["adequacy_class"], 0) + 1
    _out({"saved": saved, "frames": classes})
    return 0


def cmd_score_regenerate(args, settings: Settings) -> int:
    conn = _conn(settings)
    _out(regeneration.regenerate(conn, args.experiment, _caller(conn, settings, offline=args.offline), repeats=args.repeats))
    return 0


def cmd_score_regeneration(args, settings: Settings) -> int:
    conn = _conn(settings)
    saved = regeneration.import_judgments(conn, args.experiment, _read_rows(args.path))
    result = regeneration.analyze(conn, args.experiment)
    _out({"saved": saved, "runs": result["runs"], "pending": result["pending"]})
    return 0


def cmd_score_auxiliary(args, settings: Settings) -> int:
    result = regeneration.analyze(_conn(settings), args.experiment, replicates=args.replicates, seed=args.seed)
    _out(result)
    return 0


def cmd_survey_open(args, settings: Settings) -> int:
    conn = _conn(settings)
    survey.open_survey(conn, args.experiment)
    _out(survey.survey_state(conn, args.experiment))
    return 0


def cmd_survey_close(args, settings: Settings) -> int:
    conn = _conn(settings)
    survey.close_survey(conn, args.experiment)
    _out(survey.survey_state(conn, args.experiment))
    return 0


def cmd_survey_summary(args, settings: Settings) -> int:
    _out(survey.feedback_summary(_conn(settings), args.experiment))
    return 0


def cmd_score_summary(args, settings: Settings) -> int:
    _out(scoring.summary(_conn(settings), args.experiment))
    return 0


def cmd_score_analysis(args, settings: Settings) -> int:
    result = study2.analyze(_conn(settings), args.experiment)
    for key in ("tasks", "frames"):
        result.pop(key)
    result["burden"].pop("frames", None)
    _out(result)
    return 0


def cmd_owner_posted(args, settings: Settings) -> int:
    conn = _conn(settings)
    if bool(args.pass_) == bool(args.coder):
        raise trial.TrialError("--pass（筆者1人の判定）か --coder（以前の2名の判定）のどちらか一つを指定する")
    if args.pass_:
        saved = owner.import_posted_pass(conn, args.material, args.pass_, _read_rows(args.path))
    else:
        saved = owner.import_posted(conn, args.material, _read_rows(args.path), coder=args.coder)
    _out({"saved": saved, "agreement": owner.posted_agreement(conn, args.material)})
    return 0


def cmd_owner_posted_table(args, settings: Settings) -> int:
    conn = _conn(settings)
    columns, rows = owner.posted_table(conn, args.material, args.name)
    _write_csv(args.out, columns, rows)
    _out({"out": args.out, "rows": len(rows)})
    return 0


def cmd_owner_choices(args, settings: Settings) -> int:
    conn = _conn(settings)
    saved = owner.import_mention_choices(conn, args.material, _read_rows(args.path))
    current = owner.mention_choices(conn, args.material)
    total = conn.execute("SELECT COUNT(*) AS n FROM mention WHERE material_id = ?", (args.material,)).fetchone()["n"]
    _out({
        "saved": saved,
        "mentions": total,
        "adopted": sum(c["decision"] == "adopted" for c in current.values()),
        "excluded": sum(c["decision"] == "excluded" for c in current.values()),
        "unregistered": total - len(current),
    })
    return 0


def cmd_owner_a1(args, settings: Settings) -> int:
    conn = _conn(settings)
    result = study1.analyze(conn, args.experiment, min_posted=args.min_posted)
    if args.mentions_out:
        _write_csv(args.mentions_out, study1.MENTION_COLUMNS, result["mentions"])
    if args.table:
        if not args.out:
            raise trial.TrialError("--table には --out を指定する")
        columns, rows = study1.table(result, args.table)
        _write_csv(args.out, columns, rows)
    result.pop("responses")
    _out({k: v for k, v in result.items() if k != "mentions" or not (args.mentions_out or args.table)})
    return 0


def cmd_compare(args, settings: Settings) -> int:
    conn = _conn(settings)
    methods = [a["method"] for a in trial.arms(conn, args.experiment)] if args.all_methods else None
    _out(trial.comparison_summary(conn, args.experiment, methods=methods))
    return 0


def cmd_power(args, settings: Settings) -> int:
    """研究2の本実験の規模を，割り付けと反復の構造を再現したシミュレーションで見積もる（現在の設計．データベースを使わない）."""
    sc = power.with_overrides(
        power.WithinScenario(),
        owners=args.owners,
        questions_per_owner=args.questions_per_owner,
        free_time_sec=args.free_time,
        time_ratio=args.time_ratio,
        sd_time_buyer=args.sd_time_buyer,
        sd_time_resid=args.sd_time_resid,
        time_limit_sec=args.time_limit,
        p_role=args.p_role,
        p_free=args.p_free,
        sd_buyer=args.sd_buyer,
        sd_owner=args.sd_owner,
        sd_item=args.sd_item,
        answer_mean_sec=args.answer_mean,
        answer_diff_sec=args.answer_diff,
        answer_sd_log=args.answer_sd_log,
        sd_owner_time=args.sd_owner_time,
    )
    _out([power.simulate_within(sc, n, reps=args.reps, seed=args.seed) for n in args.n])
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


def cmd_export(args, settings: Settings) -> int:
    conn = _conn(settings)
    if args.analysis:
        path = export.analysis_bundle(conn, args.out)
    else:
        path = export.export_bundle(conn, args.out)
    _out({"path": str(path), "bytes": path.stat().st_size, "kind": "analysis" if args.analysis else "full"})
    return 0


def cmd_withdraw(args, settings: Settings) -> int:
    conn = _conn(settings)
    if bool(args.code) == bool(args.kind and args.id):
        raise ValueError("--code か，--kind と --id の組のどちらか一方を指定する")
    kind, subject = withdrawal.resolve_code(conn, args.code) if args.code else (args.kind, args.id)
    _out(withdrawal.withdraw(conn, kind, subject, args.reason))
    return 0


def cmd_withdrawals(args, settings: Settings) -> int:
    _out(withdrawal.rows(_conn(settings)))
    return 0


def llm_report(settings: Settings, *, connect: bool = False) -> dict[str, Any]:
    """生成と埋め込みの接続先・モデル名と，許可した先か．connect のときだけ，許可した先に接続して確かめる."""
    chat_check = endpoint_mod.check(settings.base_url, settings.llm_allowed)
    report: dict[str, Any] = {
        "chat": {"provider": settings.provider, "base_url": chat_check.url, "model": settings.chat_model,
                 "allowed": chat_check.allowed, "reason": chat_check.reason},
    }
    if settings.embed_provider == "hash":
        report["embed"] = {"provider": "hash", "base_url": "", "model": "offline-bigram", "allowed": True,
                           "reason": "モデルを使わない（接続しない）"}
    else:
        embed_check = endpoint_mod.check(settings.embed_base_url, settings.llm_allowed)
        report["embed"] = {"provider": settings.embed_provider, "base_url": embed_check.url,
                           "model": settings.embed_model, "allowed": embed_check.allowed, "reason": embed_check.reason}
    report["allowlist"] = list(settings.llm_allowed) or endpoint_mod.DEFAULT_LABEL
    report["note"] = ("サーバ側での外部への転送とログの保存の有無は，ここでは確かめられない．研究室のサーバの設定で確認して記録する．"
                      "接続を試すのは --connect を付けたときだけ")
    if connect:
        result: dict[str, Any] = {}
        if report["chat"]["allowed"]:
            try:
                result["chat"] = build_chat(settings).describe()
            except Exception as exc:  # noqa: BLE001 - 確認なので理由をそのまま出す
                result["chat_error"] = str(exc)
        if report["embed"]["allowed"]:
            try:
                vectors = build_embed(settings).embed(["接続の確認"])
                result["embed_dim"] = int(vectors.shape[1])
            except Exception as exc:  # noqa: BLE001
                result["embed_error"] = str(exc)
        report["connection"] = result
    return report


def cmd_llm_check(args, settings: Settings) -> int:
    report = llm_report(settings, connect=args.connect)
    _out(report)
    return 0 if report["chat"]["allowed"] and report["embed"]["allowed"] else 2


def cmd_demo(args, settings: Settings) -> int:
    conn = _conn(settings)
    result = demo.setup(conn, max_span_chars=settings.max_span_chars)
    base = f"http://{args.host}:{args.port}"
    _out(
        {
            **result,
            "参加者の画面": f"{base}/p",
            "招待コード": {trial.METHOD_LABELS_JA[m]: c for m, c in result["codes"].items()},
            "研究者の画面": f"{base}/research/experiments/{result['experiment_id']}",
            "採点の画面": f"{base}/code?experiment={result['experiment_id']}",
            "研究1（使用経験者）の画面": f"{base}/o",
            "研究1の招待コード": result["owner_code"],
            "使用経験者が依頼に答える画面": f"{base}/a",
            "依頼に答える招待コード": result["answer_code"],
            "注意": "デモの招待コードは使い回せる．終わったあとに同じコードを入れると新しいセッションになる．",
        }
    )
    return 0


def _read_json(path: str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def cmd_owner_create(args, settings: Settings) -> int:
    conn = _conn(settings)
    experiment_id = owner.create_owner_plan(
        conn,
        name=args.name,
        material_id=args.material,
        conditions=_read_json(args.conditions) if args.conditions else {},
        usage_questions=_read_json(args.usage_questions) if args.usage_questions else None,
        match_on=args.match_on,
        note=args.note,
        target_unit=args.target_unit,
    )
    _out({"experiment_id": experiment_id})
    return 0


def cmd_owner_invites(args, settings: Settings) -> int:
    conn = _conn(settings)
    if args.answer_experiment:
        # 研究1と研究2の回答をまとめた参加（入口は /u）．研究1と研究2の順は半数ずつになるよう決める．
        created = participation.create_invites(
            conn, args.answer_experiment, [args.experiment, *args.with_owner], args.count,
            label=args.label, route=args.route, relation=args.relation,
        )
        _out({"experiment_id": args.experiment, "answer_experiment_id": args.answer_experiment,
              "entry": "/u", "invites": created})
        return 0
    codes = [
        owner.create_owner_invite(
            conn, args.experiment, label=args.label, method=args.method, route=args.route, relation=args.relation
        )
        for _ in range(args.count)
    ]
    _out({"experiment_id": args.experiment, "codes": codes})
    return 0


def cmd_owner_h1(args, settings: Settings) -> int:
    conn = _conn(settings)
    result = owner.h1_analysis(conn, args.experiment, bootstrap=args.bootstrap, seed=args.seed)
    _out({**result, "groups": owner.group_counts(conn, args.experiment)})
    return 0


def cmd_judge_create(args, settings: Settings) -> int:
    conn = _conn(settings)
    experiment_id = owner.create_judge_plan(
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
    _out({"experiment_id": experiment_id, "settings": owner.judge_plan(conn, experiment_id)["settings"]})
    return 0


def cmd_judge_invites(args, settings: Settings) -> int:
    conn = _conn(settings)
    _out(owner.create_judge_invites(conn, args.experiment, blocks=args.blocks))
    return 0


def cmd_judge_summary(args, settings: Settings) -> int:
    conn = _conn(settings)
    _out(owner.judge_summary(conn, args.experiment))
    return 0


def cmd_diagnose(args, settings: Settings) -> int:
    """以前の名前．study llm check --connect と同じ（許可していない接続先には接続しない）."""
    report = llm_report(settings, connect=True)
    _out(report)
    return 0 if report["chat"]["allowed"] and report["embed"]["allowed"] else 2


def cmd_serve(args, settings: Settings) -> int:
    import uvicorn

    from .web.app import create_app

    uvicorn.run(create_app(settings), host=args.host, port=args.port, log_level="info")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="study", description="レビュー研究の実験システム（CLI）")
    parser.add_argument("--db", help="SQLiteファイルの場所（既定は環境変数 STUDY_DB）")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="データベースを作る").set_defaults(func=cmd_init)

    p = sub.add_parser("import", help="素材JSONを取り込む")
    p.add_argument("path")
    p.set_defaults(func=cmd_import)

    sub.add_parser("materials", help="素材の一覧").set_defaults(func=cmd_materials)

    p = sub.add_parser("generate", help="質問項目を作る")
    p.add_argument("material")
    p.add_argument(
        "--source",
        choices=generate.SOURCES,
        default="product_info",
        help="モデルに渡す内容．指示文は三つとも同じ",
    )
    p.add_argument("--aspects", type=int, default=6)
    p.add_argument("--items", type=int, default=3)
    p.add_argument("--label", default="")
    p.add_argument("--offline", action="store_true", help="モデルに接続しない（動作確認用）")
    p.set_defaults(func=cmd_generate)

    p = sub.add_parser("publish", help="質問項目を公開する")
    p.add_argument("--item-set", required=True)
    p.add_argument("--items", nargs="*")
    p.add_argument("--actor", default="researcher")
    p.set_defaults(func=cmd_publish)

    p = sub.add_parser("assess", help="回答可能性を判定する")
    p.add_argument("--item-set", required=True)
    p.add_argument("--corpus")
    p.add_argument("--top-k", type=int, default=12)
    p.add_argument("--batch", type=int, default=10)
    p.add_argument("--published-only", action="store_true")
    p.add_argument(
        "--full-sweep",
        action="store_true",
        help="必要な要素が揃っても残りの区間を確かめる（反例や条件の違いを見る）",
    )
    p.add_argument("--offline", action="store_true")
    p.set_defaults(func=cmd_assess)

    digest_parser = sub.add_parser("digest", help="レビューの要約と特徴（どの方式にも出す共通の土台）")
    digest_sub = digest_parser.add_subparsers(dest="digest_command", required=True)
    p = digest_sub.add_parser("generate", help="モデルで作る．使う前に研究者が確かめる")
    p.add_argument("material")
    p.add_argument("--offline", action="store_true")
    p.set_defaults(func=cmd_digest_generate)
    p = digest_sub.add_parser("import", help="研究者が書いたか直した要約を取り込む（JSON）")
    p.add_argument("material")
    p.add_argument("path")
    p.add_argument("--note", default="", help="直した点")
    p.set_defaults(func=cmd_digest_import)
    p = digest_sub.add_parser("show", help="要約の一覧と，根拠の文を表示する")
    p.add_argument("material")
    p.set_defaults(func=cmd_digest_show)

    p = sub.add_parser("mentions", help="言及（反応の対象の範囲）を取り込む（JSON）")
    p.add_argument("path")
    p.set_defaults(func=cmd_mentions)

    p = sub.add_parser("vocab", help="条件の語彙（どの場合について／使用経験者の使用条件）を取り込む（JSON）")
    p.add_argument("path")
    p.set_defaults(func=cmd_vocab)

    answer_parser = sub.add_parser("answer", help="研究2の第二段階（使用経験者が依頼に答える）")
    answer_sub = answer_parser.add_subparsers(dest="answer_command", required=True)
    p = answer_sub.add_parser("invites", help="使用経験者の招待コードを作る")
    p.add_argument("--experiment", required=True)
    p.add_argument("--slot", type=int, choices=(0, 1), required=True, help="商品の番号（計画の1件目が0）")
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--label", default="")
    p.set_defaults(func=cmd_answer_invites)

    p = sub.add_parser("scenario", help="状況の文と指定要求を取り込む（JSON）")
    p.add_argument("path")
    p.set_defaults(func=cmd_scenario)

    plan_parser = sub.add_parser("plan", help="実験2の計画")
    plan_sub = plan_parser.add_subparsers(dest="plan_command", required=True)
    p = plan_sub.add_parser("create", help="実験2を作る．商品は2件")
    p.add_argument("--name", required=True)
    p.add_argument(
        "--slot",
        action="append",
        required=True,
        help="商品ID:質問項目の集合ID:状況の文のID[:要約ID]．2回指定する．要約IDを省くと最新の要約を使う",
    )
    p.add_argument("--methods", nargs="+", default=list(trial.DEFAULT_METHODS), choices=trial.METHODS)
    p.add_argument(
        "--disable",
        nargs="*",
        default=[],
        choices=trial.METHODS,
        help="作った時点で使わない設定にする方式（例：reactions）",
    )
    p.add_argument("--time-limit", type=int, default=8, help="1つの商品ページの制限時間（分）．商品ページを表示してから数え，達したら未完了として終える")
    p.add_argument("--recall-max", type=int, default=20)
    p.add_argument("--note", default="")
    p.add_argument(
        "--topic-layout",
        choices=trial.UI_OPTIONS["topic_layout"],
        default=trial.UI_OPTIONS["topic_layout"][0],
        help="質問項目のトピックの見せ方（予備調査で決める）",
    )
    p.add_argument("--no-digest", action="store_true", help="レビューの要約と特徴を出さない")
    p.add_argument(
        "--show-existing",
        action="store_true",
        help="質問項目の下に既存の記述を出す（予備調査で効果を一度だけ見るためのもの）",
    )
    p.add_argument("--target-unit", choices=trial.UI_OPTIONS["target_unit"], default="sentence",
                   help="立場別の反応の対象（文か言及）．言及にするときは study mentions で取り込んでおく")
    p.add_argument("--detail-fields", choices=trial.UI_OPTIONS["detail_fields"], default="lack_types",
                   help="「もっと詳しく知りたい」に添えるもの．cases_forms にするときは study vocab で取り込んでおく")
    p.add_argument("--inference", choices=trial.UI_OPTIONS["inference"], default="template",
                   help="依頼の候補を作る方式（実験の環境として報告する）")
    p.add_argument("--design", choices=trial.DESIGNS, default="between",
                   help="within は提案の方式と自由記述の参加者内比較（現在の研究2の本実験．D76）．方式は role と free_text になる")
    p.add_argument("--on-failure", choices=trial.UI_OPTIONS["on_failure"], default="fail",
                   help="モデルが候補を作れなかったとき．fail は失敗として残す（本実験の既定．D49）")
    p.add_argument("--candidates", type=int, default=trial.UI_NUMBERS["candidates"][0],
                   help="候補の数（未確定．Q07で予備調査後に固定）")
    p.add_argument("--attempts", type=int, default=trial.UI_NUMBERS["attempts"][0],
                   help="生成の試行回数（未確定．Q07で予備調査後に固定）")
    p.add_argument("--answer-max", type=int, default=trial.UI_NUMBERS["answer_max"][0],
                   help="使用経験者一人に割り付ける質問の上限（両商品の合計．一人あたり平均6問程度になるよう設定する）")
    p.set_defaults(func=cmd_plan_create)

    p = plan_sub.add_parser("show", help="計画を表示する")
    p.add_argument("--experiment", required=True)
    p.set_defaults(func=cmd_plan_show)

    p = plan_sub.add_parser("arm", help="方式を使う・使わないを切り替える")
    p.add_argument("--experiment", required=True)
    p.add_argument("--method", required=True, choices=trial.METHODS)
    p.add_argument("state", choices=("on", "off"))
    p.set_defaults(func=cmd_plan_arm)

    p = plan_sub.add_parser("invites", help="層ごとに招待のまとまりを作る")
    p.add_argument("--experiment", required=True)
    p.add_argument("--stratum", default="", help="層の名前（例：ECサイトの利用が週1回以上）")
    p.add_argument("--blocks", type=int, default=1)
    p.add_argument("--seed", type=int, default=None, help="割り付けの順の乱数の種（記録用）")
    p.set_defaults(func=cmd_plan_invites)

    score_parser = sub.add_parser("score", help="研究2（参加者内比較）の採点表と主要な集計")
    score_sub = score_parser.add_subparsers(dest="score_command", required=True)
    p = score_sub.add_parser(
        "table",
        help="判定表・採点表（mapping-sheet-1／2，mapping-final，rubric，answer-sheet-1／2，answer-final，adequacy-sheet．"
        "以前の計画は question-sheet，answer-sheet）か記録と集計表（mapping，answer-scores，adequacy，feedback，frames，phases），"
        "分析の表（analysis-time，analysis-info，analysis-burden，analysis-decision など．S10.8），"
        "補助分析の判定表と表（regeneration-sheet，regeneration-runs，regeneration-targets，analysis-regeneration）をCSVに書く",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("--name", required=True, choices=scoring.table_names())
    p.add_argument("--out", required=True)
    p.add_argument("--seed", type=int, default=None, help="採点表の並びの乱数の種")
    p.set_defaults(func=cmd_score_table)
    p = score_sub.add_parser("import", help="記入した採点表を取り込む（協議後の判定は --coder consensus）")
    p.add_argument("--experiment", required=True)
    p.add_argument("--unit", required=True, choices=scoring.UNITS)
    p.add_argument("--coder", required=True)
    p.add_argument("path")
    p.set_defaults(func=cmd_score_import)
    p = score_sub.add_parser(
        "mapping",
        help="質問と知りたい情報の対応づけの判定表を取り込む（判定表は score table --name mapping-sheet-1 / "
        "mapping-sheet-2 / mapping-final で書き出す）．任意の欄 personal_info（no＝そのまま示す，redact＝presentation_text "
        "の文を示す，withhold＝示さない）で，使用経験者に示す前の個人の情報の確認も記録する",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("--pass", dest="pass_", required=True, choices=scoring.MAPPING_PASSES,
                   help="1＝1回目，2＝1回目を伏せ順序を改めた2回目，final＝2回の判定が異なった質問の決め直し")
    p.add_argument("path")
    p.set_defaults(func=cmd_score_mapping)
    p = score_sub.add_parser(
        "rubric",
        help="知りたい情報ごとの必須情報と採点の例を登録する（表は score table --name rubric で書き出す．"
        "列：need_id，required，examples）．固定した後は登録しない",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("path")
    p.set_defaults(func=cmd_score_rubric)
    p = score_sub.add_parser("freeze", help="必須情報と採点の例を固定し，日時を記録する．固定する前は回答の採点を取り込まない")
    p.add_argument("--experiment", required=True)
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_score_freeze)
    p = score_sub.add_parser(
        "answers",
        help="回答の採点表（筆者1人）を取り込む（採点表は score table --name answer-sheet-1 / answer-sheet-2 / "
        "answer-final で書き出す）",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("--pass", dest="pass_", required=True, choices=scoring.ANSWER_PASSES,
                   help="1＝1回目，2＝1回目を伏せ順序を改めた2回目，final＝2回の採点が異なった回答の決め直し")
    p.add_argument("path")
    p.set_defaults(func=cmd_score_answers)
    p = score_sub.add_parser(
        "adequacy",
        help="質問の適切さ（補助指標）の判定表を取り込む（判定表は score table --name adequacy-sheet で書き出す．"
        "adequate に yes／no）",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("path")
    p.set_defaults(func=cmd_score_adequacy)
    p = score_sub.add_parser("summary", help="方式ごとの記述統計と採点者間の一致")
    p.add_argument("--experiment", required=True)
    p.set_defaults(func=cmd_score_summary)
    p = score_sub.add_parser(
        "analysis",
        help="研究2の分析（作成時間の検定と打ち切りの感度分析，必要な情報が得られた割合と回答時間の差と区間，三つの条件による判断，"
        "補助指標）．表は score table --name analysis-* で書き出す",
    )
    p.add_argument("--experiment", required=True)
    p.set_defaults(func=cmd_score_analysis)

    p = score_sub.add_parser(
        "regenerate",
        help="補助分析：提案の方式で最初の生成の起点が記述箇所だった課題の最初の記述箇所について，記述箇所の情報を入力する・"
        "入力しない入力で，設定した生成の接続を使って候補を3回ずつ生成し直して記録する（記録済みの分は飛ばす）",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("--repeats", type=int, default=regeneration.REPEATS, help="条件ごとの生成の回数")
    p.add_argument("--offline", action="store_true", help="外部に接続しない仮の生成を使う（動作の確認用）")
    p.set_defaults(func=cmd_score_regenerate)
    p = score_sub.add_parser(
        "regeneration",
        help="補助分析の判定表を取り込む（判定表は score table --name regeneration-sheet で書き出す．"
        "条件を伏せて無作為に並べた表で，1位の候補が知りたい情報を尋ねているかを asks に yes／no．1回だけ判定する）",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("path")
    p.set_defaults(func=cmd_score_regeneration)
    p = score_sub.add_parser(
        "auxiliary",
        help="補助分析の結果（条件ごとの割合と件数，対象ごとの差の平均と対象のブートストラップの区間）．"
        "表は score table --name analysis-regeneration，regeneration-runs，regeneration-targets",
    )
    p.add_argument("--experiment", required=True)
    p.add_argument("--replicates", type=int, default=stats.BOOTSTRAP_REPLICATES, help="ブートストラップの反復回数")
    p.add_argument("--seed", type=int, default=stats.BOOTSTRAP_SEED, help="ブートストラップの乱数の種")
    p.set_defaults(func=cmd_score_auxiliary)

    survey_parser = sub.add_parser("survey", help="研究2：すべての回答が得られた後の，購入検討者への回答の提示（入口は /f）")
    survey_sub = survey_parser.add_subparsers(dest="survey_command", required=True)
    for name, func, text in (
        ("open", cmd_survey_open, "アンケートを開く（使用経験者の受付を締め切った後）"),
        ("close", cmd_survey_close, "アンケートを閉じる"),
        ("summary", cmd_survey_summary, "示した件数と回収した件数（方式ごと・購入検討者ごと）．行は score table --name feedback"),
    ):
        p = survey_sub.add_parser(name, help=text)
        p.add_argument("--experiment", required=True)
        p.set_defaults(func=func)

    p = sub.add_parser("compare", help="実験2の集計（方式ごとの記述統計と参加者ごとの値）")
    p.add_argument("--experiment", required=True)
    p.add_argument("--all-methods", action="store_true", help="使わない設定の方式も含める")
    p.set_defaults(func=cmd_compare)

    power_help = ("研究2の本実験の規模の試算（購入検討者が2商品で提案の方式と自由記述を一つずつ使う設計．三つの条件がそろう確率と"
                  "区間の半幅．データベースを使わない．仮定は予備実験の前の仮の値）")
    p = sub.add_parser("power", help=power_help, description=power_help)
    p.add_argument("--within", action="store_true", help="互換のための指定（現在の設計の試算は指定しなくても行う）")
    p.add_argument("--n", type=int, nargs="+", default=list(power.WITHIN_NS), help="購入検討者の数（4の倍数で順序が釣り合う）")
    p.add_argument("--reps", type=int, default=500, help="シミュレーションの反復回数")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--owners", type=int, help="使用経験者の数（省くと質問の総数 ÷ 一人の質問数の切り上げ．12名で8名）")
    p.add_argument("--questions-per-owner", type=int, help="使用経験者一人の質問数の目安（既定 6）")
    p.add_argument("--free-time", type=float, help="自由記述の作成時間の幾何平均（秒．既定 300）")
    p.add_argument("--time-ratio", type=float, help="提案の方式の作成時間の比（既定 0.75）")
    p.add_argument("--sd-time-buyer", type=float, help="作成時間の対数の購入検討者の標準偏差（既定 0.25）")
    p.add_argument("--sd-time-resid", type=float, help="作成時間の対数の残差の標準偏差（既定 0.25）")
    p.add_argument("--time-limit", type=float, help="制限時間（秒．既定 480）")
    p.add_argument("--p-role", type=float, help="提案の方式で必要な情報が得られる確率（既定 0.55）")
    p.add_argument("--p-free", type=float, help="自由記述で必要な情報が得られる確率（既定 0.55）")
    p.add_argument("--sd-buyer", type=float, help="必要な情報が得られるかの購入検討者の変量効果（ロジット．既定 0.8）")
    p.add_argument("--sd-owner", type=float, help="同じく使用経験者の変量効果（既定 0.5）")
    p.add_argument("--sd-item", type=float, help="同じく知りたい情報の変量効果（既定 0.5）")
    p.add_argument("--answer-mean", type=float, help="自由記述の質問1問の回答時間の平均（秒．既定 120）")
    p.add_argument("--answer-diff", type=float, help="提案の方式の回答時間の平均の差（秒．既定 0）")
    p.add_argument("--answer-sd-log", type=float, help="回答時間の対数の残差の標準偏差（既定 0.6）")
    p.add_argument("--sd-owner-time", type=float, help="回答時間の対数の使用経験者の標準偏差（既定 0.3）")
    p.set_defaults(func=cmd_power)

    p = sub.add_parser("analyze", help="集計する")
    p.add_argument(
        "what",
        choices=("exp1", "judge"),
        help="exp1＝実験1（質問項目の作り方），judge＝付録Aの判定の精度",
    )
    p.add_argument("--item-sets", nargs="*", default=[])
    p.add_argument("--item-set")
    p.add_argument("--items", nargs="*")
    p.add_argument("--corpus", help="exp1 では必須．judge では省くと質問項目の集合の商品になる")
    p.add_argument("--offline", action="store_true")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser(
        "export",
        help="実験記録をZIPに書き出す．既定は研究者用の全件（撤回した参加者に印を付ける）．--analysis は分析用"
        "（撤回した参加者，直接の識別子，分析に要らない自由記述を除き，表の説明を付ける）",
    )
    p.add_argument("--out", default="export.zip")
    p.add_argument("--analysis", action="store_true", help="分析用の書き出しにする")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser(
        "withdraw",
        help="参加者の撤回を記録する（記録は消さず，分析・判定表・割り当て・アンケート・分析用の書き出しから除く．"
        "取り消せない）．撤回した参加者を除いたデータは export --analysis で作る",
    )
    p.add_argument("--kind", choices=tuple(withdrawal.KINDS),
                   help="buyer（購入検討者．trial_session の id），participation（研究1と研究2をまとめた参加），"
                   "owner_session（研究1だけの招待），answer_session（研究2の回答だけの招待）")
    p.add_argument("--id", help="撤回する参加者の記録の id")
    p.add_argument("--code", help="参加者の招待コード（--kind と --id の代わり）")
    p.add_argument("--reason", required=True, choices=tuple(withdrawal.REASONS),
                   help="participant_request（本人の申し出），consent_issue（同意の確認の不備），"
                   "ineligible（参加の条件を満たさない），other（その他）")
    p.set_defaults(func=cmd_withdraw)
    sub.add_parser("withdrawals", help="撤回の一覧").set_defaults(func=cmd_withdrawals)

    llm_parser = sub.add_parser("llm", help="言語モデルの接続先（研究室のサーバ）の確認")
    llm_sub = llm_parser.add_subparsers(dest="llm_command", required=True)
    p = llm_sub.add_parser(
        "check",
        help="生成と埋め込みの接続先とモデル名，許可した先か（STUDY_LLM_ALLOWED）を表示する．接続はしない．"
        "許可していない接続先があれば終了コード2",
    )
    p.add_argument("--connect", action="store_true", help="許可した接続先に実際に接続して確かめる")
    p.set_defaults(func=cmd_llm_check)

    p = sub.add_parser("demo", help="決まった招待コードで開けるデモ一式を用意する")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_demo)

    owner_parser = sub.add_parser("owner", help="研究1の第一段階（使用経験者の反応）")
    owner_sub = owner_parser.add_subparsers(dest="owner_command", required=True)
    p = owner_sub.add_parser("create", help="第一段階の計画を作る．見せるレビューを固定する")
    p.add_argument("--name", required=True)
    p.add_argument("--material", required=True, help="商品の material_id")
    p.add_argument("--conditions", help="使用条件の選択肢（JSON：period，scene，usage の各一覧）．省くと使用条件を尋ねない（A1の主評価）")
    p.add_argument("--usage-questions", help="使用確認の質問（JSON：key，textを持つ質問の一覧）")
    p.add_argument("--match-on", default="scene", choices=list(owner.CONDITION_FIELDS))
    p.add_argument("--note", default="")
    p.add_argument("--target-unit", default="mention", choices=owner.TARGET_UNITS,
                   help="立場別の反応の対象の単位（既定は言及．先に study mentions で取り込む）")
    p.set_defaults(func=cmd_owner_create)
    p = owner_sub.add_parser("invites", help="招待コードを作る")
    p.add_argument("--experiment", required=True)
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--label", default="")
    p.add_argument("--method", default="role", choices=owner.OWNER_METHODS,
                   help="第一段階の方式．本実験は role．reactions は予備調査で試す")
    p.add_argument("--route", default="", help="募集の経路（例：大学の掲示）")
    p.add_argument("--relation", default="", choices=["", *owner.INVITE_RELATIONS],
                   help="筆者との関係の有無（yes か no）")
    p.add_argument("--answer-experiment", default="",
                   help="研究2の計画（参加者内比較）．指定すると，研究1と研究2の回答を一つのコードで続けて行う招待を作る（入口は /u）")
    p.add_argument("--with", dest="with_owner", action="append", default=[],
                   help="もう一方の商品の研究1の計画（--answer-experiment と使う．省くとこの商品だけ）")
    p.set_defaults(func=cmd_owner_invites)
    p = owner_sub.add_parser(
        "choices",
        help="言及ごとの二つの文（記述の内容を表す文と反対の内容を表す文）と採否を取り込む（CSVかJSON）．計画の作成前に行う",
    )
    p.add_argument("--material", required=True)
    p.add_argument("path", help="列：mention，decision（adopted／excluded），content，opposite，failed（1〜4），note")
    p.set_defaults(func=cmd_owner_choices)
    p = owner_sub.add_parser("h1", help="仮説1の集計（不一致率の差と付与率の関連）")
    p.add_argument("--experiment", required=True)
    p.add_argument("--bootstrap", type=int, default=1000)
    p.add_argument("--seed", type=int, default=0)
    p.set_defaults(func=cmd_owner_h1)
    p = owner_sub.add_parser(
        "posted-table",
        help="A1：投稿済みのレビューの集計の判定表（posted-sheet-1，posted-sheet-2，posted-final）か判定の記録（posted）をCSVに書く",
    )
    p.add_argument("--material", required=True)
    p.add_argument("--name", required=True, choices=list(owner.POSTED_TABLES))
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_owner_posted_table)
    p = owner_sub.add_parser("posted", help="A1：投稿済みのレビューの集計の判定表を取り込む（CSVかJSON）")
    p.add_argument("--material", required=True)
    p.add_argument("--pass", dest="pass_", default=None, choices=owner.passes.PASSES,
                   help="筆者1人の判定の回（1，2＝1回目を伏せ順序を改めた2回目，final＝決め直し）")
    p.add_argument("--coder", default="", help="以前の2名の判定の採点者（行に coder がなければ使う．協議後は consensus）")
    p.add_argument("path")
    p.set_defaults(func=cmd_owner_posted)
    p = owner_sub.add_parser(
        "a1",
        help="研究1の集計（A4）：同じ経験をしたと回答した人の割合と区間，投稿済みのレビューの集計との差，情報が得られた"
        "記述箇所の割合，主な結果の二つの数，分布，研究1と研究2の順で分けた割合．両商品の計画は --experiment を二つ指定する",
    )
    p.add_argument("--experiment", required=True, action="append", help="研究1の計画（商品ごと）．繰り返して指定できる")
    p.add_argument("--min-posted", type=int, default=owner.A1_MIN_POSTED,
                   help="投稿済みのレビューで情報が得られたとする件数（既定は回答と同じ1件．D85(2)）")
    p.add_argument("--mentions-out", help="記述箇所ごとの行をCSVに書く")
    p.add_argument("--table", choices=list(study1.TABLES), help="書き出す集計の表（--out と使う）")
    p.add_argument("--out", help="--table の書き出し先")
    p.set_defaults(func=cmd_owner_a1)

    judge_parser = sub.add_parser("judge", help="研究1の第二段階（購入検討者による当てはまりの判断）")
    judge_sub = judge_parser.add_subparsers(dest="judge_command", required=True)
    p = judge_sub.add_parser("create", help="第二段階の計画を作る．表示群の反応から表示する集計を固定する")
    p.add_argument("--name", required=True)
    p.add_argument("--owner-experiment", required=True)
    p.add_argument("--situations", required=True, help="状況の一覧（JSON：key，text，condition）")
    p.add_argument("--spans", nargs="*", default=[], help="判断してもらう文の id．省くと表示群の反応がある文すべて")
    p.add_argument("--helpful", help="レビューの external_id ごとの「役に立った」の件数（JSON）．省くと D1 を使わない")
    p.add_argument("--min-n", type=int, default=owner.REFERENCE_MIN_N)
    p.add_argument("--share", type=float, default=owner.REFERENCE_SHARE)
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_judge_create)
    p = judge_sub.add_parser("invites", help="表示条件と状況をそろえた招待のまとまりを作る")
    p.add_argument("--experiment", required=True)
    p.add_argument("--blocks", type=int, default=1)
    p.set_defaults(func=cmd_judge_invites)
    p = judge_sub.add_parser("summary", help="表示条件ごとの基準一致率など")
    p.add_argument("--experiment", required=True)
    p.set_defaults(func=cmd_judge_summary)

    sub.add_parser("diagnose", help="モデル接続を確かめる（study llm check --connect と同じ）").set_defaults(func=cmd_diagnose)

    p = sub.add_parser("serve", help="画面を起動する")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = load_settings()
    if args.db:
        settings = settings.with_db(args.db)
    try:
        return int(args.func(args, settings) or 0)
    except (trial.TrialError, db.SchemaMismatch, ValueError, AdapterError) as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
