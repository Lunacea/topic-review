"""research_owner のルート．"""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response

from review_study.core import db
from review_study.core import errors as core_errors
from review_study.core import recruitment as core_recruitment
from review_study.legacy import owner_judging as legacy_owner_judging
from review_study.participants import participation
from review_study.studies.study1 import analysis as study1
from review_study.studies.study1 import design as study1_design
from review_study.studies.study1 import posted as study1_posted
from review_study.studies.study1 import service as owner
from review_study.studies.study2 import planning as study2_planning
from review_study.web.context import WebContext
from review_study.web.navigation import back
from review_study.web.research_support import (
    _count,
    _invite_states,
    _step,
    _tally,
    close_role,
    csv_response,
    pass_parts,
    read_upload,
    study1_facts,
)


def register(app: FastAPI, ctx: WebContext) -> None:
    conn = ctx.connection
    render = ctx.render
    guard = ctx.guard

    @app.get("/research/owner/{experiment_id}", response_class=HTMLResponse)
    def research_owner(
        request: Request,
        experiment_id: str,
        bootstrap: int = 200,
        error: str = "",
        done: str = "",
    ):
        guard(request)
        c = conn()
        try:
            plan = owner.owner_plan(c, experiment_id)
        except core_errors.TrialError as exc:
            raise HTTPException(404, str(exc)) from exc
        page = owner._page_from_snapshot(c, plan["snapshot_id"])
        closed = core_recruitment.closed_at(c, experiment_id, "owner")
        states = _invite_states(c, "owner_invite", "owner_session", experiment_id)
        owners = _tally(states)
        a1_ready = page["target_unit"] == "mention"
        a1 = owner.a1_analysis(c, experiment_id) if a1_ready else None
        posted = study1_posted.posted_agreement(c, plan["material_id"])
        legacy = bool(plan["conditions"])
        steps = [
            _step(
                "plan",
                "計画を確認する",
                "表示するレビューと対象の言及を，招待の作成前に確認します．",
                "done",
            ),
            _step(
                "invite",
                "使用経験者を招待する",
                "商品の使用経験者に招待コードを配布します．",
                "done" if closed or owners["invites"] else "now",
            ),
            _step(
                "run",
                "実施状況を確認する",
                "完了した人数と，使用確認の回答を確認します．",
                "done" if closed else ("now" if owners["invites"] else "todo"),
            ),
            _step(
                "close-owner",
                "受付を締め切る",
                "予定の人数がそろったら締め切ります．これで実験の実施は完了です．",
                "done" if closed else ("now" if owners["finished"] else "todo"),
            ),
            _step(
                "posted",
                "投稿済みのレビューを集計する",
                "対象の言及ごとに，その言及を含まないレビューの同じ商品属性の記述を筆者が判定します．2週間以上あけて，"
                "1回目を伏せて順序を改めた2回目の判定表で判定し直し，食い違いを決め直します．"
                if posted["mode"] == "single"
                else "以前の記録：対象の言及ごとに，ほかのレビューの同じトピックの記述を2名が抽出・判定し，取り込みます．",
                "done"
                if posted["pairs"] and not posted["pending"]
                else ("now" if closed else "todo"),
            ),
            _step(
                "analyze",
                "A1を分析する",
                "締め切った後に，同じ経験をしたと回答した人の割合，投稿済みのレビューの集計との差，"
                "情報が得られた記述箇所の割合を確認します．",
                "now" if closed else "todo",
            ),
        ]
        return render(
            request,
            "research_owner.html",
            {
                "plan": plan,
                "page": page,
                "facts": study1_facts(c, plan, page, owners, closed),
                "steps": steps,
                "closed": closed,
                "owners": owners,
                "status": "完了" if closed else "受付中",
                "a1": a1,
                "a1_tables": list(study1.TABLES),
                "posted": posted,
                "posted_parts": pass_parts(posted)
                if posted["mode"] == "single"
                else [],
                "legacy": legacy,
                "groups": owner.group_counts(c, experiment_id) if legacy else {},
                "sessions": owner.owner_session_rows(c, experiment_id),
                "h1": owner.h1_analysis(
                    c, experiment_id, bootstrap=max(0, min(bootstrap, 2000))
                )
                if legacy
                else None,
                "sentence_text": page["sentence_text"],
                "criteria": study1_design.CRITERIA,
                "relations": study1_design.INVITE_RELATIONS,
                "profile_questions": study1_design.PROFILE_QUESTIONS,
                **combined_options(c, plan),
                "judges": [
                    j
                    for j in legacy_owner_judging.judge_experiments(c)
                    if j["owner_experiment_id"] == experiment_id
                ],
                "error": error,
                "done": done,
            },
        )

    def combined_options(c: sqlite3.Connection, plan: dict[str, Any]) -> dict[str, Any]:
        """研究1と研究2をまとめた招待で選べる，研究2の計画（参加者内比較でこの商品を含む）と，もう一方の商品の研究1の計画."""
        answer_plans = []
        for e in study2_planning.trial_experiments(c):
            p = study2_planning.plan(c, e["id"])
            if p["ui"]["design"] == "within" and plan["material_id"] in {
                s["material_id"] for s in p["slots"]
            }:
                answer_plans.append(
                    {
                        "id": e["id"],
                        "name": e["name"],
                        "counts": participation.invite_counts(c, e["id"]),
                    }
                )
        other_plans = [
            {"id": e["id"], "name": e["name"]}
            for e in owner.owner_experiments(c)
            if e["material_id"] != plan["material_id"]
            and not owner.owner_plan(c, e["id"])["conditions"]
        ]
        return {
            "answer_plans": answer_plans,
            "other_owner_plans": other_plans,
            "order_labels": participation.ORDER_LABELS_JA,
        }

    @app.post("/research/owner/{experiment_id}/invites", response_class=HTMLResponse)
    def research_owner_invites(
        request: Request,
        experiment_id: str,
        count: str = Form(default="1"),
        label: str = Form(default=""),
        route: str = Form(default=""),
        relation: str = Form(default=""),
        answer_experiment: str = Form(default=""),
        other_owner: str = Form(default=""),
    ):
        guard(request)
        c = conn()
        try:
            n = _count(count)
            if not route.strip() or relation not in study1_design.INVITE_RELATIONS:
                raise core_errors.TrialError(
                    "募集の経路と，筆者との関係の有無を記入してください"
                )
            if answer_experiment:
                # 研究1と研究2の回答をまとめた参加（B1）．研究1と研究2の順は半数ずつになるよう決める．
                created = participation.create_invites(
                    c,
                    answer_experiment,
                    [experiment_id, other_owner],
                    n,
                    label=label.strip(),
                    route=route,
                    relation=relation,
                )
            else:
                created = [
                    {
                        "code": owner.create_owner_invite(
                            c,
                            experiment_id,
                            label=label.strip(),
                            route=route,
                            relation=relation,
                        ),
                        "study_order": "",
                    }
                    for _ in range(n)
                ]
        except core_errors.TrialError as exc:
            return back(
                f"/research/owner/{experiment_id}", error=str(exc), anchor="invite"
            )
        plan = owner.owner_plan(c, experiment_id)
        rows = [
            {
                "番号": f"{k}",
                "招待コード": item["code"],
                "入口": "/u" if answer_experiment else "/o",
                "順": participation.ORDER_LABELS_JA.get(
                    item["study_order"], "研究1だけ"
                ),
                "募集の経路": route.strip(),
                "筆者との関係": study1_design.INVITE_RELATIONS[relation],
                "メモ": label.strip() or "—",
            }
            for k, item in enumerate(created, 1)
        ]
        return render(
            request,
            "research_invites.html",
            {
                "title": "使用経験者の招待",
                "back": f"/research/owner/{experiment_id}#invite",
                "name": plan["name"],
                "rows": rows,
                "lead": "商品の使用経験者に配布してください．入口が /u の招待では，参加者の記録を一度だけ回答し，"
                "研究1の記述への回答と研究2の質問への回答を，表の順で続けて行います．"
                if answer_experiment
                else "商品の使用経験者に配布してください．",
            },
        )

    @app.post("/research/owner/{experiment_id}/close")
    def research_owner_close(
        request: Request,
        experiment_id: str,
        role: str = Form(default="owner"),
        note: str = Form(default=""),
        confirm: str = Form(default=""),
    ):
        guard(request)
        c = conn()
        owner.owner_plan(c, experiment_id)
        error = close_role(c, experiment_id, role, note, confirm, ("owner",))
        return back(
            f"/research/owner/{experiment_id}",
            error=error,
            done="" if error else "使用経験者の受付を締め切りました",
            anchor="close-owner",
        )

    @app.post("/research/owner/{experiment_id}/posted")
    def research_owner_posted(
        request: Request,
        experiment_id: str,
        coder: str = Form(default=""),
        pass_: str = Form(default="", alias="pass"),
        file: UploadFile = File(...),
    ):
        guard(request)
        c = conn()
        plan = owner.owner_plan(c, experiment_id)
        try:
            if pass_:
                saved = study1_posted.import_posted_pass(
                    c, plan["material_id"], pass_, read_upload(file)
                )
                message = f"{'決め直し' if pass_ == 'final' else pass_ + '回目の判定'}を{saved}件取り込みました"
            else:
                saved = study1_posted.import_posted(
                    c, plan["material_id"], read_upload(file), coder=coder.strip()
                )
                message = f"{coder.strip()}さんの判定を{saved}件取り込みました"
        except (core_errors.TrialError, ValueError, KeyError) as exc:
            return back(
                f"/research/owner/{experiment_id}",
                error=f"取り込めませんでした：{exc}",
                anchor="posted",
            )
        return back(f"/research/owner/{experiment_id}", done=message, anchor="posted")

    def posted_csv_route(name: str):
        def route(request: Request, experiment_id: str) -> Response:
            guard(request)
            c = conn()
            try:
                columns, rows = study1_posted.posted_table(
                    c, owner.owner_plan(c, experiment_id)["material_id"], name
                )
            except core_errors.TrialError as exc:
                raise HTTPException(404, str(exc)) from exc
            return csv_response(columns, rows, f"{name}.csv")

        return route

    for _name in study1_posted.POSTED_TABLES:
        app.get(f"/research/owner/{{experiment_id}}/{_name}.csv")(
            posted_csv_route(_name)
        )

    def a1_csv_route(name: str):
        def route(request: Request, experiment_id: str) -> Response:
            guard(request)
            c = conn()
            try:
                columns, rows = study1.table(owner.a1_analysis(c, experiment_id), name)
            except core_errors.TrialError as exc:
                raise HTTPException(404, str(exc)) from exc
            return csv_response(columns, rows, f"{name}.csv")

        return route

    for _name in study1.TABLES:
        app.get(f"/research/owner/{{experiment_id}}/{_name}.csv")(a1_csv_route(_name))

    @app.get("/research/owner/{experiment_id}/sessions.csv")
    def research_owner_sessions_csv(request: Request, experiment_id: str):
        guard(request)
        rows = [
            {**r, "usage_answers": db.jdump(r["usage_answers"])}
            for r in owner.owner_session_rows(conn(), experiment_id)
        ]
        return csv_response(
            [
                "session_id",
                "participation_id",
                "study_order",
                "method",
                "group",
                "stratum",
                "finished",
                "task_sec",
                "reactions",
                "route",
                "relation",
                *study1_design.PROFILE_QUESTIONS,
                "usage_answers",
            ],
            rows,
            "owner-sessions.csv",
        )

    @app.get("/research/owner/{experiment_id}/reactions.csv")
    def research_owner_csv(request: Request, experiment_id: str):
        guard(request)
        rows = [
            {**r, "depends": " ".join(r["depends"])}
            for r in owner.owner_rows(conn(), experiment_id, finished_only=False)
        ]
        columns = [
            "session_id",
            "group",
            "span_id",
            "consistency",
            "choice",
            "choice_order",
            "depends",
            "condition_changed",
            *[f"condition_{f}" for f in study1_design.CONDITION_FIELDS],
            "match_value",
        ]
        return csv_response(columns, rows, "owner-reactions.csv")

    @app.get("/research/judge/{experiment_id}", response_class=HTMLResponse)
    def research_judge(
        request: Request, experiment_id: str, error: str = "", done: str = ""
    ):
        guard(request)
        c = conn()
        try:
            summary = legacy_owner_judging.judge_summary(c, experiment_id)
        except core_errors.TrialError as exc:
            raise HTTPException(404, str(exc)) from exc
        states = _invite_states(c, "judge_invite", "judge_session", experiment_id)
        closed = core_recruitment.closed_at(c, experiment_id, "judge")
        return render(
            request,
            "research_judge.html",
            {
                "summary": summary,
                "plan": legacy_owner_judging.judge_plan(c, experiment_id),
                "closed": closed,
                "judges": _tally(states),
                "status": "完了" if closed else "受付中",
                "error": error,
                "done": done,
            },
        )

    @app.post("/research/judge/{experiment_id}/close")
    def research_judge_close(
        request: Request,
        experiment_id: str,
        role: str = Form(default="judge"),
        note: str = Form(default=""),
        confirm: str = Form(default=""),
    ):
        guard(request)
        c = conn()
        legacy_owner_judging.judge_plan(c, experiment_id)
        error = close_role(c, experiment_id, role, note, confirm, ("judge",))
        return back(
            f"/research/judge/{experiment_id}",
            error=error,
            done="" if error else "受付を締め切りました",
            anchor="close-judge",
        )

    @app.get("/research/judge/{experiment_id}/judgements.csv")
    def research_judge_csv(request: Request, experiment_id: str):
        guard(request)
        columns = [
            "session_id",
            "display",
            "situation",
            "span_id",
            "answer",
            "confidence",
            "reference",
            "reference_n",
            "reference_share",
            "agree",
        ]
        return csv_response(
            columns,
            legacy_owner_judging.judge_rows(conn(), experiment_id),
            "judgements.csv",
        )
