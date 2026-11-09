"""研究2の本実験の規模を，割り付けと反復の構造を再現したシミュレーションで見積もる.

現在の設計（D76，D84，D86，D87．`WithinScenario`，`simulate_within`）
  購入検討者 n 名が，提案の方式（role）と自由記述（free_text）を2商品で一つずつ使う（方式と商品の順序の4通りを
  購入検討者の番号で順に回す）．課題ごとに知りたい情報は2件（書かれているが足りない1件，書かれていない1件）で，
  一人4件．知りたい情報1件につき1問に回答を求める．使用経験者 m 名は両商品の質問に答え（一人約6問），同じ知りたい
  情報の二つの方式の質問は同じ使用経験者に回さない．三つの条件（作成時間の短縮，必要な情報が得られた割合の差の下限
  が −10ポイントを上回る，知りたい情報1件あたりの回答時間の差の上限が30秒を下回る）がそれぞれ，またすべてそろう
  確率と，二つの差の95%区間の半幅の期待値を求める．分析は study2.py と同じ式で行う（詳しくは `simulate_within`）．

以前の設計（参加者間の三つの方式．`Scenario`，`simulate`，`grid`）
  記録として残す試算（study/scripts/ の再現）であり，`study power` では使わない．仮説2を含む．

既定の値は，予備実験の前に置いた仮の値である．予備実験の結果で確率と分散を置き換え，見積もりを更新する．
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, replace
from typing import Any

import numpy as np

from . import stats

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


def with_overrides(sc: Any, **values: Any) -> Any:
    """仮定（Scenario か WithinScenario）の一部を置き換える．None の値は置き換えない."""
    return replace(sc, **{k: v for k, v in values.items() if v is not None})


# --- 現在の設計：一つの群の参加者内比較（D76，D84，D86，D87） ---------------------------------


@dataclass(frozen=True)
class WithinScenario:
    """現在の設計の仮定．値はすべて予備実験の前に置いた仮の値であり，予備実験の結果で置き換える.

    作成時間：自由記述の課題の作成時間の幾何平均 free_time_sec，提案の方式の比 time_ratio（対数の平均の差は
    log(time_ratio)），対数の購入検討者による標準偏差 sd_time_buyer と残差の標準偏差 sd_time_resid．制限時間
    time_limit_sec を超えた課題は未完了とする（主な分析では除き，打ち切りの分析では制限時間に置き換える）．
    必要な情報が得られる確率：典型的な購入検討者・使用経験者・知りたい情報での方式ごとの確率 p_role，p_free と，
    ロジットの尺度の購入検討者・使用経験者・知りたい情報の変量効果の標準偏差 sd_buyer，sd_owner，sd_item．
    質問が作成されない場合と回答できない場合も失敗に含める．
    回答時間：自由記述の質問1問の回答時間の平均 answer_mean_sec，提案の方式との差 answer_diff_sec（秒），
    対数の残差の標準偏差 answer_sd_log と使用経験者による標準偏差 sd_owner_time（対数正規分布．平均が上の値になる
    よう対数の平均を定める）．
    """

    name: str = "仮の基準"
    items_per_task: int = 2
    """一つの課題の知りたい情報の数（書かれているが足りない1件，書かれていない1件．D84(4)）."""
    owners: int | None = None
    """使用経験者の数．None なら ceil(質問の総数 / questions_per_owner)（購入検討者12名で8名）."""
    questions_per_owner: int = 6
    free_time_sec: float = 300.0
    time_ratio: float = 0.75
    sd_time_buyer: float = 0.25
    sd_time_resid: float = 0.25
    time_limit_sec: float = 480.0
    """制限時間（8分．計画の既定）."""
    p_role: float = 0.55
    p_free: float = 0.55
    sd_buyer: float = 0.8
    sd_owner: float = 0.5
    sd_item: float = 0.5
    answer_mean_sec: float = 120.0
    answer_diff_sec: float = 0.0
    answer_sd_log: float = 0.6
    sd_owner_time: float = 0.3


WITHIN_ALPHA = 0.05
"""作成時間の検定は両側5%（D76）."""
MARGIN_INFO = -0.10
MARGIN_BURDEN = 30.0
"""許容幅（D87．study2.MARGIN_INFO，study2.MARGIN_BURDEN と同じ値）."""
WITHIN_NS = (12, 16, 20, 24)
"""既定で示す購入検討者の数（12名と，4名ずつの追加．D84(4)，G2）."""
WITHIN_NOTE = (
    "仮定は予備実験の前に置いた仮の値．区間は本分析と同じ二元のクラスタに頑健な分散（Cameron, Gelbach and Miller）と"
    "t 分布（自由度 min(購入検討者, 使用経験者) − 1）．"
    "人数は負担と募集できる範囲から置いたものであり，この試算で増やさない（D86(2)）"
)


def _orders(n: int) -> tuple[np.ndarray, np.ndarray]:
    """購入検討者ごとの，提案の方式の商品（0か1）と，提案の方式が後半か．4通りを番号で順に回す."""
    cell = np.arange(n) % 4
    return (cell % 2).astype(int), (cell >= 2)


def _assign_owners(rng: np.random.Generator, reps: int, n: int, owners: int, role_product: np.ndarray,
                   items: int) -> np.ndarray:
    """（実験，購入検討者，方式，知りたい情報）ごとの回答する使用経験者の番号.

    知りたい情報（商品 × 番号）ごとに使用経験者を無作為に二つに分け，一方に提案の方式の質問，もう一方に自由記述の
    質問を回す（同じ知りたい情報の二つの方式の質問を同じ人に回さない）．各質問は，回せる人のうち担当の少ない人に回す
    （同じなら無作為）．質問の順も無作為にする．
    """
    out = np.zeros((reps, n, 2, items), dtype=int)
    questions = [(i, m, k) for i in range(n) for m in range(2) for k in range(items)]
    product = np.where(np.arange(2)[None, :] == 0, role_product[:, None], 1 - role_product[:, None])  # (n, 方式)
    for r in range(reps):
        halves = {}
        for prod in range(2):
            for k in range(items):
                perm = rng.permutation(owners)
                cut = owners // 2 if rng.random() < 0.5 else owners - owners // 2
                halves[(prod, k)] = (perm[:cut], perm[cut:]) if owners > 1 else (perm, perm)
        load = np.zeros(owners)
        for q in rng.permutation(len(questions)):
            i, m, k = questions[q]
            allowed = halves[(int(product[i, m]), k)][m]
            least = allowed[load[allowed] == load[allowed].min()]
            o = int(least[rng.integers(len(least))])
            out[r, i, m, k] = o
            load[o] += 1
    return out


def simulate_dataset(sc: WithinScenario, n: int, reps: int, rng: np.random.Generator) -> dict[str, Any]:
    """reps 回分の実験の記録を作る．方式の軸は 0 = 提案の方式，1 = 自由記述."""
    k = sc.items_per_task
    owners = sc.owners or max(2, math.ceil(2 * n * k / sc.questions_per_owner))
    role_product, role_later = _orders(n)
    # 作成時間
    u = rng.normal(0, sc.sd_time_buyer, (reps, n, 1))
    log_t = math.log(sc.free_time_sec) + u + rng.normal(0, sc.sd_time_resid, (reps, n, 2))
    log_t[:, :, 0] += math.log(sc.time_ratio)
    t = np.exp(log_t)
    # 必要な情報が得られたか
    owner = _assign_owners(rng, reps, n, owners, role_product, k)
    product = np.stack([role_product, 1 - role_product], axis=1)  # (n, 方式)
    item_effect = rng.normal(0, sc.sd_item, (reps, 2, k))
    item = item_effect[:, product, :]  # (reps, n, 方式, k)
    buyer = rng.normal(0, sc.sd_buyer, (reps, n, 1, 1))
    owner_effect = rng.normal(0, sc.sd_owner, (reps, owners))
    w = np.take_along_axis(owner_effect, owner.reshape(reps, -1), axis=1).reshape(owner.shape)
    base = np.array([_logit(sc.p_role), _logit(sc.p_free)])[None, None, :, None]
    eta = base + item + buyer + w
    success = rng.random(eta.shape) < 1 / (1 + np.exp(-eta))
    # 回答時間
    means = np.array([sc.answer_mean_sec + sc.answer_diff_sec, sc.answer_mean_sec])
    var_log = sc.answer_sd_log**2 + sc.sd_owner_time**2
    owner_time = rng.normal(0, sc.sd_owner_time, (reps, owners))
    wt = np.take_along_axis(owner_time, owner.reshape(reps, -1), axis=1).reshape(owner.shape)
    log_s = np.log(means)[None, None, :, None] - var_log / 2 + wt + rng.normal(0, sc.answer_sd_log, owner.shape)
    return {"n": n, "owners": owners, "items": k, "role_product": role_product, "role_later": role_later,
            "time": t, "success": success, "seconds": np.exp(log_s), "owner": owner}


def _time_condition(data: dict[str, Any], limit: float) -> dict[str, np.ndarray]:
    """study2.method_effect と同じ回帰（d を提案の方式の商品と順の±1で回帰し，切片を両側5%で検定）を実験ごとに行う.

    censored では未完了の課題の時間を制限時間に置き換える．説明変数が一次従属になる実験（除く購入検討者が偏った場合）は
    stats.ols で個別に計算する（一定の列を除く）．
    """
    t = data["time"]
    n = data["n"]
    X = np.column_stack([np.ones(n), np.where(data["role_product"] == 1, 1.0, -1.0), np.where(data["role_later"], 1.0, -1.0)])
    out = {}
    for key, censor in (("main", False), ("censored", True)):
        tt = np.minimum(t, limit) if censor else t
        mask = np.ones(t.shape[:2]) if censor else (t <= limit).all(axis=2).astype(float)
        d = np.log(tt[:, :, 0]) - np.log(tt[:, :, 1])
        xtx = np.einsum("rn,ni,nj->rij", mask, X, X)
        xty = np.einsum("rn,ni,rn->ri", mask, X, d)
        rank = np.linalg.matrix_rank(xtx)
        m = mask.sum(axis=1)
        est = np.full(len(d), np.nan)
        se = np.full(len(d), np.nan)
        full = (rank == 3) & (m > 3)
        if full.any():
            inv = np.linalg.inv(xtx[full])
            beta = np.einsum("rij,rj->ri", inv, xty[full])
            resid = (d[full] - beta @ X.T) * mask[full]
            s2 = (resid**2).sum(axis=1) / (m[full] - 3)
            est[full], se[full] = beta[:, 0], np.sqrt(s2 * inv[:, 0, 0])
        df = m - rank
        for r in np.where(~full)[0]:
            keep = mask[r] > 0
            fit = stats.ols(d[r, keep], {"product": X[keep, 1], "order": X[keep, 2]})
            if "intercept" in fit["coef"] and fit["se"].get("intercept") is not None:
                est[r], se[r], df[r] = fit["coef"]["intercept"], fit["se"]["intercept"], fit["df"]
        ok = np.isfinite(se) & (se > 0) & (df > 0)
        tval = np.where(ok, est / np.where(ok, se, 1.0), 0.0)
        upper = t_upper(tval, np.where(ok, df, 1.0))
        p = np.where(ok, 2 * np.minimum(upper, 1 - upper), 1.0)
        out[key] = ok & (p < WITHIN_ALPHA) & (est < 0)
        out[f"{key}_estimate"] = est
    out["condition"] = out["main"] & out["censored"]
    return out


def _cgm_difference(y: np.ndarray, owner: np.ndarray, owners: int, level: float = 0.95) -> dict[str, np.ndarray]:
    """方式の差（提案 − 自由記述）と，購入検討者と使用経験者の二元のクラスタに頑健な分散による区間（実験ごと）.

    y と owner は（実験，購入検討者，方式，知りたい情報）の形．study2 の stats.cluster_robust_ols と同じ計算を
    実験の軸をまとめて行う．y を提案の方式の指示変数で回帰した係数の推定関数は ψ_i = e_i (D_i/N_提案 − (1 − D_i)/N_自由記述)
    （e_i は方式の平均からの残差）であり，これを購入検討者，使用経験者，両方の組で合計して二乗和をとり，次元ごとに
    stats.correction_factor（G/(G−1)・(N−1)/(N−K)，K = 2）を掛けて stats.cgm_combine で合わせる．
    課題の知りたい情報の件数がすべて等しいので，回答時間の差の重み 1/件数 は一定で，結果を変えない．
    """
    reps, n, _, k = y.shape
    total = 2 * n * k
    mean = y.mean(axis=(1, 3))  # (実験，方式)
    e = y - mean[:, None, :, None]
    psi = e * np.array([1.0, -1.0])[None, None, :, None] / (n * k)
    rep_index = np.arange(reps)[:, None, None, None]
    v = {}
    groups = {}
    for key, idx, size in (
        ("buyer", np.broadcast_to(rep_index * n + np.arange(n)[None, :, None, None], y.shape), n),
        ("owner", rep_index * owners + owner, owners),
        ("both", (rep_index * n + np.arange(n)[None, :, None, None]) * owners + owner, n * owners),
    ):
        flat = np.asarray(idx).ravel()
        sums = np.bincount(flat, weights=psi.ravel(), minlength=reps * size).reshape(reps, size)
        counts = np.bincount(flat, minlength=reps * size).reshape(reps, size)
        groups[key] = (counts > 0).sum(axis=1)
        v[key] = stats.correction_factor(groups[key], total, 2) * (sums**2).sum(axis=1)
    var, fallback = stats.cgm_combine(v["buyer"], v["owner"], v["both"])
    df = np.minimum(groups["buyer"], groups["owner"]) - 1
    crit = np.array([stats.t_ppf(0.5 + level / 2.0, int(d)) for d in df])
    half = crit * np.sqrt(var)
    diff = mean[:, 0] - mean[:, 1]
    return {"difference": diff, "low": diff - half, "high": diff + half, "half_width": half, "fallback": fallback,
            "df": df, "role": mean[:, 0], "free": mean[:, 1]}


def cgm_intervals(data: dict[str, Any]) -> dict[str, np.ndarray]:
    """二つの差（必要な情報が得られた割合，知りたい情報1件あたりの回答時間．提案 − 自由記述）と95%区間.

    study2 と同じ二元のクラスタに頑健な分散（_cgm_difference）で，実験ごとに求める．
    """
    out: dict[str, np.ndarray] = {}
    for key, values in (("info", data["success"].astype(float)), ("burden", data["seconds"])):
        r = _cgm_difference(values, data["owner"], data["owners"])
        out |= {key: r["difference"], f"{key}_low": r["low"], f"{key}_high": r["high"],
                f"{key}_half_width": r["half_width"], f"{key}_fallback": r["fallback"], f"{key}_df": r["df"],
                f"{key}_role": r["role"], f"{key}_free": r["free"]}
    return out


def simulate_within(sc: WithinScenario, n: int, *, reps: int = 500, seed: int = 7) -> dict[str, Any]:
    """現在の設計で，三つの条件がそれぞれ・すべてそろう確率と，二つの差の95%区間の半幅の期待値.

    条件(1)：study2 と同じく，購入検討者ごとの d = log t(提案) − log t(自由記述) を提案の方式の商品と順（±1）で
    最小二乗法で回帰し，切片が負で両側5%で有意であること．完了した課題だけの分析と，未完了の課題を制限時間で
    打ち切った分析の両方で満たすこと．
    条件(2)：必要な情報が得られた割合の差の95%区間の下限が −10ポイントを上回ること．
    条件(3)：知りたい情報1件あたりの回答時間の差の95%区間の上限が30秒を下回ること．
    区間は本分析と同じ二元のクラスタに頑健な分散と t 分布で求める（cgm_intervals）．
    持ち越しと順序の効果は表さない．未完了の課題の知りたい情報も，制限時間までに確定した質問で判定する本分析に合わせて
    すべて数える（未完了と質問の確定の関係は表さない）．
    """
    if n < 4:
        raise ValueError("購入検討者は4人以上（4通りの順序を一巡させる）")
    rng = np.random.default_rng(seed)
    data = simulate_dataset(sc, n, reps, rng)
    time = _time_condition(data, sc.time_limit_sec)
    ci = cgm_intervals(data)
    c2 = ci["info_low"] > MARGIN_INFO
    c3 = ci["burden_high"] < MARGIN_BURDEN
    c1 = time["condition"]
    completed = (data["time"] <= sc.time_limit_sec).mean(axis=(0, 1))
    return {
        "scenario": sc.name,
        "buyers": n,
        "owners": data["owners"],
        "questions": 2 * n * data["items"],
        "questions_per_owner": round(2 * n * data["items"] / data["owners"], 2),
        "balanced_orders": n % 4 == 0,
        "p_time": round(float(c1.mean()), 3),
        "p_time_main": round(float(time["main"].mean()), 3),
        "p_time_censored": round(float(time["censored"].mean()), 3),
        "p_information": round(float(c2.mean()), 3),
        "p_burden": round(float(c3.mean()), 3),
        "p_all": round(float((c1 & c2 & c3).mean()), 3),
        "half_width_information": round(float(np.nanmean(ci["info_half_width"])), 4),
        "half_width_burden": round(float(np.nanmean(ci["burden_half_width"])), 2),
        "fallback_information": round(float(ci["info_fallback"].mean()), 3),
        "fallback_burden": round(float(ci["burden_fallback"].mean()), 3),
        "df_information_mean": round(float(ci["info_df"].mean()), 2),
        "rate_role": round(float(ci["info_role"].mean()), 3),
        "rate_free": round(float(ci["info_free"].mean()), 3),
        "burden_role_sec": round(float(ci["burden_role"].mean()), 1),
        "burden_free_sec": round(float(ci["burden_free"].mean()), 1),
        "completed_role": round(float(completed[0]), 3),
        "completed_free": round(float(completed[1]), 3),
        "margins": {"information": MARGIN_INFO, "burden_sec": MARGIN_BURDEN, "alpha_time": WITHIN_ALPHA},
        "reps": reps,
        "interval": "cgm",
        "seed": seed,
        "assumptions": {k_: v for k_, v in asdict(sc).items() if k_ != "name"},
        "note": WITHIN_NOTE,
    }


def frames_for_study2(
    data: dict[str, Any], rep: int, limit: float
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """一つの実験の記録を study2 の行（課題の行と知りたい情報の行）にする．近似を本分析と比べる試験に使う."""
    n, k = data["n"], data["items"]
    methods = ("role", "free_text")
    tasks, frames = [], []
    for i in range(n):
        for m, method in enumerate(methods):
            later = bool(data["role_later"][i]) == (m == 0)
            role_on_second = data["role_product"][i] == 1
            slot = (1 if role_on_second else 0) if m == 0 else (0 if role_on_second else 1)
            tt = float(data["time"][rep, i, m])
            done = tt <= limit
            tasks.append({"buyer": f"b{i}", "seq": i, "condition": method, "phase": 2 if later else 1, "slot_ord": slot,
                          "product": f"p{slot}", "status": "completed" if done else "time_limit",
                          "end": "finished" if done else "time_limit", "task_sec": tt if done else limit, "questions": k})
            for j in range(k):
                frames.append({
                    "frame_id": f"f{i}-{m}-{j}", "buyer": f"b{i}", "seq": i, "condition": method,
                    "phase": 2 if later else 1, "slot_ord": slot, "product": f"p{slot}", "need_key": f"n{j}",
                    "need_kind": "insufficient" if j == 0 else "unwritten",
                    "status": "success" if data["success"][rep, i, m, j] else "answer_none",
                    "success": int(data["success"][rep, i, m, j]), "task_status": "completed",
                    "request_id": f"q{i}-{m}-{j}", "start": "", "owner": f"o{data['owner'][rep, i, m, j]}",
                    "study_order": "", "seconds": float(data["seconds"][rep, i, m, j]),
                })
    return tasks, frames
