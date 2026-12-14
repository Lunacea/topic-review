"""共有する試験の準備と記録．"""

from __future__ import annotations

from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import tasks as trial
from support.mapping import _detail, _finish, _next_phase


def _buyer(conn, exp: str, conditions) -> tuple[str, str]:
    code = study2_invitations.create_invite(
        conn, exp, method="role", first_slot=0, conditions=conditions
    )
    sid = study2_invitations.start_session(conn, code)["id"]
    trial.complete_intro(conn, sid)
    return code, sid


def _two_buyers(conn, exp: str) -> dict[str, str]:
    """test_mapping._buyers と同じ質問を作る二人の購入検討者（招待コードつき）."""
    code_a, a = _buyer(conn, exp, ["free_text", "role"])
    trial.add_free_text(conn, a, 1, "寝ているとき，モーターの音は気になりますか")
    trial.add_free_text(conn, a, 1, "モーターのうなりはどのくらいですか")
    trial.add_free_text(conn, a, 1, "色は何色ですか")
    _next_phase(conn, a)
    pump = _detail(conn, a, 2, "ポンプの音")
    _finish(conn, a)
    code_b, b = _buyer(conn, exp, ["role", "free_text"])
    motor = _detail(conn, b, 1, "モーターのうなり")
    _next_phase(conn, b)
    trial.add_free_text(conn, b, 2, "ごみ捨てはどうですか")
    _finish(conn, b)
    return {
        "a": a,
        "b": b,
        "code_a": code_a,
        "code_b": code_b,
        "pump": pump,
        "motor": motor,
    }


def _fill(rows: list[dict], column: str, rule) -> list[dict]:
    return [{**r, column: rule(r)} for r in rows]
