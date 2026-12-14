"""精度確認の準備と書き出し．"""

import sys
from dataclasses import replace

from review_study.accuracy import draft, judging, prepare, summary
from review_study.cli.common import _caller, _conn, _out, _write_csv
from review_study.core.errors import TrialError
from review_study.llm.client import StructuredCaller


class _ReportedChat:
    def __init__(self, adapter):
        self.adapter = adapter
        self.returned_models: set[str] = set()

    def __getattr__(self, name):
        return getattr(self.adapter, name)

    def chat(self, **options):
        result = self.adapter.chat(**options)
        if result.model:
            self.returned_models.add(result.model)
        return result


def cmd_accuracy_prepare(args, settings) -> int:
    conn = _conn(settings)
    if args.model:
        settings = replace(settings, chat_model=args.model)
    caller = (
        StructuredCaller(conn, settings, prepare.OfflineAccuracyChat())
        if args.offline
        else _caller(conn, settings, offline=False)
    )

    caller.chat = _ReportedChat(caller.chat)

    def report(index, total, unit):
        state = (
            "生成に失敗"
            if unit.status.startswith("failed:")
            else f"{len(unit.items)}件"
        )
        print(
            f"{index}/{total}　{state}（{unit.wait_ms / 1000:.1f}秒）",
            file=sys.stderr,
            flush=True,
        )

    options = {"label": args.label, "progress": report}
    if args.kind == "questions":
        task_id = prepare.prepare_questions(
            conn, caller, args.material, candidates=args.candidates, **options
        )
    else:
        task_id = prepare.prepare_mentions(conn, caller, args.material, **options)
    task = next(
        task for task in judging.list_tasks(conn, args.kind) if task["id"] == task_id
    )
    _out(
        {
            "id": task_id,
            "kind": task["kind"],
            "model": task["model"],
            "returned_models": task["settings"].get("returned_models", []),
            "endpoint": task["endpoint"],
            "prompt_version": task["prompt_version"],
            "started_at": task["started_at"],
            "finished_at": task["finished_at"],
            "units": task["units"],
            "items": task["items"],
            "failed": task["failed"],
            "duration_ms": task["settings"]["duration_ms"],
            "url": f"/research/accuracy/{task_id}",
        }
    )
    return 0


def cmd_accuracy_export(args, settings) -> int:
    conn = _conn(settings)
    if judging.in_progress_pass2(conn, args.task):
        raise TrialError("2回目の判定を終えてから書き出す")
    columns, rows = summary.export_rows(conn, args.task)
    _write_csv(args.out, columns, summary.spreadsheet_rows(rows))
    _out({"path": args.out, "rows": len(rows)})
    return 0


def cmd_accuracy_draft(args, settings) -> int:
    import json
    from pathlib import Path

    data = draft.mention_draft(_conn(settings), args.task)
    Path(args.out).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _out(
        {
            "path": args.out,
            "mentions": len(data["mentions"]),
            "to_check": sum(1 for m in data["mentions"] if m["check"]),
            "failed_reviews": data["failed_reviews"],
        }
    )
    return 0
