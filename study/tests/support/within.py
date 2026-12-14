"""共有する試験の準備と記録．"""

from __future__ import annotations

from review_study.studies.study1 import service as owner

OWNER_PROFILE = {
    "posted_review": "yes",
    "usage_period": "6m_1y",
    "usage_frequency": "weekly",
}


def _owner_session(conn, exp: str) -> str:
    sid = owner.start_owner_session(conn, owner.create_owner_invite(conn, exp))["id"]
    assert owner.owner_step(conn, sid) == "conditions"  # 参加者の記録を先に尋ねる
    owner.save_conditions(conn, sid, {}, profile=OWNER_PROFILE)
    assert owner.owner_step(conn, sid) == "task"  # 使用条件は尋ねない
    return sid


def _owner(conn, exp: str, answers: dict[str, str]) -> str:
    """answers は言及 → 選んだもの（content，opposite，not_experienced）."""
    sid = _owner_session(conn, exp)
    for mention_id, choice in answers.items():
        owner.save_choice(conn, sid, mention_id, choice)
    owner.confirm_owner_task(conn, sid)
    owner.save_owner_reflection(
        conn, sid, {"burden": "2", "expressible": "4", "use": "4"}
    )
    return sid
