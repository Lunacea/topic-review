"""legacy_judging のルート．"""

from __future__ import annotations

import sqlite3

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse

from review_study.core import errors as core_errors
from review_study.legacy import owner_judging as legacy_owner_judging
from review_study.studies.study1 import design as study1_design
from review_study.web.context import WebContext
from review_study.web.navigation import JUDGE_URLS, fail, redirect


def register(app: FastAPI, ctx: WebContext) -> None:
    conn = ctx.connection
    render = ctx.render

    def judge_session(request: Request, c: sqlite3.Connection) -> sqlite3.Row:
        session_id = request.cookies.get("jsid")
        if not session_id:
            raise HTTPException(403, "招待コードで始めてください")
        try:
            return legacy_owner_judging.get_judge_session(c, session_id)
        except core_errors.TrialError as exc:
            raise HTTPException(403, str(exc)) from exc

    @app.get("/j", response_class=HTMLResponse)
    def j_start(request: Request, error: str = ""):
        return render(
            request,
            "p_start.html",
            {
                "error": error,
                "action": "/j",
                "lead": "レビューの読み取りについての調査",
            },
        )

    @app.post("/j")
    def j_start_post(code: str = Form(...)):
        c = conn()
        try:
            session = legacy_owner_judging.start_judge_session(c, code)
        except core_errors.TrialError as exc:
            return fail("/j", exc)
        response = redirect(
            JUDGE_URLS[legacy_owner_judging.judge_step(c, session["id"])]
        )
        response.set_cookie("jsid", session["id"], httponly=True, samesite="lax")
        return response

    @app.get("/j/intro", response_class=HTMLResponse)
    def j_intro(request: Request):
        c = conn()
        session = judge_session(request, c)
        if legacy_owner_judging.judge_step(c, session["id"]) != "intro":
            return redirect(
                JUDGE_URLS[legacy_owner_judging.judge_step(c, session["id"])]
            )
        return render(request, "j_intro.html", {"display": session["display"]})

    @app.post("/j/intro")
    def j_intro_post(request: Request):
        c = conn()
        session = judge_session(request, c)
        legacy_owner_judging.complete_judge_intro(c, session["id"])
        return redirect(JUDGE_URLS[legacy_owner_judging.judge_step(c, session["id"])])

    @app.get("/j/task", response_class=HTMLResponse)
    def j_task(request: Request, error: str = ""):
        c = conn()
        session = judge_session(request, c)
        if legacy_owner_judging.judge_step(c, session["id"]) != "task":
            return redirect(
                JUDGE_URLS[legacy_owner_judging.judge_step(c, session["id"])]
            )
        view = legacy_owner_judging.judge_view(c, session)
        return render(
            request,
            "j_task.html",
            {
                "view": view,
                "answers": legacy_owner_judging.ANSWERS,
                "confidence": study1_design.CONFIDENCE,
                "consistency": study1_design.CONSISTENCY,
                "error": error,
            },
        )

    @app.post("/j/task")
    async def j_task_post(request: Request):
        c = conn()
        session = judge_session(request, c)
        form = await request.form()
        view = legacy_owner_judging.judge_view(c, session)
        answers = {}
        for t in view["targets"]:
            answer = str(form.get(f"answer:{t['span_id']}", ""))
            confidence = str(form.get(f"confidence:{t['span_id']}", ""))
            if answer or confidence:
                answers[t["span_id"]] = (
                    answer,
                    int(confidence) if confidence.isdigit() else 0,
                )
        try:
            legacy_owner_judging.save_judgements(c, session["id"], answers)
        except core_errors.TrialError as exc:
            return fail("/j/task", exc)
        return redirect(JUDGE_URLS[legacy_owner_judging.judge_step(c, session["id"])])

    @app.get("/j/done", response_class=HTMLResponse)
    def j_done(request: Request):
        return render(request, "p_done.html", {})
