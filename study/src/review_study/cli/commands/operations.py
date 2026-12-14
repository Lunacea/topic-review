"""operations のコマンド処理．"""

from __future__ import annotations

import sys
from pathlib import Path

from review_study.cli.common import _conn, _out
from review_study.core import backup, db
from review_study.core.config import Settings, deployment_problems
from review_study.demo import setup as demo
from review_study.llm.diagnostics import llm_report
from review_study.privacy import export, withdrawal
from review_study.studies.study2 import design as study2_design


def cmd_init(args, settings: Settings) -> int:
    conn = _conn(settings)
    _out({"db": str(settings.db_path), "schema": db.SCHEMA_VERSION})
    conn.close()
    return 0


def cmd_export(args, settings: Settings) -> int:
    conn = _conn(settings)
    if args.analysis:
        path = export.analysis_bundle(conn, args.out)
    else:
        path = export.export_bundle(conn, args.out)
    _out(
        {
            "path": str(path),
            "bytes": path.stat().st_size,
            "kind": "analysis" if args.analysis else "full",
        }
    )
    return 0


def cmd_withdraw(args, settings: Settings) -> int:
    conn = _conn(settings)
    if bool(args.code) == bool(args.kind and args.id):
        raise ValueError("--code か，--kind と --id の組のどちらか一方を指定する")
    kind, subject = (
        withdrawal.resolve_code(conn, args.code) if args.code else (args.kind, args.id)
    )
    _out(withdrawal.withdraw(conn, kind, subject, args.reason))
    return 0


def cmd_withdrawals(args, settings: Settings) -> int:
    _out(withdrawal.rows(_conn(settings)))
    return 0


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
            "招待コード": {
                study2_design.METHOD_LABELS_JA[m]: c for m, c in result["codes"].items()
            },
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


def cmd_serve(args, settings: Settings) -> int:
    import uvicorn

    from review_study.web.app import create_app

    problems = deployment_problems(settings)
    if problems:
        for problem in problems:
            print(f"起動しない：{problem}", file=sys.stderr)
        return 2
    uvicorn.run(create_app(settings), host=args.host, port=args.port, log_level="info")
    return 0


def cmd_backup(args, settings: Settings) -> int:
    """稼働中のデータベースの整合したコピーを作り，検証する."""
    result = backup.make_backup(_conn(settings), Path(args.out))
    _out(result)
    return 0 if result["ok"] else 1


def cmd_backup_check(args, settings: Settings) -> int:
    """コピーから戻せるかを確かめる（壊れていないか，版，行数，書き換えの禁止）."""
    result = backup.check_copy(Path(args.path))
    _out(result)
    return 0 if result["ok"] else 1
