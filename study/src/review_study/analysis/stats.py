"""分析に使う統計の計算（研究1のA4，研究2のG1．S10.8）.

t分布にはSciPyを使い，回帰とクラスタの分散はNumPyで計算する．

- Wilson の95%区間（割合）
- t 分布の分布関数（SciPyによる）と両側の p 値，分位点
- 最小二乗法（係数，標準誤差，残差の自由度）
- クラスタに頑健な分散（一元と二元）．二元は Cameron, Gelbach and Miller（2011）の式
  V = V_A + V_B − V_{A∩B} で，購入検討者と使用経験者，使用経験者と記述箇所のように二つの単位が交差する
  観測の推定量の分散を求める（`cluster_robust_ols`）．研究1の全体の割合と，研究2の二つの差（必要な情報が
  得られた割合，知りたい情報1件あたりの回答時間）の主な区間に使う．
- 二元のクラスタ・ブートストラップ（二つの単位を，それぞれ独立に復元抽出する．観測ごとの重みは二つの単位の
  抽出回数の積．Owen（2007）の pigeonhole bootstrap と同じ考え方）．区間はパーセンタイル法で求め，乱数の種は
  固定する．小さなクラスタでは残差の分散を単位ごとに重ねて数えるため分散を大きく見積もる．主な分析では使わず，
  補助分析（regeneration．対象だけを復元抽出する一元）と，クラスタに頑健な分散との比較に残す．
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from functools import lru_cache
from typing import Any

import numpy as np
from scipy.stats import t as student_t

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


# --- t 分布（SciPyの検証済みの実装を共有する） -------------------------------


def t_cdf(t: float, df: float) -> float:
    if df <= 0:
        raise ValueError("自由度は正の値")
    return float(student_t.cdf(t, df))


def t_two_sided_p(t: float, df: float) -> float:
    return float(2 * student_t.sf(abs(t), df))


@lru_cache(maxsize=256)
def t_ppf(q: float, df: float) -> float:
    if not 0 < q < 1 or df <= 0:
        raise ValueError("q は 0 と 1 の間，自由度は正の値")
    return float(student_t.ppf(q, df))


def t_upper(t: np.ndarray, df: np.ndarray) -> np.ndarray:
    return np.asarray(student_t.sf(t, df), dtype=float)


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
        return {
            "coef": {},
            "se": {},
            "df": max(0, n - p),
            "n": n,
            "used": names,
            "dropped": dropped,
        }
    coef, *_ = np.linalg.lstsq(design, yv, rcond=None)
    df = n - p
    se: dict[str, float | None] = dict.fromkeys(names)
    if df > 0:
        resid = yv - design @ coef
        sigma2 = float(resid @ resid) / df
        cov = sigma2 * np.linalg.inv(design.T @ design)
        se = {k: float(math.sqrt(max(cov[i, i], 0.0))) for i, k in enumerate(names)}
    return {
        "coef": {k: float(coef[i]) for i, k in enumerate(names)},
        "se": se,
        "df": df,
        "n": n,
        "used": names,
        "dropped": dropped,
    }


def t_test(
    estimate: float, se: float | None, df: int, level: float = 0.95
) -> dict[str, Any]:
    """推定値が0かどうかの両側の t 検定と区間."""
    if se is None or df <= 0:
        return {
            "estimate": estimate,
            "se": se,
            "df": df,
            "t": None,
            "p": None,
            "low": None,
            "high": None,
        }
    if se == 0:
        t = math.copysign(math.inf, estimate) if estimate else 0.0
        p = 0.0 if estimate else 1.0
        return {
            "estimate": estimate,
            "se": se,
            "df": df,
            "t": t,
            "p": p,
            "low": estimate,
            "high": estimate,
        }
    t = estimate / se
    crit = t_ppf(0.5 + level / 2.0, df)
    return {
        "estimate": estimate,
        "se": se,
        "df": df,
        "t": t,
        "p": t_two_sided_p(t, df),
        "low": estimate - crit * se,
        "high": estimate + crit * se,
    }


# --- 記述統計 ----------------------------------------------------------------------


def five_numbers(values: Sequence[float]) -> dict[str, Any]:
    """件数，最小，第1四分位，中央値，第3四分位，最大，平均（四分位は numpy の既定の線形補間）."""
    v = np.asarray([x for x in values if x is not None], dtype=float)
    if not len(v):
        return {
            "n": 0,
            "min": None,
            "q1": None,
            "median": None,
            "q3": None,
            "max": None,
            "mean": None,
        }
    q = np.quantile(v, [0.0, 0.25, 0.5, 0.75, 1.0])
    return {
        "n": int(len(v)),
        "min": float(q[0]),
        "q1": float(q[1]),
        "median": float(q[2]),
        "q3": float(q[3]),
        "max": float(q[4]),
        "mean": float(v.mean()),
    }


# --- クラスタに頑健な分散（一元と二元） ---------------------------------------------------

CLUSTER_CORRECTION = "G/(G−1)・(N−1)/(N−K)"
"""小標本の補正（Stata の CR1 と同じ）．クラスタの次元ごとに，その次元のクラスタの数 G で掛ける.

N は観測の数，K は係数の数．クラスタがすべて一つの観測なら G = N で N/(N−K) になり，HC1 と一致する．
"""


def cluster_codes(labels: Sequence[Any]) -> tuple[np.ndarray, int]:
    """単位の値を0からの番号にする．空（"" か None）の観測は，それぞれ一つだけのクラスタ（他の観測と共有しない）にする.

    戻り値は番号と，値を持つクラスタの数（一つだけのクラスタを数えない）．
    """
    seen: dict[Any, int] = {}
    codes = []
    for k in labels:
        if k not in ("", None):
            codes.append(seen.setdefault(k, len(seen)))
        else:
            codes.append(-1)
    labeled = len(seen)
    out = np.asarray(codes, dtype=int)
    missing = np.where(out < 0)[0]
    out[missing] = labeled + np.arange(len(missing))
    return out, labeled


def correction_factor(
    groups: int | np.ndarray, n: int | np.ndarray, k: int
) -> float | np.ndarray:
    """小標本の補正 G/(G−1)・(N−1)/(N−K)（CLUSTER_CORRECTION）．G < 2 では定まらないので nan."""
    g = np.asarray(groups, dtype=float)
    nn = np.asarray(n, dtype=float)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = np.where(g >= 2, g / (g - 1.0), np.nan) * (nn - 1.0) / (nn - k)
    return float(out) if out.ndim == 0 else out


def cgm_combine(v_a: Any, v_b: Any, v_ab: Any) -> tuple[Any, Any]:
    """二元の分散 V = V_A + V_B − V_{A∩B}（スカラーか配列）．負になれば max(V_A, V_B) で置き換える.

    戻り値は分散と，置き換えたか（fallback）．三つが0に近いときの丸めの誤差は置き換えとしない．
    """
    a, b, ab = (np.asarray(x, dtype=float) for x in (v_a, v_b, v_ab))
    v = a + b - ab
    tol = 1e-12 * (np.abs(a) + np.abs(b) + np.abs(ab))
    fallback = v < -tol
    v = np.where(fallback, np.maximum(a, b), np.maximum(v, 0.0))
    if v.ndim == 0:
        return float(v), bool(fallback)
    return v, fallback


def _meat(scores: np.ndarray, codes: np.ndarray) -> np.ndarray:
    """Σ_g s_g s_g'．s_g はクラスタ g の観測の推定関数（重み × 説明変数 × 残差）の和."""
    sums = np.zeros((int(codes.max()) + 1 if len(codes) else 0, scores.shape[1]))
    np.add.at(sums, codes, scores)
    return sums.T @ sums


def cluster_robust_ols(
    y: Sequence[float],
    columns: dict[str, Sequence[float]],
    clusters: dict[str, Sequence[Any]],
    *,
    target: str = "intercept",
    weights: Sequence[float] | None = None,
    level: float = 0.95,
) -> dict[str, Any]:
    """切片と columns の列による（重みつき）最小二乗法の係数 target と，クラスタに頑健な分散による区間.

    分散はサンドイッチ型 B M B（B = (X'WX)^{-1}，M = Σ_g s_g s_g'，s_g = Σ_{i∈g} w_i x_i e_i）で，
    クラスタの次元ごとに小標本の補正 G/(G−1)・(N−1)/(N−K) を掛ける（CLUSTER_CORRECTION）．
    clusters が一つなら一元（method = "cluster"）．二つなら Cameron, Gelbach and Miller（2011）の二元
    （method = "cgm"）で，V = V_A + V_B − V_{A∩B}（A∩B は二つの単位の組）．target の分散が負になれば
    max(V_A, V_B) で置き換え，fallback を True にする．クラスタの値が空の観測は，その次元で一つだけのクラスタとする
    （その観測はその次元で他の観測と相関しない）．二元で実在するクラスタが1つしかない次元は，区間を判定不能とし，dropped_dimensions に示す．
    一元ではクラスタが2未満の次元を除く．

    区間は estimate ± t(自由度 df, (1 + level)/2)・se．df は，次元ごとの値を持つクラスタの数（2未満なら一つだけの
    クラスタも含めた数）の最小 − 1．二元では min(G_A, G_B) − 1．
    """
    yv = np.asarray(y, dtype=float)
    n = len(yv)
    names = ["intercept", *columns]
    X = (
        np.column_stack(
            [np.ones(n), *(np.asarray(v, dtype=float) for v in columns.values())]
        )
        if n
        else np.zeros((0, len(names)))
    )
    w = np.ones(n) if weights is None else np.asarray(weights, dtype=float)
    k = X.shape[1]
    j = names.index(target)
    empty = {
        "estimate": None,
        "se": None,
        "df": None,
        "crit": None,
        "low": None,
        "high": None,
        "half_width": None,
        "method": "cgm" if len(clusters) == 2 else "cluster",
        "fallback": False,
        "psd": None,
        "n": n,
        "groups": {},
        "labeled_groups": {},
        "variance": {},
        "dropped_dimensions": [],
        "correction": CLUSTER_CORRECTION,
    }
    if n <= k:
        return empty
    xtwx = X.T @ (w[:, None] * X)
    if np.linalg.matrix_rank(xtwx) < k:
        return empty
    bread = np.linalg.inv(xtwx)
    coef = bread @ (X.T @ (w * yv))
    scores = (w * (yv - X @ coef))[:, None] * X
    estimate = float(coef[j])

    dims: dict[str, tuple[np.ndarray, int]] = {
        name: cluster_codes(labels) for name, labels in clusters.items()
    }
    groups = {name: int(codes.max()) + 1 for name, (codes, _) in dims.items()}
    labeled = {name: lab for name, (_, lab) in dims.items()}
    dropped = [name for name, g in groups.items() if g < 2]
    kept = [name for name in dims if name not in dropped]
    insufficient = [name for name in dims if groups[name] < 2 or labeled[name] == 1]
    if len(clusters) == 2 and insufficient:
        # 一元に切り替えて二元の反復を調整できたと扱わない．全て空の次元は独立な観測として扱う．
        return empty | {
            "estimate": estimate,
            "groups": groups,
            "labeled_groups": labeled,
            "dropped_dimensions": insufficient,
        }

    def vcov(codes: np.ndarray) -> np.ndarray:
        g = int(codes.max()) + 1
        return correction_factor(g, n, k) * (bread @ _meat(scores, codes) @ bread)

    variance: dict[str, float] = {}
    if not kept:
        return empty | {
            "estimate": estimate,
            "groups": groups,
            "labeled_groups": labeled,
            "dropped_dimensions": dropped,
        }
    if len(kept) == 1:
        V = vcov(dims[kept[0]][0])
        variance[kept[0]] = float(V[j, j])
        v_target, fallback = max(float(V[j, j]), 0.0), False
        method = "cluster"
    else:
        a, b = kept
        codes_a, codes_b = dims[a][0], dims[b][0]
        pair = codes_a.astype(np.int64) * (int(codes_b.max()) + 1) + codes_b
        _, codes_ab = np.unique(pair, return_inverse=True)
        Va, Vb, Vab = vcov(codes_a), vcov(codes_b), vcov(codes_ab.reshape(-1))
        groups[f"{a}∩{b}"] = int(codes_ab.max()) + 1
        V = Va + Vb - Vab
        variance = {
            a: float(Va[j, j]),
            b: float(Vb[j, j]),
            f"{a}∩{b}": float(Vab[j, j]),
        }
        v_target, fallback = cgm_combine(Va[j, j], Vb[j, j], Vab[j, j])
        method = "cgm"
    variance["combined"] = v_target
    eig = np.linalg.eigvalsh((V + V.T) / 2)
    psd = bool(eig.min() >= -1e-12 * max(1.0, float(np.abs(eig).max())))
    df = min((labeled[d] if labeled[d] >= 2 else groups[d]) for d in kept) - 1
    se = math.sqrt(v_target)
    crit = t_ppf(0.5 + level / 2.0, df) if df >= 1 else None
    half = None if crit is None else crit * se
    return {
        "estimate": estimate,
        "se": se,
        "df": df,
        "crit": crit,
        "low": None if half is None else estimate - half,
        "high": None if half is None else estimate + half,
        "half_width": half,
        "method": method,
        "fallback": fallback,
        "psd": psd,
        "n": n,
        "coef": {name: float(coef[i]) for i, name in enumerate(names)},
        "groups": groups,
        "labeled_groups": labeled,
        "variance": variance,
        "dropped_dimensions": dropped,
        "correction": CLUSTER_CORRECTION,
    }


def interval_fields(fit: dict[str, Any]) -> dict[str, Any]:
    """cluster_robust_ols の結果から，分析の結果に加える項目（区間，求め方，置き換えたか，詳細）."""
    return {
        "low": fit["low"],
        "high": fit["high"],
        "half_width": fit["half_width"],
        "method": fit["method"],
        "fallback": fit["fallback"],
        "interval": {
            k: fit[k]
            for k in (
                "se",
                "df",
                "crit",
                "groups",
                "labeled_groups",
                "variance",
                "psd",
                "dropped_dimensions",
                "correction",
            )
        },
    }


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
    wa = (
        rng.multinomial(n_a, np.full(n_a, 1.0 / n_a), size=replicates)
        if n_a
        else np.zeros((replicates, 0))
    )
    wb = (
        rng.multinomial(n_b, np.full(n_b, 1.0 / n_b), size=replicates)
        if n_b
        else np.zeros((replicates, 0))
    )
    wb = np.column_stack(
        [wb, np.ones(replicates)]
    )  # 単位を持たない観測（b_index < 0）は最後の列（重み1）
    wa_obs = wa[:, a].astype(float) if len(a) else np.zeros((replicates, 0))
    wb_obs = (
        wb[:, np.where(b >= 0, b, n_b)].astype(float)
        if len(b)
        else np.zeros((replicates, 0))
    )
    values = np.asarray(statistic(wa_obs, wb_obs), dtype=float)
    ok = values[np.isfinite(values)]
    alpha = (1.0 - level) / 2.0
    low, high = (
        (float(x) for x in np.quantile(ok, [alpha, 1.0 - alpha]))
        if len(ok)
        else (None, None)
    )
    return {
        "low": low,
        "high": high,
        "replicates": replicates,
        "seed": seed,
        "invalid": int(replicates - len(ok)),
        "units_a": n_a,
        "units_b": n_b,
    }


def ratio_statistic(
    y: Sequence[float], mask: Sequence[bool] | None = None
) -> Callable[[np.ndarray, np.ndarray], np.ndarray]:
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
    first: Callable[[np.ndarray, np.ndarray], np.ndarray],
    second: Callable[[np.ndarray, np.ndarray], np.ndarray],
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


# --- 判定の一致 --------------------------------------------------------------------


def cohen_kappa(
    a: list[str], b: list[str], labels: tuple[str, ...] | None = None
) -> float | None:
    if len(a) != len(b) or not a:
        return None
    labels = tuple(sorted(set(a) | set(b))) if labels is None else labels
    n = len(a)
    observed = sum(1 for x, y in zip(a, b, strict=True) if x == y) / n
    expected = sum((a.count(label) / n) * (b.count(label) / n) for label in labels)
    if expected >= 1.0:
        return None
    return (observed - expected) / (1 - expected)
