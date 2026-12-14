"""participation のルート．"""

from __future__ import annotations

import sqlite3

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse

from review_study.core import errors as core_errors
from review_study.participants import consent, participation
from review_study.web.context import WebContext
from review_study.web.navigation import answer_goto, fail, owner_goto, redirect


def register(app: FastAPI, ctx: WebContext) -> None:
    conn = ctx.connection
    render = ctx.render

    def participation_of(request: Request, c: sqlite3.Connection) -> sqlite3.Row:
        participation_id = request.cookies.get("usid")
        if not participation_id:
            raise HTTPException(403, "招待コードで始めてください")
        try:
            return participation.get(c, participation_id)
        except core_errors.TrialError as exc:
            raise HTTPException(403, str(exc)) from exc

    @app.get("/u", response_class=HTMLResponse)
    def u_start(request: Request, error: str = ""):
        return render(
            request,
            "p_start.html",
            {"error": error, "action": "/u", "lead": "使用経験についての調査"},
        )

    @app.post("/u")
    def u_start_post(code: str = Form(...)):
        c = conn()
        try:
            started = participation.start(c, code)
        except core_errors.TrialError as exc:
            return fail("/u", exc)
        response = redirect("/u/next")
        response.set_cookie("usid", started["id"], httponly=True, samesite="lax")
        return response

    @app.get("/u/next")
    def u_next(request: Request):
        """いまの段階の画面へ送る．研究1と研究2の画面は，商品ごとのセッションを Cookie に入れて使う."""
        c = conn()
        pid = participation_of(request, c)["id"]
        current = participation.step(c, pid)
        if current["step"] != "done" and consent.needed(c, "participation", pid):
            return redirect("/u/consent")
        if current["step"] == "profile":
            return redirect("/u/profile")
        if current["step"] == "owner":
            response = owner_goto(c, current["session_id"])
            response.set_cookie(
                "osid", current["session_id"], httponly=True, samesite="lax"
            )
            return response
        if current["step"] == "answer":
            response = answer_goto(c, current["session_id"])
            response.set_cookie(
                "asid", current["session_id"], httponly=True, samesite="lax"
            )
            return response
        return redirect("/u/done")

    def u_consent_page(request: Request, error: str = "") -> HTMLResponse:
        return render(
            request,
            "consent.html",
            {
                "doc": consent.KINDS["participation"],
                "title": consent.RESEARCH_TITLE,
                "contact": consent.contact_text(),
                "action": "/u/consent",
                "error": error,
            },
        )

    @app.get("/u/consent", response_class=HTMLResponse)
    def u_consent(request: Request):
        c = conn()
        if not consent.needed(c, "participation", participation_of(request, c)["id"]):
            return redirect("/u/next")
        return u_consent_page(request)

    @app.post("/u/consent")
    def u_consent_post(request: Request, agree: str = Form(default="")):
        c = conn()
        pid = participation_of(request, c)["id"]
        if agree != "yes":
            return u_consent_page(
                request, "同意する場合は，確認の欄に印を付けてください．"
            )
        consent.record(c, "participation", pid)
        return redirect("/u/next")

    def u_profile_page(
        request: Request,
        c: sqlite3.Connection,
        pid: str,
        values: dict[str, str],
        error: str = "",
    ) -> HTMLResponse:
        form = participation.profile_form(c, pid)
        return render(
            request, "u_profile.html", {**form, "values": values, "error": error}
        )

    @app.get("/u/profile", response_class=HTMLResponse)
    def u_profile(request: Request, error: str = ""):
        c = conn()
        pid = participation_of(request, c)["id"]
        if participation.step(c, pid)["step"] != "profile" or consent.needed(
            c, "participation", pid
        ):
            return redirect("/u/next")
        return u_profile_page(request, c, pid, {}, error)

    @app.post("/u/profile")
    async def u_profile_post(request: Request):
        c = conn()
        pid = participation_of(request, c)["id"]
        values = {k: str(v) for k, v in (await request.form()).items()}
        try:
            participation.save_profile(c, pid, values)
        except core_errors.TrialError as exc:
            return u_profile_page(request, c, pid, values, str(exc))
        return redirect("/u/next")

    @app.get("/u/done", response_class=HTMLResponse)
    def u_done(request: Request):
        return render(request, "p_done.html", {})
