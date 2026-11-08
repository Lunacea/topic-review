"""分析に使う統計の計算（研究1のA4，研究2のG1．S10.8）.

scipy や statsmodels に頼らず，numpy と標準の math だけで計算する．

- Wilson の95%区間（割合）
- t 分布の分布関数（正則化不完全ベータ関数による）と両側の p 値，分位点
- 最小二乗法（係数，標準誤差，残差の自由度）
- 二元のクラスタ・ブートストラップ（二つの単位，例えば使用経験者と記述箇所，購入検討者と使用経験者を，
  それぞれ独立に復元抽出する．観測ごとの重みは二つの単位の抽出回数の積．Owen（2007）の pigeonhole
  bootstrap と同じ考え方）．区間はパーセンタイル法で求め，乱数の種は固定する．
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

Z95 = 1.959963984540054
"""標準正規分布の97.5%点."""

BOOTSTRAP_REPLICATES = 2000
BOOTSTRAP_SEED = 20261108
"""ブートストラップの反復回数と乱数の種．結果を見る前に固定する（S10.8）."""


# --- 割合 --------------------------------------------------------------------------


def wilson(k: int, n: int, z: float = Z95) -> tuple[float | None, float | None]:
    """k / n の Wilson の区間．n = 0 なら (None, None)."""
    if n <= 0:
        return None, None
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    low = 0.0 if k == 0 else max(0.0, center - half)
    high = 1.0 if k == n else min(1.0, center + half)
    return low, high


def share(k: int, n: int) -> dict[str, Any]:
    """件数・分母・割合・Wilson の区間."""
    low, high = wilson(k, n)
    return {"k": k, "n": n, "share": (k / n) if n else None, "low": low, "high": high}


# --- t 分布 ------------------------------------------------------------------------


def _betacf(a: float, b: float, x: float, iterations: int = 500, eps: float = 1e-15) -> float:
    """不完全ベータ関数の連分数（修正 Lentz 法）."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = tiny if abs(d) < tiny else d
    d = 1.0 / d
    h = d
    for m in range(1, iterations + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = tiny if abs(d) < tiny else d
        c = 1.0 + aa / c
        c = tiny if abs(c) < tiny else c
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = tiny if abs(d) < tiny else d
        c = 1.0 + aa / c
        c = tiny if abs(c) < tiny else c
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """正則化不完全ベータ関数 I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    log_front = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    front = math.exp(log_front)
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def t_cdf(t: float, df: float) -> float:
    """自由度 df の t 分布の分布関数 P(T ≤ t)."""
    if df <= 0:
        raise ValueError("自由度は正の値")
    tail = 0.5 * betainc(df / 2.0, 0.5, df / (df + t * t))  # P(T > |t|)
    return 1.0 - tail if t > 0 else tail


def t_two_sided_p(t: float, df: float) -> float:
    """両側の p 値 P(|T| ≥ |t|)."""
    return betainc(df / 2.0, 0.5, df / (df + t * t))


def t_ppf(q: float, df: float) -> float:
    """t 分布の分位点（二分法）."""
    if not 0.0 < q < 1.0:
        raise ValueError("q は 0 と 1 の間")
    if q < 0.5:
        return -t_ppf(1.0 - q, df)
    lo, hi = 0.0, 1.0
    while t_cdf(hi, df) < q:
        hi *= 2.0
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if t_cdf(mid, df) < q:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


# --- 最小二乗法 --------------------------------------------------------------------


def ols(y: Sequence[float], columns: dict[str, Sequence[float]]) -> dict[str, Any]:
    """切片と columns の列による最小二乗法.

    切片や先に加えた列と一次従属になる列（値が一定の列など）は除き，除いた列の名前を dropped に示す．
    戻り値は係数（coef），標準誤差（se），残差の自由度（df）．自由度が0なら標準誤差は None．
    """
    yv = np.asarray(y, dtype=float)
    n = len(yv)
    names, X = ["intercept"], [np.ones(n)]
    dropped = []
    for name, values in columns.items():
        candidate = np.column_stack([*X, np.asarray(values, dtype=float)])
        if n and np.linalg.matrix_rank(candidate) > len(X):
            names.append(name)
            X.append(np.asarray(values, dtype=float))
        else:
            dropped.append(name)
    design = np.column_stack(X) if n else np.zeros((0, len(X)))
    p = design.shape[1]
    if n < p or n == 0:
        return {"coef": {}, "se": {}, "df": max(0, n - p), "n": n, "used": names, "dropped": dropped}
    coef, *_ = np.linalg.lstsq(design, yv, rcond=None)
    df = n - p
    se: dict[str, float | None] = dict.fromkeys(names)
    if df > 0:
        resid = yv - design @ coef
        sigma2 = float(resid @ resid) / df
        cov = sigma2 * np.linalg.inv(design.T @ design)
        se = {k: float(math.sqrt(max(cov[i, i], 0.0))) for i, k in enumerate(names)}
    return {"coef": {k: float(coef[i]) for i, k in enumerate(names)}, "se": se, "df": df, "n": n,
            "used": names, "dropped": dropped}


def t_test(estimate: float, se: float | None, df: int, level: float = 0.95) -> dict[str, Any]:
    """推定値が0かどうかの両側の t 検定と区間."""
    if se is None or df <= 0:
        return {"estimate": estimate, "se": se, "df": df, "t": None, "p": None, "low": None, "high": None}
    if se == 0:
        t = math.copysign(math.inf, estimate) if estimate else 0.0
        p = 0.0 if estimate else 1.0
        return {"estimate": estimate, "se": se, "df": df, "t": t, "p": p, "low": estimate, "high": estimate}
    t = estimate / se
    crit = t_ppf(0.5 + level / 2.0, df)
    return {"estimate": estimate, "se": se, "df": df, "t": t, "p": t_two_sided_p(t, df),
            "low": estimate - crit * se, "high": estimate + crit * se}


# --- 記述統計 ----------------------------------------------------------------------


def five_numbers(values: Sequence[float]) -> dict[str, Any]:
    """件数，最小，第1四分位，中央値，第3四分位，最大，平均（四分位は numpy の既定の線形補間）."""
    v = np.asarray([x for x in values if x is not None], dtype=float)
    if not len(v):
        return {"n": 0, "min": None, "q1": None, "median": None, "q3": None, "max": None, "mean": None}
    q = np.quantile(v, [0.0, 0.25, 0.5, 0.75, 1.0])
    return {"n": int(len(v)), "min": float(q[0]), "q1": float(q[1]), "median": float(q[2]), "q3": float(q[3]),
            "max": float(q[4]), "mean": float(v.mean())}


# --- 二元のクラスタ・ブートストラップ ------------------------------------------------


def two_way_bootstrap(
    statistic: Callable[[np.ndarray, np.ndarray], np.ndarray],
    a_index: Sequence[int],
    b_index: Sequence[int],
    *,
    replicates: int = BOOTSTRAP_REPLICATES,
    seed: int = BOOTSTRAP_SEED,
    level: float = 0.95,
) -> dict[str, Any]:
    """二つの単位（a と b）を独立に復元抽出するブートストラップのパーセンタイル区間.

    a_index，b_index は観測ごとの単位の番号（0から）．b_index が負の観測は b の単位を持たない（例えば回答が
    なかった知りたい情報）とし，b の抽出では重み1とする．各反復で，a の単位を a の数だけ，b の単位を b の数だけ
    復元抽出し，観測ごとに a の抽出回数と b の抽出回数を求める．statistic はその二つの行列（反復 × 観測）を
    受け取り，反復ごとの値を返す（観測の重みは通常，二つの積）．値が定まらない反復（分母が0など，nan）は除き，
    その数を invalid に示す.
    """
    a = np.asarray(a_index, dtype=int)
    b = np.asarray(b_index, dtype=int)
    n_a = int(a.max()) + 1 if len(a) else 0
    n_b = int(b.max()) + 1 if len(b) and b.max() >= 0 else 0
    rng = np.random.default_rng(seed)
    wa = rng.multinomial(n_a, np.full(n_a, 1.0 / n_a), size=replicates) if n_a else np.zeros((replicates, 0))
    wb = rng.multinomial(n_b, np.full(n_b, 1.0 / n_b), size=replicates) if n_b else np.zeros((replicates, 0))
    wb = np.column_stack([wb, np.ones(replicates)])  # 単位を持たない観測（b_index < 0）は最後の列（重み1）
    wa_obs = wa[:, a].astype(float) if len(a) else np.zeros((replicates, 0))
    wb_obs = wb[:, np.where(b >= 0, b, n_b)].astype(float) if len(b) else np.zeros((replicates, 0))
    values = np.asarray(statistic(wa_obs, wb_obs), dtype=float)
    ok = values[np.isfinite(values)]
    alpha = (1.0 - level) / 2.0
    low, high = (float(x) for x in np.quantile(ok, [alpha, 1.0 - alpha])) if len(ok) else (None, None)
    return {"low": low, "high": high, "replicates": replicates, "seed": seed, "invalid": int(replicates - len(ok)),
            "units_a": n_a, "units_b": n_b}


def ratio_statistic(y: Sequence[float], mask: Sequence[bool] | None = None) -> Callable[[np.ndarray, np.ndarray], np.ndarray]:
    """重みつきの平均（割合）Σwy / Σw．重み w は二つの単位の抽出回数の積．mask で対象の観測を絞る."""
    yv = np.asarray(y, dtype=float)
    m = np.ones(len(yv), dtype=bool) if mask is None else np.asarray(mask, dtype=bool)

    def stat(wa: np.ndarray, wb: np.ndarray) -> np.ndarray:
        ww = (wa * wb)[:, m]
        den = ww.sum(axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            return (ww @ yv[m]) / den

    return stat


def difference_statistic(
    first: Callable[[np.ndarray, np.ndarray], np.ndarray], second: Callable[[np.ndarray, np.ndarray], np.ndarray]
) -> Callable[[np.ndarray, np.ndarray], np.ndarray]:
    """二つの統計量の差（first − second）."""
    return lambda wa, wb: first(wa, wb) - second(wa, wb)


def index_of(keys: Sequence[Any]) -> list[int]:
    """単位の値を0からの番号にする．空（"" か None）は -1（単位なし）."""
    seen: dict[Any, int] = {}
    out = []
    for k in keys:
        if k in ("", None):
            out.append(-1)
            continue
        out.append(seen.setdefault(k, len(seen)))
    return out
