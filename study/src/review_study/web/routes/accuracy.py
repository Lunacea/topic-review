"""研究者の精度確認画面．"""

import csv
import io
import json
import os
from pathlib import Path
from urllib.parse import urlencode

from fastapi import Form, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response

from review_study.accuracy import judging, summary
from review_study.accuracy.prepare import KIND_LABELS_JA, START_LABELS_JA
from review_study.core.errors import TrialError
from review_study.web.navigation import back, redirect

ROOT = "/research/accuracy"


def _judge_url(task_id, pass_, rater, step=None):
    query = {"round": pass_, "rater": rater}
    if step is not None:
        query["step"] = step
    return f"{ROOT}/{task_id}/judge?{urlencode(query)}"


def _highlight(text, ranges):
    """重なる範囲も，本文を欠落・重複させずに強調する．"""
    merged = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(end, merged[-1][1])
        else:
            merged.append([start, end])
    parts, cursor = [], 0
    for start, end in merged:
        parts.extend([(text[cursor:start], False), (text[start:end], True)])
        cursor = end
    return [*parts, (text[cursor:], False)]


def register(app, ctx):
    reference_path = os.environ.get("STUDY_ACCURACY_REFERENCE")
    references = (
        json.loads(Path(reference_path).read_text(encoding="utf-8"))
        if reference_path
        else {}
    )

    def render(request, name, **data):
        response = ctx.render(
            request,
            f"accuracy_{name}.html",
            {
                "root": ROOT,
                "kind_labels": KIND_LABELS_JA,
                "offline_tasks": any(
                    task["provider"] == "offline" for task in data.get("tasks", [])
                ),
                **data,
            },
        )
        response.headers["Cache-Control"] = "no-store"
        return ctx.with_token_cookie(request, response)

    def task_or_404(conn, task_id):
        try:
            return judging.get_task(conn, task_id)
        except TrialError as exc:
            raise HTTPException(404, str(exc)) from exc

    def overview(request, task, *, early=None, rater=None, error=""):
        conn = ctx.connection()
        return render(
            request,
            "task",
            task=task,
            early=early,
            rater=rater,
            passes=judging.pass_overview(conn, task["id"]),
            error=error,
            min_days=judging.MIN_DAYS,
            default_rater=judging.DEFAULT_RATER,
            has_reference=bool(references.get(task["id"])),
            failed=sum(
                u["status"].startswith("failed:")
                for u in judging.units_of(conn, task["id"])
            ),
        )

    @app.get(ROOT)
    def index(request: Request):
        ctx.guard(request)
        conn = ctx.connection()
        tasks = judging.list_tasks(conn)
        for task in tasks:
            task["passes"] = judging.pass_overview(conn, task["id"])
        return render(request, "index", tasks=tasks)

    @app.get(ROOT + "/summary")
    def show_summary(
        request: Request, task: list[str] = Query(default=[]), rater: str = ""
    ):
        ctx.guard(request)
        conn = ctx.connection()
        try:
            if not task:
                raise TrialError("集計する課題を選択してください．")
            tasks = [judging.get_task(conn, tid) for tid in dict.fromkeys(task)]
            if len({t["provider"] == "offline" for t in tasks}) > 1:
                raise TrialError(
                    "動作確認用の課題とモデルで生成した課題は，別々に集計してください．"
                )
            if judging.in_progress_pass2(conn, task):
                raise TrialError("2回目の判定を終えると集計を確認できます．")
            names = summary.all_raters(conn, task)
            name = judging.check_rater(
                rater or (names[0] if names else judging.DEFAULT_RATER)
            )
            result = summary.summary(conn, task, name)
        except TrialError as exc:
            return render(request, "message", message=str(exc))
        return render(
            request,
            "summary",
            result=result,
            tasks=tasks,
            names=names,
            names_selected=name,
        )

    @app.get(ROOT + "/export")
    def export(request: Request, task: list[str] = Query(default=[])):
        ctx.guard(request)
        conn = ctx.connection()
        try:
            if judging.in_progress_pass2(conn, task):
                raise TrialError("2回目の判定を終えると書き出せます．")
            columns, rows = summary.export_rows(conn, task)
        except TrialError as exc:
            return render(request, "message", message=str(exc))
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=columns)
        writer.writeheader()
        writer.writerows(summary.spreadsheet_rows(rows))
        return Response(
            "\ufeff" + buffer.getvalue(),
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="accuracy.csv"',
                "Cache-Control": "no-store",
            },
        )

    @app.get(ROOT + "/{task_id}")
    def task_page(request: Request, task_id: str, error: str = ""):
        ctx.guard(request)
        return overview(request, task_or_404(ctx.connection(), task_id), error=error)

    @app.post(ROOT + "/{task_id}/start")
    def start(
        request: Request,
        task_id: str,
        round: str = Form(),
        rater: str = Form(),
        override: bool = Form(False),
    ):
        ctx.guard(request)
        conn = ctx.connection()
        task = task_or_404(conn, task_id)
        try:
            rater = judging.check_rater(rater)
            judging.start_pass(conn, task_id, round, rater, override=override)
        except judging.TooEarly as exc:
            return overview(request, task, early=exc.days, rater=rater)
        except TrialError as exc:
            return overview(request, task, error=str(exc))
        return redirect(_judge_url(task_id, round, rater))

    @app.get(ROOT + "/{task_id}/judge")
    def judge(
        request: Request, task_id: str, round: str, rater: str, step: int | None = None
    ):
        ctx.guard(request)
        conn = ctx.connection()
        task = task_or_404(conn, task_id)
        try:
            round, rater = judging.check_pass(round), judging.check_rater(rater)
            events = judging.pass_events(conn, task_id, rater, round)
            if not events["start"]:
                raise TrialError("課題の画面から判定を始めてください．")
        except TrialError as exc:
            return overview(request, task, error=str(exc))
        if events["finish"]:
            return ctx.with_token_cookie(request, redirect(f"{ROOT}/{task_id}"))
        state = judging.progress(conn, task_id, round, rater)
        order = judging.steps(conn, task_id, round)
        index = state["next"] if step is None else step - 1
        if index is None:
            return render(
                request,
                "finish",
                task=task,
                round=round,
                rater=rater,
                state=state,
                last_url=_judge_url(task_id, round, rater, len(order)) if order else "",
            )
        if not 0 <= index < len(order):
            raise HTTPException(404, "判定する項目がありません．")
        target_kind, target_id = order[index]
        items = judging.items_of(conn, task_id)
        item = next((i for i in items if i["id"] == target_id), None)
        unit_id = item["unit_id"] if item else target_id
        unit = next(u for u in judging.units_of(conn, task_id) if u["id"] == unit_id)
        saved = judging.latest(conn, task_id, round, rater).get(
            (target_kind, target_id), {}
        )
        reference = None
        if round == "1" and not saved:
            entry = references.get(task_id, {}).get(target_id)
            if entry:
                answer = judging.clean_answer(task, target_kind, entry["answer"])
                if judging.complete(task["kind"], target_kind, answer):
                    reference = {"answer": answer, "reason": entry.get("reason", "")}
        review = conn.execute(
            "SELECT text FROM document WHERE id = ?", (unit["document_id"],)
        ).fetchone()
        ranges = (
            item["ranges"]
            if item
            else [
                pair for i in items if i["unit_id"] == unit_id for pair in i["ranges"]
            ]
        )
        answer_url = f"{ROOT}/{task_id}/judge/{index + 1}"
        return render(
            request,
            "judge",
            task=task,
            round=round,
            rater=rater,
            index=index + 1,
            state=state,
            item=item,
            unit=unit,
            target_kind=target_kind,
            answer=reference["answer"] if reference else saved.get("answer", {}),
            reference=reference,
            note=saved.get("note", ""),
            read_review=_highlight(review["text"], ranges) if review else [],
            start_labels=START_LABELS_JA,
            viewpoints=judging.QUESTION_VIEWPOINTS,
            range_labels=judging.RANGE_LABELS,
            attribute_labels=judging.ATTRIBUTE_LABELS,
            attribute_choices=judging.attribute_choices(task),
            missed_max=judging.MISSED_MAX,
            save_url=answer_url,
            resume_url=_judge_url(task_id, round, rater),
            previous_url=_judge_url(task_id, round, rater, index) if index else "",
        )

    @app.post(ROOT + "/{task_id}/judge/{step}")
    async def save(request: Request, task_id: str, step: int):
        ctx.guard(request)
        conn = ctx.connection()
        form = await request.form()
        round = str(form.get("round", ""))
        rater = str(form.get("rater", ""))
        autosave = form.get("action") == "autosave"
        try:
            order = judging.steps(conn, task_id, round)
            if not 1 <= step <= len(order):
                raise TrialError("判定する項目がありません．")
            kind, target_id = order[step - 1]
            reference_used = (
                round == "1"
                and form.get("reference_shown") == "1"
                and target_id in references.get(task_id, {})
            )
            if autosave and reference_used:
                state = judging.progress(conn, task_id, round, rater)
                return JSONResponse({"complete": False, "done": state["done"]})
            result = judging.save(
                conn,
                task_id,
                round,
                rater,
                kind,
                target_id,
                dict(form),
                str(form.get("note", "")),
                reference_used=reference_used,
            )
            state = judging.progress(conn, task_id, round, rater)
        except TrialError as exc:
            if autosave:
                return JSONResponse({"error": str(exc)}, status_code=422)
            return back(f"{ROOT}/{task_id}", error=str(exc))
        if autosave:
            return JSONResponse({"complete": result["complete"], "done": state["done"]})
        if not result["complete"]:
            return redirect(_judge_url(task_id, round, rater, step))
        return redirect(
            _judge_url(task_id, round, rater, step + 1 if step < len(order) else None)
        )

    @app.post(ROOT + "/{task_id}/finish")
    def finish(
        request: Request, task_id: str, round: str = Form(), rater: str = Form()
    ):
        ctx.guard(request)
        try:
            judging.finish_pass(ctx.connection(), task_id, round, rater)
        except TrialError as exc:
            return back(f"{ROOT}/{task_id}", error=str(exc))
        return redirect(f"{ROOT}/{task_id}")
