"""研究2の本実験の規模を，割り付けと反復の構造を再現したシミュレーションで見積もる.

現在の設計（D76，D84，D86，D87．`WithinScenario`，`simulate_within`）
  購入検討者 n 名が，提案の方式（role）と自由記述（free_text）を2商品で一つずつ使う（方式と商品の順序の4通りを
  購入検討者の番号で順に回す）．課題ごとに知りたい情報は2件（書かれているが足りない1件，書かれていない1件）で，
  一人4件．知りたい情報1件につき1問に回答を求める．使用経験者 m 名は両商品の質問に答え（到着順に上限まで割り付け），同じ知りたい
  情報の二つの方式の質問は同じ使用経験者に回さない．三つの条件（作成時間の短縮，必要な情報が得られた割合の差の下限
  が −10ポイントを上回る，知りたい情報1件あたりの回答時間の差の上限が30秒を下回る）がそれぞれ，またすべてそろう
  確率と，二つの差の95%区間の半幅の期待値を求める．分析は study2.analysis と同じ関数で行う（詳しくは `simulate_within`）．

既定の値は，予備実験の前に置いた仮の値である．予備実験の結果で確率と分散を置き換え，見積もりを更新する．
"""

from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass, replace
from typing import Any

import numpy as np

from review_study.analysis import stats, time_model
from review_study.studies.study2 import allocation


def _logit(p: float) -> float:
    return math.log(p / (1 - p))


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
    answer_max: int = 8
    """実際の計画と同じ，一人に割り付ける質問の上限（両商品の合計）．"""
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

    def __post_init__(self) -> None:
        for name in ("items_per_task", "questions_per_owner", "answer_max"):
            if not isinstance(getattr(self, name), int) or getattr(self, name) < 1:
                raise ValueError(f"{name} は正の整数")
        if self.owners is not None and self.owners < 2:
            raise ValueError("使用経験者は2人以上")
        if not all(0 < p < 1 for p in (self.p_role, self.p_free)):
            raise ValueError("情報が得られる確率は0より大きく1より小さい値")
        if (
            min(
                self.free_time_sec,
                self.time_ratio,
                self.time_limit_sec,
                self.answer_mean_sec,
                self.answer_mean_sec + self.answer_diff_sec,
            )
            <= 0
        ):
            raise ValueError("時間と時間の比は正の値")
        if (
            min(
                self.sd_buyer,
                self.sd_owner,
                self.sd_item,
                self.sd_time_buyer,
                self.sd_time_resid,
                self.answer_sd_log,
                self.sd_owner_time,
            )
            < 0
        ):
            raise ValueError("標準偏差は0以上")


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


def _assign_owners(
    rng: np.random.Generator,
    reps: int,
    n: int,
    owners: int,
    role_product: np.ndarray,
    items: int,
    limit: int = 8,
) -> np.ndarray:
    """実際の受付と同じ規則で，各人に順に割り付ける．回しきれない質問は−1．"""
    out = np.full((reps, n, 2, items), -1, dtype=int)
    product = np.stack([role_product, 1 - role_product], axis=1)
    questions = [
        {
            "id": f"q{i}-{m}-{k}",
            "buyer": i,
            "method": str(m),
            "item": k,
            "keys": {f"p{product[i, m]}-n{k}"},
        }
        for i in range(n)
        for m in range(2)
        for k in range(items)
    ]
    for rep in range(reps):
        remaining = {q["id"]: q for q in questions}
        generator = random.Random(int(rng.integers(0, 2**63)))
        for owner in range(owners):
            pool: dict[str, list] = {}
            for question in remaining.values():
                pool.setdefault(question["method"], []).append(
                    (question, question["keys"])
                )
            for question, _ in allocation.select(pool, {}, limit, generator):
                out[
                    rep, question["buyer"], int(question["method"]), question["item"]
                ] = owner
                del remaining[question["id"]]
    return out


def simulate_dataset(
    sc: WithinScenario, n: int, reps: int, rng: np.random.Generator
) -> dict[str, Any]:
    """reps 回分の実験の記録を作る．方式の軸は 0 = 提案の方式，1 = 自由記述."""
    k = sc.items_per_task
    owners = sc.owners or max(2, math.ceil(2 * n * k / sc.questions_per_owner))
    role_product, role_later = _orders(n)
    # 作成時間
    u = rng.normal(0, sc.sd_time_buyer, (reps, n, 1))
    log_t = (
        math.log(sc.free_time_sec) + u + rng.normal(0, sc.sd_time_resid, (reps, n, 2))
    )
    log_t[:, :, 0] += math.log(sc.time_ratio)
    t = np.exp(log_t)
    # 必要な情報が得られたか
    owner = _assign_owners(rng, reps, n, owners, role_product, k, sc.answer_max)
    product = np.stack([role_product, 1 - role_product], axis=1)  # (n, 方式)
    item_effect = rng.normal(0, sc.sd_item, (reps, 2, k))
    item = item_effect[:, product, :]  # (reps, n, 方式, k)
    buyer = rng.normal(0, sc.sd_buyer, (reps, n, 1, 1))
    owner_effect = rng.normal(0, sc.sd_owner, (reps, owners))
    w = np.take_along_axis(owner_effect, owner.reshape(reps, -1), axis=1).reshape(
        owner.shape
    )
    base = np.array([_logit(sc.p_role), _logit(sc.p_free)])[None, None, :, None]
    eta = base + item + buyer + w
    success = rng.random(eta.shape) < 1 / (1 + np.exp(-eta))
    # 回答時間
    means = np.array([sc.answer_mean_sec + sc.answer_diff_sec, sc.answer_mean_sec])
    var_log = sc.answer_sd_log**2 + sc.sd_owner_time**2
    owner_time = rng.normal(0, sc.sd_owner_time, (reps, owners))
    wt = np.take_along_axis(owner_time, owner.reshape(reps, -1), axis=1).reshape(
        owner.shape
    )
    log_s = (
        np.log(means)[None, None, :, None]
        - var_log / 2
        + wt
        + rng.normal(0, sc.answer_sd_log, owner.shape)
    )
    return {
        "n": n,
        "owners": owners,
        "items": k,
        "role_product": role_product,
        "role_later": role_later,
        "time": t,
        "success": success,
        "seconds": np.exp(log_s),
        "owner": owner,
    }


def _time_condition(data: dict[str, Any], limit: float) -> dict[str, np.ndarray]:
    """本分析と同じtime_model.effectで，各実験の完了した対と打ち切りの対を評価する．"""
    times = data["time"]
    product = np.where(data["role_product"] == 1, 1.0, -1.0)
    order = np.where(data["role_later"], 1.0, -1.0)
    out = {}
    for key, censor in (("main", False), ("censored", True)):
        values = np.minimum(times, limit) if censor else times
        differences = np.log(values[:, :, 0]) - np.log(values[:, :, 1])
        fits = []
        for index, difference in enumerate(differences):
            present = (
                np.ones(data["n"], dtype=bool)
                if censor
                else (times[index] <= limit).all(axis=1)
            )
            fits.append(
                time_model.effect(difference[present], product[present], order[present])
            )
        out[key] = np.array([fit["significant_shorter"] is True for fit in fits])
        out[f"{key}_estimate"] = np.array(
            [fit["estimate"] if fit["estimate"] is not None else np.nan for fit in fits]
        )
    out["condition"] = out["main"] & out["censored"]
    return out


def cgm_intervals(data: dict[str, Any]) -> dict[str, np.ndarray]:
    """割り付け漏れを含め，本分析の割合・負担と同じ推定処理を使う．"""
    from review_study.studies.study2 import analysis

    results = {key: [] for key in ("info", "burden")}
    for rep in range(len(data["owner"])):
        _, frames = frames_for_study2(data, rep, float("inf"))
        decided = [f for f in frames if f["status"] not in analysis.MISSING]
        results["info"].append(
            analysis._info_diff(decided, [float(f["success"]) for f in decided])
        )
        results["burden"].append(analysis.burden_analysis(frames))
    out = {}
    for key, fits in results.items():
        for field, source in (
            ("", "difference"),
            ("_low", "low"),
            ("_high", "high"),
            ("_half_width", "half_width"),
            ("_fallback", "fallback"),
            ("_role", "role"),
            ("_free", "free_text"),
        ):
            out[key + field] = np.array(
                [f.get(source) if f.get(source) is not None else np.nan for f in fits]
            )
        out[key + "_df"] = np.array(
            [(f.get("interval") or {}).get("df", np.nan) for f in fits]
        )
    return out


def simulate_within(
    sc: WithinScenario, n: int, *, reps: int = 500, seed: int = 7
) -> dict[str, Any]:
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
    if reps < 1:
        raise ValueError("試算の反復回数は1以上")
    rng = np.random.default_rng(seed)
    data = simulate_dataset(sc, n, reps, rng)
    time = _time_condition(data, sc.time_limit_sec)
    ci = cgm_intervals(data)
    c2 = ci["info_low"] > MARGIN_INFO
    c3 = ci["burden_high"] < MARGIN_BURDEN
    c1 = time["condition"]
    completed = (data["time"] <= sc.time_limit_sec).mean(axis=(0, 1))

    def average(values, digits):
        finite = np.asarray(values, dtype=float)
        finite = finite[np.isfinite(finite)]
        return round(float(finite.mean()), digits) if len(finite) else None

    return {
        "scenario": sc.name,
        "buyers": n,
        "owners": data["owners"],
        "owners_used_mean": float(
            np.mean([len(set(row.ravel()) - {-1}) for row in data["owner"]])
        ),
        "unassigned_mean": float((data["owner"] < 0).sum(axis=(1, 2, 3)).mean()),
        "questions": 2 * n * data["items"],
        "questions_per_owner": round(2 * n * data["items"] / data["owners"], 2),
        "balanced_orders": n % 4 == 0,
        "p_time": round(float(c1.mean()), 3),
        "p_time_main": round(float(time["main"].mean()), 3),
        "p_time_censored": round(float(time["censored"].mean()), 3),
        "p_information": round(float(c2.mean()), 3),
        "p_burden": round(float(c3.mean()), 3),
        "p_all": round(float((c1 & c2 & c3).mean()), 3),
        "monte_carlo_all": stats.share(int((c1 & c2 & c3).sum()), reps),
        "undefined_information": int((~np.isfinite(ci["info_low"])).sum()),
        "undefined_burden": int((~np.isfinite(ci["burden_high"])).sum()),
        "half_width_information": average(ci["info_half_width"], 4),
        "half_width_burden": average(ci["burden_half_width"], 2),
        "fallback_information": average(ci["info_fallback"], 3),
        "fallback_burden": average(ci["burden_fallback"], 3),
        "df_information_mean": average(ci["info_df"], 2),
        "rate_role": average(ci["info_role"], 3),
        "rate_free": average(ci["info_free"], 3),
        "burden_role_sec": average(ci["burden_role"], 1),
        "burden_free_sec": average(ci["burden_free"], 1),
        "completed_role": round(float(completed[0]), 3),
        "completed_free": round(float(completed[1]), 3),
        "margins": {
            "information": MARGIN_INFO,
            "burden_sec": MARGIN_BURDEN,
            "alpha_time": WITHIN_ALPHA,
        },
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
            slot = (
                (1 if role_on_second else 0) if m == 0 else (0 if role_on_second else 1)
            )
            tt = float(data["time"][rep, i, m])
            done = tt <= limit
            tasks.append(
                {
                    "buyer": f"b{i}",
                    "seq": i,
                    "condition": method,
                    "phase": 2 if later else 1,
                    "slot_ord": slot,
                    "product": f"p{slot}",
                    "status": "completed" if done else "time_limit",
                    "end": "finished" if done else "time_limit",
                    "task_sec": tt if done else limit,
                    "questions": k,
                }
            )
            for j in range(k):
                frames.append(
                    {
                        "frame_id": f"f{i}-{m}-{j}",
                        "buyer": f"b{i}",
                        "seq": i,
                        "condition": method,
                        "phase": 2 if later else 1,
                        "slot_ord": slot,
                        "product": f"p{slot}",
                        "need_key": f"n{j}",
                        "need_kind": "insufficient" if j == 0 else "unwritten",
                        "status": (
                            "not_assigned"
                            if data["owner"][rep, i, m, j] < 0
                            else (
                                "success"
                                if data["success"][rep, i, m, j]
                                else "answer_none"
                            )
                        ),
                        "success": int(data["success"][rep, i, m, j]),
                        "task_status": "completed" if done else "time_limit",
                        "request_id": f"q{i}-{m}-{j}",
                        "start": "",
                        "owner": f"o{data['owner'][rep, i, m, j]}"
                        if data["owner"][rep, i, m, j] >= 0
                        else "",
                        "study_order": "",
                        "seconds": float(data["seconds"][rep, i, m, j])
                        if data["owner"][rep, i, m, j] >= 0
                        else None,
                    }
                )
    return tasks, frames
