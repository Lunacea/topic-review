"""参加者の受付と締め切り．研究1と研究2で共有する．"""

from __future__ import annotations

import sqlite3

from review_study.core import db
from review_study.core.errors import TrialError

CLOSE_ROLES = {
    "buyer": "購入検討者",
    "answer": "使用経験者（回答）",
    "owner": "使用経験者",
    "judge": "購入検討者（判断）",
}

CLOSED_MESSAGE = "この実験の受付は締め切りました"


def closed_at(conn: sqlite3.Connection, experiment_id: str, role: str) -> str | None:
    row = conn.execute(
        "SELECT closed_at FROM recruitment_close WHERE experiment_id = ? AND role = ?",
        (experiment_id, role),
    ).fetchone()
    return row["closed_at"] if row else None


def close_recruitment(
    conn: sqlite3.Connection, experiment_id: str, role: str, note: str = ""
) -> str:
    """受付を締め切る．取り消さない（途中の結果を見て人数を足すことを防ぐ．D54）."""
    if role not in CLOSE_ROLES:
        raise TrialError(f"締め切る対象は {', '.join(CLOSE_ROLES)} のいずれか")
    if (
        conn.execute(
            "SELECT 1 FROM experiment WHERE id = ?", (experiment_id,)
        ).fetchone()
        is None
    ):
        raise TrialError("実験が見つからない")
    if closed_at(conn, experiment_id, role):
        raise TrialError("すでに締め切っている")
    at = db.now()
    with db.transaction(conn):
        db.insert(
            conn,
            "recruitment_close",
            {
                "experiment_id": experiment_id,
                "role": role,
                "closed_at": at,
                "note": note.strip(),
            },
        )
    return at


def require_open(conn: sqlite3.Connection, experiment_id: str, role: str) -> None:
    if closed_at(conn, experiment_id, role):
        raise TrialError(CLOSED_MESSAGE)
