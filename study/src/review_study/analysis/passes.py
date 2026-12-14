"""筆者1人が同じ判定を2回行い，食い違いを決め直す手順の共通部分（D90，D92(2)）.

判定者は筆者1人である．同じ判定表を2回（pass = 1，2）記入する．2回目の判定表は1回目の判定を出さず，
並びを回ごとに異なる種で無作為にする．両方の回で判定した対象について，一致率と Cohen のκ係数
（評定者内の一致）を求める．2回の判定が異なった対象は定義と照らして決め直し（pass = final），その値を
確定とする．分析に使う値は，2回の判定が一致した値か，決め直した値である．

質問と知りたい情報の対応づけ（scoring），回答の採点（scoring），投稿済みのレビューの集計の判定（owner）が
この手順を使う．訂正は行の追加で表し，同じ回・対象の最後の行を使う．
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Callable, Hashable, Iterable
from typing import Any

from review_study.core.ids import checksum

PASSES = ("1", "2", "final")
"""判定の回．1 と 2 は同じ判定表の1回目と2回目（2回目は1回目を伏せ，順序を改める），final は決め直し."""

STATUS_JA = {
    "agreed": "確定（1回目と2回目が一致）",
    "resolved": "確定（食い違いを決め直した）",
    "disagree": "未確定：食い違いの決め直し待ち",
    "pass2_missing": "未確定：2回目の判定待ち",
    "pass1_missing": "未確定：1回目の判定待ち",
}

Latest = dict[str, dict[Hashable, Any]]


def rng(namespace: str, scope_id: str, pass_: str) -> random.Random:
    """判定表の並びの乱数．回ごとに種を変え，同じ回は何度書き出しても同じ並びにする."""
    return random.Random(int(checksum(f"{namespace}:{scope_id}:{pass_}")[:12], 16))


def empty() -> Latest:
    return {p: {} for p in PASSES}


def status(latest: Latest, key: Hashable) -> tuple[str, Any | None]:
    """対象の判定の状態（STATUS_JA のキー）と確定した値（未確定なら None）."""
    if key not in latest["1"]:
        return "pass1_missing", None
    if key not in latest["2"]:
        return "pass2_missing", None
    first, second = latest["1"][key], latest["2"][key]
    if first == second:
        return "agreed", first
    if key in latest["final"]:
        return "resolved", latest["final"][key]
    return "disagree", None


def check(latest: Latest, key: Hashable, pass_: str) -> str:
    """その回の判定を取り込めるか．取り込めなければ理由の文（取り込めれば空）."""
    if pass_ not in PASSES:
        return f"判定の回は {', '.join(PASSES)} のいずれか"
    if pass_ == "2" and key not in latest["1"]:
        return "1回目の判定がない対象である"
    if pass_ == "final" and status(latest, key)[0] not in ("disagree", "resolved"):
        return "決め直すのは1回目と2回目の判定が異なった対象だけである"
    return ""


def agreement(
    latest: Latest, keys: Iterable[Hashable], *, label: Callable[[Any], str] = str
) -> dict[str, Any]:
    """1回目と2回目の一致（一致率とκ係数）と，決め直しの進み具合.

    一致率とκ係数は，両方の回で判定した対象で求める．label は判定の値をκ係数のカテゴリに変える．
    ready は，すべての対象の判定が確定した（2回が一致したか，決め直した）か．対象がなければ真.
    """
    from review_study.analysis.stats import cohen_kappa

    keys = list(keys)
    counts = Counter(status(latest, k)[0] for k in keys)
    both = [k for k in keys if k in latest["1"] and k in latest["2"]]
    a = [label(latest["1"][k]) for k in both]
    b = [label(latest["2"][k]) for k in both]
    kappa = cohen_kappa(a, b, labels=tuple(sorted(set(a) | set(b)))) if both else None
    agree = sum(x == y for x, y in zip(a, b, strict=True))
    return {
        "units": len(keys),
        "pass1": sum(k in latest["1"] for k in keys),
        "pass2": sum(k in latest["2"] for k in keys),
        "pairs": len(both),
        "agree": agree,
        "percent": round(agree / len(both), 4) if both else None,
        "kappa": round(kappa, 4) if kappa is not None else None,
        "disagree": counts["disagree"] + counts["resolved"],
        "resolved": counts["resolved"],
        "unresolved": counts["disagree"],
        "pass1_missing": counts["pass1_missing"],
        "pass2_missing": counts["pass2_missing"],
        "agreed": counts["agreed"],
        "ready": counts["agreed"] + counts["resolved"] == len(keys),
    }
