"""研究1（A4）と研究2（G1）の分析（S10.8）.

統計の計算（Wilson の区間，t 分布，最小二乗法，一元と二元のクラスタに頑健な分散，二元のクラスタ・ブートストラップ）を
既知の値と手計算で確かめ，
研究1の記述箇所ごとの割合と差，情報が得られた記述箇所，主な結果の二つの数，研究1と研究2の順で分けた割合，
研究2の作成時間の検定と打ち切りの感度分析（制限時間で終えた課題は未完了），必要な情報が得られた割合の差と
種類ごとの件数，欠測の四つの感度分析，知りたい情報1件あたりの回答時間，三つの条件による判断，補助指標を
小さな合成データで確かめる．最後に，記録から分析し，表を書き出し，画面に示せること（以前の計画も読めること）を
確かめる．
"""

from __future__ import annotations

import csv
import json
import math

import numpy as np
import pytest
from fastapi.testclient import TestClient
from support.analysis import _frame
from support.buyer_task import _later
from support.buyer_task import _start as _buyer_start
from support.buyer_task import _within_plan as _timed_plan
from support.common import legacy_plan, map_questions
from support.judging import _fill, _two_buyers
from support.mapping import _rule, _within_plan
from support.within import _owner

from review_study import cli
from review_study.analysis import stats
from review_study.core import recruitment as core_recruitment
from review_study.demo import setup as demo
from review_study.studies.study1 import analysis as study1
from review_study.studies.study1 import posted as study1_posted
from review_study.studies.study1 import service as owner
from review_study.studies.study2 import analysis as study2
from review_study.studies.study2 import answers as answer
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scoring
from review_study.studies.study2 import tasks as trial
from review_study.web.app import create_app

# --- 統計の計算 -------------------------------------------------------------------------


def test_wilson_interval_matches_known_values():
    low, high = stats.wilson(5, 10)
    assert low == pytest.approx(0.236593, abs=1e-6) and high == pytest.approx(
        0.763407, abs=1e-6
    )
    assert stats.wilson(0, 10) == (
        0.0,
        pytest.approx(3.841459 / 13.841459, abs=1e-6),
    )  # z²/(n + z²)
    assert stats.wilson(10, 10)[1] == 1.0 and stats.wilson(0, 0) == (None, None)
    z = stats.Z95  # 3/12 を式どおりに計算する
    p, n = 0.25, 12
    center = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    assert stats.wilson(3, 12) == (
        pytest.approx(center - half),
        pytest.approx(center + half),
    )
    assert stats.share(3, 12)["share"] == 0.25 and stats.share(0, 0)["share"] is None


def test_t_distribution_matches_closed_forms_and_tables():
    assert stats.t_cdf(1.0, 1) == pytest.approx(
        0.75, abs=1e-12
    )  # 自由度1はコーシー分布
    assert stats.t_cdf(-1.0, 1) == pytest.approx(0.25, abs=1e-12)
    assert stats.t_cdf(1.0, 2) == pytest.approx(
        0.5 + 1 / (2 * math.sqrt(3)), abs=1e-12
    )  # 自由度2の閉じた形
    assert stats.t_cdf(0.0, 7) == pytest.approx(0.5)
    assert stats.t_two_sided_p(2.228138852, 10) == pytest.approx(
        0.05, abs=1e-8
    )  # t 分布表
    assert stats.t_two_sided_p(2.570581836, 5) == pytest.approx(0.05, abs=1e-8)
    assert stats.t_ppf(0.975, 5) == pytest.approx(2.570581836, abs=1e-6)
    assert stats.t_ppf(0.025, 30) == pytest.approx(-2.042272456, abs=1e-6)
    assert stats.t_cdf(stats.Z95, 1e7) == pytest.approx(
        0.975, abs=1e-6
    )  # 自由度が大きいと正規分布


def test_ols_drops_constant_columns_and_the_intercept_test_matches_a_hand_calculation():
    # 釣り合った四つの割り付け：切片は d の平均，残差は ±0.1，標準誤差は √(0.04/1/4) = 0.1
    d = [-0.3, -0.1, -0.2, -0.4]
    fit = stats.ols(
        d,
        {"product": [1, -1, 1, -1], "order": [1, 1, -1, -1], "constant": [1, 1, 1, 1]},
    )
    assert fit["dropped"] == ["constant"] and fit["df"] == 1
    assert fit["coef"]["intercept"] == pytest.approx(-0.25) and fit["coef"][
        "order"
    ] == pytest.approx(0.05)
    assert fit["se"]["intercept"] == pytest.approx(0.1)
    test = stats.t_test(fit["coef"]["intercept"], fit["se"]["intercept"], fit["df"])
    assert test["t"] == pytest.approx(-2.5)
    assert test["p"] == pytest.approx(
        1 - 2 * math.atan(2.5) / math.pi, abs=1e-10
    )  # 自由度1の両側 p
    assert stats.t_test(-0.2, None, 0)["p"] is None


def test_two_way_bootstrap_is_deterministic_with_the_seed_and_weights_units_independently():
    y = [1, 0, 1, 1, 0, 1]
    a = [0, 0, 1, 1, 2, 2]
    b = [0, 1, 0, 1, -1, -1]  # 最後の二つは b の単位を持たない
    first = stats.two_way_bootstrap(
        stats.ratio_statistic(y), a, b, replicates=300, seed=11
    )
    again = stats.two_way_bootstrap(
        stats.ratio_statistic(y), a, b, replicates=300, seed=11
    )
    other = stats.two_way_bootstrap(
        stats.ratio_statistic(y), a, b, replicates=300, seed=12
    )
    assert first == again and (first["low"], first["high"]) != (
        other["low"],
        other["high"],
    )
    assert (
        first["low"] <= 4 / 6 <= first["high"]
        and first["units_a"] == 3
        and first["units_b"] == 2
    )
    seen = {}

    def capture(wa, wb):
        seen["wa"], seen["wb"] = wa, wb
        return np.zeros(len(wa))

    stats.two_way_bootstrap(capture, a, b, replicates=50, seed=1)
    assert np.all(seen["wb"][:, 4:] == 1.0)  # 単位を持たない観測は b の抽出で重み1
    assert np.all(seen["wa"][:, 0] == seen["wa"][:, 1])  # 同じ単位の観測は同じ抽出回数
    assert np.all(seen["wa"][:, [0, 2, 4]].sum(axis=1) == 3)  # a は3単位を3回抽出
    assert np.all(seen["wb"][:, [0, 1]].sum(axis=1) == 2)


# --- クラスタに頑健な分散（Cameron, Gelbach and Miller） --------------------------------------


def test_singleton_clusters_reduce_to_hc1_in_one_and_two_dimensions():
    # 群の平均は 1.5 と 5.5，残差は ±0.5，±1.5．HC0 = (0.25 + 0.25)/2² + (2.25 + 2.25)/2² = 1.25．
    # 補正 G/(G−1)・(N−1)/(N−K) は G = N = 4，K = 2 で 4/2 になり，HC1 = 2.5
    y, d = [1, 2, 4, 7], [0, 0, 1, 1]
    one = stats.cluster_robust_ols(y, {"d": d}, {"i": [1, 2, 3, 4]}, target="d")
    assert one["estimate"] == pytest.approx(4.0) and one["se"] ** 2 == pytest.approx(
        2.5
    )
    assert one["method"] == "cluster" and one["df"] == 3 and one["fallback"] is False
    assert one["crit"] == pytest.approx(stats.t_ppf(0.975, 3))
    assert one["low"] == pytest.approx(4.0 - one["crit"] * math.sqrt(2.5)) and one[
        "half_width"
    ] == pytest.approx(one["crit"] * math.sqrt(2.5))
    # 二元でも両方の次元が一つだけのクラスタなら V_A + V_B − V_{A∩B} = 2.5 + 2.5 − 2.5
    two = stats.cluster_robust_ols(
        y, {"d": d}, {"a": [1, 2, 3, 4], "b": ["w", "x", "y", "z"]}, target="d"
    )
    assert two["method"] == "cgm" and two["se"] ** 2 == pytest.approx(2.5)
    assert two["variance"] == pytest.approx(
        {"a": 2.5, "b": 2.5, "a∩b": 2.5, "combined": 2.5}
    )
    # 値が空の観測は一つだけのクラスタ（同じ結果）
    assert stats.cluster_robust_ols(
        y, {"d": d}, {"i": ["", None, "", None]}, target="d"
    )["se"] ** 2 == pytest.approx(2.5)
    assert stats.correction_factor(4, 4, 2) == pytest.approx(2.0) and math.isnan(
        stats.correction_factor(1, 4, 2)
    )


def test_one_way_and_two_way_cluster_variance_match_hand_calculations():
    # 切片だけ：平均3，残差 (−2, 0, −1, 3)，推定関数は残差 / 4
    y = [1, 3, 2, 6]
    a = ["a", "a", "b", "b"]
    b = ["x", "y", "x", "y"]
    one = stats.cluster_robust_ols(y, {}, {"a": a})
    # クラスタの和 −2/4 と 2/4．二乗和 0.5 に補正 2/1・3/3 = 2 を掛けて 1.0
    assert (
        one["estimate"] == pytest.approx(3.0)
        and one["se"] ** 2 == pytest.approx(1.0)
        and one["df"] == 1
    )
    two = stats.cluster_robust_ols(y, {}, {"a": a, "b": b})
    # V_a = 1.0．V_b：和 −3/4 と 3/4 → 9/8 × 2 = 2.25．V_{a∩b}：(4 + 0 + 1 + 9)/16 × 4/3 = 7/6
    assert two["variance"]["a"] == pytest.approx(1.0) and two["variance"][
        "b"
    ] == pytest.approx(2.25)
    assert two["variance"]["a∩b"] == pytest.approx(7 / 6)
    assert (
        two["se"] ** 2 == pytest.approx(1.0 + 2.25 - 7 / 6)
        and two["fallback"] is False
        and two["psd"] is True
    )
    assert two["df"] == 1 and two["groups"] == {
        "a": 2,
        "b": 2,
        "a∩b": 4,
    }  # 自由度は min(2, 2) − 1


def test_a_negative_two_way_variance_falls_back_to_the_larger_one_way_variance():
    # 平均1.25，残差 (1.75, −1.25, −1.25, 0.75)．V_a = V_b = 2 × 2 × (0.5/4)² = 0.0625，
    # V_{a∩b} = (3.0625 + 1.5625 + 1.5625 + 0.5625)/16 × 4/3 = 0.5625．V = −0.4375 < 0
    fit = stats.cluster_robust_ols(
        [3, 0, 0, 2], {}, {"a": ["a", "a", "b", "b"], "b": ["x", "y", "x", "y"]}
    )
    assert fit["variance"]["a∩b"] == pytest.approx(0.5625)
    assert (
        fit["fallback"] is True
        and fit["psd"] is False
        and fit["se"] ** 2 == pytest.approx(0.0625)
    )
    v, fallback = stats.cgm_combine(
        np.array([1.0, 0.0, 0.0]), np.array([2.0, 0.0, 0.5]), np.array([0.5, 0.0, 1.0])
    )
    assert v.tolist() == [2.5, 0.0, 0.5] and fallback.tolist() == [
        False,
        False,
        True,
    ]  # すべて0は置き換えとしない


def test_weighted_cluster_variance_matches_the_influence_function_of_the_task_mean_difference():
    # 課題ごとの平均の差（提案 − 自由記述）は，重み 1/件数 の最小二乗法の係数に等しい．
    # 課題は (t1: 2件, t2: 1件) が提案，(t3: 2件, t4: 1件) が自由記述
    buyer = ["b1", "b1", "b2", "b1", "b1", "b2"]
    owner = ["o1", "o2", "o1", "o2", "", "o1"]
    role = np.array([1, 1, 1, 0, 0, 0], dtype=float)
    y = np.array([2.0, 4.0, 6.0, 1.0, 3.0, 5.0])
    m = np.array([2, 2, 1, 2, 2, 1], dtype=float)
    fit = stats.cluster_robust_ols(
        y,
        {"role": role},
        {"buyer": buyer, "owner": owner},
        target="role",
        weights=1 / m,
    )
    assert fit["estimate"] == pytest.approx((3 + 6) / 2 - (2 + 5) / 2)
    # 推定関数 ψ_i = w_i e_i (D_i/W_提案 − (1 − D_i)/W_自由記述) を別に計算する
    w = 1 / m
    means = {g: (w * y)[role == g].sum() / w[role == g].sum() for g in (0.0, 1.0)}
    e = y - np.array([means[g] for g in role])
    psi = w * e * np.where(role == 1, 1 / w[role == 1].sum(), -1 / w[role == 0].sum())

    def part(labels):
        keys = [lab if lab else f"single{i}" for i, lab in enumerate(labels)]
        sums = {}
        for k_, v in zip(keys, psi, strict=True):
            sums[k_] = sums.get(k_, 0.0) + v
        g = len(sums)
        return g / (g - 1) * 5 / 4 * sum(v * v for v in sums.values())

    va, vb = part(buyer), part(owner)
    vab = part([f"{x}|{o}" if o else "" for x, o in zip(buyer, owner, strict=True)])
    expected, fallback = stats.cgm_combine(va, vb, vab)
    assert fit["se"] ** 2 == pytest.approx(expected) and fit["fallback"] == fallback
    assert fit["df"] == 1  # 購入検討者2人，値を持つ使用経験者2人


# --- 研究1（A4） ------------------------------------------------------------------------


def _resp(owner_id: str, mention: str, consistency: str, order: str = "") -> dict:
    return {
        "owner_id": owner_id,
        "mention_id": mention,
        "consistency": consistency,
        "study_order": order,
    }


def test_study1_rows_give_the_share_wilson_interval_difference_coverage_and_main_counts():
    rows = [
        _resp("o1", "m1", "consistent", "owner_first"),
        _resp("o2", "m1", "consistent", "answer_first"),
        _resp("o3", "m1", "consistent", "answer_first"),
        _resp("o4", "m1", "inconsistent", "owner_first"),
        _resp("o5", "m1", "not_experienced"),
        _resp("o6", "m1", "not_experienced"),
        _resp("o1", "m2", "not_experienced", "owner_first"),
        _resp("o1", "m3", "consistent", "owner_first"),
        _resp("o2", "m3", "consistent", "answer_first"),
    ]
    labels = {
        "m1": ["same", "same", "different", "undecidable", "unrelated", None],
        "m2": ["same"],
        "m3": [],
    }
    mentions = [
        study1.mention_row(
            {"mention_id": m}, [r for r in rows if r["mention_id"] == m], labels[m]
        )
        for m in ("m1", "m2", "m3")
    ]
    m1, m2, m3 = mentions
    assert (m1["consistent"], m1["inconsistent"], m1["not_experienced"]) == (
        3,
        1,
        2,
    )  # 経験していないは分母に含めない
    assert m1["same_share"] == 0.75 and (
        m1["same_low"],
        m1["same_high"],
    ) == stats.wilson(3, 4)
    assert m1["posted_n"] == 3 and m1["posted_share"] == pytest.approx(
        2 / 3
    )  # 判断できない・述べていない・未確定は数えない
    assert m1["posted_pending"] == 1 and m1["posted_unrelated"] == 1
    assert m1["difference"] == pytest.approx(
        2 / 3 - 0.75
    )  # 投稿済みのレビューの集計 − 回答の割合
    assert m1["opposite_any"] == 1 and m1["no_posted_but_answer"] == 0
    assert (
        m1["same_owner_first"],
        m1["answers_owner_first"],
        m1["same_answer_first"],
        m1["answers_answer_first"],
    ) == (1, 2, 2, 2)
    assert (
        m2["same_share"] is None
        and m2["posted_share"] == 1.0
        and m2["difference"] is None
    )  # 回答がなければ差は求めない
    assert (
        m3["posted_share"] is None
        and m3["difference"] is None
        and m3["no_posted_but_answer"] == 1
    )
    result = study1.summarize(mentions, rows)
    assert result["coverage"] == {
        "direct": 2,
        "posted": 2,
        "both": 1,
        "posted_no_mention": 1,
    }
    assert result["coverage_share"]["posted"]["share"] == pytest.approx(2 / 3)
    assert result["main"] == {"no_posted_but_answer": 1, "opposite_any": 1}
    assert result["distribution"]["same_share"]["median"] == pytest.approx(0.875)
    assert result["distribution"]["difference"]["n"] == 1
    assert result["distribution"]["posted_n"]["histogram"] == {0: 1, 1: 1, 3: 1}
    assert result["distribution"]["answers"]["histogram"] == {0: 1, 2: 1, 4: 1}
    pooled = result["pooled"]
    assert (pooled["k"], pooled["n"], pooled["owners"], pooled["mentions"]) == (
        5,
        6,
        4,
        2,
    )
    assert (
        pooled["low"] <= 5 / 6 <= pooled["high"] <= 1.0
        and pooled["method"] == "cgm"
        and pooled["fallback"] in (True, False)
    )
    fit = stats.cluster_robust_ols(
        [1, 1, 1, 0, 1, 1],
        {},
        {
            "owner": ["o1", "o2", "o3", "o4", "o1", "o2"],
            "mention": ["m1", "m1", "m1", "m1", "m3", "m3"],
        },
    )
    assert (
        pooled["interval"]["se"] == pytest.approx(fit["se"])
        and pooled["interval"]["df"] == 1
    )  # min(4, 2) − 1
    assert (
        result["by_order"]["owner_first"]["k"] == 2
        and result["by_order"]["owner_first"]["n"] == 3
    )
    assert (
        result["by_order"]["answer_first"]["share"] == 1.0
        and result["by_order"][""]["n"] == 0
    )
    assert (
        "使用経験者と記述箇所の二元のクラスタに頑健な分散"
        in result["method"]["pooled_interval"]
    )
    labels_out = {
        r["key"]: r for r in study1.summary_rows({**result, "mentions_excluded": 0})
    }
    assert (
        labels_out["pooled_same_share"]["label"]
        == "同じ経験をしたと回答した人の割合（全体）"
    )
    assert labels_out["no_posted_but_answer"]["value"] == 1


def test_study1_from_records_uses_the_final_posted_judgments_and_shows_on_the_owner_page(
    conn, settings
):
    material_id = study2_planning.plan(conn, demo.setup(conn)["experiment_id"])[
        "slots"
    ][0]["material_id"]
    exp = owner.create_owner_plan(
        conn, name="A4", material_id=material_id, conditions={}
    )
    page = owner._page_from_snapshot(conn, owner.owner_plan(conn, exp)["snapshot_id"])
    target = next(mid for mid, m in page["mentions"].items() if m["key"] == "p1m4")
    for value in ("content", "content", "opposite", "not_experienced"):
        _owner(conn, exp, {target: value})

    def rule(row):
        if row["mention"] == "p1m4":
            return "same" if row["review"] == "レビュー2" else "different"
        return "unrelated"

    for pass_ in ("1", "2"):
        study1_posted.import_posted_pass(
            conn,
            material_id,
            pass_,
            _fill(study1_posted.posted_sheet(conn, material_id, pass_), "label", rule),
        )
    result = owner.a1_analysis(conn, exp)
    row = next(m for m in result["mentions"] if m["mention_key"] == "p1m4")
    assert (row["consistent"], row["inconsistent"], row["not_experienced"]) == (2, 1, 1)
    assert row["same_share"] == pytest.approx(2 / 3) and row["posted_share"] == 0.5
    assert row["difference"] == pytest.approx(0.5 - 2 / 3)
    assert result["coverage"] == {
        "direct": 1,
        "posted": 1,
        "both": 1,
        "posted_no_mention": len(page["mentions"]) - 1,
    }
    assert result["main"]["opposite_any"] == 1 and result["owners"] == 4
    assert result["by_order"][""]["n"] == 3  # 単独の招待は「研究1だけ」
    research = TestClient(create_app(settings))
    core_recruitment.close_recruitment(conn, exp, "owner")
    text = research.get(f"/research/owner/{exp}").text
    for label in (
        "同じ経験をしたと回答した人の割合",
        "投稿済みのレビューの集計との差",
        "情報が得られた記述箇所の割合",
        "投稿済みのレビューでは得られず，回答では得られた記述箇所",
        "反対の内容を表す文を選んだ人が一人以上いた記述箇所",
        "研究2の回答より先か後かで分けた割合",
        "a1-summary.csv",
    ):
        assert label in text, label
    csv_text = research.get(f"/research/owner/{exp}/a1-mentions.csv").text.lstrip("﻿")
    assert (
        csv_text.startswith("experiment_id,product,mention_key") and "p1m4" in csv_text
    )
    assert research.get(f"/research/owner/{exp}/a1-summary.csv").status_code == 200


def test_study1_cli_combines_plans_and_writes_tables(conn, settings, tmp_path, capsys):
    result = demo.setup(conn)
    slots = study2_planning.plan(conn, result["experiment_id"])["slots"]
    exps = [
        owner.create_owner_plan(
            conn, name=f"A4-{i}", material_id=s["material_id"], conditions={}
        )
        for i, s in enumerate(slots)
    ]
    out = tmp_path / "summary.csv"
    capsys.readouterr()
    args = ["--db", str(settings.db_path), "owner", "a1"]
    for e in exps:
        args += ["--experiment", e]
    assert cli.main([*args, "--table", "a1-summary", "--out", str(out)]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["experiment_ids"] == exps and printed["mentions_total"] == sum(
        len(
            owner._page_from_snapshot(conn, owner.owner_plan(conn, e)["snapshot_id"])[
                "mentions"
            ]
        )
        for e in exps
    )
    with open(out, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert rows[0]["key"] == "mentions_total" and {r["key"] for r in rows} >= {
        "coverage_posted",
        "opposite_any",
    }


# --- 研究2（G1）：作成時間 -----------------------------------------------------------------


def _task(buyer, method, slot, phase, status, sec, questions=1):
    return {
        "buyer": buyer,
        "condition": method,
        "slot_ord": slot,
        "phase": phase,
        "status": status,
        "task_sec": sec,
        "questions": questions,
    }


def _pair(buyer, d, role_slot, role_phase, free_sec=300.0):
    return [
        _task(
            buyer, "role", role_slot, role_phase, "completed", free_sec * math.exp(d)
        ),
        _task(buyer, "free_text", 1 - role_slot, 3 - role_phase, "completed", free_sec),
    ]


def test_creation_time_uses_completed_tasks_and_the_time_limit_only_in_the_censored_analysis():
    tasks = [
        *_pair("b1", -0.3, 1, 2),
        *_pair("b2", -0.1, 0, 2),
        *_pair("b3", -0.2, 1, 1),
        *_pair("b4", -0.4, 0, 1),
    ]
    tasks += [
        _task("b5", "role", 1, 1, "time_limit", 480.0, 2),
        _task("b5", "free_text", 0, 2, "completed", 300.0, 3),
    ]
    tasks += [
        _task("b6", "role", 0, 1, "not_started", None, 0),
        _task("b6", "free_text", 1, 2, "not_started", None, 0),
    ]
    result = study2.time_analysis(tasks, 480.0)
    role = result["by_method"]["role"]
    assert (role["completed"]["k"], role["completed"]["n"]) == (
        4,
        5,
    )  # 制限時間で終えた課題は未完了
    assert role["incomplete"] == {"time_limit": 1} and role["questions_total"] == 6
    assert result["by_method"]["free_text"]["completed"]["share"] == 1.0
    main = result["main"]
    assert (
        main["buyers"] == 4
        and main["estimate"] == pytest.approx(-0.25)
        and main["se"] == pytest.approx(0.1)
    )
    assert main["p"] == pytest.approx(1 - 2 * math.atan(2.5) / math.pi, abs=1e-9)
    assert (
        main["ratio"] == pytest.approx(math.exp(-0.25))
        and not main["significant_shorter"]
    )
    censored = result["censored"]
    assert censored["buyers"] == 5
    b5 = next(r for r in result["buyers_censored"] if r["buyer"] == "b5")
    assert (
        b5["d"] == pytest.approx(math.log(480 / 300)) and b5["censored"] == 1
    )  # 制限時間に置き換える
    assert result["condition"] is False and result["incomplete_tasks"] == 1


def test_condition_1_needs_a_significant_shortening_in_both_analyses():
    rng = np.random.default_rng(5)
    tasks = []
    for k in range(8):
        tasks += _pair(f"b{k}", -0.3 + rng.normal(0, 0.05), k % 2, 1 + (k // 2) % 2)
    both = study2.time_analysis(tasks, 480.0)
    assert (
        both["main"]["significant_shorter"]
        and both["censored"]["significant_shorter"]
        and both["condition"] is True
    )
    for k in range(
        3
    ):  # 制限時間で終えた提案の方式の課題が多いと，打ち切りの分析で短縮が保たれない
        tasks += [
            _task(f"t{k}", "role", k % 2, 1, "time_limit", 480.0),
            _task(f"t{k}", "free_text", 1 - k % 2, 2, "completed", 60.0),
        ]
    mixed = study2.time_analysis(tasks, 480.0)
    assert mixed["main"]["significant_shorter"] and mixed["main"]["buyers"] == 8
    assert not mixed["censored"]["significant_shorter"] and mixed["condition"] is False


# --- 研究2：必要な情報が得られた割合と回答時間 ------------------------------------------------


def _frames() -> list[dict]:
    return [
        _frame(
            "f1",
            "b1",
            1,
            "role",
            "insufficient",
            "success",
            "o1",
            60.0,
            "r1",
            "passage",
            "owner_first",
        ),
        _frame("f2", "b1", 1, "role", "unwritten", "no_question"),
        _frame(
            "f3",
            "b2",
            2,
            "role",
            "insufficient",
            "unable",
            "o2",
            40.0,
            "r3",
            "attribute",
            "answer_first",
        ),
        _frame(
            "f4",
            "b2",
            2,
            "role",
            "unwritten",
            "success",
            "o1",
            None,
            "r4",
            "attribute",
            "owner_first",
            "time_limit",
        ),
        _frame(
            "f5",
            "b2",
            2,
            "role",
            "unwritten",
            "not_assigned",
            request="r5x",
            start="passage",
        ),
        _frame(
            "g1",
            "b1",
            2,
            "free_text",
            "insufficient",
            "partial",
            "o2",
            90.0,
            "r5",
            order="answer_first",
        ),
        _frame(
            "g2",
            "b1",
            2,
            "free_text",
            "unwritten",
            "success",
            "o2",
            90.0,
            "r5",
            order="answer_first",
        ),
        _frame(
            "g3",
            "b2",
            1,
            "free_text",
            "insufficient",
            "declined",
            "o1",
            20.0,
            "r7",
            order="owner_first",
        ),
        _frame("g4", "b2", 1, "free_text", "unwritten", "not_collected", request="r8"),
        _frame("g5", "b2", 1, "free_text", "insufficient", "no_question"),
    ]


def test_information_rate_counts_missing_reasons_types_starts_and_four_missing_sensitivities():
    frames = [
        *_frames(),
        _frame("f6", "b1", 1, "role", "insufficient", "pending", "o1", None, "r6"),
        _frame("x1", "b3", 1, "role", "insufficient", "incomplete"),
    ]
    result = study2.info_analysis(frames)
    role, free = result["by_method"]["role"], result["by_method"]["free_text"]
    assert (role["k"], role["n"], free["k"], free["n"]) == (
        2,
        4,
        1,
        4,
    )  # 欠測と未確定と対象外は分母に含めない
    assert (
        role["missing"] == 1
        and role["missing_share"] == pytest.approx(1 / 5)
        and role["undetermined"] == 1
    )
    assert (
        role["missing_reasons"]
        == {"not_assigned": 1, "not_collected": 0, "withheld": 0}
        and free["missing_reasons"]["not_collected"] == 1
    )
    assert role["failures"] == {
        "no_question": 1,
        "unable": 1,
        "declined": 0,
        "partial": 0,
        "answer_none": 0,
    }
    assert free["failures"] == {
        "no_question": 1,
        "unable": 0,
        "declined": 1,
        "partial": 1,
        "answer_none": 0,
    }
    assert (
        role["by_kind"]["insufficient"]["k"] == 1
        and role["by_kind"]["insufficient"]["n"] == 2
    )
    assert (
        free["by_kind"]["insufficient"]["k"],
        free["by_kind"]["insufficient"]["n"],
    ) == (0, 3)
    assert free["by_kind"]["unwritten"]["low"] == stats.wilson(1, 1)[0]
    assert result["main"]["difference"] == pytest.approx(0.25)
    assert (
        result["main"]["low"] <= 0.25 <= result["main"]["high"]
        and result["main"]["method"] == "cgm"
    )
    decided = [f for f in frames if f["status"] in study2.FINAL]
    fit = stats.cluster_robust_ols(
        [float(f["status"] == "success") for f in decided],
        {"role": [float(f["condition"] == "role") for f in decided]},
        {
            "buyer": [f["buyer"] for f in decided],
            "owner": [f["owner"] for f in decided],
        },
        target="role",
    )
    assert fit["estimate"] == pytest.approx(0.25)  # 割合の差は回帰の係数に等しい
    assert (
        result["main"]["low"] == pytest.approx(fit["low"])
        and result["main"]["fallback"] == fit["fallback"]
    )
    assert (
        result["main"]["half_width"] == pytest.approx(fit["half_width"])
        and result["main"]["interval"]["df"] == 1
    )
    s = result["sensitivity"]
    assert s["missing_fail"]["difference"] == pytest.approx(0.4 - 0.2)
    assert s["missing_success"]["difference"] == pytest.approx(0.6 - 0.4)
    assert s["role_fail_free_success"]["difference"] == pytest.approx(
        0.0
    )  # 方式に偏った欠測の下限
    assert s["role_success_free_fail"]["difference"] == pytest.approx(0.4)  # 上限
    assert s["partial_ok"]["difference"] == pytest.approx(0.0)
    assert s["completed_only"]["role"] == pytest.approx(
        1 / 3
    )  # 制限時間で終えた課題の f4 を除く
    assert (
        result["starts"]["passage"]["k"] == 1
        and result["starts"]["attribute"]["n"] == 2
    )
    assert result["starts"]["no_question"]["n"] == 1
    assert result["condition"] == (result["main"]["low"] > -0.10)


def test_burden_sums_shown_questions_once_imputes_missing_times_and_divides_by_the_items():
    result = study2.burden_analysis(_frames())
    tasks = {(t["buyer"], t["condition"]): t for t in result["tasks"]}
    # 提案：b1 は 60秒と質問なし（0秒）を2件で割る．b2 は 40秒と，記録のない時間と割り付け漏れを提案の平均 50秒で補う
    assert tasks[("b1", "role")]["per_item_sec"] == pytest.approx(30.0)
    assert (
        tasks[("b2", "role")]["per_item_sec"] == pytest.approx(140 / 3)
        and tasks[("b2", "role")]["imputed"] == 2
    )
    # 自由記述：同じ質問（r5）に結びついた二つの知りたい情報は，回答時間を一度だけ数える
    assert tasks[("b1", "free_text")]["per_item_sec"] == pytest.approx(45.0)
    # 回答しない（20秒）を含め，回収漏れは自由記述の平均 55秒で補い，質問なしは0秒
    assert tasks[("b2", "free_text")]["per_item_sec"] == pytest.approx(25.0)
    assert result["role"] == pytest.approx((30 + 140 / 3) / 2) and result[
        "free_text"
    ] == pytest.approx(35.0)
    assert result["difference"] == pytest.approx((30 + 140 / 3) / 2 - 35)
    assert (
        result["low"] <= result["difference"] <= result["high"]
        and result["method"] == "cgm"
    )
    assert result["high"] - result["low"] == pytest.approx(2 * result["half_width"])
    assert result["by_method"]["role"]["imputed"] == {
        "time_not_recorded": 1,
        "not_assigned": 1,
    }
    assert result["by_method"]["free_text"]["imputed"] == {"not_collected": 1}
    assert result["sensitivity"]["role_imputed_with"] == 90.0
    assert result["sensitivity"]["role"] == pytest.approx(
        (30 + 220 / 3) / 2
    )  # 提案の欠測を最大の 90秒で補う
    assert result["condition"] == (result["high"] < 30)


def test_the_decision_needs_all_three_conditions():
    assert study2.decide(True, True, True) == {
        "conditions": {"time": True, "information": True, "burden": True},
        "improved": True,
        "label": "改善を確認",
        "undetermined": [],
    }
    assert (
        study2.decide(False, True, True)["label"] == "方式全体の改善は確定できなかった"
    )
    unknown = study2.decide(True, None, True)
    assert not unknown["improved"] and unknown["undetermined"] == ["information"]


def test_auxiliary_survey_agreement_merges_partial_and_not_obtained_and_counts_shown_and_collected():
    def row(method, shown, judgment, level):
        return {
            "condition": method,
            "shown": shown,
            "judgment": judgment,
            "answer_level": level,
        }

    rows = [
        row("role", 1, "obtained", "match"),
        row("role", 1, "partial", "match"),
        row("role", 0, "", "match"),
        row("free_text", 1, "not_obtained", "none"),
        row("free_text", 1, "obtained", "partial"),
        row("free_text", 1, "partial", ""),
    ]
    result = study2.survey_summary(rows)
    assert (
        result["role"]["k"],
        result["role"]["n"],
        result["role"]["eligible"],
        result["role"]["shown"],
    ) == (1, 2, 3, 2)
    assert result["free_text"]["share"] == pytest.approx(
        1 / 3
    )  # 分母は判断を回収できた知りたい情報
    a = result["agreement"]
    assert (a["n"], a["agree"], a["share"], a["unscored"]) == (4, 2, 0.5, 1)
    assert a["kappa"] == pytest.approx(0.0)  # 観測の一致 0.5，偶然の一致 0.5
    assert a["table"] == {
        "obtained|obtained": 1,
        "obtained|not_obtained": 1,
        "not_obtained|obtained": 1,
        "not_obtained|not_obtained": 1,
    }
    adequacy = study2.adequacy_summary(
        [
            {"condition": "role", "adequacy_class": c}
            for c in ("first", "later_only", "none", "no_question", "pending", "")
        ]
    )
    assert (
        adequacy["role"]["k"],
        adequacy["role"]["n"],
        adequacy["role"]["first"],
        adequacy["role"]["later_only"],
    ) == (2, 4, 1, 1)
    order = study2.order_summary(_frames())
    assert (order["role"]["owner_first"]["k"], order["role"]["owner_first"]["n"]) == (
        2,
        2,
    )
    assert (
        order["free_text"]["answer_first"]["seconds_mean"] == 90.0
        and order["role"]["answer_first"]["k"] == 0
    )


# --- 記録から：制限時間，分析の表，画面 ---------------------------------------------------


def test_a_task_ended_by_the_time_limit_is_incomplete_in_the_records_and_the_summary(
    conn, monkeypatch
):
    exp = _timed_plan(conn)
    sid = _buyer_start(conn, exp)
    trial.complete_brief(conn, sid, 1)
    _later(monkeypatch, 8.5)
    assert (
        trial.current_step(conn, sid) == "rating"
        and trial.task_end(conn, sid, 1) == "time_limit"
    )
    rows = {
        r["phase"]: r for r in scoring.phase_rows(conn, exp) if r["session_id"] == sid
    }
    assert (
        rows[1]["confirmed"] == 1
        and rows[1]["completed"] == 0
        and rows[1]["task_status"] == "time_limit"
    )
    assert rows[2]["task_status"] == "not_started" and rows[2]["started"] == 0
    h4 = scoring.summary(conn, exp)["h4"]["role"]
    assert (
        h4["n"] == 0 and h4["time_limit_phases"] == 1 and h4["unconfirmed_phases"] == 1
    )  # 作成時間に含めない
    assert scoring.paired(conn, exp)["h4"]["n"] == 0
    tasks = study2.task_rows(conn, exp)
    result = study2.time_analysis(tasks, 480.0)
    assert result["by_method"]["role"]["completed"]["k"] == 0 and result["by_method"][
        "role"
    ]["incomplete"] == {"time_limit": 1}


def test_an_abandoned_task_past_its_deadline_is_read_as_ended_by_the_time_limit_without_writing(
    conn, monkeypatch
):
    exp = _timed_plan(conn)
    sid = _buyer_start(conn, exp)
    trial.complete_brief(conn, sid, 1)  # 商品ページを表示した
    view = study2_pages.page(conn, study2_invitations.get_session(conn, sid), 1)
    mention = next(
        mid
        for mid, m in view["mentions"].items()
        if "モーターのうなり" in m["target_text"]
    )
    kept = trial.set_buyer_detail(conn, sid, 1, mention, [], cases={}, forms=[])
    trial.confirm_request(conn, sid, 1, kept, 0)
    trial.set_buyer_detail(
        conn,
        sid,
        1,
        next(
            mid for mid, m in view["mentions"].items() if "カタカタ" in m["target_text"]
        ),
        [],
        cases={},
        forms=[],
    )  # 確認していない候補は質問にしない

    # 制限時間の前：実施中．分析から除き，件数を示す
    _later(monkeypatch, 3)
    rows = {
        r["phase"]: r for r in scoring.phase_rows(conn, exp) if r["session_id"] == sid
    }
    assert (
        rows[1]["task_status"] == "in_progress"
        and rows[1]["confirmed"] == 0
        and rows[1]["task_sec"] is None
    )
    assert {
        f["status"]
        for f in scoring.frame_rows(conn, exp)
        if f["session_id"] == sid and f["phase"] == 1
    } == {"incomplete"}
    time = study2.time_analysis(study2.task_rows(conn, exp), 480.0)
    assert (
        time["by_method"]["role"]["started"] == 0
        and time["by_method"]["role"]["in_progress"] == 1
    )
    assert time["in_progress_tasks"] == 1
    info = study2.info_analysis(study2.frame_analysis_rows(conn, exp))
    assert (
        info["by_method"]["role"]["in_progress"] == 4
        and info["by_method"]["role"]["n"] == 0
    )

    # 画面を閉じたまま制限時間を過ぎた：サーバで打ち切る機会がなくても，制限時間で終えた未完了の課題として読む
    _later(monkeypatch, 8.5)
    assert (
        trial.task_end(conn, sid, 1) == ""
        and trial.effective_end(conn, sid, 1) == "time_limit"
    )
    rows = {
        r["phase"]: r for r in scoring.phase_rows(conn, exp) if r["session_id"] == sid
    }
    assert (
        rows[1]["task_status"] == "time_limit"
        and rows[1]["completed"] == 0
        and rows[1]["task_sec"] == 8 * 60
    )
    units = scoring.mapping_units(
        conn, exp
    )  # 制限時間までに確定した質問だけを対応づけの対象にする
    assert [u["end"] for u in units] == ["time_limit"] and len(units) == 1
    map_questions(conn, exp, lambda row: "n2")
    frames = {
        f["need_key"]: f
        for f in scoring.frame_rows(conn, exp)
        if f["session_id"] == sid and f["phase"] == 1
    }
    assert (
        frames["n2"]["status"] == "not_assigned"
        and frames["n3"]["status"] == "no_question"
    )  # 分母に入る
    tasks = study2.task_rows(conn, exp)
    time = study2.time_analysis(tasks, 480.0)
    assert time["by_method"]["role"]["completed"]["n"] == 1 and time["by_method"][
        "role"
    ]["incomplete"] == {"time_limit": 1}
    assert time["incomplete_tasks"] == 1 and time["in_progress_tasks"] == 0
    rows = study2.frame_analysis_rows(conn, exp)
    info = study2.info_analysis(rows)
    assert (
        info["by_method"]["role"]["n"] == 3
        and info["by_method"]["role"]["missing"] == 1
    )  # n3〜n5 は質問なし
    assert {
        f["task_status"] for f in rows if f["buyer"] == sid and f["phase"] == 1
    } == {"time_limit"}
    # 打ち切りの分析に含める：自由記述の課題を終えると，提案の方式の時間を制限時間に置き換える
    tasks = [
        t
        if t["condition"] == "role"
        else {**t, "status": "completed", "task_sec": 300.0}
        for t in tasks
    ]
    assert study2.time_analysis(tasks, 480.0)["buyers_censored"][0]["role_sec"] == 480.0
    assert (
        conn.execute(
            "SELECT COUNT(*) AS n FROM trial_event WHERE session_id = ? AND name = 'task_confirmed'",
            (sid,),
        ).fetchone()["n"]
        == 0
    )  # 分析は記録を書かない


def _pipeline(conn) -> tuple[str, dict]:
    """二人の購入検討者，対応づけ，使用経験者の回答（示した時刻を残す），必須情報の固定と2回の採点."""
    exp = _within_plan(conn)
    made = _two_buyers(conn, exp)
    map_questions(conn, exp, _rule(made))
    for slot in (0, 0, 1):
        sid = answer.start_answer_session(
            conn, answer.create_answer_invite(conn, exp, slot_ord=slot)
        )["id"]
        for item in answer.queue(conn, sid):
            answer.mark_shown(conn, sid, item["id"])
            if "ごみ捨て" in item["text"]:
                answer.decline(conn, sid, item["id"])
            else:
                answer.save_answer(
                    conn, sid, item["id"], gate="can", text="回答：気にならない"
                )
        answer.finish(conn, sid)
    scoring.import_rubric(
        conn,
        exp,
        [
            {**r, "required": "必須", "examples": "例"}
            for r in scoring.rubric_rows(conn, exp)
        ],
    )
    scoring.freeze_rubric(conn, exp)
    for pass_ in ("1", "2"):
        sheet = scoring.answer_score_sheet(conn, exp, pass_)
        scoring.import_answer_scores(
            conn,
            exp,
            pass_,
            _fill(
                sheet,
                "level",
                lambda r: "match" if "ポンプ" in r["need"] else "partial",
            ),
        )
    from review_study.privacy import answer_review

    answer_review.import_rows(
        conn,
        exp,
        [{**r, "personal_info": "no"} for r in answer_review.sheet(conn, exp)],
    )
    return exp, made


def test_the_analysis_runs_on_records_exports_tables_and_shows_the_conditions(
    conn, clock, settings, tmp_path, capsys
):
    exp, made = _pipeline(conn)
    result = study2.analyze(conn, exp)
    frames = [f for f in result["frames"] if f["status"] in study2.ANSWERED]
    assert frames and all(
        f["owner"] and f["seconds"] and f["seconds"] > 0 for f in frames
    )  # 示した時刻からの回答時間
    assert {f["start"] for f in frames if f["condition"] == "role"} == {"passage"}
    assert (
        result["information"]["by_method"]["role"]["k"] == 1
    )  # ポンプの音の質問への回答
    assert (
        result["burden"]["by_method"]["free_text"]["questions_timed"] == 2
    )  # 辞退した質問の時間も含める
    assert result["decision"]["label"] in study2.DECISION_LABELS.values()
    assert result["adequacy"] is not None and result["survey"]["role"]["eligible"] == 2
    # 表は一つの分析に一つ．CLI と画面で書き出す
    out = tmp_path / "decision.csv"
    capsys.readouterr()
    assert (
        cli.main(
            [
                "--db",
                str(settings.db_path),
                "score",
                "table",
                "--experiment",
                exp,
                "--name",
                "analysis-decision",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    with open(out, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert [r["key"] for r in rows] == ["time", "information", "burden", "decision"]
    capsys.readouterr()
    assert (
        cli.main(
            ["--db", str(settings.db_path), "score", "analysis", "--experiment", exp]
        )
        == 0
    )
    printed = json.loads(capsys.readouterr().out)
    assert (
        printed["decision"]["label"]
        and "frames" not in printed
        and printed["settings"]["interval"] == "cgm"
    )
    research = TestClient(create_app(settings))
    for name in study2.TABLES:
        response = research.get(f"/research/experiments/{exp}/{name}.csv")
        assert response.status_code == 200 and response.text.lstrip("﻿").startswith(
            study2.TABLES[name][1][0]
        ), name
    core_recruitment.close_recruitment(conn, exp, "buyer")
    core_recruitment.close_recruitment(conn, exp, "answer")
    page = research.get(f"/research/experiments/{exp}/analysis").text
    for label in (
        "必要な情報が得られた割合",
        "知りたい情報1件あたりの回答時間",
        "方式全体の判断",
        "完了した課題の割合",
        "書かれているが足りない",
        "書かれていない",
        "必要な情報が得られなかった理由",
        "提案の方式の質問の起点",
        "感度分析",
        "購入検討者が「得られた」を選んだ割合",
        "使用経験者が研究1が先",
    ):
        assert label in page, label
    assert "協議前の一致率" not in page and "1名だけ採点" not in page


def test_a_legacy_within_plan_keeps_the_old_analysis_screen(conn, settings):
    exp = _within_plan(conn)
    legacy_plan(conn, exp)
    core_recruitment.close_recruitment(conn, exp, "buyer")
    research = TestClient(create_app(settings))
    page = research.get(f"/research/experiments/{exp}/analysis")
    assert page.status_code == 200
    assert (
        "協議前の一致率" in page.text
        and "課題時間の中央値" in page.text
        and "方式全体の判断" not in page.text
    )
    assert scoring.table(conn, exp, "analysis-info")[
        1
    ]  # 以前の計画の記録も分析の表で読める


def test_two_way_interval_is_undetermined_with_only_one_observed_owner():
    result = stats.cluster_robust_ols(
        [0, 1, 1, 0],
        {"method": [0, 0, 1, 1]},
        {"buyer": ["a", "b", "c", "d"], "owner": ["one", "one", "", ""]},
        target="method",
    )
    assert result["estimate"] == pytest.approx(0)
    assert result["low"] is None and result["high"] is None
    assert result["dropped_dimensions"] == ["owner"]


def test_study1_answerable_share_potential_time_survey_and_criteria(monkeypatch):
    from review_study.studies.study1 import design as study1_design

    def resp(owner_id, mention, consistency, potential):
        return {
            "owner_id": owner_id,
            "mention_id": mention,
            "consistency": consistency,
            "study_order": "",
            "potential": potential,
            "experiment_id": "e1",
        }

    rows = [
        resp("o1", "m1", "consistent", False),
        resp("o2", "m1", "inconsistent", True),
        resp("o3", "m1", "not_experienced", True),
        resp("o1", "m2", "not_experienced", False),
        resp("o2", "m2", "not_experienced", True),
    ]
    mentions = [
        study1.mention_row(
            {"mention_id": m, "experiment_id": "e1"},
            [r for r in rows if r["mention_id"] == m],
            [],
        )
        for m in ("m1", "m2")
    ]
    m1, m2 = mentions
    assert m1["answerable_share"] == pytest.approx(
        2 / 3
    )  # 経験していないを分母に含める
    assert m2["answerable_share"] == 0.0
    assert m1["potential_answerable_share"] == 0.5 and m1["potential_reports"] == 1
    sessions = [
        {
            "potential": False,
            "seconds_per_element": 10.0,
            "survey_burden": 2,
            "survey_expressible": 4,
            "survey_use": 5,
        },
        {
            "potential": True,
            "seconds_per_element": 20.0,
            "survey_burden": 1,
            "survey_expressible": 5,
            "survey_use": 4,
        },
    ]
    result = study1.summarize(mentions, rows, sessions)
    assert result["answerable"]["median"] == pytest.approx(1 / 3)
    assert result["potential"]["owners"] == 2 and result["potential"]["reports"] == 1
    assert result["time"]["median"] == 15.0
    assert result["survey"]["burden"]["median"] == 1.5
    assert result["criteria"]["both"] is None  # 閾値が未定なら判定しない
    monkeypatch.setattr(study1_design, "A1_ANSWERABLE_MEDIAN_MIN", 0.3)
    monkeypatch.setattr(study1_design, "A1_TIME_MEDIAN_MAX_SECONDS", 12.0)
    crit = study1.summarize(mentions, rows, sessions)["criteria"]
    assert crit["answerable"]["met"] is True and crit["time"]["met"] is False
    assert crit["both"] is False
    keys = {
        r["key"]
        for r in study1.summary_rows(
            study1.summarize(mentions, rows, sessions)
            | {
                "mentions_total": 2,
                "owners": 3,
                "pooled": study1._pooled(rows),
                "not_experienced": 3,
            }
        )
    }
    assert {
        "answerable_median",
        "time_median",
        "potential_owners",
        "survey_burden",
    } <= keys


def test_study1_answerable_share_counts_skipped_elements_as_not_answerable():
    rows = [
        {
            "owner_id": "o1",
            "mention_id": "m1",
            "consistency": "consistent",
            "study_order": "",
            "potential": True,
        },
    ]
    row = study1.mention_row(
        {"mention_id": "m1", "shown": 4, "shown_potential": 2}, rows, []
    )
    assert (
        row["answerable_share"] == 0.25
    )  # 投稿を終えた4人のうち1人だけが答えた（3人は飛ばした）
    assert row["potential_answerable_share"] == 0.5
