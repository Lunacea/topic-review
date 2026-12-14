"""本人評価で別の参加者の回答を示す前の確認．

質問への回答を変更せず，確認の履歴と提示用の文を別に記録する．
"""

from __future__ import annotations

import sqlite3
from typing import Any

from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import random_id
from review_study.privacy.presentation import sheet_values
from review_study.privacy.review import parse_decision

COLUMNS = ["answer_id", "question", "answer", "personal_info", "presentation_text"]


def latest(conn: sqlite3.Connection, experiment_id: str) -> dict[str, sqlite3.Row]:
    return {
        r["answer_id"]: r
        for r in conn.execute(
            "SELECT * FROM answer_presentation WHERE experiment_id = ? ORDER BY rowid",
            (experiment_id,),
        )
    }


def candidates(
    conn: sqlite3.Connection, experiment_id: str
) -> dict[str, dict[str, Any]]:
    from review_study.studies.study2 import scoring

    return {
        f["answer_id"]: f
        for f in scoring.frame_rows(conn, experiment_id)
        if f["answer_id"] and f["gate"] == "can"
    }


def original(frame: dict[str, Any]) -> str:
    return "\n".join(
        str(frame[key])
        for key in ("answer_choice", "answer_number", "answer_text")
        if frame[key] is not None and str(frame[key]).strip()
    )


def sheet(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    current = latest(conn, experiment_id)
    return [
        {
            "answer_id": aid,
            "question": f["question"],
            "answer": original(f),
            **sheet_values(current.get(aid)),
        }
        for aid, f in candidates(conn, experiment_id).items()
    ]


def import_rows(
    conn: sqlite3.Connection, experiment_id: str, rows: list[dict[str, Any]]
) -> int:
    state = conn.execute(
        "SELECT action FROM buyer_survey WHERE experiment_id = ? ORDER BY rowid DESC LIMIT 1",
        (experiment_id,),
    ).fetchone()
    if state is not None and state["action"] == "open":
        raise TrialError("アンケートを閉じてから提示文を確認する")
    frames, current = candidates(conn, experiment_id), latest(conn, experiment_id)
    records, seen = [], set()
    for line, row in enumerate(rows, 2):
        aid = str(row.get("answer_id", "")).strip()
        if aid not in frames:
            raise TrialError(f"{line}行目：この実験の提示対象の回答ではない（{aid}）")
        if aid in seen:
            raise TrialError(f"{line}行目：answer_id が重複している（{aid}）")
        seen.add(aid)
        values = parse_decision(
            row,
            original=original(frames[aid]),
            current=current.get(aid),
            line=line,
            max_chars=2000,
        )
        if values is not None:
            records.append(
                {
                    "id": random_id("apr"),
                    "experiment_id": experiment_id,
                    "answer_id": aid,
                    "created_at": db.now(),
                    **values,
                }
            )
    with db.transaction(conn):
        db.insert_many(conn, "answer_presentation", records)
    return len(records)


def require_review(conn: sqlite3.Connection, experiment_id: str) -> None:
    pending = (
        candidates(conn, experiment_id).keys() - latest(conn, experiment_id).keys()
    )
    if pending:
        raise TrialError(
            f"本人評価に示す回答の個人情報の確認が{len(pending)}件終わっていない．study survey review-table／review-import で確認する"
        )


def counts(conn: sqlite3.Connection, experiment_id: str) -> dict[str, int]:
    reviews = latest(conn, experiment_id)
    values = {key: 0 for key in ("as_is", "redact", "withhold", "unchecked")}
    for aid in candidates(conn, experiment_id):
        values[reviews[aid]["decision"] if aid in reviews else "unchecked"] += 1
    return values
