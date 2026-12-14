"""answers のルート．"""

from __future__ import annotations

import sqlite3

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse

from review_study.core import errors as core_errors
from review_study.materials import targets
from review_study.studies.study2 import answers as answer
from review_study.web.context import WebContext
from review_study.web.navigation import answer_goto, fail, redirect


def register(app: FastAPI, ctx: WebContext) -> None:
    conn = ctx.connection
    render = ctx.render

    def answer_session(request: Request, c: sqlite3.Connection) -> sqlite3.Row:
        session_id = request.cookies.get("asid")
        if not session_id:
            raise HTTPException(403, "招待コードで始めてください")
        try:
            return answer.get_answer_session(c, session_id)
        except core_errors.TrialError as exc:
            raise HTTPException(403, str(exc)) from exc

    @app.get("/a", response_class=HTMLResponse)
    def a_start(request: Request, error: str = ""):
        return render(
            request,
            "p_start.html",
            {"error": error, "action": "/a", "lead": "使っている人への質問"},
        )

    @app.post("/a")
    def a_start_post(code: str = Form(...)):
        c = conn()
        try:
            session = answer.start_answer_session(c, code)
        except core_errors.TrialError as exc:
            return fail("/a", exc)
        response = answer_goto(c, session["id"])
        response.set_cookie("asid", session["id"], httponly=True, samesite="lax")
        return response

    @app.get("/a/conditions", response_class=HTMLResponse)
    def a_conditions(request: Request, error: str = ""):
        c = conn()
        session = answer_session(request, c)
        if session["ended_at"]:
            return redirect("/a/done")
        try:
            form = answer.conditions_form(c, session)
        except core_errors.TrialError as exc:
            raise HTTPException(400, str(exc)) from exc
        return render(
            request,
            "o_conditions.html",
            {
                "material": {"name": form["product"]},
                "fields": form["fields"],
                "options": form["options"],
                "current": form["current"],
                "error": error,
                "action": "/a/conditions",
                "lead": "使っている人に，購入を考えている人からの質問に答えてもらいます．はじめに，ふだんの使い方を教えてください．",
            },
        )

    @app.post("/a/conditions")
    async def a_conditions_post(request: Request):
        c = conn()
        session = answer_session(request, c)
        form = await request.form()
        try:
            answer.save_conditions(
                c,
                session["id"],
                {k: str(form.get(k, "")) for k in targets.OWNER_FIELDS},
            )
        except core_errors.TrialError as exc:
            return fail("/a/conditions", exc)
        return answer_goto(c, session["id"])

    @app.get("/a/task", response_class=HTMLResponse)
    def a_task(request: Request, error: str = ""):
        c = conn()
        session = answer_session(request, c)
        step = answer.answer_step(c, session["id"])
        if step == "conditions" or step == "done":
            return answer_goto(c, session["id"])
        if not answer.brief_done(c, session["id"]):
            # 作業の前に，この画面ですることを示す．質問は指示を読み終えてから出す．
            answer.mark_brief_shown(c, session["id"])
            return render(
                request, "a_task.html", {"gated": True, "item": None, "error": error}
            )
        items = answer.queue(c, session["id"])
        if not items:
            return render(
                request,
                "a_task.html",
                {
                    "item": None,
                    "error": error,
                    "more": bool(session["participation_id"]),
                },
            )
        current = items[0]
        answer.mark_shown(c, session["id"], current["id"])
        # 質問ごとに使用条件を変える欄は出さない．使用条件を尋ねる以前の計画では，最初に入力した使用条件で記録する．
        return render(
            request,
            "a_task.html",
            {
                "item": answer.request_view(c, current, session),
                "remaining": len(items),
                "show_product": len(answer.group(c, session["id"])) > 1,
                "cannot_text": answer.CANNOT_ANSWER_TEXT,
                "decline_text": answer.DECLINE_TEXT,
                "error": error,
            },
        )

    @app.post("/a/brief")
    def a_brief(request: Request):
        c = conn()
        session = answer_session(request, c)
        answer.complete_brief(c, session["id"])
        return redirect("/a/task")

    @app.post("/a/answer")
    async def a_answer(request: Request):
        c = conn()
        session = answer_session(request, c)
        form = await request.form()
        request_id, outcome = (
            str(form.get("request_id", "")),
            str(form.get("outcome", "answer")),
        )
        try:
            if outcome == "decline":
                answer.decline(c, session["id"], request_id)
            else:
                answer.save_answer(
                    c,
                    session["id"],
                    request_id,
                    gate="unknown" if outcome == "cannot" else "can",
                    choice=str(form.get("choice", "")) if outcome != "cannot" else "",
                    number=str(form.get("number", "")) if outcome != "cannot" else "",
                    text=str(form.get("text", "")) if outcome != "cannot" else "",
                    conditions={k: str(form.get(k, "")) for k in targets.OWNER_FIELDS},
                )
        except core_errors.TrialError as exc:
            return fail("/a/task", exc)
        return redirect("/a/task")

    @app.post("/a/finish")
    def a_finish(request: Request):
        c = conn()
        session = answer_session(request, c)
        answer.finish(c, session["id"])
        return redirect("/a/done")

    @app.get("/a/done", response_class=HTMLResponse)
    def a_done(request: Request):
        c = conn()
        session_id = request.cookies.get("asid")
        row = c.execute(
            "SELECT participation_id FROM answer_session WHERE id = ?",
            (session_id or "",),
        ).fetchone()
        if row is not None and row["participation_id"]:
            return redirect("/u/next")  # まとめた参加では，次の部分へ進む
        return render(request, "p_done.html", {})
