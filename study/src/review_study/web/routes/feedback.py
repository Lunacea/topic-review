"""feedback のルート．"""

from __future__ import annotations

import sqlite3

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse

from review_study.core import errors as core_errors
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import survey
from review_study.web.context import WebContext
from review_study.web.navigation import fail, redirect


def register(app: FastAPI, ctx: WebContext) -> None:
    conn = ctx.connection
    render = ctx.render

    def feedback_session(request: Request, c: sqlite3.Connection) -> sqlite3.Row:
        session_id = request.cookies.get("fsid")
        if not session_id:
            raise HTTPException(403, "招待コードで始めてください")
        try:
            return study2_invitations.get_session(c, session_id)
        except core_errors.TrialError as exc:
            raise HTTPException(403, str(exc)) from exc

    @app.get("/f", response_class=HTMLResponse)
    def f_start(request: Request, error: str = ""):
        return render(
            request,
            "p_start.html",
            {
                "error": error,
                "action": "/f",
                "lead": "回答のご確認",
                "hint": "実験に参加したときの招待コードを入力してください．",
                "button": "表示する",
            },
        )

    @app.post("/f")
    def f_start_post(code: str = Form(...)):
        c = conn()
        try:
            session = survey.session_by_code(c, code)
        except core_errors.TrialError as exc:
            return fail("/f", exc)
        response = redirect("/f/survey")
        response.set_cookie("fsid", session["id"], httponly=True, samesite="lax")
        return response

    @app.get("/f/survey", response_class=HTMLResponse)
    def f_survey(request: Request, error: str = ""):
        c = conn()
        session = feedback_session(request, c)
        if survey.submitted(c, session["id"]):
            return redirect("/f/done")
        try:
            items = survey.show(c, session)
        except survey.SurveyClosed:
            return render(request, "f_survey.html", {"closed": True})
        return render(
            request,
            "f_survey.html",
            {"items": items, "choices": survey.JUDGMENTS, "error": error},
        )

    @app.post("/f/survey")
    async def f_survey_post(request: Request):
        c = conn()
        session = feedback_session(request, c)
        form = await request.form()
        values = {k[2:]: str(v) for k, v in form.items() if k.startswith("j_")}
        try:
            survey.save(c, session, values)
        except survey.SurveyClosed:
            return redirect("/f/survey")
        except core_errors.TrialError as exc:
            return fail("/f/survey", exc)
        return redirect("/f/done")

    @app.get("/f/done", response_class=HTMLResponse)
    def f_done(request: Request):
        return render(request, "f_survey.html", {"done": True})
