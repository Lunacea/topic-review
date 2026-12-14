"""owners のルート．"""

from __future__ import annotations

import sqlite3

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from review_study.core import errors as core_errors
from review_study.studies.study1 import design as study1_design
from review_study.studies.study1 import service as owner
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import pages as study2_pages
from review_study.web.context import WebContext
from review_study.web.navigation import fail, owner_goto, redirect


def register(app: FastAPI, ctx: WebContext) -> None:
    conn = ctx.connection
    render = ctx.render

    def owner_session(request: Request, c: sqlite3.Connection) -> sqlite3.Row:
        session_id = request.cookies.get("osid")
        if not session_id:
            raise HTTPException(403, "招待コードで始めてください")
        try:
            return owner.get_owner_session(c, session_id)
        except core_errors.TrialError as exc:
            raise HTTPException(403, str(exc)) from exc

    def owner_at(
        request: Request, c: sqlite3.Connection, step: str
    ) -> sqlite3.Row | RedirectResponse:
        session = owner_session(request, c)
        if owner.owner_step(c, session["id"]) != step:
            return owner_goto(c, session["id"])
        return session

    @app.get("/o", response_class=HTMLResponse)
    def o_start(request: Request, error: str = ""):
        return render(
            request,
            "p_start.html",
            {"error": error, "action": "/o", "lead": "使用経験についての調査"},
        )

    @app.post("/o")
    def o_start_post(code: str = Form(...)):
        c = conn()
        try:
            session = owner.start_owner_session(c, code)
        except core_errors.TrialError as exc:
            return fail("/o", exc)
        response = owner_goto(c, session["id"])
        response.set_cookie("osid", session["id"], httponly=True, samesite="lax")
        return response

    @app.get("/o/conditions", response_class=HTMLResponse)
    def o_conditions(request: Request, error: str = ""):
        c = conn()
        session = owner_session(request, c)
        if owner.owner_step(c, session["id"]) not in ("conditions", "task"):
            return owner_goto(c, session["id"])
        page = owner.owner_page(c, session)
        return render(
            request,
            "o_conditions.html",
            {
                "material": page["material"],
                "fields": study1_design.CONDITION_FIELDS
                if owner.collects_conditions(page["plan"])
                else {},
                "options": page["plan"]["conditions"],
                "current": owner.base_condition(c, session["id"]) or {},
                "usage_questions": page["usage_questions"],
                "usage_answers": owner.usage_answers(c, session["id"]),
                "profile_questions": study1_design.PROFILE_QUESTIONS,
                "profile": owner.owner_profile(c, session["id"]) or {},
                "error": error,
            },
        )

    @app.post("/o/conditions")
    async def o_conditions_post(request: Request):
        c = conn()
        session = owner_session(request, c)
        form = await request.form()
        values = {key: str(form.get(key, "")) for key in study1_design.CONDITION_FIELDS}
        page = owner.owner_page(c, session)
        responses = {
            q["key"]: str(form.get(f"usage:{q['key']}", ""))
            for q in page["usage_questions"]
        }
        profile = {
            key: str(form.get(key, "")) for key in study1_design.PROFILE_QUESTIONS
        }
        try:
            owner.save_conditions(
                c, session["id"], values, usage_responses=responses, profile=profile
            )
        except core_errors.TrialError as exc:
            return render(
                request,
                "o_conditions.html",
                {
                    "material": page["material"],
                    "fields": study1_design.CONDITION_FIELDS
                    if owner.collects_conditions(page["plan"])
                    else {},
                    "options": page["plan"]["conditions"],
                    "current": values,
                    "usage_questions": page["usage_questions"],
                    "usage_answers": responses,
                    "profile_questions": study1_design.PROFILE_QUESTIONS,
                    "profile": profile,
                    "error": str(exc),
                },
            )
        return owner_goto(c, session["id"])

    @app.get("/o/task", response_class=HTMLResponse)
    def o_task(request: Request, error: str = ""):
        c = conn()
        session = owner_at(request, c, "task")
        if isinstance(session, RedirectResponse):
            return session
        owner.mark_brief_shown(c, session["id"])
        page = owner.owner_page(c, session)
        review_topic = (
            owner.active_review_topics(c, session["id"])
            if page["target_unit"] == "mention"
            else {}
        )
        reactions = owner.current_reactions(c, session["id"])
        return render(
            request,
            "o_task.html",
            {
                "gated": not owner.brief_done(c, session["id"]),
                "method": session["method"],
                "page": page,
                "reactions": reactions,
                "notes": owner.current_notes(c, session["id"]),
                "review_topics": study2_pages.review_topics(page),
                "review_topic": review_topic,
                "pieces": study2_pages.mention_pieces(
                    page,
                    study2_pages.ALL_TOPICS
                    if study1_design.HIGHLIGHT_ALL_TARGETS
                    else review_topic,
                )
                if page["target_unit"] == "mention"
                else {},
                "highlight_all": study1_design.HIGHLIGHT_ALL_TARGETS,
                "show_unwritten": study1_design.SHOW_UNWRITTEN,
                "unwritten_topic": owner.active_unwritten_topic(c, session["id"]),
                "other_topic": study1_design.OTHER_TOPIC,
                "answered": owner.answered_spans(c, session),
                "generic": study2_design.REACTIONS,
                "comment_max": study1_design.COMMENT_MAX_CHARS,
                # 使用条件を尋ねる以前の計画でも，記述ごとに使用条件を変える欄は出さない．
                # 回答は最初に入力した使用条件と対応づけて記録する（current_reactions）．
                "choice_stem": study1_design.CHOICE_STEM,
                "choices": {
                    mid: owner.choice_options(page, session["id"], mid)
                    for mid in page["mentions"]
                }
                if page["has_choices"]
                else {},
                "error": error,
            },
        )

    def owner_action(request: Request, anchor: str, action) -> RedirectResponse:
        c = conn()
        session = owner_at(request, c, "task")
        if isinstance(session, RedirectResponse):
            return session
        try:
            action(c, session["id"])
        except core_errors.TrialError as exc:
            return fail("/o/task", exc, "input")
        return redirect(f"/o/task#{anchor}")

    @app.post("/o/task/generic")
    def o_generic(
        request: Request,
        span_id: str = Form(...),
        reaction: str = Form(...),
        on: int = Form(...),
    ):
        return owner_action(
            request,
            f"m-{span_id}",
            lambda c, sid: owner.set_generic_reaction(
                c, sid, span_id, reaction, bool(on)
            ),
        )

    @app.post("/o/task/review-topic")
    def o_review_topic(
        request: Request, review: str = Form(...), topic: str = Form(default="")
    ):
        return owner_action(
            request,
            f"rv-{review}",
            lambda c, sid: owner.set_review_topic(c, sid, review, topic),
        )

    @app.post("/o/task/unwritten-topic")
    def o_unwritten_topic(request: Request, topic: str = Form(default="")):
        return owner_action(
            request,
            "unwritten",
            lambda c, sid: owner.set_unwritten_topic(c, sid, topic),
        )

    @app.post("/o/task/unwritten")
    def o_unwritten(
        request: Request, topic: str = Form(...), text: str = Form(default="")
    ):
        return owner_action(
            request,
            "unwritten",
            lambda c, sid: owner.add_unwritten(c, sid, topic, text),
        )

    @app.post("/o/task/unwritten/remove")
    def o_unwritten_remove(request: Request, record_id: str = Form(...)):
        return owner_action(
            request,
            "unwritten",
            lambda c, sid: owner.remove_unwritten(c, sid, record_id),
        )

    @app.post("/o/task/brief")
    def o_brief(request: Request):
        c = conn()
        session = owner_at(request, c, "task")
        if isinstance(session, RedirectResponse):
            return session
        owner.complete_brief(c, session["id"])
        return redirect("/o/task#product")

    @app.post("/o/task/reaction")
    def o_reaction(
        request: Request,
        span_id: str = Form(...),
        choice: str = Form(default=""),
        period: str = Form(default=""),
        scene: str = Form(default=""),
        usage: str = Form(default=""),
        clear: int = Form(default=0),
    ):
        c = conn()
        session = owner_session(request, c)
        try:
            if clear:
                owner.save_choice(c, session["id"], span_id, "")
            else:
                if not choice:
                    raise core_errors.TrialError(
                        "あなたの経験に近いものを選んでください"
                    )
                values = {"period": period, "scene": scene, "usage": usage}
                owner.save_choice(
                    c,
                    session["id"],
                    span_id,
                    choice,
                    condition=values if any(values.values()) else None,
                )
        except core_errors.TrialError as exc:
            return fail("/o/task", exc, "input")
        return redirect(f"/o/task#m-{span_id}")

    @app.post("/o/task/confirm")
    def o_confirm(request: Request):
        c = conn()
        session = owner_session(request, c)
        try:
            owner.confirm_owner_task(c, session["id"])
        except core_errors.TrialError as exc:
            return fail("/o/task", exc)
        return owner_goto(c, session["id"])

    @app.get("/o/reflection", response_class=HTMLResponse)
    def o_reflection(request: Request, error: str = ""):
        c = conn()
        session = owner_at(request, c, "reflection")
        if isinstance(session, RedirectResponse):
            return session
        return render(
            request,
            "o_reflection.html",
            {
                "product": owner.owner_page(c, session)["material"]["name"],
                "survey": study1_design.SURVEY_QUESTIONS,
                "scale": study1_design.SURVEY_SCALE,
                "questions": study1_design.REFLECTION_QUESTIONS,
                "max_chars": study1_design.REFLECTION_MAX_CHARS,
                "error": error,
            },
        )

    @app.post("/o/reflection")
    async def o_reflection_post(request: Request):
        c = conn()
        session = owner_session(request, c)
        form = await request.form()
        values = {
            k: str(form.get(k, ""))
            for k in (
                *study1_design.SURVEY_QUESTIONS,
                *study1_design.REFLECTION_QUESTIONS,
            )
        }
        try:
            owner.save_owner_reflection(c, session["id"], values)
        except core_errors.TrialError as exc:
            return fail("/o/reflection", exc)
        return owner_goto(c, session["id"])

    @app.get("/o/done", response_class=HTMLResponse)
    def o_done(request: Request):
        c = conn()
        session_id = request.cookies.get("osid")
        row = c.execute(
            "SELECT participation_id FROM owner_session WHERE id = ?",
            (session_id or "",),
        ).fetchone()
        if row is not None and row["participation_id"]:
            return redirect("/u/next")  # まとめた参加では，次の商品か次の部分へ進む
        return render(request, "p_done.html", {})
