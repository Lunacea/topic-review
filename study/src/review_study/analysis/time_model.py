"""研究2の作成時間．本分析と規模の試算が同じ回帰と検定を使う．

購入検討者ごとの対数時間の差を，提案の方式の商品と順序（±1）で回帰する．
切片と二つの調整項を識別できない場合は，調整項を落として検定せず，判定不能にする．
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from review_study.analysis import stats

ALPHA = 0.05
MODEL = "paired_log_difference_ols"


def effect(
    differences: Sequence[float], product: Sequence[float], order: Sequence[float]
) -> dict[str, Any]:
    fit = stats.ols(differences, {"product": product, "order": order})
    identified = bool(fit["coef"]) and not fit["dropped"]
    if not identified:
        return {
            "buyers": len(differences),
            "model": MODEL,
            "identified": False,
            "estimate": None,
            "se": None,
            "df": fit["df"],
            "t": None,
            "p": None,
            "low": None,
            "high": None,
            "ratio": None,
            "ratio_low": None,
            "ratio_high": None,
            "product_effect": None,
            "order_effect": None,
            "dropped": fit["dropped"],
            "significant_shorter": None,
        }
    test = stats.t_test(fit["coef"]["intercept"], fit["se"]["intercept"], fit["df"])

    def exponent(value):
        return None if value is None else math.exp(value)

    return {
        "buyers": len(differences),
        "model": MODEL,
        "identified": True,
        **test,
        "ratio": exponent(test["estimate"]),
        "ratio_low": exponent(test["low"]),
        "ratio_high": exponent(test["high"]),
        "product_effect": fit["coef"]["product"],
        "order_effect": fit["coef"]["order"],
        "dropped": [],
        "significant_shorter": None
        if test["p"] is None
        else bool(test["p"] < ALPHA and test["estimate"] < 0),
    }
