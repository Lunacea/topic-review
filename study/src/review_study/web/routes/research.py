"""research のルート．"""

from __future__ import annotations

import csv
import io
import json
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response

from review_study.core import db
from review_study.core import errors as core_errors
from review_study.core import recruitment as core_recruitment
from review_study.core.ids import random_id
from review_study.legacy import analysis, reference
from review_study.legacy import generation as generate
from review_study.legacy import owner_judging as legacy_owner_judging
from review_study.legacy import trial_analysis as legacy_trial_analysis
from review_study.llm.adapters.offline import HashEmbed
from review_study.llm.schemas import SENTIMENT_LABELS_JA
from review_study.materials import digest
from review_study.materials.ingest import base_corpus
from review_study.privacy import export, withdrawal
from review_study.studies.prestudy import service as prestudy_service
from review_study.studies.study1 import service as owner
from review_study.studies.study2 import analysis as study2
from review_study.studies.study2 import answers as answer
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import regeneration, scoring, survey
from review_study.studies.study2 import scenarios as study2_scenarios
from review_study.studies.study2 import tasks as trial
from review_study.web import logic
from review_study.web.constants import FORM_ITEM_IDS, INTERVIEW_QUESTIONS
from review_study.web.context import WebContext
from review_study.web.navigation import back, redirect, safe_next
from review_study.web.research_support import (
    _count,
    _experiment_sessions,
    _invite_states,
    _material_for_item,
    _methods_for,
    _seeded_order,
    _step,
    _tally,
    close_role,
    frame_parts,
    mapping_parts,
    pass_parts,
    read_upload,
    scoring_parts,
    study2_facts,
    trial_overview,
    within_orders,
)


def register(app: FastAPI, ctx: WebContext) -> None:
    conn = ctx.connection
    render = ctx.render
    guard = ctx.guard
    with_token_cookie = ctx.with_token_cookie
    research_token = ctx.research_token

    @app.get("/")
    def home():
        return redirect("/research")

    @app.get("/research/login", response_class=HTMLResponse)
    def research_login(request: Request, next: str = "/research"):
        return render(
            request, "research_login.html", {"next": safe_next(next), "error": ""}
        )

    @app.post("/research/login", response_class=HTMLResponse)
    def research_login_post(
        request: Request,
        token: str = Form(default=""),
        next: str = Form(default="/research"),
    ):
        target = safe_next(next)
        if research_token and token.strip() != research_token:
            return render(
                request,
                "research_login.html",
                {"next": target, "error": "合言葉が違います"},
            )
        response = redirect(target)
        if research_token:
            response.set_cookie(
                "research", research_token, httponly=True, samesite="lax"
            )
        return response

    @app.get("/research/design", response_class=HTMLResponse)
    def research_design(request: Request):
        guard(request)
        c = conn()
        experiments = {
            "study2": [
                {"name": e["name"], "url": f"/research/experiments/{e['id']}"}
                for e in study2_planning.trial_experiments(c)
            ],
            "study1": [
                {"name": e["name"], "url": f"/research/owner/{e['id']}"}
                for e in owner.owner_experiments(c)
            ],
            "accuracy": [{"name": "精度確認の画面", "url": "/research/accuracy"}],
            "prestudy": [
                {"name": p["name"], "url": f"/research/prestudy/{p['id']}"}
                for p in prestudy_service.all_prestudies(c)
            ]
            or [{"name": "予備調査の画面", "url": "/research/prestudy"}],
        }
        return render(
            request,
            "research_design.html",
            {
                "studies": list(logic.ORDER),
                "columns": logic.COLUMNS,
                "experiments": experiments,
            },
        )

    @app.get("/research", response_class=HTMLResponse)
    def research_index(request: Request):
        guard(request)
        c = conn()
        materials = list(
            c.execute(
                "SELECT m.*, (SELECT COUNT(*) FROM document d WHERE d.material_id = m.id "
                "AND d.kind = 'review' AND d.scope = '') AS reviews FROM material m "
                "ORDER BY m.created_at"
            )
        )
        item_sets = list(
            c.execute(
                "SELECT s.*, m.name AS material_name, "
                "(SELECT COUNT(*) FROM item i WHERE i.item_set_id = s.id) AS items, "
                "(SELECT COUNT(*) FROM item_current i WHERE i.item_set_id = s.id "
                "AND i.published = 1) AS published "
                "FROM item_set s JOIN material m ON m.id = s.material_id ORDER BY s.created_at"
            )
        )
        scenarios = list(
            c.execute(
                "SELECT s.*, m.name AS material_name, "
                "(SELECT COUNT(*) FROM scenario_need n WHERE n.scenario_id = s.id) AS needs "
                "FROM scenario s JOIN material m ON m.id = s.material_id ORDER BY s.created_at"
            )
        )
        experiments = []
        for e in study2_planning.trial_experiments(c):
            experiments.append({**dict(e), **trial_overview(c, e["id"])})
        owners = []
        for e in owner.owner_experiments(c):
            states = _invite_states(c, "owner_invite", "owner_session", e["id"])
            closed = core_recruitment.closed_at(c, e["id"], "owner")
            owners.append(
                {
                    **dict(e),
                    "owners": _tally(states),
                    "closed": closed,
                    "status": "完了" if closed else "受付中",
                    "judges": [
                        j
                        for j in legacy_owner_judging.judge_experiments(c)
                        if j["owner_experiment_id"] == e["id"]
                    ],
                }
            )
        response = render(
            request,
            "research_index.html",
            {
                "materials": materials,
                "item_sets": item_sets,
                "scenarios": scenarios,
                "experiments": experiments,
                "owner_experiments": owners,
            },
        )
        return with_token_cookie(request, response)

    @app.get("/research/items/{item_set_id}", response_class=HTMLResponse)
    def research_items(request: Request, item_set_id: str):
        guard(request)
        c = conn()
        item_set = c.execute(
            "SELECT s.*, m.name AS material_name FROM item_set s JOIN material m "
            "ON m.id = s.material_id WHERE s.id = ?",
            (item_set_id,),
        ).fetchone()
        if item_set is None:
            raise HTTPException(404, "質問項目の集合がない")
        topics: list[dict[str, Any]] = []
        for topic in c.execute(
            "SELECT * FROM aspect WHERE item_set_id = ? ORDER BY ord", (item_set_id,)
        ):
            items = [
                {**dict(i), "flags": db.jload(i["flags"], [])}
                for i in c.execute(
                    "SELECT * FROM item_current WHERE aspect_id = ? ORDER BY ord",
                    (topic["id"],),
                )
            ]
            topics.append({"name": topic["name"], "items": items})
        return render(
            request, "research_items.html", {"item_set": item_set, "topics": topics}
        )

    @app.post("/research/items/{item_set_id}/publish")
    def research_publish(
        request: Request, item_set_id: str, item_ids: list[str] = FORM_ITEM_IDS
    ):
        guard(request)
        c = conn()
        current = [
            r["id"]
            for r in c.execute(
                "SELECT id FROM item_current WHERE item_set_id = ? AND published = 1",
                (item_set_id,),
            )
        ]
        to_publish = [i for i in item_ids if i not in current]
        to_withdraw = [i for i in current if i not in item_ids]
        if to_publish:
            generate.publish(c, to_publish)
        if to_withdraw:
            generate.unpublish(c, to_withdraw)
        return redirect(f"/research/items/{item_set_id}")

    """回答枠の状態．not_started（招待が未使用）と incomplete（相が未確定）は分母に入れないので別に数える."""

    @app.get("/research/experiments/{experiment_id}", response_class=HTMLResponse)
    def research_experiment(
        request: Request, experiment_id: str, error: str = "", done: str = ""
    ):
        guard(request)
        c = conn()
        try:
            ov = trial_overview(c, experiment_id)
        except core_errors.TrialError as exc:
            raise HTTPException(404, str(exc)) from exc
        plan, closed, buyers = ov["plan"], ov["closed"], ov["buyers"]
        for slot in plan["slots"]:
            slot["digest"] = (
                digest.load(c, slot["digest_id"]) if slot["digest_id"] else None
            )
            slot["coverage"] = study2_scenarios.candidate_coverage(slot["scenario"])
        sessions = _experiment_sessions(c, experiment_id)
        methods = {a["id"]: a["method"] for a in plan["arms"]}
        for i in ov["invites"]:
            i["method"] = methods.get(i["arm_id"], "")
        keys = (
            [study2_design.WITHIN_GROUP]
            if ov["within"]
            else [a["method"] for a in plan["arms"]]
        )
        by_group = {
            k: _tally(
                [
                    i
                    for i in ov["invites"]
                    if (i["grp"] if ov["within"] else i["method"]) == k
                ]
            )
            for k in keys
        }
        ctx: dict[str, Any] = {
            **ov,
            "ui_labels": study2_design.UI_LABELS_JA,
            "ui_names": {
                "topic_layout": "質問項目のトピック",
                "show_digest": "お客様のご意見（要約とトピックのボタン）",
                "show_existing": "質問項目の下の既存の記述",
                "target_unit": "反応の対象",
                "detail_fields": "「もっと詳しく知りたい」に添えるもの",
                "confirm": "質問候補の確認",
                "inference": "質問候補の作り方",
                "design": "設計",
                "on_failure": "生成できなかったとき",
                "candidates": "候補の数",
                "attempts": "生成の試行回数",
                "answer_max": "使用経験者一人あたりの質問の上限",
                "frame_link": "質問と知りたい情報の結びつけ",
                "agreement_display": "商品ページでの研究1の回答の集計",
            },
            "undecided": {"candidates": "Q07", "attempts": "Q07"},
            "sentiment_labels": SENTIMENT_LABELS_JA,
            "sessions": sessions,
            "by_group": by_group,
            "primary": study2_design.PRIMARY_CONTRAST,
            "error": error,
            "done": done,
            "active_buyers": buyers["active"],
        }
        if ov["within"]:
            answers = _invite_states(
                c, "answer_invite", "answer_session", experiment_id
            )
            by_slot = {
                s["ord"]: _tally([a for a in answers if a["slot_ord"] == s["ord"]])
                for s in plan["slots"]
            }
            q = scoring.progress(c, experiment_id, "question")
            a = scoring.progress(c, experiment_id, "answer")
            frames = scoring.frame_rows(c, experiment_id)
            outside = sum(f["status"] in ("not_started", "incomplete") for f in frames)
            mapping = (
                scoring.mapping_agreement(c, experiment_id)
                if scoring.uses_mapping(c, experiment_id)
                else None
            )
            q_done = (
                mapping["ready"]
                if mapping
                else bool(q["targets"]) and q["done"] == q["targets"]
            )
            answer_scores = (
                scoring.answer_agreement(c, experiment_id) if mapping else None
            )
            if answer_scores:
                a_done = bool(answer_scores["units"]) and answer_scores["ready"]
            else:
                a_done = bool(a["targets"]) and a["done"] == a["targets"]
            survey_state = survey.survey_state(c, experiment_id)
            feedback = survey.feedback_summary(c, experiment_id) if mapping else None
            adequacy = scoring.adequacy_rows(c, experiment_id) if mapping else []
            adequacy_counts = {
                k: sum(r["adequacy_class"] == k for r in adequacy)
                for k in scoring.ADEQUACY_CLASS_JA
            }
            link_step = (
                _step(
                    "map",
                    "質問を知りたい情報に対応づける",
                    "方式名と作成の履歴を伏せた判定表で，質問が尋ねている商品属性によって，その相の知りたい情報に対応づけます．"
                    "2週間以上あけて，1回目を伏せて順序を改めた2回目の判定表で判定し直し，食い違いを決め直します．",
                    "done"
                    if closed["buyer"] and q_done and mapping["questions"]
                    else ("now" if closed["buyer"] else "todo"),
                )
                if mapping
                else _step(
                    "score-q",
                    "質問を採点する",
                    "方式を伏せた採点表に2名が記入し，取り込みます．判定が異なる行は協議して取り込みます．",
                    "done"
                    if closed["buyer"] and q_done
                    else ("now" if closed["buyer"] else "todo"),
                )
            )
            steps = [
                _step(
                    "plan",
                    "計画を確認する",
                    "商品・課題文・質問内容と画面の設定を，招待の作成前に確認します．",
                    "done",
                ),
                _step(
                    "invite",
                    "購入検討者を招待する",
                    "方式の順2通り × 商品の順2通りの4件を1まとまりとして招待を作成し，同じ層では番号の小さい順に配布します．",
                    "done"
                    if closed["buyer"]
                    else ("now" if not buyers["invites"] else "done"),
                ),
                _step(
                    "run",
                    "購入検討者の実施状況を確認する",
                    "完了した人数と，4通りの順序の均衡を確認します．",
                    "done"
                    if closed["buyer"]
                    else ("now" if buyers["invites"] else "todo"),
                ),
                _step(
                    "close-buyer",
                    "購入検討者の受付を締め切る",
                    "予定の人数がそろったら締め切ります．採点の分母はここで確定します．",
                    "done"
                    if closed["buyer"]
                    else ("now" if buyers["finished"] else "todo"),
                ),
                link_step,
                _step(
                    "answer",
                    "使用経験者に回答を求める",
                    "回答枠に対応づけた質問に，商品ごとの使用経験者が回答します．",
                    "done"
                    if closed["answer"]
                    else ("now" if q_done or answers else "todo"),
                ),
                _step(
                    "close-answer",
                    "使用経験者の受付を締め切る",
                    "回答の収集を終了します．これで実験の実施は完了です．",
                    "done"
                    if closed["answer"]
                    else (
                        "now"
                        if by_slot and any(t["finished"] for t in by_slot.values())
                        else "todo"
                    ),
                ),
                _step(
                    "score-a",
                    "回答を採点する",
                    "必須情報と採点の例を固定してから，方式名と履歴を伏せた採点表で回答を採点します．2週間以上あけて，"
                    "1回目を伏せて順序を改めた2回目の採点表で採点し直し，食い違いを決め直します．"
                    if mapping
                    else "回答が必要な情報を含むかを2名が採点し，取り込みます．",
                    "done"
                    if closed["answer"] and a_done
                    else ("now" if closed["answer"] else "todo"),
                ),
                *(
                    [
                        _step(
                            "adequacy",
                            "質問の適切さを判定する（補助指標）",
                            "対応づけとは別の判定表で，質問が必要な情報と条件を表しているかを判定します．",
                            "done"
                            if adequacy_counts["pending"] == 0
                            and any(adequacy_counts.values())
                            else ("now" if q_done and mapping["questions"] else "todo"),
                        ),
                        _step(
                            "feedback",
                            "購入検討者に回答を示す",
                            "使用経験者の受付を締め切った後にアンケートを開き，購入検討者が自分の質問への回答を見て，"
                            "知りたいことが得られたかを選びます．",
                            "done"
                            if survey_state["closed_at"] and not survey_state["open"]
                            else ("now" if closed["answer"] else "todo"),
                        ),
                    ]
                    if mapping
                    else []
                ),
                _step(
                    "analyze",
                    "分析する",
                    "締め切った後に，H3・H4の結果と分析用の表を確認します．",
                    "now" if closed["buyer"] and closed["answer"] else "todo",
                ),
            ]
            ctx |= {
                "facts": study2_facts(c, ov, frames),
                "steps": steps,
                "orders": within_orders(ov["invites"]),
                "answer_slots": by_slot,
                "answer_invites": answers,
                "q_progress": q,
                "a_progress": a,
                "q_parts": scoring_parts(q),
                "a_parts": scoring_parts(a),
                "frame_parts": frame_parts(
                    [
                        f
                        for f in frames
                        if f["status"] not in ("not_started", "incomplete")
                    ]
                ),
                "frames_outside": outside,
                "answer_active": sum(t["active"] for t in by_slot.values()),
                "agreement": {
                    u: scoring.agreement(c, experiment_id, u) for u in scoring.UNITS
                },
                "mapping": mapping,
                "mapping_parts": mapping_parts(mapping) if mapping else [],
                "presentation_counts": scoring.presentation_counts(c, experiment_id)
                if mapping
                else {},
                "answer_scores": answer_scores,
                "answer_parts": pass_parts(answer_scores) if answer_scores else [],
                "rubric_rows": scoring.rubric_rows(c, experiment_id) if mapping else [],
                "rubric_frozen": scoring.rubric_frozen(c, experiment_id)
                if mapping
                else None,
                "adequacy_counts": adequacy_counts,
                "adequacy_labels": scoring.ADEQUACY_CLASS_JA,
                "survey_state": survey_state,
                "feedback": feedback,
            }
        else:
            steps = [
                _step(
                    "plan",
                    "計画を確認する",
                    "商品・購入検討者の状況説明・事前に設定した質問内容と画面の設定を確認します．",
                    "done",
                ),
                _step(
                    "arms",
                    "比較する方式を選択する",
                    "主比較の二つは外せません．追加の比較は招待の作成前に決定します．",
                    "done" if buyers["invites"] else "now",
                ),
                _step(
                    "invite",
                    "購入検討者を招待する",
                    "1まとまりは「方式の数 × 商品の順2通り」件です．",
                    "done" if closed["buyer"] or buyers["invites"] else "todo",
                ),
                _step(
                    "run",
                    "実施状況を確認する",
                    "完了した人数を方式ごとに確認します．",
                    "done"
                    if closed["buyer"]
                    else ("now" if buyers["invites"] else "todo"),
                ),
                _step(
                    "close-buyer",
                    "受付を締め切る",
                    "予定の人数がそろったら締め切ります．",
                    "done"
                    if closed["buyer"]
                    else ("now" if buyers["finished"] else "todo"),
                ),
                _step(
                    "score",
                    "受け手の解釈と採点",
                    "受け手と採点者が，方式を伏せた画面で作業します．",
                    "now" if closed["buyer"] else "todo",
                ),
                _step(
                    "analyze",
                    "分析する",
                    "締め切った後に，方式ごとの値と分析用の表を確認します．",
                    "now" if closed["buyer"] else "todo",
                ),
            ]
            ctx |= {"steps": steps, "facts": study2_facts(c, ov)}
        return render(request, "research_experiment.html", ctx)

    @app.post("/research/experiments/{experiment_id}/arms/{method}")
    def research_arm(
        request: Request, experiment_id: str, method: str, enabled: int = Form(...)
    ):
        guard(request)
        c = conn()
        try:
            study2_planning.set_arm_enabled(c, experiment_id, method, bool(enabled))
        except core_errors.TrialError as exc:
            return back(
                f"/research/experiments/{experiment_id}", error=str(exc), anchor="arms"
            )
        return back(f"/research/experiments/{experiment_id}", anchor="arms")

    @app.post("/research/experiments/{experiment_id}/close")
    def research_close(
        request: Request,
        experiment_id: str,
        role: str = Form(...),
        note: str = Form(default=""),
        confirm: str = Form(default=""),
    ):
        guard(request)
        c = conn()
        try:
            within = study2_planning.plan(c, experiment_id)["ui"]["design"] == "within"
        except core_errors.TrialError as exc:
            raise HTTPException(404, str(exc)) from exc
        error = close_role(
            c,
            experiment_id,
            role,
            note,
            confirm,
            ("buyer", "answer") if within else ("buyer",),
        )
        anchor = "close-answer" if role == "answer" else "close-buyer"
        done = (
            ""
            if error
            else f"{core_recruitment.CLOSE_ROLES[role]}の受付を締め切りました"
        )
        return back(
            f"/research/experiments/{experiment_id}",
            error=error,
            done=done,
            anchor=anchor,
        )

    @app.post(
        "/research/experiments/{experiment_id}/invites", response_class=HTMLResponse
    )
    def research_invites(
        request: Request,
        experiment_id: str,
        stratum: str = Form(default=""),
        blocks: str = Form(default="1"),
    ):
        guard(request)
        c = conn()
        try:
            created = study2_invitations.create_invites(
                c, experiment_id, stratum=stratum.strip(), blocks=_count(blocks)
            )
        except core_errors.TrialError as exc:
            return back(
                f"/research/experiments/{experiment_id}",
                error=str(exc),
                anchor="invite",
            )
        plan = study2_planning.plan(c, experiment_id)
        rows = [
            {
                "番号": f"{i['stratum'] or '—'}-{i['seq']:03d}",
                "招待コード": i["code"],
                "条件・方式": " → ".join(
                    study2_design.CONDITION_LABELS_JA[x]
                    for x in i["conditions"].split("→")
                )
                if i.get("conditions")
                else study2_design.METHOD_LABELS_JA.get(i["method"], i["method"]),
                "前半の商品": f"商品{i['first_slot'] + 1}",
            }
            for i in created
        ]
        return render(
            request,
            "research_invites.html",
            {
                "title": "購入検討者の招待",
                "back": f"/research/experiments/{experiment_id}#invite",
                "name": plan["experiment"]["name"],
                "rows": rows,
                "lead": "同じ層の参加者には，番号の小さい順に配布してください．",
            },
        )

    @app.post(
        "/research/experiments/{experiment_id}/answer-invites",
        response_class=HTMLResponse,
    )
    def research_answer_invites(
        request: Request,
        experiment_id: str,
        slot: int = Form(...),
        count: str = Form(default="1"),
        label: str = Form(default=""),
    ):
        guard(request)
        c = conn()
        try:
            n = _count(count)
            codes = [
                answer.create_answer_invite(
                    c, experiment_id, slot_ord=slot, label=label.strip()
                )
                for _ in range(n)
            ]
        except core_errors.TrialError as exc:
            return back(
                f"/research/experiments/{experiment_id}",
                error=str(exc),
                anchor="answer",
            )
        plan = study2_planning.plan(c, experiment_id)
        product = next(s["material_name"] for s in plan["slots"] if s["ord"] == slot)
        rows = [
            {
                "番号": f"{k}",
                "招待コード": code,
                "商品": product,
                "メモ": label.strip() or "—",
            }
            for k, code in enumerate(codes, 1)
        ]
        return render(
            request,
            "research_invites.html",
            {
                "title": "使用経験者の招待",
                "back": f"/research/experiments/{experiment_id}#answer",
                "name": plan["experiment"]["name"],
                "rows": rows,
                "lead": "商品の使用経験者に配布してください．質問は，回答の開始時に方式と無関係に割り付けます．",
            },
        )

    @app.post("/research/experiments/{experiment_id}/scores")
    def research_scores(
        request: Request,
        experiment_id: str,
        unit: str = Form(...),
        coder: str = Form(default=""),
        file: UploadFile = File(...),
    ):
        guard(request)
        c = conn()
        anchor = "score-a" if unit == "answer" else "score-q"
        try:
            saved = scoring.import_scores(
                c, experiment_id, coder=coder, unit=unit, rows=read_upload(file)
            )
        except (core_errors.TrialError, ValueError, KeyError) as exc:
            return back(
                f"/research/experiments/{experiment_id}",
                error=f"取り込めませんでした：{exc}",
                anchor=anchor,
            )
        return back(
            f"/research/experiments/{experiment_id}",
            done=f"{coder.strip()}さんの採点を{saved}件取り込みました",
            anchor=anchor,
        )

    @app.post("/research/experiments/{experiment_id}/mapping")
    def research_mapping(
        request: Request,
        experiment_id: str,
        pass_: str = Form(..., alias="pass"),
        file: UploadFile = File(...),
    ):
        guard(request)
        c = conn()
        before = c.execute("SELECT COUNT(*) FROM question_presentation").fetchone()[0]
        try:
            saved = scoring.import_mapping(c, experiment_id, pass_, read_upload(file))
        except (core_errors.TrialError, ValueError, KeyError) as exc:
            return back(
                f"/research/experiments/{experiment_id}",
                error=f"取り込めませんでした：{exc}",
                anchor="map",
            )
        checked = (
            c.execute("SELECT COUNT(*) FROM question_presentation").fetchone()[0]
            - before
        )
        label = "決め直し" if pass_ == "final" else f"{pass_}回目の判定"
        extra = f"．個人の情報の確認を{checked}件記録しました" if checked else ""
        return back(
            f"/research/experiments/{experiment_id}",
            done=f"{label}を{saved}件取り込みました{extra}",
            anchor="map",
        )

    def experiment_upload(
        request: Request, experiment_id: str, anchor: str, run
    ) -> RedirectResponse:
        """研究2の判定表・採点表の取り込み．run は取り込む関数で，画面に出す完了の文を返す."""
        guard(request)
        c = conn()
        try:
            message = run(c)
        except (core_errors.TrialError, ValueError, KeyError) as exc:
            return back(
                f"/research/experiments/{experiment_id}",
                error=f"取り込めませんでした：{exc}",
                anchor=anchor,
            )
        return back(
            f"/research/experiments/{experiment_id}", done=message, anchor=anchor
        )

    @app.post("/research/experiments/{experiment_id}/rubric")
    def research_rubric(
        request: Request, experiment_id: str, file: UploadFile = File(...)
    ):
        return experiment_upload(
            request,
            experiment_id,
            "score-a",
            lambda c: (
                f"必須情報と採点の例を{scoring.import_rubric(c, experiment_id, read_upload(file))}件登録しました"
            ),
        )

    @app.post("/research/experiments/{experiment_id}/rubric/freeze")
    def research_rubric_freeze(
        request: Request, experiment_id: str, confirm: str = Form(default="")
    ):
        guard(request)
        c = conn()
        if confirm != "1":
            return back(
                f"/research/experiments/{experiment_id}",
                anchor="score-a",
                error="固定することを確認したら，確認の欄に印を付けてください",
            )
        try:
            record = scoring.freeze_rubric(c, experiment_id)
        except core_errors.TrialError as exc:
            return back(
                f"/research/experiments/{experiment_id}",
                error=str(exc),
                anchor="score-a",
            )
        return back(
            f"/research/experiments/{experiment_id}",
            anchor="score-a",
            done=f"必須情報と採点の例を固定しました（{record['frozen_at'][:16].replace('T', ' ')}）",
        )

    @app.post("/research/experiments/{experiment_id}/answer-scores")
    def research_answer_scores(
        request: Request,
        experiment_id: str,
        pass_: str = Form(..., alias="pass"),
        file: UploadFile = File(...),
    ):
        label = "決め直し" if pass_ == "final" else f"{pass_}回目の採点"
        return experiment_upload(
            request,
            experiment_id,
            "score-a",
            lambda c: (
                f"{label}を{scoring.import_answer_scores(c, experiment_id, pass_, read_upload(file))}件取り込みました"
            ),
        )

    @app.post("/research/experiments/{experiment_id}/adequacy")
    def research_adequacy(
        request: Request, experiment_id: str, file: UploadFile = File(...)
    ):
        return experiment_upload(
            request,
            experiment_id,
            "adequacy",
            lambda c: (
                f"質問の適切さの判定を{scoring.import_adequacy(c, experiment_id, read_upload(file))}件取り込みました"
            ),
        )

    @app.post("/research/experiments/{experiment_id}/regeneration")
    def research_regeneration(
        request: Request, experiment_id: str, file: UploadFile = File(...)
    ):
        guard(request)
        c = conn()
        url = f"/research/experiments/{experiment_id}/analysis"
        try:
            saved = regeneration.import_judgments(c, experiment_id, read_upload(file))
        except (core_errors.TrialError, ValueError, KeyError) as exc:
            return back(url, error=f"取り込めませんでした：{exc}", anchor="regen-title")
        return back(
            url, done=f"補助分析の判定を{saved}件取り込みました", anchor="regen-title"
        )

    @app.post("/research/experiments/{experiment_id}/survey")
    def research_survey(request: Request, experiment_id: str, action: str = Form(...)):
        guard(request)
        c = conn()
        try:
            if action == "open":
                survey.open_survey(c, experiment_id)
            elif action == "close":
                survey.close_survey(c, experiment_id)
            else:
                raise core_errors.TrialError("操作は open か close")
        except core_errors.TrialError as exc:
            return back(
                f"/research/experiments/{experiment_id}",
                error=str(exc),
                anchor="feedback",
            )
        return back(
            f"/research/experiments/{experiment_id}",
            anchor="feedback",
            done="アンケートを開きました"
            if action == "open"
            else "アンケートを閉じました",
        )

    @app.get("/research/sessions/{session_id}", response_class=HTMLResponse)
    def research_session(request: Request, session_id: str):
        guard(request)
        c = conn()
        try:
            session = study2_invitations.get_session(c, session_id)
        except core_errors.TrialError as exc:
            raise HTTPException(404, str(exc)) from exc
        phases = []
        for phase in (1, 2):
            view = study2_pages.page(c, session, phase)
            records = trial.describe_records(
                trial.current_records(c, session_id, phase), view
            )
            phases.append({"phase": phase, "view": view, "records": records})
        notes = list(
            c.execute(
                "SELECT * FROM interview_note WHERE session_id = ? ORDER BY rowid",
                (session_id,),
            )
        )
        reflection: dict[str, dict[str, str]] = {}
        general: dict[str, str] = {}
        for a in trial.answers(c, session_id, "reflection"):
            if a["record_id"]:
                reflection.setdefault(a["record_id"], {})[a["question"]] = a["value"]
            else:
                general[a["question"]] = a["value"]
        general_questions = {
            "hard": study2_design.REFLECTION_GENERAL["hard"],
            "missing": study2_design.REFLECTION_GENERAL["missing"][session["method"]],
            "digest": study2_design.REFLECTION_GENERAL["digest"],
        }
        profile_labels = {k: v[0] for k, v in study2_design.PROFILE_QUESTIONS.items()}
        profile_labels |= {
            f"own_{p['phase']}": f"{p['view']['material']['name']}の使用経験"
            for p in phases
        }
        return render(
            request,
            "research_session.html",
            {
                "reflection": reflection,
                "general": general,
                "general_questions": general_questions,
                "profile_labels": profile_labels,
                "session": session,
                "step": trial.current_step(c, session_id),
                "phases": phases,
                "metrics": legacy_trial_analysis.session_metrics(c, session_id),
                "recall": trial.recall_items(c, session_id),
                "notes": notes,
                "questions": INTERVIEW_QUESTIONS,
                "rating_questions": study2_design.RATING_QUESTIONS,
            },
        )

    @app.post("/research/sessions/{session_id}/notes")
    def research_note(
        request: Request,
        session_id: str,
        text: str = Form(...),
        author: str = Form(default=""),
    ):
        guard(request)
        c = conn()
        try:
            trial.add_interview_note(c, session_id, text, author)
        except core_errors.TrialError as exc:
            raise HTTPException(400, str(exc)) from exc
        return redirect(f"/research/sessions/{session_id}#notes")

    @app.get(
        "/research/experiments/{experiment_id}/analysis", response_class=HTMLResponse
    )
    def research_analysis(request: Request, experiment_id: str, all: int = 0):
        guard(request)
        c = conn()
        try:
            ov = trial_overview(c, experiment_id)
        except core_errors.TrialError as exc:
            raise HTTPException(404, str(exc)) from exc
        ctx: dict[str, Any] = {
            **ov,
            "rating_questions": study2_design.RATING_QUESTIONS,
            "all": bool(all),
        }
        if ov["within"]:
            summary = scoring.summary(c, experiment_id)
            frames = scoring.frame_rows(c, experiment_id)
            mapping = scoring.uses_mapping(c, experiment_id)
            ctx |= {
                "summary": summary,
                "mapping": mapping,
                "frames_outside": sum(
                    f["status"] in ("not_started", "incomplete") for f in frames
                ),
                "facts": study2_facts(c, ov, frames),
            }
            if mapping:
                # 新しい計画（S10.8）：三つの条件と補助指標．2名の採点の表示は出さない
                ctx |= {
                    "analysis": study2.analyze(c, experiment_id),
                    "method_names": study2.METHOD_LABELS,
                    "failure_labels": study2.FAILURE_LABELS,
                    "missing_labels": study2.MISSING_LABELS,
                    "start_labels": study2.START_LABELS,
                    "sensitivity_labels": study2.SENSITIVITY_LABELS,
                    "order_labels": study2.ORDER_LABELS,
                    "ok": study2.CONDITION_LABELS,
                    "auxiliary": regeneration.analyze(c, experiment_id),
                    "regen_labels": {
                        "conditions": regeneration.CONDITION_LABELS,
                        "excluded": regeneration.EXCLUDED_LABELS,
                        "links": regeneration.LINK_LABELS,
                    },
                }
            else:
                # 以前の計画（採点による結びつけ，2名の採点）の記録を読む
                by_condition = {
                    cond: frame_parts(
                        [
                            f
                            for f in frames
                            if f["condition"] == cond
                            and f["status"] not in ("not_started", "incomplete")
                        ]
                    )
                    for cond in ("role", "free_text")
                }
                phases = scoring.phase_rows(c, experiment_id)
                ctx |= {
                    "paired": scoring.paired(c, experiment_id),
                    "q_progress": scoring.progress(c, experiment_id, "question"),
                    "a_progress": scoring.progress(c, experiment_id, "answer"),
                    "frame_by_condition": by_condition,
                    "unconfirmed_phases": sum(1 for r in phases if not r["completed"]),
                    "phases_total": len(phases),
                }
        else:
            try:
                summary = legacy_trial_analysis.comparison_summary(
                    c, experiment_id, methods=_methods_for(c, experiment_id, bool(all))
                )
            except core_errors.TrialError as exc:
                raise HTTPException(404, str(exc)) from exc
            ctx |= {"summary": summary, "facts": study2_facts(c, ov)}
        return render(request, "research_analysis.html", ctx)

    @app.get("/research/experiments/{experiment_id}/participants.csv")
    def research_participants_csv(request: Request, experiment_id: str, all: int = 0):
        guard(request)
        c = conn()
        summary = legacy_trial_analysis.comparison_summary(
            c, experiment_id, methods=_methods_for(c, experiment_id, bool(all))
        )
        columns = [
            "session_id",
            "method",
            "stratum",
            "first_slot",
            "finished",
            "records_1",
            "no_match_1",
            "used_1",
            "records_2",
            "recall_items",
            "time_1_sec",
            "hidden_1_sec",
            "time_1_active_sec",
            "op_sentence_1_sec",
            "op_unwritten_1_sec",
            "op_confirm_1_sec",
            "time_2_sec",
            "precision",
            "recall",
            "recall_insufficient",
            "recall_insufficient_condition",
            "recall_unwritten",
            "recall_in_items",
            "recall_not_in_items",
            "answered_recorded",
            "control_affirmed",
            "conveyed",
            "sec_per_conveyed",
            *[f"loss_{k}" for k in legacy_trial_analysis.LOSS_KINDS],
            "meets_required",
            "receivers",
            "coders",
            "feature_clicks_1",
            "feature_clicks_2",
            *[f"rating_{q}" for q in study2_design.RATING_QUESTIONS],
            *[
                f"profile_{q}"
                for q in (*study2_design.PROFILE_QUESTIONS, "own_1", "own_2")
            ],
        ]
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(columns)
        for p in summary["participants"]:
            row = {
                **p,
                "coders": " ".join(p["coders"]),
                "receivers": " ".join(p["receivers"]),
            }
            row.update(
                {
                    f"rating_{q}": p["rating"].get(q, "")
                    for q in study2_design.RATING_QUESTIONS
                }
            )
            row.update({f"profile_{q}": v for q, v in p["profile"].items()})
            row.update({f"loss_{k}": v for k, v in p["losses"].items()})
            writer.writerow(["" if row.get(k) is None else row.get(k) for k in columns])
        return Response(
            "﻿" + buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=participants.csv"},
        )

    @app.get("/research/experiments/{experiment_id}/needs.csv")
    def research_needs_csv(request: Request, experiment_id: str, all: int = 0):
        guard(request)
        c = conn()
        rows = legacy_trial_analysis.need_rows(
            c, experiment_id, methods=_methods_for(c, experiment_id, bool(all))
        )
        columns = [
            "session_id",
            "method",
            "product",
            "first_slot",
            "stratum",
            "need_key",
            "kind",
            "lack_type",
            "answered",
            "in_items",
            "conveyed",
            "partial",
            "conveyed_condition",
            "pairs",
            "meets_required",
        ]
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([row[k] for k in columns])
        return Response(
            "\ufeff" + buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=needs.csv"},
        )

    @app.get("/research/experiments/{experiment_id}/need-pairs.csv")
    def research_need_pairs_csv(request: Request, experiment_id: str, all: int = 0):
        guard(request)
        c = conn()
        rows = legacy_trial_analysis.need_pair_rows(
            c, experiment_id, methods=_methods_for(c, experiment_id, bool(all))
        )
        columns = [
            "session_id",
            "method",
            "product",
            "stratum",
            "receiver",
            "coder",
            "need_key",
            "kind",
            "in_items",
            "level",
            "condition",
            "meets_required",
        ]
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(columns)
        for row in rows:
            writer.writerow(["" if row[k] is None else row[k] for k in columns])
        return Response(
            "\ufeff" + buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=need-pairs.csv"},
        )

    @app.get("/research/rq1", response_class=HTMLResponse)
    def research_rq1(request: Request, sets: str = ""):
        guard(request)
        c = conn()
        all_sets = list(
            c.execute(
                "SELECT s.*, m.name AS material_name FROM item_set s JOIN material m "
                "ON m.id = s.material_id ORDER BY s.created_at"
            )
        )
        chosen = [s for s in sets.split(",") if s]
        summary = None
        error = ""
        if chosen:
            marks = ", ".join("?" for _ in chosen)
            materials = {
                r["material_id"]
                for r in c.execute(
                    f"SELECT material_id FROM item_set WHERE id IN ({marks})",
                    tuple(chosen),
                )
            }
            if len(materials) != 1:
                error = "同じ商品の集合だけを選ぶ"
            else:
                summary = analysis.rq0_summary(
                    c,
                    HashEmbed(),
                    item_set_ids=chosen,
                    corpus_key=base_corpus(materials.pop()),
                )
        return render(
            request,
            "research_rq1.html",
            {
                "item_sets": all_sets,
                "chosen": chosen,
                "summary": json.dumps(summary, ensure_ascii=False, indent=2)
                if summary
                else "",
                "error": error,
            },
        )

    @app.get("/research/export")
    def research_export(request: Request):
        guard(request)
        c = conn()
        directory = Path(tempfile.mkdtemp(prefix="review-study-export-"))
        path = export.export_bundle(c, directory / "export.zip")
        return FileResponse(
            path, filename="review-study-export.zip", media_type="application/zip"
        )

    @app.get("/research/export/analysis")
    def research_export_analysis(request: Request):
        """分析用の書き出し（撤回した参加者，直接の識別子，分析に要らない自由記述を除く）."""
        guard(request)
        c = conn()
        directory = Path(tempfile.mkdtemp(prefix="review-study-analysis-"))
        path = export.analysis_bundle(c, directory / "analysis.zip")
        return FileResponse(
            path, filename="review-study-analysis.zip", media_type="application/zip"
        )

    @app.get("/research/withdrawals", response_class=HTMLResponse)
    def research_withdrawals(request: Request, error: str = "", done: str = ""):
        guard(request)
        c = conn()
        return render(
            request,
            "research_withdrawals.html",
            {
                "rows": withdrawal.rows(c),
                "kinds": withdrawal.KINDS,
                "reasons": withdrawal.REASONS,
                "error": error,
                "done": done,
            },
        )

    @app.post("/research/withdrawals")
    def research_withdraw(
        request: Request,
        reason: str = Form(...),
        code: str = Form(default=""),
        kind: str = Form(default=""),
        subject_id: str = Form(default=""),
        confirm: str = Form(default=""),
    ):
        guard(request)
        c = conn()
        url = "/research/withdrawals"
        if confirm != "1":
            return back(
                url,
                error="撤回は取り消せないことを確認したら，確認の欄に印を付けてください",
            )
        try:
            if code.strip():
                kind, subject_id = withdrawal.resolve_code(c, code)
            elif not (kind and subject_id.strip()):
                raise core_errors.TrialError(
                    "招待コードか，種類と記録のIDを入力してください"
                )
            record = withdrawal.withdraw(c, kind, subject_id, reason)
        except core_errors.TrialError as exc:
            return back(url, error=f"記録できませんでした：{exc}")
        return back(
            url,
            done=f"撤回を記録しました（{withdrawal.KINDS[record['kind']][1]} {record['subject_id']}）",
        )

    @app.get("/rate", response_class=HTMLResponse)
    def rate(request: Request, judge: str = "", sets: str = "", n: int = 0):
        guard(request)
        c = conn()
        all_sets = list(
            c.execute(
                "SELECT s.*, m.name AS material_name, "
                "(SELECT COUNT(*) FROM item i WHERE i.item_set_id = s.id) AS items "
                "FROM item_set s JOIN material m ON m.id = s.material_id ORDER BY s.created_at"
            )
        )
        chosen = [s for s in sets.split(",") if s]
        if not judge.strip() or not chosen:
            response = render(
                request,
                "rate_start.html",
                {"item_sets": all_sets, "judge": judge, "error": ""},
            )
            return with_token_cookie(request, response)
        try:
            pool = analysis.rating_pool(c, chosen, n or None)
        except ValueError as exc:
            return render(
                request,
                "rate_start.html",
                {"item_sets": all_sets, "judge": judge, "error": str(exc)},
            )
        done = {
            r["item_id"]
            for r in c.execute(
                "SELECT DISTINCT item_id FROM item_rating WHERE judge = ?",
                (judge.strip(),),
            )
        }
        queue = [i for i in _seeded_order(pool, f"{judge}:{sets}:{n}") if i not in done]
        item = (
            c.execute("SELECT * FROM item WHERE id = ?", (queue[0],)).fetchone()
            if queue
            else None
        )
        return render(
            request,
            "rate.html",
            {
                "judge": judge,
                "sets": sets,
                "n": n,
                "item": item,
                "material": _material_for_item(c, item["id"]) if item else None,
                "remaining": len(queue),
                "total": len(pool),
            },
        )

    @app.post("/rate")
    def rate_post(
        request: Request,
        judge: str = Form(...),
        sets: str = Form(...),
        n: int = Form(default=0),
        item_id: str = Form(...),
        attribute_type: str = Form(...),
        answerable: str = Form(...),
        relevance: int = Form(...),
        grounded: str = Form(...),
        note: str = Form(default=""),
    ):
        guard(request)
        c = conn()
        if attribute_type not in ("search", "experience", "unclear"):
            raise HTTPException(400, "属性の評定が不正")
        if answerable not in ("yes", "partial", "no", "unsure"):
            raise HTTPException(400, "回答の見立てが不正")
        if not 1 <= relevance <= 5:
            raise HTTPException(400, "有用性は1〜5で選ぶ")
        with db.transaction(c):
            db.insert(
                c,
                "item_rating",
                {
                    "id": random_id("rat"),
                    "item_id": item_id,
                    "judge": judge.strip(),
                    "attribute_type": attribute_type,
                    "answerable": answerable,
                    "relevance": int(relevance),
                    "grounded": 1 if grounded == "1" else 0,
                    "note": note,
                    "created_at": db.now(),
                },
            )
        return redirect("/rate?" + urlencode({"judge": judge, "sets": sets, "n": n}))

    @app.get("/judge", response_class=HTMLResponse)
    def judge(request: Request, judge: str = "", sets: str = "", error: str = ""):
        guard(request)
        c = conn()
        chosen = [s for s in sets.split(",") if s]
        if not judge.strip() or not chosen:
            all_sets = list(
                c.execute(
                    "SELECT s.*, m.name AS material_name, "
                    "(SELECT COUNT(*) FROM item i WHERE i.item_set_id = s.id) AS items "
                    "FROM item_set s JOIN material m ON m.id = s.material_id ORDER BY s.created_at"
                )
            )
            response = render(
                request, "judge_start.html", {"item_sets": all_sets, "judge": judge}
            )
            return with_token_cookie(request, response)
        try:
            pending = reference.queue(c, judge, chosen)
            total = sum(
                c.execute(
                    "SELECT COUNT(*) AS n FROM item WHERE item_set_id = ?", (s,)
                ).fetchone()["n"]
                for s in chosen
            )
            material = reference.material_for(c, pending[0]) if pending else None
        except reference.JudgeError as exc:
            raise HTTPException(400, str(exc)) from exc
        return render(
            request,
            "judge.html",
            {
                "judge": judge,
                "sets": sets,
                "material": material,
                "remaining": len(pending),
                "total": total,
                "choices": reference.STATUS_CHOICES,
                "guide": reference.GUIDE,
                "error": error,
            },
        )

    @app.post("/judge")
    async def judge_post(request: Request):
        guard(request)
        c = conn()
        form = await request.form()
        judge_name = str(form.get("judge", ""))
        sets = str(form.get("sets", ""))
        back = "/judge?" + urlencode({"judge": judge_name, "sets": sets})
        try:
            shown = int(str(form.get("shown_ms") or 0))
            sent = int(str(form.get("sent_ms") or 0))
            reference.save(
                c,
                judge=judge_name,
                item_id=str(form.get("item_id", "")),
                status=str(form.get("status", "")),
                evidence=[str(v) for v in form.getlist("evidence")],
                note=str(form.get("note", "")),
                duration_ms=(sent - shown) if shown and sent > shown else None,
            )
        except (reference.JudgeError, ValueError) as exc:
            return redirect(back + "&" + urlencode({"error": str(exc)}))
        return redirect(back)

    @app.get("/interpret", response_class=HTMLResponse)
    def interpret(
        request: Request, receiver: str = "", experiment: str = "", error: str = ""
    ):
        guard(request)
        c = conn()
        if not receiver.strip() or not experiment:
            response = render(
                request,
                "interpret_start.html",
                {
                    "experiments": study2_planning.trial_experiments(c),
                    "receiver": receiver,
                },
            )
            return with_token_cookie(request, response)
        try:
            queue = legacy_trial_analysis.interpretation_queue(c, experiment, receiver)
        except core_errors.TrialError as exc:
            raise HTTPException(400, str(exc)) from exc
        return render(
            request,
            "interpret.html",
            {
                "receiver": receiver,
                "experiment": experiment,
                "record": queue[0] if queue else None,
                "remaining": len(queue),
                "max_chars": legacy_trial_analysis.INTERPRETATION_MAX_CHARS,
                "error": error,
            },
        )

    @app.post("/interpret")
    def interpret_post(
        request: Request,
        receiver: str = Form(...),
        experiment: str = Form(...),
        record_id: str = Form(...),
        text: str = Form(default=""),
    ):
        guard(request)
        back = "/interpret?" + urlencode(
            {"receiver": receiver, "experiment": experiment}
        )
        try:
            legacy_trial_analysis.save_interpretation(conn(), receiver, record_id, text)
        except core_errors.TrialError as exc:
            return redirect(back + "&" + urlencode({"error": str(exc)}))
        return redirect(back)

    @app.get("/code", response_class=HTMLResponse)
    def code(request: Request, coder: str = "", experiment: str = ""):
        guard(request)
        c = conn()
        experiments = study2_planning.trial_experiments(c)
        if not coder.strip() or not experiment:
            response = render(
                request, "code_start.html", {"experiments": experiments, "coder": coder}
            )
            return with_token_cookie(request, response)
        try:
            queue = legacy_trial_analysis.coding_queue(c, experiment, coder)
            total = len(
                legacy_trial_analysis.coding_queue(
                    c, experiment, coder, include_done=True
                )
            )
        except core_errors.TrialError as exc:
            raise HTTPException(400, str(exc)) from exc
        target = queue[0] if queue else None
        return render(
            request,
            "code.html",
            {
                "coder": coder,
                "experiment": experiment,
                "target": target,
                "scenario": study2_scenarios.load_scenario(c, target["scenario_id"])
                if target
                else None,
                "remaining": len(queue),
                "total": total,
                "levels": study2_design.LEVELS,
                "need_kind_labels": study2_design.NEED_KIND_LABELS_JA,
                "lack_types": study2_design.LACK_TYPES,
            },
        )

    @app.post("/code")
    async def code_post(request: Request):
        guard(request)
        form = await request.form()
        coder = str(form.get("coder", ""))
        experiment = str(form.get("experiment", ""))
        levels = {
            key[len("need:") :]: str(value)
            for key, value in form.items()
            if key.startswith("need:")
        }
        conditions = {
            key[len("condition:") :]: str(value) == "1"
            for key, value in form.items()
            if key.startswith("condition:")
        }
        c = conn()
        try:
            legacy_trial_analysis.save_coding(
                c,
                coder,
                str(form.get("interpretation_id", "")),
                levels,
                int(str(form.get("extra") or 0)),
                conditions,
            )
        except (core_errors.TrialError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc
        return redirect(
            "/code?" + urlencode({"coder": coder, "experiment": experiment})
        )
