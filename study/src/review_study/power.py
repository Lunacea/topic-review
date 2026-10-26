"""研究2の本実験の必要人数を，割り付けの構造を再現したシミュレーションで見積もる.

本実験の構造は次のとおりである．

- 購入検討者は三つの方式のどれか一つで記録する（参加者間）．一人の前半の課題に，
  書かれているが足りない要求と書かれていない要求（答えの出ない指定要求）がある
- 指定要求ごとに，依頼が作られ，割り付けた使用経験者一人が答える．依頼が作られなかった
  場合と，回答が要求を満たさなかった場合は未充足とする（分母は指定要求）
- 使用経験者は一人あたり ANSWER_MAX 件まで答える．回答者による違いを変量効果で入れる

充足の確率は，方式と要求の種類ごとの基準の確率に，購入検討者，指定要求，回答者の
変量効果を足したロジットで決める．基準の確率は，変量効果が0の（典型的な）購入検討者・
要求・回答者での値である．全体の充足の割合は変量効果の分だけ0.5に寄るので，結果には
シミュレーションで得た全体の割合（rate_*）も示す．非劣性の許容幅は全体の割合の差に
対して判定する．時間は課題時間の対数を正規分布で生成する．

検定は，計画の混合モデルの代わりに，購入検討者ごとの充足の割合を単位とする Welch の
t 検定で近似する．購入検討者の中の相関を集約で扱うので，混合モデルより検出力は低めに
出る（保守的な見積もり）．多重性の扱いは二つを比べる．

- `holm`      三つの片側 p 値（仮説2の優越，仮説3の非劣性，仮説4の時間）を Holm 法で調整し，
              片側2.5%で判定する
- `sequence`  主な主張（仮説3と仮説4がともに成り立つ）を先に検定し，成り立ったときだけ
              仮説2を検定する（固定順序）．主な主張は両方の成立を求めるので（交差-合併検定），
              仮説3と仮説4はそれぞれ片側2.5%で判定する．この手順でも，誤って一つ以上を
              主張する確率は2.5%以下に保たれる

`paired` の仮定では，提案と自由記述を同じ購入検討者が二つの商品で使う（参加者内，順序を
入れ替える）．購入検討者の違いが差から消える代わりに，順序と持ち越しの影響が入る．
持ち越しはこのシミュレーションでは表さない．汎用の反応は別の購入検討者のままとする．

既定の値は，予備調査の前に置いた仮定である．予備調査の結果で確率と分散を置き換え，
見積もりを更新する．
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, replace
from typing import Any

import numpy as np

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
    Scenario(name="要求を増やす（足りない3・書かれていない3）", insufficient=3, unwritten=3),
    Scenario(name="提案が5ポイント低い", p_role=0.50),
    Scenario(name="提案と自由記述を参加者内で比べる", paired=True),
)
PROCEDURES = ("holm", "sequence")


def _logit(p: float) -> float:
    return math.log(p / (1 - p))


_lgamma = np.frompyfunc(math.lgamma, 1, 1)


def _betacf(a: np.ndarray, b: np.ndarray, x: np.ndarray, iterations: int = 300) -> np.ndarray:
    """不完全ベータ関数の連分数（Lentz の方法）．配列のまま計算する."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = np.ones_like(x)
    d = 1.0 - qab * x / qap
    d = np.where(np.abs(d) < tiny, tiny, d)
    d = 1.0 / d
    h = d.copy()
    for m in range(1, iterations + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = np.where(np.abs(d) < tiny, tiny, d)
        c = 1.0 + aa / c
        c = np.where(np.abs(c) < tiny, tiny, c)
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = np.where(np.abs(d) < tiny, tiny, d)
        c = 1.0 + aa / c
        c = np.where(np.abs(c) < tiny, tiny, c)
        d = 1.0 / d
        delta = d * c
        h *= delta
        if np.all(np.abs(delta - 1.0) < 1e-12):
            break
    return h


def _betainc(a: np.ndarray, b: np.ndarray, x: np.ndarray) -> np.ndarray:
    """正則化された不完全ベータ関数 I_x(a, b)."""
    x = np.clip(x, 0.0, 1.0)
    out = np.zeros_like(x)
    inner = (x > 0) & (x < 1)
    out[x >= 1] = 1.0
    a_, b_, x_ = a[inner], b[inner], x[inner]
    front = np.exp(
        (_lgamma(a_ + b_) - _lgamma(a_) - _lgamma(b_)).astype(float) + a_ * np.log(x_) + b_ * np.log1p(-x_)
    )
    direct = x_ < (a_ + 1.0) / (a_ + b_ + 2.0)
    value = np.empty_like(x_)
    value[direct] = front[direct] * _betacf(a_[direct], b_[direct], x_[direct]) / a_[direct]
    flip = ~direct
    value[flip] = 1.0 - front[flip] * _betacf(b_[flip], a_[flip], 1.0 - x_[flip]) / b_[flip]
    out[inner] = value
    return out


def t_upper(t: np.ndarray, df: np.ndarray) -> np.ndarray:
    """t 分布の上側確率 P(T > t)."""
    t = np.asarray(t, dtype=float)
    df = np.asarray(df, dtype=float)
    tail = 0.5 * _betainc(df / 2.0, np.full_like(df, 0.5), df / (df + t * t))
    return np.where(t > 0, tail, 1.0 - tail)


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
    eta = np.array([_logit(p) for p in base])[None, None, :] + need_effect[:, None, :] + buyer + w
    return rng.random((reps, n, len(base))) < 1 / (1 + np.exp(-eta))


def simulate(
    sc: Scenario, n: int, delta: float, *, procedure: str = "holm", reps: int = 2000, seed: int = 7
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
        free = _fulfilled(rng, reps, n, [sc.p_free] * k, other_product, sc, owners, buyer)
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
    generic = _fulfilled(rng, reps, n, [sc.p_generic] * k_ins, need_effect[:, :k_ins], sc, owners)
    p_h2 = welch_upper(role[:, :, :k_ins].mean(axis=2), generic.mean(axis=2))
    if procedure == "holm":
        rejected = holm(np.stack([p_h2, p_h3, p_h4], axis=1))
    else:
        main = (p_h3 <= ALPHA) & (p_h4 <= ALPHA)
        rejected = np.stack([main & (p_h2 <= ALPHA), p_h3 <= ALPHA, p_h4 <= ALPHA], axis=1)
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


def with_overrides(sc: Scenario, **values: Any) -> Scenario:
    return replace(sc, **{k: v for k, v in values.items() if v is not None})


# --- 二群の参加者内比較（現在の設計．D42・D46・D49・D50） -----------------------------


@dataclass(frozen=True)
class WithinScenario:
    """二群の参加者内比較の仮定．値はすべて予備調査前の仮の値であり，予備調査の結果で置き換える（Q18）.

    第二の群（H2）は，購入検討者が指定情報を渡す条件と渡さない条件を別々の商品で使う．主要指標は
    「不足」の質問内容ごとの最初の候補の一致である．第一の群（H3，H4）は提案と自由記述を別々の
    商品で使う．条件の順と商品の順の四通りを均衡化する．持ち越しは表さない．
    """

    name: str = "二群・仮の基準"
    insufficient: int = 2
    """一つの商品の課題にある「不足」の質問内容の数（H2の分母．デモでは商品により1〜2）."""
    p_spec: float = 0.55
    """第二の群：指定情報を渡すときの最初の候補の一致（典型的な購入検討者・質問内容）．仮の値."""
    p_blind: float = 0.35
    """第二の群：指定情報を渡さないときの最初の候補の一致．仮の値."""
    sd_buyer: float = 0.8
    sd_need: float = 0.5
    period: float = 0.0
    """後半の相のロジットへの加算（順序の影響）．四通りの均衡化で差からは打ち消される."""
    time_ratio: float = 0.75
    """第一の群：提案の課題時間の自由記述に対する比（生成待ちを含む）．仮の値."""
    sd_log_time: float = 0.35
    sd_log_time_buyer: float = 0.25
    frames: int = 4
    """第一の群：一つの相で回答を求める枠の数（Q17）."""
    p_role: float = 0.55
    p_free: float = 0.55
    sd_owner: float = 0.5
    answers_per_owner: int = 12


WITHIN_ALPHA = 0.05
"""H2とH4は両側5%を一つの検定群として Holm 法で調整する（D49）."""


def _two_sided(d: np.ndarray) -> np.ndarray:
    upper = paired_upper(d)
    return np.minimum(1.0, 2 * np.minimum(upper, 1 - upper))


def _within_pair(
    rng: np.random.Generator, reps: int, n: int, k: int, p_x: float, p_y: float,
    sc: WithinScenario, buyer: np.ndarray, owner: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """（実験，購入検討者）ごとの，条件 x と y の一致（成功）の割合.

    購入検討者の番号で四通り（x が前半か後半か × x が商品Aか商品Bか）を順に回す．商品ごとの
    質問内容の効果と，後半の相の効果（sc.period）を入れる．
    """
    cell = np.arange(n) % 4
    x_first = (cell < 2)[None, :, None]
    x_on_a = (cell % 2 == 0)[None, :, None]
    need_a = rng.normal(0, sc.sd_need, (reps, 1, k))
    need_b = rng.normal(0, sc.sd_need, (reps, 1, k))

    def draw(p: float, on_a: np.ndarray, later: np.ndarray) -> np.ndarray:
        eta = _logit(p) + np.where(on_a, need_a, need_b) + buyer + sc.period * later
        if owner is not None:
            who = rng.integers(0, owner.shape[1], (reps, n, k))
            eta = eta + np.take_along_axis(owner[:, None, :].repeat(n, axis=1), who, axis=2)
        return (rng.random((reps, n, k)) < 1 / (1 + np.exp(-eta))).mean(axis=2)

    x = draw(p_x, x_on_a, (~x_first).astype(float))
    y = draw(p_y, ~x_on_a, x_first.astype(float))
    return x, y


def simulate_within(
    sc: WithinScenario, n1: int, n2: int, *, reps: int = 2000, seed: int = 7
) -> dict[str, Any]:
    """二群の参加者内比較の検出力と区間の幅.

    H2：第二の群の購入検討者ごとの一致の割合の差（指定あり−なし）．H4：第一の群の課題時間の対数の
    差．どちらも両側の対応のある t 検定で近似し，Holm 法で調整する（混合モデルの結果との違いは確認していない）．
    H3：第一の群の回答枠の成功の割合の差の95%区間の半幅（中央値．正規近似）．条件の割り付けは
    購入検討者の番号で四通りを順に回すので，n が4の倍数でないと均衡しない．時間の差は購入検討者
    ごとの対数の差だけで表し，商品・順の効果は入れない．
    """
    if n1 < 4 or n2 < 4:
        raise ValueError("各群4人以上（四通りの順を一巡させる）")
    rng = np.random.default_rng(seed)
    buyer2 = rng.normal(0, sc.sd_buyer, (reps, n2, 1))
    spec, blind = _within_pair(rng, reps, n2, sc.insufficient, sc.p_spec, sc.p_blind, sc, buyer2)
    p_h2 = _two_sided(spec - blind)

    own = rng.normal(0, sc.sd_log_time_buyer, (reps, n1))
    rest = math.sqrt(max(sc.sd_log_time**2 - sc.sd_log_time_buyer**2, 1e-6))
    p_h4 = _two_sided(
        (own + rng.normal(0, rest, (reps, n1))) - (own + rng.normal(math.log(sc.time_ratio), rest, (reps, n1)))
    )
    rejected = holm(np.stack([p_h2, p_h4], axis=1), alpha=WITHIN_ALPHA)

    answers = 2 * n1 * sc.frames
    owners = max(2, math.ceil(answers / 2 / sc.answers_per_owner))  # 商品ごとの使用経験者
    owner = rng.normal(0, sc.sd_owner, (reps, owners))
    buyer1 = rng.normal(0, sc.sd_buyer, (reps, n1, 1))
    role, free = _within_pair(rng, reps, n1, sc.frames, sc.p_role, sc.p_free, sc, buyer1, owner)
    diff = role - free
    half = 1.96 * diff.std(axis=1, ddof=1) / math.sqrt(n1)
    return {
        "scenario": sc.name,
        "group1_buyers": n1,
        "group2_buyers": n2,
        "power_h2": round(float(rejected[:, 0].mean()), 3),
        "power_h4": round(float(rejected[:, 1].mean()), 3),
        "power_h2_and_h4": round(float(rejected.all(axis=1).mean()), 3),
        "h3_half_width": round(float(np.median(half)), 3),
        "answers_needed": answers,
        "owners_per_product": owners,
        "rate_spec": round(float(spec.mean()), 3),
        "rate_blind": round(float(blind.mean()), 3),
        "assumptions": {k: v for k, v in asdict(sc).items() if k != "name"},
        "note": "仮定は予備調査前の仮の値．人数の決定に使う前に予備調査の値で置き換える",
    }
