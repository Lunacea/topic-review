"""使用経験者に示す前の個人の情報の確認（倫理の文書の表1，D70．S10.9）.

研究者は，購入検討者の質問を使用経験者に示す前に，本人や第三者を特定できる情報が含まれていないかを確かめる．
確認は質問と知りたい情報の対応づけの判定表（scoring.mapping_sheet）の二つの任意の欄で行う．

- personal_info：空なら変えない．no（なし）＝そのまま示す，redact（あり）＝個人の情報を削除または一般的な表現に
  置き換えた presentation_text を示す，withhold（示さない）＝使用経験者に示さない（割り当てない）
- presentation_text：redact のときに示す文．質問の対象と必要な条件を変えない

記録しなかった質問はそのまま示す．元の文と提示用の文の両方を question_presentation に追記し，質問ごとに最後の
行を使う．採点と分析には元の文を使い，回答枠の行（scoring.frame_rows）には，質問を示した時点で有効だった
示し方（presentation）を残す．
"""

from __future__ import annotations

import sqlite3
from typing import Any

from . import db
from .ids import random_id
from .trial import TrialError

DECISIONS = {"as_is": "そのまま示す", "redact": "個人の情報を置き換えた文を示す", "withhold": "示さない"}
INPUT = {
    "no": "as_is", "なし": "as_is", "as_is": "as_is",
    "yes": "redact", "あり": "redact", "redact": "redact", "置き換え": "redact",
    "withhold": "withhold", "示さない": "withhold", "提示しない": "withhold",
}
SHEET_VALUE = {"as_is": "no", "redact": "redact", "withhold": "withhold"}
COLUMNS = ("personal_info", "presentation_text")
TEXT_MAX = 400


def latest(conn: sqlite3.Connection, experiment_id: str) -> dict[str, sqlite3.Row]:
    """質問 → 最後の記録."""
    out: dict[str, sqlite3.Row] = {}
    for r in conn.execute(
        "SELECT * FROM question_presentation WHERE experiment_id = ? ORDER BY rowid", (experiment_id,)
    ):
        out[r["question_id"]] = r
    return out


def at(conn: sqlite3.Connection, experiment_id: str, question_id: str, when: str | None) -> sqlite3.Row | None:
    """その時刻に有効だった記録（when が空なら最後の記録）."""
    rows = list(conn.execute(
        "SELECT * FROM question_presentation WHERE experiment_id = ? AND question_id = ? ORDER BY rowid",
        (experiment_id, question_id),
    ))
    if when:
        rows = [r for r in rows if r["created_at"] <= when]
    return rows[-1] if rows else None


def sheet_values(current: sqlite3.Row | None) -> dict[str, str]:
    """判定表に書き出す現在の値（記録がなければ空）."""
    if current is None:
        return {"personal_info": "", "presentation_text": ""}
    return {"personal_info": SHEET_VALUE[current["decision"]], "presentation_text": current["presentation_text"]}


def parse(
    row: dict[str, Any], *, experiment_id: str, question_id: str, original: str, current: sqlite3.Row | None, line: int
) -> dict[str, Any] | None:
    """判定表の行から追記する記録を作る．欄が空か，現在の記録と同じなら None."""
    raw = str(row.get("personal_info", "") or "").strip()
    if not raw:
        return None
    decision = INPUT.get(raw.lower(), INPUT.get(raw))
    if decision is None:
        raise TrialError(f"{line}行目：personal_info は no（そのまま示す），redact（置き換えた文を示す），withhold（示さない）のいずれか（{raw}）")
    text = str(row.get("presentation_text", "") or "").strip() if decision == "redact" else ""
    if decision == "redact":
        if not text:
            raise TrialError(f"{line}行目：redact のときは presentation_text に示す文を書く")
        if text == original.strip():
            raise TrialError(f"{line}行目：presentation_text が元の文と同じである（置き換えないなら no）")
        if len(text) > TEXT_MAX:
            raise TrialError(f"{line}行目：presentation_text は{TEXT_MAX}字までにする")
    if current is not None and (current["decision"], current["presentation_text"]) == (decision, text):
        return None
    return {
        "id": random_id("qpr"),
        "experiment_id": experiment_id,
        "question_id": question_id,
        "decision": decision,
        "original_text": original,
        "presentation_text": text,
        "created_at": db.now(),
    }


def shown_text(conn: sqlite3.Connection, experiment_id: str, question_id: str, text: str) -> tuple[str, str]:
    """使用経験者に示す文と示し方（as_is，redact，withhold）."""
    current = at(conn, experiment_id, question_id, None)
    if current is None:
        return text, "as_is"
    if current["decision"] == "redact":
        return current["presentation_text"], "redact"
    return text, current["decision"]
