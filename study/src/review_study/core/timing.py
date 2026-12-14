"""記録の時刻から経過時間を求める．"""

from __future__ import annotations

from datetime import datetime


def _seconds(start: str | None, end: str | None) -> float | None:
    if not start or not end:
        return None
    return round(
        (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds(), 1
    )
