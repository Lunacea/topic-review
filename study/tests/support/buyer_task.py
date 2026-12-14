"""共有する試験の準備と記録．"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from review_study.core import db
from review_study.demo import setup as demo
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scenarios as study2_scenarios
from review_study.studies.study2 import tasks as trial


def _within_plan(conn, name: str = "参加者内（S10.5）", **ui) -> str:
    base = study2_planning.plan(conn, demo.setup(conn)["experiment_id"])
    slots = [
        study2_scenarios.SlotSpec(
            s["material_id"], s["item_set_id"], s["scenario_id"], s["digest_id"]
        )
        for s in base["slots"]
    ]
    return study2_planning.create_plan(
        conn,
        name=name,
        slots=slots,
        methods=study2_design.PRIMARY_CONTRAST,
        time_limit_minutes=8,
        ui={**demo.DEMO_UI, "design": "within", **ui},
    )


def _start(conn, exp: str, conditions=("role", "free_text")) -> str:
    code = study2_invitations.create_invite(
        conn, exp, method=conditions[0], first_slot=0, conditions=list(conditions)
    )
    session_id = study2_invitations.start_session(conn, code)["id"]
    trial.complete_intro(conn, session_id)
    return session_id


def _later(monkeypatch, minutes: float) -> None:
    """サーバの時計を進める（db.now を差し替える）."""
    at = datetime.now(UTC) + timedelta(minutes=minutes)
    monkeypatch.setattr(
        db, "now", lambda: at.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    )
