"""研究2の規模の試算（G2，D84，D86，D87）と，以前の設計の試算の部品.

現在の設計の試算が，購入検討者12名・知りたい情報4件・使用経験者8名（一人6問）の割り付けを再現すること，
同じ知りたい情報の二つの方式の質問を同じ使用経験者に回さないこと，作成時間の検定が study2 と同じ値になること，
区間が study2 の二元のクラスタに頑健な分散と同じ値になること，帰無仮説のもとで水準を保つこと，
種を固定すれば同じ結果になること，コマンドの出力とヘルプを確かめる．
"""

import json

import numpy as np
import pytest

from review_study import cli
from review_study.analysis import stats
from review_study.legacy import power as legacy_power
from review_study.studies.study2 import analysis as study2
from review_study.studies.study2 import power

# --- 以前の設計（記録として残す試算の部品） ---------------------------------------------


def test_the_t_distribution_and_holm_match_known_values():
    p = stats.t_upper(np.array([2.0, 0.0, -1.0]), np.array([10.0, 7.0, 5.0]))
    assert (
        abs(p[0] - 0.03669) < 1e-4
        and abs(p[1] - 0.5) < 1e-9
        and abs(p[2] - 0.8184) < 1e-3
    )
    rejected = legacy_power.holm(np.array([[0.01, 0.02, 0.2], [0.03, 0.001, 0.012]]))
    assert rejected.tolist() == [[False, False, False], [False, True, True]]


def test_the_earlier_between_design_still_keeps_its_level():
    sc = legacy_power.Scenario(
        p_role=0.45, p_free=0.55, sd_buyer=0, sd_need=0, sd_owner=0
    )
    r = legacy_power.simulate(sc, 30, 0.10, procedure="sequence", reps=3000, seed=3)
    assert r.power_h3 <= 0.04


# --- 現在の設計 ---------------------------------------------------------------------


def test_the_dataset_reproduces_the_allocation_and_keeps_both_methods_of_an_item_apart():
    sc = power.WithinScenario()
    data = power.simulate_dataset(sc, 12, 20, np.random.default_rng(1))
    assert data["owners"] == 8 and data["success"].shape == (20, 12, 2, 2)
    role_product, role_later = power._orders(12)
    assert (
        sorted(zip(role_product.tolist(), role_later.tolist())).count((0, False)) == 3
    )  # 4通りに3名ずつ
    product = np.stack([role_product, 1 - role_product], axis=1)
    for r in range(20):
        load = np.bincount(data["owner"][r].ravel(), minlength=8)
        assert load.sum() == 48 and load.max() <= sc.answer_max
        # 実際の受付と同じく，到着の早い人から上限まで回す．8人に均等とは限らない．
        assert load.mean() == 6
        for prod in (0, 1):
            for k in (0, 1):
                role = {
                    int(data["owner"][r, i, 0, k])
                    for i in range(12)
                    if product[i, 0] == prod
                }
                free = {
                    int(data["owner"][r, i, 1, k])
                    for i in range(12)
                    if product[i, 1] == prod
                }
                assert role and free and not role & free
    assert (
        power.simulate_dataset(power.WithinScenario(), 24, 2, np.random.default_rng(1))[
            "owners"
        ]
        == 16
    )


def test_the_time_test_and_the_cgm_intervals_match_study2():
    sc = power.WithinScenario()
    data = power.simulate_dataset(sc, 12, 6, np.random.default_rng(3))
    time = power._time_condition(data, sc.time_limit_sec)
    ci = power.cgm_intervals(data)
    for r in range(6):
        tasks, frames = power.frames_for_study2(data, r, sc.time_limit_sec)
        for key, censor in (("main", None), ("censored", sc.time_limit_sec)):
            fit = study2.method_effect(
                study2._buyer_differences(tasks, censor_at=censor)
            )
            assert time[f"{key}_estimate"][r] == pytest.approx(fit["estimate"])
            assert bool(time[key][r]) == bool(fit["significant_shorter"])
        y = [float(f["status"] == "success") for f in frames]
        info = study2._info_diff(frames, y)
        burden = study2._burden_estimate(frames, {"role": 120.0, "free_text": 120.0})
        # 配列でまとめた計算は，本分析の区間と同じ値になる
        for key, main in (("info", info), ("burden", burden)):
            assert ci[key][r] == pytest.approx(main["difference"])
            assert ci[f"{key}_low"][r] == pytest.approx(main["low"]) and ci[
                f"{key}_high"
            ][r] == pytest.approx(main["high"])
            assert (
                bool(ci[f"{key}_fallback"][r]) == main["fallback"]
                and ci[f"{key}_df"][r] == main["interval"]["df"]
            )


def test_the_cgm_interval_is_narrower_than_the_two_way_bootstrap_with_few_clusters():
    data = power.simulate_dataset(
        power.WithinScenario(), 12, 4, np.random.default_rng(5)
    )
    ci = power.cgm_intervals(data)
    for r in range(4):
        _, frames = power.frames_for_study2(data, r, 480.0)
        y = [float(f["status"] == "success") for f in frames]
        role = [f["condition"] == "role" for f in frames]
        boot = stats.two_way_bootstrap(
            stats.difference_statistic(
                stats.ratio_statistic(y, role),
                stats.ratio_statistic(y, [not m for m in role]),
            ),
            stats.index_of([f["buyer"] for f in frames]),
            stats.index_of([f["owner"] for f in frames]),
            replicates=500,
            seed=1,
        )
        assert ci["info_half_width"][r] < (boot["high"] - boot["low"]) / 2


def test_the_simulation_keeps_the_time_level_under_the_null_and_reports_each_condition():
    null = power.simulate_within(
        power.WithinScenario(time_ratio=1.0), 12, reps=400, seed=2
    )
    assert null["p_time_main"] <= 0.08 and null["p_time"] <= null["p_time_main"]
    easy = power.simulate_within(
        power.WithinScenario(
            time_ratio=0.5, p_role=0.9, p_free=0.6, answer_diff_sec=-60.0
        ),
        24,
        reps=100,
        seed=2,
    )
    assert (
        easy["p_time"] > 0.9 and easy["p_information"] > 0.5 and easy["p_burden"] > 0.5
    )
    assert easy["p_all"] <= min(easy["p_time"], easy["p_information"], easy["p_burden"])
    small = power.simulate_within(power.WithinScenario(), 12, reps=100, seed=4)
    large = power.simulate_within(power.WithinScenario(), 24, reps=100, seed=4)
    assert large["half_width_information"] < small["half_width_information"]
    assert large["half_width_burden"] < small["half_width_burden"]
    assert small == power.simulate_within(
        power.WithinScenario(), 12, reps=100, seed=4
    )  # 種で決まる
    assert small["margins"] == {
        "information": -0.1,
        "burden_sec": 30.0,
        "alpha_time": 0.05,
    }
    assert (
        small["owners"] == 8
        and small["questions_per_owner"] == 6.0
        and "仮の値" in small["note"]
    )
    with pytest.raises(ValueError):
        power.simulate_within(power.WithinScenario(), 3, reps=10)


def test_the_command_prints_one_row_per_size_and_the_help_works(capsys):
    assert (
        cli.main(
            ["power", "--within", "--n", "12", "16", "--reps", "40", "--p-role", "0.5"]
        )
        == 0
    )
    rows = json.loads(capsys.readouterr().out)
    assert [r["buyers"] for r in rows] == [12, 16] and rows[0]["assumptions"][
        "p_role"
    ] == 0.5
    assert {
        "p_time",
        "p_information",
        "p_burden",
        "p_all",
        "half_width_information",
        "half_width_burden",
        "fallback_information",
        "fallback_burden",
    } <= set(rows[0]) and rows[0]["interval"] == "cgm"
    with pytest.raises(SystemExit) as exc:
        cli.main(["power", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert (
        "--p-spec" not in out
        and "--procedure" not in out
        and "--boot" not in out
        and "三つの条件" in out
    )
