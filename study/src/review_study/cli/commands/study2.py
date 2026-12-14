"""study2 のコマンド処理．"""

from __future__ import annotations

import json
from pathlib import Path

from review_study.cli.common import _caller, _conn, _out, _read_rows, _write_csv
from review_study.core.config import Settings
from review_study.legacy import trial_analysis as legacy_trial_analysis
from review_study.privacy import answer_review
from review_study.studies.study2 import analysis as study2
from review_study.studies.study2 import answers as answer
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import power, regeneration, scoring, survey
from review_study.studies.study2 import scenarios as study2_scenarios


def cmd_scenario(args, settings: Settings) -> int:
    conn = _conn(settings)
    data = json.loads(Path(args.path).read_text(encoding="utf-8"))
    scenario_id = study2_scenarios.import_scenario(conn, data)
    _out(
        {
            "scenario_id": scenario_id,
            "scenario": study2_scenarios.load_scenario(conn, scenario_id),
        }
    )
    return 0


def _slot(text: str) -> study2_scenarios.SlotSpec:
    parts = text.split(":")
    if len(parts) not in (3, 4):
        raise SystemExit(
            "--slot は 商品ID:質問項目の集合ID:状況の文のID[:要約ID] の形で指定する"
        )
    return study2_scenarios.SlotSpec(*parts)


def cmd_plan_create(args, settings: Settings) -> int:
    conn = _conn(settings)
    methods = args.methods
    if args.design == "within" and methods == list(study2_design.DEFAULT_METHODS):
        methods = list(study2_design.PRIMARY_CONTRAST)
    experiment_id = study2_planning.create_plan(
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
            "agreement_display": getattr(args, "agreement_display", False),
        },
    )
    _out(study2_planning.plan(conn, experiment_id))
    return 0


def cmd_answer_invites(args, settings: Settings) -> int:
    conn = _conn(settings)
    codes = [
        answer.create_answer_invite(
            conn, args.experiment, slot_ord=args.slot, label=args.label
        )
        for _ in range(args.count)
    ]
    _out({"experiment_id": args.experiment, "slot": args.slot, "codes": codes})
    return 0


def cmd_plan_show(args, settings: Settings) -> int:
    _out(study2_planning.plan(_conn(settings), args.experiment))
    return 0


def cmd_plan_arm(args, settings: Settings) -> int:
    conn = _conn(settings)
    study2_planning.set_arm_enabled(
        conn, args.experiment, args.method, args.state == "on"
    )
    _out({"arms": study2_planning.plan(conn, args.experiment)["arms"]})
    return 0


def cmd_plan_invites(args, settings: Settings) -> int:
    conn = _conn(settings)
    created = study2_invitations.create_invites(
        conn, args.experiment, stratum=args.stratum, blocks=args.blocks, seed=args.seed
    )
    _out(
        {
            "invites": created,
            "note": "招待コードはここにしか表示されない．同じ層の参加者には番号の小さいものから順に渡す．",
        }
    )
    return 0


def cmd_score_table(args, settings: Settings) -> int:
    conn = _conn(settings)
    if args.name.endswith("sheet") and args.name in scoring.TABLES:
        rows_of, columns = scoring.TABLES[args.name]
        study2_planning.plan(conn, args.experiment)
        rows = rows_of(conn, args.experiment, seed=args.seed)
    else:
        columns, rows = scoring.table(conn, args.experiment, args.name, seed=args.seed)
    _write_csv(args.out, columns, rows)
    _out({"out": args.out, "rows": len(rows)})
    return 0


def cmd_score_import(args, settings: Settings) -> int:
    conn = _conn(settings)
    saved = scoring.import_scores(
        conn,
        args.experiment,
        coder=args.coder,
        unit=args.unit,
        rows=_read_rows(args.path),
    )
    _out(
        {
            "saved": saved,
            "agreement": scoring.agreement(conn, args.experiment, args.unit),
        }
    )
    return 0


def cmd_score_mapping(args, settings: Settings) -> int:
    conn = _conn(settings)
    saved = scoring.import_mapping(
        conn, args.experiment, args.pass_, _read_rows(args.path)
    )
    _out(
        {
            "saved": saved,
            "mapping": scoring.mapping_agreement(conn, args.experiment),
            "presentation": scoring.presentation_counts(conn, args.experiment),
        }
    )
    return 0


def cmd_score_rubric(args, settings: Settings) -> int:
    conn = _conn(settings)
    saved = scoring.import_rubric(conn, args.experiment, _read_rows(args.path))
    rows = scoring.rubric_rows(conn, args.experiment)
    _out(
        {
            "saved": saved,
            "needs": len(rows),
            "registered": sum(bool(r["required"]) for r in rows),
        }
    )
    return 0


def cmd_score_freeze(args, settings: Settings) -> int:
    _out(scoring.freeze_rubric(_conn(settings), args.experiment, args.note))
    return 0


def cmd_score_answers(args, settings: Settings) -> int:
    conn = _conn(settings)
    saved = scoring.import_answer_scores(
        conn, args.experiment, args.pass_, _read_rows(args.path)
    )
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
    _out(
        regeneration.regenerate(
            conn,
            args.experiment,
            _caller(conn, settings, offline=args.offline),
            repeats=args.repeats,
        )
    )
    return 0


def cmd_score_regeneration(args, settings: Settings) -> int:
    conn = _conn(settings)
    saved = regeneration.import_judgments(conn, args.experiment, _read_rows(args.path))
    result = regeneration.analyze(conn, args.experiment)
    _out({"saved": saved, "runs": result["runs"], "pending": result["pending"]})
    return 0


def cmd_score_auxiliary(args, settings: Settings) -> int:
    result = regeneration.analyze(
        _conn(settings), args.experiment, replicates=args.replicates, seed=args.seed
    )
    _out(result)
    return 0


def cmd_survey_review_table(args, settings: Settings) -> int:
    with _conn(settings) as conn:
        rows = answer_review.sheet(conn, args.experiment)
        _write_csv(args.out, answer_review.COLUMNS, rows)
    _out({"rows": len(rows), "out": args.out})
    return 0


def cmd_survey_review_import(args, settings: Settings) -> int:
    with _conn(settings) as conn:
        saved = answer_review.import_rows(conn, args.experiment, _read_rows(args.path))
    _out({"saved": saved})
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


def cmd_compare(args, settings: Settings) -> int:
    conn = _conn(settings)
    methods = (
        [a["method"] for a in study2_planning.arms(conn, args.experiment)]
        if args.all_methods
        else None
    )
    _out(
        legacy_trial_analysis.comparison_summary(conn, args.experiment, methods=methods)
    )
    return 0


def cmd_power(args, settings: Settings) -> int:
    """研究2の本実験の規模を，割り付けと反復の構造を再現したシミュレーションで見積もる（現在の設計．データベースを使わない）."""
    sc = power.with_overrides(
        power.WithinScenario(),
        owners=args.owners,
        questions_per_owner=args.questions_per_owner,
        answer_max=args.answer_max,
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
