"""提示文の確認に共通する入力の検証．"""

from __future__ import annotations

from typing import Any

from review_study.core.errors import TrialError

INPUT = {
    "no": "as_is",
    "なし": "as_is",
    "as_is": "as_is",
    "yes": "redact",
    "あり": "redact",
    "redact": "redact",
    "置き換え": "redact",
    "withhold": "withhold",
    "示さない": "withhold",
    "提示しない": "withhold",
}


def parse_decision(
    row, *, original: str, current, line: int, max_chars: int
) -> dict[str, Any] | None:
    raw = str(row.get("personal_info", "") or "").strip()
    if not raw:
        return None
    decision = INPUT.get(raw.lower(), INPUT.get(raw))
    if decision is None:
        raise TrialError(
            f"{line}行目：personal_info は no（そのまま示す），redact（置き換えた文を示す），withhold（示さない）のいずれか（{raw}）"
        )
    text = (
        str(row.get("presentation_text", "") or "").strip()
        if decision == "redact"
        else ""
    )
    if decision == "redact":
        if not text:
            raise TrialError(
                f"{line}行目：redact のときは presentation_text に示す文を書く"
            )
        if text == original.strip():
            raise TrialError(
                f"{line}行目：presentation_text が元の文と同じである（置き換えないなら no）"
            )
        if len(text) > max_chars:
            raise TrialError(f"{line}行目：presentation_text は{max_chars}字までにする")
    if current is not None and (current["decision"], current["presentation_text"]) == (
        decision,
        text,
    ):
        return None
    return {"decision": decision, "original_text": original, "presentation_text": text}
