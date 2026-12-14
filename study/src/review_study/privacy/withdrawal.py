"""参加者の撤回（倫理の文書の撤回，S10.9）.

記録の書き換えと削除をトリガーで禁じる設計（db.py）は保つ．撤回は，撤回した参加者と時刻と理由の区分を
withdrawal に一度だけ追記して表す．アプリは記録を物理的には削除しない．撤回した参加者の記録は次から除く．

- 分析：研究2（scoring，study2，補助分析の regeneration），研究1（study1）
- 判定表と採点表：対応づけ，回答の採点，質問の適切さ，補助分析の判定表
- 割り当て：撤回した使用経験者には新しく割り当てない．撤回した購入検討者の質問はこの後は示さない．撤回した
  使用経験者に割り当てて結果が除かれた質問は，ほかの使用経験者に割り当て直せる
- アンケート：撤回した購入検討者は開けない．撤回した使用経験者の回答は示さない
- 分析用の書き出し（export.analysis_bundle）：撤回した参加者の行を含めない．全件の書き出し（export.export_bundle）
  には行を残し，withdrawn.csv に撤回した参加者とそのセッションを示す

撤回した参加者を除いたデータは，分析用の書き出しで作る．元の記録から物理的に消す必要がある場合は，研究者が
データベースのファイルの扱い（保存先と保存期間）として，アプリの外で行う．
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Any

from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import random_id
from review_study.studies.study2 import invitations as study2_invitations

KINDS = {
    "buyer": ("trial_session", "購入検討者（研究2の課題）"),
    "participation": ("participation", "使用経験者（研究1と研究2をまとめた参加）"),
    "owner_session": ("owner_session", "使用経験者（研究1だけの招待）"),
    "answer_session": ("answer_session", "使用経験者（研究2の回答だけの招待）"),
}
"""撤回の対象の種類 → （対象の表，表示名）."""

REASONS = {
    "participant_request": "本人の申し出",
    "consent_issue": "同意の確認の不備",
    "ineligible": "参加の条件を満たさないことが分かった",
    "other": "その他",
}
"""撤回の理由の区分．自由記述は残さない（個人の情報を書き込まないため）."""


# --- 除くための条件 ------------------------------------------------------------------


def buyer_clause(column: str = "s.id") -> str:
    """購入検討者のセッション（trial_session.id）が撤回していないことの SQL の条件."""
    return f"{column} NOT IN (SELECT subject_id FROM withdrawal WHERE kind = 'buyer')"


def answer_clause(alias: str = "s") -> str:
    """使用経験者の回答のセッション（answer_session）が撤回していないことの SQL の条件."""
    return (
        f"{alias}.id NOT IN (SELECT subject_id FROM withdrawal WHERE kind = 'answer_session') "
        f"AND {alias}.participation_id NOT IN (SELECT subject_id FROM withdrawal WHERE kind = 'participation')"
    )


def owner_clause(alias: str = "s") -> str:
    """研究1のセッション（owner_session）が撤回していないことの SQL の条件."""
    return (
        f"{alias}.id NOT IN (SELECT subject_id FROM withdrawal WHERE kind = 'owner_session') "
        f"AND {alias}.participation_id NOT IN (SELECT subject_id FROM withdrawal WHERE kind = 'participation')"
    )


@dataclass
class Withdrawn:
    """撤回した参加者の記録のまとまり（id の集合）."""

    buyer_sessions: set[str] = field(default_factory=set)
    participations: set[str] = field(default_factory=set)
    owner_sessions: set[str] = field(default_factory=set)
    answer_sessions: set[str] = field(default_factory=set)

    def __bool__(self) -> bool:
        return bool(
            self.buyer_sessions
            or self.participations
            or self.owner_sessions
            or self.answer_sessions
        )


def withdrawn(conn: sqlite3.Connection) -> Withdrawn:
    """撤回した参加者のセッションの集合．研究1と研究2をまとめた参加は，その参加のセッションに広げる."""
    out = Withdrawn()
    for r in conn.execute("SELECT kind, subject_id FROM withdrawal"):
        if r["kind"] == "buyer":
            out.buyer_sessions.add(r["subject_id"])
        elif r["kind"] == "participation":
            out.participations.add(r["subject_id"])
        elif r["kind"] == "owner_session":
            out.owner_sessions.add(r["subject_id"])
        else:
            out.answer_sessions.add(r["subject_id"])
    if out.participations:
        marks = ", ".join("?" for _ in out.participations)
        ids = list(out.participations)
        out.owner_sessions |= {
            r[0]
            for r in conn.execute(
                f"SELECT id FROM owner_session WHERE participation_id IN ({marks})", ids
            )
        }
        out.answer_sessions |= {
            r[0]
            for r in conn.execute(
                f"SELECT id FROM answer_session WHERE participation_id IN ({marks})",
                ids,
            )
        }
    return out


def answer_session_withdrawn(conn: sqlite3.Connection, session_id: str) -> bool:
    """使用経験者の回答のセッションが撤回したものか."""
    return (
        conn.execute(
            f"SELECT 1 FROM answer_session s WHERE s.id = ? AND NOT ({answer_clause('s')})",
            (session_id,),
        ).fetchone()
        is not None
    )


def buyer_withdrawn(conn: sqlite3.Connection, session_id: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM withdrawal WHERE kind = 'buyer' AND subject_id = ?",
            (session_id,),
        ).fetchone()
        is not None
    )


# --- 記録 ------------------------------------------------------------------------


def resolve_code(conn: sqlite3.Connection, code: str) -> tuple[str, str]:
    """参加者が知っている招待コードから，撤回の対象（種類，id）を探す.

    招待コードそのものは保存していないので，ハッシュ値で照らす．使い回せるデモの招待では最後のセッション．
    """
    from review_study.participants import participation
    from review_study.studies.study1 import service as owner
    from review_study.studies.study2 import answers as answer

    lookups = (
        ("buyer", "trial_invite", "trial_session", study2_invitations._code_hash),
        (
            "participation",
            "participation_invite",
            "participation",
            participation._code_hash,
        ),
        ("answer_session", "answer_invite", "answer_session", answer._code_hash),
        ("owner_session", "owner_invite", "owner_session", owner._code_hash),
    )
    for kind, invite_table, session_table, hasher in lookups:
        invite = conn.execute(
            f"SELECT id FROM {invite_table} WHERE code_hash = ?",
            (hasher(code.strip()),),
        ).fetchone()
        if invite is None:
            continue
        session = conn.execute(
            f"SELECT id FROM {session_table} WHERE invite_id = ? ORDER BY rowid DESC LIMIT 1",
            (invite["id"],),
        ).fetchone()
        if session is None:
            raise TrialError("この招待コードはまだ使われていない（記録がない）")
        return kind, session["id"]
    raise TrialError("招待コードが見つからない")


def _subject(conn: sqlite3.Connection, kind: str, subject_id: str) -> sqlite3.Row:
    table = KINDS[kind][0]
    row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (subject_id,)).fetchone()
    if row is None:
        raise TrialError(f"{KINDS[kind][1]}の記録 {subject_id} が見つからない")
    return row


def withdraw(
    conn: sqlite3.Connection, kind: str, subject_id: str, reason: str
) -> dict[str, Any]:
    """撤回を記録する．同じ参加者の撤回は一度だけで，取り消さない."""
    if kind not in KINDS:
        raise TrialError(f"撤回の対象の種類は {', '.join(KINDS)} のいずれか")
    if reason not in REASONS:
        raise TrialError(f"理由の区分は {', '.join(REASONS)} のいずれか")
    subject_id = subject_id.strip()
    row = _subject(conn, kind, subject_id)
    if kind in ("owner_session", "answer_session") and row["participation_id"]:
        raise TrialError(
            "このセッションは研究1と研究2をまとめた参加の一部である．参加（participation "
            f"{row['participation_id']}）を撤回する"
        )
    if conn.execute(
        "SELECT 1 FROM withdrawal WHERE kind = ? AND subject_id = ?", (kind, subject_id)
    ).fetchone():
        raise TrialError("この参加者の撤回はすでに記録してある")
    record = {
        "id": random_id("wdr"),
        "kind": kind,
        "subject_id": subject_id,
        "reason": reason,
        "created_at": db.now(),
    }
    with db.transaction(conn):
        db.insert(conn, "withdrawal", record)
    return {**record, "sessions": sessions_of(conn, kind, subject_id)}


def sessions_of(
    conn: sqlite3.Connection, kind: str, subject_id: str
) -> dict[str, list[str]]:
    """撤回の対象に含まれるセッション（表 → id）."""
    if kind == "participation":
        return {
            "owner_session": [
                r[0]
                for r in conn.execute(
                    "SELECT id FROM owner_session WHERE participation_id = ? ORDER BY rowid",
                    (subject_id,),
                )
            ],
            "answer_session": [
                r[0]
                for r in conn.execute(
                    "SELECT id FROM answer_session WHERE participation_id = ? ORDER BY rowid",
                    (subject_id,),
                )
            ],
        }
    return {KINDS[kind][0]: [subject_id]}


def _experiments(conn: sqlite3.Connection, kind: str, subject_id: str) -> list[str]:
    if kind == "participation":
        return sorted(
            {
                r[0]
                for r in conn.execute(
                    "SELECT experiment_id FROM owner_session WHERE participation_id = ? "
                    "UNION SELECT experiment_id FROM answer_session WHERE participation_id = ?",
                    (subject_id, subject_id),
                )
            }
        )
    row = conn.execute(
        f"SELECT experiment_id FROM {KINDS[kind][0]} WHERE id = ?", (subject_id,)
    ).fetchone()
    return [row[0]] if row else []


ROW_COLUMNS = [
    "withdrawal_id",
    "kind",
    "kind_label",
    "subject_id",
    "experiments",
    "sessions",
    "reason",
    "reason_label",
    "withdrawn_at",
]


def rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """撤回の一覧（全件の書き出しと研究者の画面に使う）."""
    out = []
    for r in conn.execute("SELECT * FROM withdrawal ORDER BY rowid"):
        sessions = sessions_of(conn, r["kind"], r["subject_id"])
        out.append(
            {
                "withdrawal_id": r["id"],
                "kind": r["kind"],
                "kind_label": KINDS[r["kind"]][1],
                "subject_id": r["subject_id"],
                "experiments": " ".join(_experiments(conn, r["kind"], r["subject_id"])),
                "sessions": " ".join(
                    f"{table}:{sid}" for table, ids in sessions.items() for sid in ids
                ),
                "reason": r["reason"],
                "reason_label": REASONS[r["reason"]],
                "withdrawn_at": r["created_at"],
            }
        )
    return out
