"""study1 のコマンド処理．"""

from __future__ import annotations

from review_study.cli.common import _conn, _out, _read_json, _read_rows, _write_csv
from review_study.core import errors as core_errors
from review_study.core.config import Settings
from review_study.participants import participation
from review_study.studies.study1 import analysis as study1
from review_study.studies.study1 import posted as study1_posted
from review_study.studies.study1 import service as owner


def cmd_owner_posted(args, settings: Settings) -> int:
    conn = _conn(settings)
    if bool(args.pass_) == bool(args.coder):
        raise core_errors.TrialError(
            "--pass（筆者1人の判定）か --coder（以前の2名の判定）のどちらか一つを指定する"
        )
    if args.pass_:
        saved = study1_posted.import_posted_pass(
            conn, args.material, args.pass_, _read_rows(args.path)
        )
    else:
        saved = study1_posted.import_posted(
            conn, args.material, _read_rows(args.path), coder=args.coder
        )
    _out(
        {
            "saved": saved,
            "agreement": study1_posted.posted_agreement(conn, args.material),
        }
    )
    return 0


def cmd_owner_posted_table(args, settings: Settings) -> int:
    conn = _conn(settings)
    columns, rows = study1_posted.posted_table(conn, args.material, args.name)
    _write_csv(args.out, columns, rows)
    _out({"out": args.out, "rows": len(rows)})
    return 0


def cmd_owner_choices(args, settings: Settings) -> int:
    conn = _conn(settings)
    saved = owner.import_mention_choices(conn, args.material, _read_rows(args.path))
    current = owner.mention_choices(conn, args.material)
    total = conn.execute(
        "SELECT COUNT(*) AS n FROM mention WHERE material_id = ?", (args.material,)
    ).fetchone()["n"]
    _out(
        {
            "saved": saved,
            "mentions": total,
            "adopted": sum(c["decision"] == "adopted" for c in current.values()),
            "excluded": sum(c["decision"] == "excluded" for c in current.values()),
            "unregistered": total - len(current),
        }
    )
    return 0


def cmd_owner_a1(args, settings: Settings) -> int:
    conn = _conn(settings)
    result = study1.analyze(conn, args.experiment, min_posted=args.min_posted)
    if args.mentions_out:
        _write_csv(args.mentions_out, study1.MENTION_COLUMNS, result["mentions"])
    if args.table:
        if not args.out:
            raise core_errors.TrialError("--table には --out を指定する")
        columns, rows = study1.table(result, args.table)
        _write_csv(args.out, columns, rows)
    result.pop("responses")
    _out(
        {
            k: v
            for k, v in result.items()
            if k != "mentions" or not (args.mentions_out or args.table)
        }
    )
    return 0


def cmd_owner_create(args, settings: Settings) -> int:
    conn = _conn(settings)
    experiment_id = owner.create_owner_plan(
        conn,
        name=args.name,
        material_id=args.material,
        conditions=_read_json(args.conditions) if args.conditions else {},
        usage_questions=_read_json(args.usage_questions)
        if args.usage_questions
        else None,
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
            conn,
            args.answer_experiment,
            [args.experiment, *args.with_owner],
            args.count,
            label=args.label,
            route=args.route,
            relation=args.relation,
        )
        _out(
            {
                "experiment_id": args.experiment,
                "answer_experiment_id": args.answer_experiment,
                "entry": "/u",
                "invites": created,
            }
        )
        return 0
    codes = [
        owner.create_owner_invite(
            conn,
            args.experiment,
            label=args.label,
            method=args.method,
            route=args.route,
            relation=args.relation,
        )
        for _ in range(args.count)
    ]
    _out({"experiment_id": args.experiment, "codes": codes})
    return 0
