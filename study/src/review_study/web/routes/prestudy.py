"""予備調査（修士論文8.3）のルート．調査参加者は /s，研究者は /research/prestudy."""

from __future__ import annotations

import sqlite3

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from review_study.core import errors as core_errors
from review_study.participants import consent
from review_study.studies.prestudy import service as prestudy
from review_study.web.context import WebContext
from review_study.web.navigation import back, fail, redirect
from review_study.web.research_support import csv_response

COOKIE = "psid"


def register(app: FastAPI, ctx: WebContext) -> None:
    conn = ctx.connection
    render = ctx.render
    guard = ctx.guard

    # ---- 調査参加者 ----------------------------------------------------------

    def participant(request: Request, c: sqlite3.Connection) -> sqlite3.Row:
        session_id = request.cookies.get(COOKIE)
        if not session_id:
            raise HTTPException(403, "招待コードで始めてください")
        try:
            return prestudy.get_session(c, session_id)
        except core_errors.TrialError as exc:
            raise HTTPException(403, str(exc)) from exc

    def goto(c: sqlite3.Connection, session: sqlite3.Row) -> RedirectResponse:
        path = prestudy.current_path(c, session)
        if path != "/s/done" and consent.needed(c, "prestudy", session["id"]):
            return redirect("/s/consent")
        return redirect(path)

    def at(
        request: Request, c: sqlite3.Connection, path: str
    ) -> sqlite3.Row | RedirectResponse:
        """その画面を出してよい段階か．違えば，いるべき画面へ送る."""
        session = participant(request, c)
        if prestudy.current_path(c, session) != path or consent.needed(
            c, "prestudy", session["id"]
        ):
            return goto(c, session)
        return session

    @app.get("/s", response_class=HTMLResponse)
    def s_start(request: Request, error: str = ""):
        return render(
            request,
            "p_start.html",
            {
                "error": error,
                "action": "/s",
                "lead": "調査への参加",
                "hint": "研究者から受け取った招待コードを入力してください．",
            },
        )

    @app.post("/s")
    def s_start_post(code: str = Form(...)):
        c = conn()
        try:
            session = prestudy.start(c, code)
        except core_errors.TrialError as exc:
            return fail("/s", exc)
        response = goto(c, session)
        response.set_cookie(COOKIE, session["id"], httponly=True, samesite="lax")
        return response

    @app.get("/s/next")
    def s_next(request: Request):
        c = conn()
        return goto(c, participant(request, c))

    def consent_page(request: Request, error: str = "") -> HTMLResponse:
        return render(
            request,
            "consent.html",
            {
                "doc": consent.KINDS["prestudy"],
                "title": consent.RESEARCH_TITLE,
                "contact": consent.contact_text(),
                "action": "/s/consent",
                "error": error,
            },
        )

    @app.get("/s/consent", response_class=HTMLResponse)
    def s_consent(request: Request):
        c = conn()
        session = participant(request, c)
        if not consent.needed(c, "prestudy", session["id"]):
            return goto(c, session)
        return consent_page(request)

    @app.post("/s/consent")
    def s_consent_post(request: Request, agree: str = Form(default="")):
        c = conn()
        session = participant(request, c)
        if agree != "yes":
            return consent_page(
                request, "同意する場合は，確認の欄に印を付けてください．"
            )
        consent.record(c, "prestudy", session["id"])
        return goto(c, session)

    @app.get("/s/intro", response_class=HTMLResponse)
    def s_intro(request: Request):
        c = conn()
        session = at(request, c, "/s/intro")
        if isinstance(session, RedirectResponse):
            return session
        return render(request, "s_intro.html", {})

    @app.post("/s/intro")
    def s_intro_post(request: Request):
        c = conn()
        session = at(request, c, "/s/intro")
        if isinstance(session, RedirectResponse):
            return session
        prestudy.begin(c, session)
        return redirect("/s/page")

    @app.get("/s/page", response_class=HTMLResponse)
    def s_page(request: Request, error: str = ""):
        c = conn()
        session = at(request, c, "/s/page")
        if isinstance(session, RedirectResponse):
            return session
        material_id = prestudy.material_for(c, session, session["step"])
        return render(
            request,
            "s_page.html",
            {
                "view": prestudy.page(c, material_id),
                "needs": prestudy.needs(c, session["id"], session["step"]),
                "step": session["step"],
                "can_pick": bool(prestudy.mention_quotes(c, material_id)),
                "max_chars": prestudy.MAX_NEED_CHARS,
                "error": error,
            },
        )

    def page_action(request: Request, action, anchor: str = "needs"):
        c = conn()
        session = at(request, c, "/s/page")
        if isinstance(session, RedirectResponse):
            return session
        try:
            action(c, session)
        except core_errors.TrialError as exc:
            return fail("/s/page", exc, anchor)
        return redirect(f"/s/page#{anchor}")

    @app.post("/s/need")
    def s_need(request: Request, text: str = Form(default="")):
        return page_action(request, lambda c, s: prestudy.add_need(c, s, text))

    @app.post("/s/need/{need_id}/remove")
    def s_need_remove(request: Request, need_id: str):
        return page_action(request, lambda c, s: prestudy.remove_need(c, s, need_id))

    @app.get("/s/pick/{need_id}", response_class=HTMLResponse)
    def s_pick(request: Request, need_id: str):
        c = conn()
        session = at(request, c, "/s/page")
        if isinstance(session, RedirectResponse):
            return session
        need = next(
            (
                n
                for n in prestudy.needs(c, session["id"], session["step"])
                if n["id"] == need_id
            ),
            None,
        )
        if need is None:
            return redirect("/s/page#needs")
        view = prestudy.page(c, need["material_id"])
        return render(
            request,
            "s_pick.html",
            {
                "need": need,
                "view": view,
                "pieces": prestudy.review_pieces(
                    c, need["material_id"], view["reviews"]
                ),
            },
        )

    @app.post("/s/pick/{need_id}")
    def s_pick_post(request: Request, need_id: str, mention_id: str = Form(default="")):
        return page_action(
            request,
            lambda c, s: prestudy.pick(c, s, need_id, mention_id),
            f"need-{need_id}",
        )

    @app.post("/s/advance")
    def s_advance(request: Request):
        c = conn()
        session = at(request, c, "/s/page")
        if isinstance(session, RedirectResponse):
            return session
        prestudy.advance(c, session)
        return goto(c, prestudy.get_session(c, session["id"]))

    @app.get("/s/done", response_class=HTMLResponse)
    def s_done(request: Request):
        c = conn()
        session = participant(request, c)
        if not session["ended_at"]:
            return goto(c, session)
        return render(request, "s_done.html", {})

    # ---- 研究者 --------------------------------------------------------------

    def materials(c: sqlite3.Connection) -> list[sqlite3.Row]:
        return c.execute(
            "SELECT id, name, version, created_at FROM material ORDER BY name, version"
        ).fetchall()

    def list_page(
        request: Request, *, error: str = "", done: str = "", codes=None, target=""
    ) -> HTMLResponse:
        c = conn()
        return render(
            request,
            "research_prestudy.html",
            {
                "prestudies": prestudy.all_prestudies(c),
                "materials": materials(c),
                "error": error,
                "done": done,
                "codes": codes or [],
                "target": target,
            },
        )

    @app.get("/research/prestudy", response_class=HTMLResponse)
    def research_prestudy(request: Request, error: str = "", done: str = ""):
        guard(request)
        return list_page(request, error=error, done=done)

    @app.post("/research/prestudy")
    def research_prestudy_create(
        request: Request,
        name: str = Form(default=""),
        material_a: str = Form(default=""),
        material_b: str = Form(default=""),
    ):
        guard(request)
        try:
            prestudy.create(conn(), name, [material_a, material_b])
        except core_errors.TrialError as exc:
            return back("/research/prestudy", error=f"作成できませんでした：{exc}")
        return back("/research/prestudy", done="予備調査を作成しました")

    @app.post("/research/prestudy/{prestudy_id}/invites", response_class=HTMLResponse)
    def research_prestudy_invites(
        request: Request,
        prestudy_id: str,
        count: int = Form(default=1),
        label: str = Form(default=""),
    ):
        guard(request)
        try:
            codes = prestudy.create_invites(conn(), prestudy_id, count, label)
        except core_errors.TrialError as exc:
            return back(
                "/research/prestudy", error=f"招待を作成できませんでした：{exc}"
            )
        return list_page(
            request,
            done=f"招待を{len(codes)}件作成しました．コードはこの画面でだけ表示します",
            codes=codes,
            target=prestudy_id,
        )

    @app.get("/research/prestudy/{prestudy_id}", response_class=HTMLResponse)
    def research_prestudy_detail(request: Request, prestudy_id: str):
        guard(request)
        c = conn()
        try:
            info = prestudy.get(c, prestudy_id)
        except core_errors.TrialError as exc:
            raise HTTPException(404, str(exc)) from exc
        return render(
            request,
            "research_prestudy_detail.html",
            {
                "info": info,
                "summary": prestudy.summary(c, prestudy_id),
                "sessions": prestudy.sessions(c, prestudy_id),
                "labels": {
                    "influence": prestudy.INFLUENCE,
                    "written": prestudy.WRITTEN,
                    "experience": prestudy.EXPERIENCE,
                    "adopted": prestudy.ADOPTED,
                },
            },
        )

    @app.get("/research/prestudy/{prestudy_id}/needs.csv")
    def research_prestudy_csv(request: Request, prestudy_id: str):
        guard(request)
        return csv_response(
            prestudy.CSV_COLUMNS,
            prestudy.csv_rows(conn(), prestudy_id),
            "prestudy-needs.csv",
        )

    def need_context(c: sqlite3.Connection, need_id: str) -> dict:
        row = c.execute(
            "SELECT n.*, s.prestudy_id FROM prestudy_need n "
            "JOIN prestudy_session s ON s.id = n.session_id WHERE n.id = ?",
            (need_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "知りたいことが見つからない")
        need = next(
            r for r in prestudy.need_rows(c, row["prestudy_id"]) if r["id"] == need_id
        )
        return {
            "need": need,
            "prestudy_id": row["prestudy_id"],
            "influence": prestudy.INFLUENCE,
            "written": prestudy.WRITTEN,
            "experience": prestudy.EXPERIENCE,
            "rubric_labels": prestudy.RUBRIC,
            "adopted": prestudy.ADOPTED,
        }

    @app.get("/research/prestudy/need/{need_id}", response_class=HTMLResponse)
    def research_prestudy_need(
        request: Request, need_id: str, error: str = "", done: str = ""
    ):
        guard(request)
        return render(
            request,
            "research_prestudy_need.html",
            {
                **need_context(conn(), need_id),
                "values": None,
                "error": error,
                "done": done,
            },
        )

    @app.post("/research/prestudy/need/{need_id}")
    async def research_prestudy_need_save(request: Request, need_id: str):
        guard(request)
        form = await request.form()
        values = {k: str(form.get(k, "")) for k in prestudy.CHECK_FIELDS}
        url = f"/research/prestudy/need/{need_id}"
        c = conn()
        try:
            prestudy.save_check(c, need_id, values)
        except core_errors.TrialError as exc:
            # 書いた内容を失わないよう，入力をそのまま示し直す
            if values.get("rubric_ok") in ("0", "1"):
                values["rubric_ok"] = int(values["rubric_ok"])
            return render(
                request,
                "research_prestudy_need.html",
                {
                    **need_context(c, need_id),
                    "values": values,
                    "error": f"記録できませんでした：{exc}",
                    "done": "",
                },
            )
        return back(url, done="記録しました")
