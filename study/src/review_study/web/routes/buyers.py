"""buyers のルート．"""

from __future__ import annotations

import sqlite3
from typing import Any
from urllib.parse import urlencode

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from review_study.core import errors as core_errors
from review_study.participants import consent
from review_study.studies.study1 import service as study1_owner
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import tasks as trial
from review_study.web.constants import STEP_URLS
from review_study.web.context import WebContext
from review_study.web.navigation import fail, redirect
from review_study.web.research_support import _group_comments, _group_reactions


def register(app: FastAPI, ctx: WebContext) -> None:
    conn = ctx.connection
    render = ctx.render
    settings = ctx.settings

    def participant(request: Request, c: sqlite3.Connection) -> sqlite3.Row:
        session_id = request.cookies.get("tsid")
        if not session_id:
            raise HTTPException(403, "招待コードで始めてください")
        try:
            return study2_invitations.get_session(c, session_id)
        except core_errors.TrialError as exc:
            raise HTTPException(403, str(exc)) from exc

    def goto_step(c: sqlite3.Connection, session_id: str) -> RedirectResponse:
        step = trial.current_step(c, session_id)
        if step != "done" and consent.needed(c, "buyer", session_id):
            return redirect("/p/consent")
        return redirect(STEP_URLS[step])

    def at_step(
        request: Request, c: sqlite3.Connection, step: str
    ) -> sqlite3.Row | RedirectResponse:
        """その画面を出してよい段階か．違えば，いるべき画面へ送る."""
        session = participant(request, c)
        if trial.current_step(c, session["id"]) != step or consent.needed(
            c, "buyer", session["id"]
        ):
            return goto_step(c, session["id"])
        return session

    @app.get("/p", response_class=HTMLResponse)
    def p_start(request: Request, error: str = ""):
        return render(request, "p_start.html", {"error": error})

    @app.post("/p")
    def p_start_post(code: str = Form(...)):
        c = conn()
        try:
            session = study2_invitations.start_session(c, code)
        except core_errors.TrialError as exc:
            return fail("/p", exc)
        response = goto_step(c, session["id"])
        response.set_cookie("tsid", session["id"], httponly=True, samesite="lax")
        return response

    def consent_page(request: Request, error: str = "") -> HTMLResponse:
        return render(
            request,
            "consent.html",
            {
                "doc": consent.KINDS["buyer"],
                "title": consent.RESEARCH_TITLE,
                "contact": consent.contact_text(),
                "action": "/p/consent",
                "error": error,
            },
        )

    @app.get("/p/consent", response_class=HTMLResponse)
    def p_consent(request: Request):
        c = conn()
        session = participant(request, c)
        if not consent.needed(c, "buyer", session["id"]):
            return goto_step(c, session["id"])
        return consent_page(request)

    @app.post("/p/consent")
    def p_consent_post(request: Request, agree: str = Form(default="")):
        c = conn()
        session = participant(request, c)
        if agree != "yes":
            return consent_page(
                request, "同意する場合は，確認の欄に印を付けてください．"
            )
        consent.record(c, "buyer", session["id"])
        return goto_step(c, session["id"])

    @app.get("/p/next")
    def p_next(request: Request):
        c = conn()
        return goto_step(c, participant(request, c)["id"])

    @app.get("/p/intro", response_class=HTMLResponse)
    def p_intro(request: Request):
        c = conn()
        session = at_step(request, c, "intro")
        if isinstance(session, RedirectResponse):
            return session
        return intro_page(request, c, session)

    def intro_page(
        request: Request,
        c: sqlite3.Connection,
        session: sqlite3.Row,
        answers: dict[str, str] | None = None,
        wrong: list[dict[str, Any]] | None = None,
    ) -> HTMLResponse:
        plan = study2_planning.plan(c, session["experiment_id"])
        view = study2_pages.page(c, session, 1)
        method = study2_invitations.method_of(session, 1)
        within = study2_invitations.is_within(session)
        # 参加者内比較では，前半と後半で方式が変わることがある．後半の教示は後半の課題の画面で示す．
        return render(
            request,
            "p_intro.html",
            {
                "method": method,
                "within": within,
                "time_limit": plan["settings"]["time_limit_minutes"],
                "method_instruction": study2_design.method_instruction(
                    method, view["ui"], bool(view["digest"])
                ),
                "steps": study2_design.method_steps(
                    method, view["ui"], bool(view["digest"])
                ),
                "checks": study2_design.INTRO_CHECKS,
                "answers": answers or {},
                "wrong": {w["key"] for w in (wrong or [])},
                "wrong_where": [w["where"] for w in (wrong or [])],
            },
        )

    @app.post("/p/intro")
    async def p_intro_post(request: Request):
        c = conn()
        session = participant(request, c)
        if trial.current_step(c, session["id"]) == "intro":
            form = await request.form()
            answers = {
                ch["key"]: str(form.get(ch["key"], ""))
                for ch in study2_design.INTRO_CHECKS
            }
            wrong = trial.check_intro(c, session["id"], answers)
            if wrong:
                return intro_page(request, c, session, answers, wrong)
            trial.complete_intro(c, session["id"])
        return goto_step(c, session["id"])

    @app.get("/p/task/{phase}", response_class=HTMLResponse)
    def p_task(request: Request, phase: int, error: str = ""):
        c = conn()
        if phase not in (1, 2):
            raise HTTPException(404, "課題は前半と後半だけ")
        session = at_step(request, c, f"task{phase}")
        if isinstance(session, RedirectResponse):
            return session
        view = study2_pages.page(c, session, phase)
        trial.mark_brief_shown(c, session["id"], phase)
        gated = not trial.brief_done(c, session["id"], phase)
        records = trial.describe_records(
            trial.current_records(c, session["id"], phase), view
        )
        session_requests = trial.requests_of(c, session["id"], phase)
        shown = study2_pages.apply_feature(
            view, trial.active_feature(c, session["id"], phase)
        )
        # 要約の特徴を出す計画では，特徴のボタンが言及のトピックを兼ねる．出さない計画ではトピックのボタンを別に出す．
        mention_topic = (
            shown["topic"]
            if view["digest"]
            else trial.active_mention_topic(c, session["id"], phase)
        )
        # レビューごとのトピックのボタンで選んだトピックを優先し，なければ特徴のトピックをどのレビューにも強調する．
        review_topic = study2_pages.effective_review_topics(
            view, mention_topic, trial.active_review_topics(c, session["id"], phase)
        )
        plan = study2_planning.plan(c, session["experiment_id"])
        selected = {r["item_id"] for r in records if r["kind"] == "item"}
        method = study2_invitations.method_of(session, phase)
        # 機能A：研究1の回答の集計を記述箇所の近くに出す．計画の設定で出す場合（デモ）だけ数える．
        # 研究2の実験では，方式によらず同じ商品ページを示すために出さない（agreement_display の既定）．
        agreements = (
            study1_owner.agreement_counts(c, view["material"]["id"])
            if view["ui"]["agreement_display"]
            and method == "role"
            and view["ui"]["target_unit"] == "mention"
            else {}
        )
        within = study2_invitations.is_within(session)
        return render(
            request,
            "p_task.html",
            {
                "phase": phase,
                "gated": gated,
                "within": within,
                "method": method,
                "view": view,
                "shown": shown,
                "open_topic": request.query_params.get("open", ""),
                "topic_counts": {
                    t["id"]: sum(1 for i in t["items"] if i["id"] in selected)
                    for t in view["topics"]
                },
                "records": records,
                "selected_items": selected,
                "reactions_by_span": _group_reactions(records),
                "buyer_used": {
                    r["span_id"] or r["mention_id"]
                    for r in records
                    if r["kind"] == "buyer" and r["reaction"] == "used"
                },
                "buyer_detail": {
                    r["span_id"] or r["mention_id"]: r
                    for r in records
                    if r["kind"] == "buyer" and r["reaction"] == "detail"
                },
                "requests": session_requests,
                "pending_requests": sum(
                    1 for r in session_requests.values() if r["origin"] == "pending"
                ),
                "unit": view["ui"]["target_unit"],
                "detail_mode": view["ui"]["detail_fields"],
                "mention_topic": mention_topic,
                "review_topics": study2_pages.review_topics(view),
                "review_topic": review_topic,
                "pieces": study2_pages.mention_pieces(view, review_topic),
                "agreements": agreements,
                "note_max": trial.NOTE_MAX_CHARS,
                "topic_reactable": any(
                    m["topic"] == mention_topic for m in view["mentions"].values()
                ),
                "unwritten_topic": trial.active_unwritten_topic(
                    c, session["id"], phase
                ),
                "other_topic": study2_design.OTHER_TOPIC,
                "topic_wants": {
                    r["detail"].get("topic"): r for r in records if r["kind"] == "topic"
                },
                "attribute_options": list(
                    dict.fromkeys(
                        [*view["mention_topics"], *(t["name"] for t in view["topics"])]
                    )
                ),
                "comments_by_span": _group_comments(records),
                "sentence_records": [
                    r for r in records if r["kind"] in ("buyer", "comment", "reaction")
                ],
                "no_match": any(r["kind"] == "no_match" for r in records),
                "free_texts": [r for r in records if r["kind"] == "free_text"],
                "reactions": study2_design.REACTIONS,
                "buyer_reactions": study2_design.BUYER_REACTIONS,
                "lack_types": study2_design.LACK_TYPES,
                "lack_type_hints": study2_design.LACK_TYPE_HINTS,
                "sentence_mode": method in study2_design.SENTENCE_METHODS,
                "item_mode": method in study2_design.ITEM_METHODS,
                "time_limit": plan["settings"]["time_limit_minutes"],
                "remaining": trial.remaining_seconds(c, session["id"], phase),
                "common_instruction": study2_design.COMMON_INSTRUCTION,
                "method_instruction": study2_design.method_instruction(
                    method, view["ui"], bool(view["digest"])
                ),
                "steps": study2_design.method_steps(
                    method, view["ui"], bool(view["digest"])
                ),
                "record_rows": trial.record_groups(records, view, session_requests),
                "phase_instruction": study2_design.PHASE_INSTRUCTIONS[
                    1 if within else phase
                ],
                "error": error,
            },
        )

    def task_action(
        request: Request, phase: int, anchor: str, action, open_topic: str = ""
    ) -> RedirectResponse:
        c = conn()
        session = participant(request, c)
        try:
            action(c, session["id"])
        except core_errors.TrialError as exc:
            return fail(f"/p/task/{phase}", exc, "input")
        # JavaScript がない場合でも，操作したトピックを開いたまま戻す．
        query = f"?{urlencode({'open': open_topic})}" if open_topic else ""
        return redirect(f"/p/task/{phase}{query}#{anchor}")

    @app.post("/p/task/{phase}/item")
    def p_item(
        request: Request,
        phase: int,
        item_id: str = Form(...),
        selected: int = Form(...),
        topic_id: str = Form(default=""),
    ):
        return task_action(
            request,
            phase,
            f"item-{item_id}",
            lambda c, sid: trial.set_item(c, sid, phase, item_id, bool(selected)),
            open_topic=topic_id,
        )

    @app.post("/p/task/{phase}/feature")
    def p_feature(request: Request, phase: int, feature: str = Form(default="")):
        return task_action(
            request,
            phase,
            "reviews",
            lambda c, sid: trial.set_feature(c, sid, phase, feature),
        )

    @app.post("/p/task/{phase}/event")
    def p_ui_event(
        request: Request,
        phase: int,
        name: str = Form(...),
        target: str = Form(default=""),
    ):
        c = conn()
        session = participant(request, c)
        try:
            trial.log_ui_event(c, session["id"], phase, name, target)
        except core_errors.TrialError as exc:
            raise HTTPException(400, str(exc)) from exc
        return Response(status_code=204)

    @app.post("/p/task/{phase}/no-match")
    def p_no_match(request: Request, phase: int, on: int = Form(...)):
        return task_action(
            request,
            phase,
            "input",
            lambda c, sid: trial.set_no_match(c, sid, phase, bool(on)),
        )

    @app.post("/p/task/{phase}/free-text")
    def p_free_text(
        request: Request,
        phase: int,
        text: str = Form(...),
        topic: str = Form(default=""),
        back: str = Form(default="input"),
    ):
        return task_action(
            request,
            phase,
            back if back in ("input", "unwritten") else "input",
            lambda c, sid: trial.add_free_text(c, sid, phase, text, topic=topic),
        )

    @app.post("/p/task/{phase}/free-text/remove")
    def p_free_text_remove(request: Request, phase: int, record_id: str = Form(...)):
        return task_action(
            request,
            phase,
            "input",
            lambda c, sid: trial.remove_free_text(c, sid, phase, record_id),
        )

    @app.post("/p/task/{phase}/reaction")
    def p_reaction(
        request: Request,
        phase: int,
        span_id: str = Form(...),
        reaction: str = Form(default=""),
        on: int = Form(default=1),
    ):
        return task_action(
            request,
            phase,
            f"m-{span_id}",
            lambda c, sid: trial.set_reaction(
                c,
                sid,
                phase,
                span_id,
                reaction,
                on=bool(on),
                caller=inference_caller(c, sid),
            ),
        )

    def inference_caller(c: sqlite3.Connection, session_id: str):
        """推定に言語モデルを使う計画なら，呼び出しの道具を作る．使わなければ None."""
        session = study2_invitations.get_session(c, session_id)
        if (
            study2_planning.plan(c, session["experiment_id"])["ui"]["inference"]
            != "model"
        ):
            return None
        from review_study.llm.client import StructuredCaller
        from review_study.llm.factory import build_chat

        return StructuredCaller(c, settings, build_chat(settings))

    @app.post("/p/task/{phase}/buyer-used")
    def p_buyer_used(
        request: Request,
        phase: int,
        target: str = Form(default=""),
        span_id: str = Form(default=""),
        on: int = Form(...),
    ):
        tid = target or span_id
        return task_action(
            request,
            phase,
            f"m-{tid}",
            lambda c, sid: trial.set_buyer_used(c, sid, phase, tid, bool(on)),
        )

    @app.post("/p/task/{phase}/buyer-detail")
    async def p_buyer_detail(request: Request, phase: int):
        form = await request.form()
        tid = str(form.get("target") or form.get("span_id") or "")
        types = [str(v) for v in form.getlist("types")]
        forms = [str(v) for v in form.getlist("forms")]
        cases = {
            k[len("case_") :]: str(v) for k, v in form.items() if k.startswith("case_")
        }
        note = str(form.get("note") or "")
        clear = str(form.get("clear") or "") == "1"
        return task_action(
            request,
            phase,
            f"m-{tid}",
            lambda c, sid: trial.set_buyer_detail(
                c,
                sid,
                phase,
                tid,
                types,
                cases=cases,
                forms=forms,
                note=note,
                remove=clear,
                caller=inference_caller(c, sid),
            ),
        )

    @app.post("/p/task/{phase}/request")
    def p_request(
        request: Request,
        phase: int,
        record_id: str = Form(...),
        choice: str = Form(default=""),
        text: str = Form(default=""),
        target: str = Form(default=""),
    ):
        def act(c, sid):
            if not choice.lstrip("-").isdigit():
                raise core_errors.TrialError(
                    "候補から選ぶか，「どれでもない」を選んでください"
                )
            trial.confirm_request(c, sid, phase, record_id, int(choice), text)

        return task_action(
            request, phase, f"m-{target}" if target else f"confirm-btn-{record_id}", act
        )

    @app.post("/p/task/{phase}/unwritten-topic")
    def p_unwritten_topic(request: Request, phase: int, topic: str = Form(default="")):
        return task_action(
            request,
            phase,
            "unwritten",
            lambda c, sid: trial.set_unwritten_topic(c, sid, phase, topic),
        )

    @app.post("/p/task/{phase}/topic-want")
    async def p_topic_want(request: Request, phase: int):
        form = await request.form()
        topic = str(form.get("topic") or "")
        on = str(form.get("on") or "0") == "1"
        forms = [str(v) for v in form.getlist("forms")]
        cases = {
            k[len("case_") :]: str(v) for k, v in form.items() if k.startswith("case_")
        }
        note = str(form.get("note") or "")
        return task_action(
            request,
            phase,
            "unwritten",
            lambda c, sid: trial.set_topic_want(
                c,
                sid,
                phase,
                topic,
                on,
                cases=cases,
                forms=forms,
                note=note,
                caller=inference_caller(c, sid),
            ),
        )

    @app.post("/p/task/{phase}/brief")
    def p_brief(request: Request, phase: int):
        c = conn()
        session = participant(request, c)
        try:
            trial.complete_brief(c, session["id"], phase)
        except core_errors.TrialError:
            return goto_step(c, session["id"])
        return redirect(f"/p/task/{phase}#product")

    @app.post("/p/task/{phase}/review-topic")
    def p_review_topic(
        request: Request,
        phase: int,
        review: str = Form(...),
        topic: str = Form(default=""),
    ):
        return task_action(
            request,
            phase,
            f"rv-{review}",
            lambda c, sid: trial.set_review_topic(c, sid, phase, review, topic),
        )

    @app.post("/p/task/{phase}/mention-topic")
    def p_mention_topic(request: Request, phase: int, topic: str = Form(default="")):
        return task_action(
            request,
            phase,
            "reviews",
            lambda c, sid: trial.set_mention_topic(c, sid, phase, topic),
        )

    @app.post("/p/task/{phase}/comment")
    def p_comment(
        request: Request, phase: int, span_id: str = Form(...), text: str = Form(...)
    ):
        return task_action(
            request,
            phase,
            f"m-{span_id}",
            lambda c, sid: trial.add_comment(c, sid, phase, span_id, text),
        )

    @app.post("/p/task/{phase}/comment/remove")
    def p_comment_remove(
        request: Request,
        phase: int,
        record_id: str = Form(...),
        target: str = Form(default=""),
    ):
        return task_action(
            request,
            phase,
            f"m-{target}" if target else "input",
            lambda c, sid: trial.remove_comment(c, sid, phase, record_id),
        )

    @app.post("/p/task/{phase}/confirm")
    def p_confirm(request: Request, phase: int):
        c = conn()
        session = participant(request, c)
        try:
            trial.confirm_task(c, session["id"], phase)
        except core_errors.TrialError as exc:
            return fail(f"/p/task/{phase}", exc)
        return goto_step(c, session["id"])

    def rating_page(
        request: Request,
        session: sqlite3.Row,
        values: dict[str, Any] | None = None,
        error: str = "",
        phase: int = 1,
    ) -> HTMLResponse:
        response = render(
            request,
            "p_rating.html",
            {
                "questions": study2_design.RATING_QUESTIONS,
                "scale": study2_design.RATING_SCALE,
                "reason_question": study2_design.RATING_REASON,
                "reason_max": study2_design.RATING_REASON_MAX_CHARS,
                "method": study2_invitations.method_of(session, phase),
                "phase": phase,
                "within": study2_invitations.is_within(session),
                "timed_out": trial.task_end(conn(), session["id"], phase)
                == "time_limit",
                "values": {k: str(v) for k, v in (values or {}).items()},
                "error": error,
            },
        )
        if error:
            response.status_code = 400
        return response

    @app.get("/p/rating", response_class=HTMLResponse)
    def p_rating(request: Request):
        c = conn()
        session = at_step(request, c, "rating")
        if isinstance(session, RedirectResponse):
            return session
        return rating_page(request, session)

    @app.get("/p/rating/2", response_class=HTMLResponse)
    def p_rating2(request: Request):
        c = conn()
        session = at_step(request, c, "rating2")
        if isinstance(session, RedirectResponse):
            return session
        return rating_page(request, session, phase=2)

    @app.post("/p/rating")
    @app.post("/p/rating/{phase}")
    async def p_rating_post(request: Request, phase: int = 1):
        c = conn()
        session = participant(request, c)
        form = await request.form()
        try:
            values = {
                q: int(str(form.get(q) or 0)) for q in study2_design.RATING_QUESTIONS
            }
            reasons = {
                q: str(form.get(f"reason:{q}") or "")
                for q in study2_design.RATING_QUESTIONS
            }
            trial.save_ratings(c, session["id"], values, reasons, phase=phase)
        except (core_errors.TrialError, ValueError) as exc:
            # 書いた理由を消さずに，同じ画面で直してもらう．
            return rating_page(request, session, dict(form), str(exc), phase=phase)
        return goto_step(c, session["id"])

    @app.get("/p/recall", response_class=HTMLResponse)
    def p_recall(request: Request, error: str = ""):
        c = conn()
        session = at_step(request, c, "recall")
        if isinstance(session, RedirectResponse):
            return session
        plan = study2_planning.plan(c, session["experiment_id"])
        return render(
            request,
            "p_recall.html",
            {
                "product": study2_pages.page(c, session, 2)["material"]["name"],
                "items": trial.recall_items(c, session["id"]),
                "limit": plan["settings"]["recall_max"],
                "error": error,
            },
        )

    @app.post("/p/recall")
    def p_recall_post(request: Request, text: str = Form(...)):
        c = conn()
        session = participant(request, c)
        try:
            trial.add_recall(c, session["id"], text)
        except core_errors.TrialError as exc:
            return fail("/p/recall", exc, "recall-text")
        return redirect("/p/recall#recall-text")

    @app.post("/p/recall/done")
    def p_recall_done(request: Request):
        c = conn()
        session = participant(request, c)
        try:
            trial.finish_recall(c, session["id"])
        except core_errors.TrialError as exc:
            return fail("/p/recall", exc)
        return goto_step(c, session["id"])

    def reflection_page(
        request: Request,
        c: sqlite3.Connection,
        session: sqlite3.Row,
        values: dict[str, str] | None = None,
        error: str = "",
    ) -> HTMLResponse:
        response = render(
            request,
            "p_reflection.html",
            {
                "targets": trial.reflection_targets(c, session["id"]),
                "general": trial.reflection_questions(c, session["id"]),
                "reason_question": study2_design.REFLECTION_REASON[session["method"]],
                "reason_hint": study2_design.REFLECTION_HINT,
                "use_question": study2_design.REFLECTION_USE,
                "origin_question": study2_design.REFLECTION_ORIGIN,
                "origin_choices": study2_design.REFLECTION_ORIGIN_CHOICES[
                    session["method"]
                ],
                "importance_question": study2_design.REFLECTION_IMPORTANCE,
                "importance_choices": study2_design.REFLECTION_IMPORTANCE_CHOICES,
                "use_hint": study2_design.REFLECTION_USE_HINT,
                "max_chars": study2_design.REFLECTION_MAX_CHARS,
                "general_max": study2_design.GENERAL_MAX_CHARS,
                "values": values or {},
                "error": error,
            },
        )
        if error:
            response.status_code = 400
        return response

    @app.get("/p/reflection", response_class=HTMLResponse)
    def p_reflection(request: Request):
        c = conn()
        session = at_step(request, c, "reflection")
        if isinstance(session, RedirectResponse):
            return session
        return reflection_page(request, c, session)

    @app.post("/p/reflection")
    async def p_reflection_post(request: Request):
        c = conn()
        session = participant(request, c)
        form = {k: str(v) for k, v in (await request.form()).items()}
        per_record: dict[str, dict[str, str]] = {}
        general: dict[str, str] = {}
        for key, value in form.items():
            kind, _, rest = key.partition(":")
            if kind in ("reason", "use", "origin", "importance"):
                per_record.setdefault(rest, {})[kind] = value
            elif kind == "general":
                general[rest] = value
        try:
            trial.save_reflection(c, session["id"], per_record, general)
        except core_errors.TrialError as exc:
            # 書いた内容を消さずに，同じ画面で直してもらう．
            return reflection_page(request, c, session, form, str(exc))
        return goto_step(c, session["id"])

    def profile_page(
        request: Request,
        c: sqlite3.Connection,
        session: sqlite3.Row,
        values: dict[str, str] | None = None,
        error: str = "",
    ) -> HTMLResponse:
        response = render(
            request,
            "p_profile.html",
            {
                "questions": trial.profile_questions(c, session["id"]),
                "within": study2_invitations.is_within(session),
                "values": values or {},
                "error": error,
            },
        )
        if error:
            response.status_code = 400
        return response

    @app.get("/p/profile", response_class=HTMLResponse)
    def p_profile(request: Request):
        c = conn()
        session = at_step(request, c, "profile")
        if isinstance(session, RedirectResponse):
            return session
        return profile_page(request, c, session)

    @app.post("/p/profile")
    async def p_profile_post(request: Request):
        c = conn()
        session = participant(request, c)
        form = {k: str(v) for k, v in (await request.form()).items()}
        try:
            trial.save_profile(c, session["id"], form)
        except core_errors.TrialError as exc:
            return profile_page(request, c, session, form, str(exc))
        return goto_step(c, session["id"])

    @app.get("/p/done", response_class=HTMLResponse)
    def p_done(request: Request):
        return render(request, "p_done.html", {})
