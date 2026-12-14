"""共有する試験の準備と記録．"""

from __future__ import annotations

from review_study.demo import setup as demo
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scenarios as study2_scenarios
from review_study.studies.study2 import tasks as trial


def _slots(conn) -> list[study2_scenarios.SlotSpec]:
    base = study2_planning.plan(conn, demo.setup(conn)["experiment_id"])
    return [
        study2_scenarios.SlotSpec(
            s["material_id"], s["item_set_id"], s["scenario_id"], s["digest_id"]
        )
        for s in base["slots"]
    ]


def _within_plan(conn, name: str = "対応づけ", **ui) -> str:
    return study2_planning.create_plan(
        conn,
        name=name,
        slots=_slots(conn),
        methods=study2_design.PRIMARY_CONTRAST,
        ui={**demo.DEMO_UI, "design": "within", **ui},
    )


def _start(conn, exp: str, conditions, first_slot: int = 0) -> str:
    sid = study2_invitations.start_session(
        conn,
        study2_invitations.create_invite(
            conn, exp, method="role", first_slot=first_slot, conditions=conditions
        ),
    )["id"]
    trial.complete_intro(conn, sid)
    return sid


def _mention(conn, sid: str, phase: int, phrase: str) -> str:
    view = study2_pages.page(conn, study2_invitations.get_session(conn, sid), phase)
    return next(
        mid for mid, m in view["mentions"].items() if phrase in m["target_text"]
    )


def _detail(conn, sid: str, phase: int, phrase: str) -> str:
    record = trial.set_buyer_detail(
        conn, sid, phase, _mention(conn, sid, phase, phrase), [], cases={}, forms=[]
    )
    trial.confirm_request(conn, sid, phase, record, 0)
    return trial.requests_of(conn, sid, phase)[record]["text"]


def _next_phase(conn, sid: str) -> None:
    trial.confirm_task(conn, sid, 1)
    trial.save_ratings(conn, sid, {q: 3 for q in study2_design.RATING_QUESTIONS})


def _finish(conn, sid: str) -> None:
    trial.confirm_task(conn, sid, 2)
    trial.save_ratings(
        conn, sid, {q: 4 for q in study2_design.RATING_QUESTIONS}, phase=2
    )


def _rule(made: dict[str, str]):
    def rule(row: dict) -> str:
        q = row["question"]
        if "モーター" in q or q == made["motor"]:
            return "n2"
        if q == made["pump"]:
            return "n2"
        if "ごみ捨て" in q:
            return "n4"  # 尋ねている商品属性（手入れ）で対応づける
        return "none"

    return rule
