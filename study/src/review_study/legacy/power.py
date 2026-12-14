"""以前の参加者間・三方式の試算．過去の記録の再現に限って使う．"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from review_study.analysis.stats import t_upper
from review_study.studies.study2.power import _logit

ALPHA = 0.025


@dataclass(frozen=True)
class Scenario:
    """シミュレーションの仮定."""

    name: str = "基準"
    insufficient: int = 2
    """一人の前半の課題にある，書かれているが足りない指定要求の数（デモの課題では2）."""
    unwritten: int = 2
    """書かれていない指定要求の数（デモの課題では2）."""
    p_free: float = 0.55
    """自由記述で，指定要求が依頼と回答で満たされる確率."""
    p_role: float = 0.55
    """提案で，指定要求が満たされる確率．p_free と同じなら，非劣性の真の差は0."""
    p_generic: float = 0.30
    """汎用の反応で，書かれているが足りない要求が満たされる確率."""
    sd_buyer: float = 0.8
    sd_need: float = 0.5
    sd_owner: float = 0.5
    time_ratio: float = 0.75
    """提案の課題時間の，自由記述に対する比（幾何平均）."""
    sd_log_time: float = 0.35
    answers_per_owner: int = 12
    paired: bool = False
    """提案と自由記述を同じ購入検討者が使うか（参加者内）."""
    sd_log_time_buyer: float = 0.25
    """課題時間の対数のうち，購入検討者による部分の標準偏差（参加者内のときに使う）."""


@dataclass(frozen=True)
class Result:
    scenario: str
    n_per_arm: int
    delta: float
    power_h2: float
    power_h3: float
    power_h4: float
    power_h3_and_h4: float
    procedure: str
    buyers: int
    owners: int
    needs_per_arm: int
    rate_role: float
    rate_free: float
    rate_generic: float
    assumptions: dict[str, Any] = field(default_factory=dict)


SCENARIOS = (
    Scenario(),
    Scenario(
        name="要求を増やす（足りない3・書かれていない3）", insufficient=3, unwritten=3
    ),
    Scenario(name="提案が5ポイント低い", p_role=0.50),
    Scenario(name="提案と自由記述を参加者内で比べる", paired=True),
)

PROCEDURES = ("holm", "sequence")


def welch_upper(x: np.ndarray, y: np.ndarray, shift: float = 0.0) -> np.ndarray:
    """帰無仮説「mean(x) − mean(y) ≤ −shift」に対する片側 p 値．行ごとに一つの実験."""
    nx, ny = x.shape[1], y.shape[1]
    vx, vy = x.var(axis=1, ddof=1) / nx, y.var(axis=1, ddof=1) / ny
    se = np.sqrt(vx + vy)
    se = np.where(se == 0, 1e-12, se)
    t = (x.mean(axis=1) - y.mean(axis=1) + shift) / se
    df = (vx + vy) ** 2 / (vx**2 / (nx - 1) + vy**2 / (ny - 1) + 1e-300)
    return t_upper(t, df)


def paired_upper(d: np.ndarray, shift: float = 0.0) -> np.ndarray:
    """帰無仮説「mean(d) ≤ −shift」に対する片側 p 値（対応のある t 検定）．行ごとに一つの実験."""
    n = d.shape[1]
    se = d.std(axis=1, ddof=1) / math.sqrt(n)
    se = np.where(se == 0, 1e-12, se)
    return t_upper((d.mean(axis=1) + shift) / se, np.full(d.shape[0], n - 1.0))


def holm(p: np.ndarray, alpha: float = ALPHA) -> np.ndarray:
    """Holm 法で調整した判定．p は（実験，仮説）の形．棄却なら True."""
    order = np.argsort(p, axis=1)
    k = p.shape[1]
    sorted_p = np.take_along_axis(p, order, axis=1)
    thresholds = alpha / (k - np.arange(k))
    passed = np.cumprod(sorted_p <= thresholds, axis=1).astype(bool)
    out = np.zeros_like(passed)
    np.put_along_axis(out, order, passed, axis=1)
    return out


def _fulfilled(
    rng: np.random.Generator,
    reps: int,
    n: int,
    base: list[float],
    need_effect: np.ndarray,
    sc: Scenario,
    owners: int,
    buyer: np.ndarray | None = None,
) -> np.ndarray:
    """（実験，購入検討者，指定要求）の充足を生成する."""
    if buyer is None:
        buyer = rng.normal(0, sc.sd_buyer, (reps, n, 1))
    owner_effect = rng.normal(0, sc.sd_owner, (reps, owners))
    who = rng.integers(0, owners, (reps, n, len(base)))
    w = np.take_along_axis(owner_effect[:, None, :].repeat(n, axis=1), who, axis=2)
    eta = (
        np.array([_logit(p) for p in base])[None, None, :]
        + need_effect[:, None, :]
        + buyer
        + w
    )
    return rng.random((reps, n, len(base))) < 1 / (1 + np.exp(-eta))


def simulate(
    sc: Scenario,
    n: int,
    delta: float,
    *,
    procedure: str = "holm",
    reps: int = 2000,
    seed: int = 7,
) -> Result:
    if procedure not in PROCEDURES:
        raise ValueError(f"procedure は {', '.join(PROCEDURES)} のいずれか")
    rng = np.random.default_rng(seed)
    k_ins, k_unw = sc.insufficient, sc.unwritten
    k = k_ins + k_unw
    needs_total = 3 * n * k
    owners = max(2, math.ceil(needs_total / sc.answers_per_owner))
    need_effect = rng.normal(0, sc.sd_need, (reps, k))
    if sc.paired:
        buyer = rng.normal(0, sc.sd_buyer, (reps, n, 1))
        other_product = rng.normal(0, sc.sd_need, (reps, k))
        role = _fulfilled(rng, reps, n, [sc.p_role] * k, need_effect, sc, owners, buyer)
        free = _fulfilled(
            rng, reps, n, [sc.p_free] * k, other_product, sc, owners, buyer
        )
        p_h3 = paired_upper(role.mean(axis=2) - free.mean(axis=2), shift=delta)
        own = rng.normal(0, sc.sd_log_time_buyer, (reps, n))
        rest = math.sqrt(max(sc.sd_log_time**2 - sc.sd_log_time_buyer**2, 1e-6))
        log_free = own + rng.normal(0, rest, (reps, n))
        log_role = own + rng.normal(math.log(sc.time_ratio), rest, (reps, n))
        p_h4 = paired_upper(log_free - log_role)
        buyers = 2 * n
    else:
        role = _fulfilled(rng, reps, n, [sc.p_role] * k, need_effect, sc, owners)
        free = _fulfilled(rng, reps, n, [sc.p_free] * k, need_effect, sc, owners)
        p_h3 = welch_upper(role.mean(axis=2), free.mean(axis=2), shift=delta)
        log_free = rng.normal(0, sc.sd_log_time, (reps, n))
        log_role = rng.normal(math.log(sc.time_ratio), sc.sd_log_time, (reps, n))
        p_h4 = welch_upper(log_free, log_role)
        buyers = 3 * n
    generic = _fulfilled(
        rng, reps, n, [sc.p_generic] * k_ins, need_effect[:, :k_ins], sc, owners
    )
    p_h2 = welch_upper(role[:, :, :k_ins].mean(axis=2), generic.mean(axis=2))
    if procedure == "holm":
        rejected = holm(np.stack([p_h2, p_h3, p_h4], axis=1))
    else:
        main = (p_h3 <= ALPHA) & (p_h4 <= ALPHA)
        rejected = np.stack(
            [main & (p_h2 <= ALPHA), p_h3 <= ALPHA, p_h4 <= ALPHA], axis=1
        )
    return Result(
        scenario=sc.name,
        n_per_arm=n,
        delta=delta,
        power_h2=round(float(rejected[:, 0].mean()), 3),
        power_h3=round(float(rejected[:, 1].mean()), 3),
        power_h4=round(float(rejected[:, 2].mean()), 3),
        power_h3_and_h4=round(float((rejected[:, 1] & rejected[:, 2]).mean()), 3),
        procedure=procedure,
        buyers=buyers,
        owners=owners,
        needs_per_arm=n * k,
        rate_role=round(float(role.mean()), 3),
        rate_free=round(float(free.mean()), 3),
        rate_generic=round(float(generic.mean()), 3),
        assumptions={k_: v for k_, v in asdict(sc).items() if k_ != "name"},
    )


def grid(
    ns: list[int],
    deltas: list[float],
    *,
    scenarios: tuple[Scenario, ...] = SCENARIOS,
    procedures: tuple[str, ...] = PROCEDURES,
    reps: int = 2000,
    seed: int = 7,
) -> list[Result]:
    return [
        simulate(sc, n, d, procedure=pr, reps=reps, seed=seed)
        for sc in scenarios
        for pr in procedures
        for d in deltas
        for n in ns
    ]
