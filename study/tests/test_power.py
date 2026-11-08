"""研究2の規模の試算（G2，D84，D86，D87）と，以前の設計の試算の部品.

現在の設計の試算が，購入検討者12名・知りたい情報4件・使用経験者8名（一人6問）の割り付けを再現すること，
同じ知りたい情報の二つの方式の質問を同じ使用経験者に回さないこと，作成時間の検定が study2 と同じ値になること，
区間が study2 の二元のクラスタ・ブートストラップとおおよそ一致すること，帰無仮説のもとで水準を保つこと，
種を固定すれば同じ結果になること，コマンドの出力とヘルプを確かめる．
"""

import json

import numpy as np
import pytest

from review_study import cli, power, study2

# --- 以前の設計（記録として残す試算の部品） ---------------------------------------------


def test_the_t_distribution_and_holm_match_known_values():
    p = power.t_upper(np.array([2.0, 0.0, -1.0]), np.array([10.0, 7.0, 5.0]))
    assert abs(p[0] - 0.03669) < 1e-4 and abs(p[1] - 0.5) < 1e-9 and abs(p[2] - 0.8184) < 1e-3
    rejected = power.holm(np.array([[0.01, 0.02, 0.2], [0.03, 0.001, 0.012]]))
    assert rejected.tolist() == [[False, False, False], [False, True, True]]


def test_the_earlier_between_design_still_keeps_its_level():
    sc = power.Scenario(p_role=0.45, p_free=0.55, sd_buyer=0, sd_need=0, sd_owner=0)
    r = power.simulate(sc, 30, 0.10, procedure="sequence", reps=3000, seed=3)
    assert r.power_h3 <= 0.04


# --- 現在の設計 ---------------------------------------------------------------------


def test_the_dataset_reproduces_the_allocation_and_keeps_both_methods_of_an_item_apart():
    sc = power.WithinScenario()
    data = power.simulate_dataset(sc, 12, 20, np.random.default_rng(1))
    assert data["owners"] == 8 and data["success"].shape == (20, 12, 2, 2)
    role_product, role_later = power._orders(12)
    assert sorted(zip(role_product.tolist(), role_later.tolist())).count((0, False)) == 3  # 4通りに3名ずつ
    product = np.stack([role_product, 1 - role_product], axis=1)
    for r in range(20):
        load = np.bincount(data["owner"][r].ravel(), minlength=8)
        assert load.sum() == 48 and load.max() - load.min() <= 2  # 一人約6問
        for prod in (0, 1):
            for k in (0, 1):
                role = {int(data["owner"][r, i, 0, k]) for i in range(12) if product[i, 0] == prod}
                free = {int(data["owner"][r, i, 1, k]) for i in range(12) if product[i, 1] == prod}
                assert role and free and not role & free
    assert power.simulate_dataset(power.WithinScenario(), 24, 2, np.random.default_rng(1))["owners"] == 16


def test_the_time_test_matches_study2_and_the_bootstrap_matches_the_main_analysis():
    sc = power.WithinScenario()
    data = power.simulate_dataset(sc, 12, 6, np.random.default_rng(3))
    time = power._time_condition(data, sc.time_limit_sec)
    ci = power.bootstrap_intervals(data, np.random.default_rng(1), replicates=1000)
    ratios = {"info": [], "burden": []}
    for r in range(6):
        tasks, frames = power.frames_for_study2(data, r, sc.time_limit_sec)
        for key, censor in (("main", None), ("censored", sc.time_limit_sec)):
            fit = study2.method_effect(study2._buyer_differences(tasks, censor_at=censor))
            assert time[f"{key}_estimate"][r] == pytest.approx(fit["estimate"])
            assert bool(time[key][r]) == bool(fit["significant_shorter"])
        y = [float(f["status"] == "success") for f in frames]
        info = study2._info_diff(frames, y, replicates=1000, seed=1)
        burden = study2._burden_estimate(frames, {"role": 120.0, "free_text": 120.0}, replicates=1000, seed=1)
        assert ci["info"][r] == pytest.approx(info["difference"]) and ci["burden"][r] == pytest.approx(burden["difference"])
        ratios["info"].append((info["high"] - info["low"]) / (ci["info_high"][r] - ci["info_low"][r]))
        ratios["burden"].append((burden["high"] - burden["low"]) / (ci["burden_high"][r] - ci["burden_low"][r]))
    # 反復を減らしても，区間の幅は本分析の区間とおおよそ一致する
    assert 0.85 < np.mean(ratios["info"]) < 1.15 and 0.85 < np.mean(ratios["burden"]) < 1.15


def test_the_simulation_keeps_the_time_level_under_the_null_and_reports_each_condition():
    null = power.simulate_within(power.WithinScenario(time_ratio=1.0), 12, reps=400, seed=2, boot=50)
    assert null["p_time_main"] <= 0.08 and null["p_time"] <= null["p_time_main"]
    easy = power.simulate_within(
        power.WithinScenario(time_ratio=0.5, p_role=0.9, p_free=0.6, answer_diff_sec=-60.0), 24, reps=100, seed=2, boot=50
    )
    assert easy["p_time"] > 0.9 and easy["p_information"] > 0.5 and easy["p_burden"] > 0.5
    assert easy["p_all"] <= min(easy["p_time"], easy["p_information"], easy["p_burden"])
    small = power.simulate_within(power.WithinScenario(), 12, reps=100, seed=4, boot=50)
    large = power.simulate_within(power.WithinScenario(), 24, reps=100, seed=4, boot=50)
    assert large["half_width_information"] < small["half_width_information"]
    assert large["half_width_burden"] < small["half_width_burden"]
    assert small == power.simulate_within(power.WithinScenario(), 12, reps=100, seed=4, boot=50)  # 種で決まる
    assert small["margins"] == {"information": -0.1, "burden_sec": 30.0, "alpha_time": 0.05}
    assert small["owners"] == 8 and small["questions_per_owner"] == 6.0 and "仮の値" in small["note"]
    with pytest.raises(ValueError):
        power.simulate_within(power.WithinScenario(), 3, reps=10)


def test_the_command_prints_one_row_per_size_and_the_help_works(capsys):
    assert cli.main(["power", "--within", "--n", "12", "16", "--reps", "40", "--boot", "30", "--p-role", "0.5"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["buyers"] for r in rows] == [12, 16] and rows[0]["assumptions"]["p_role"] == 0.5
    assert {"p_time", "p_information", "p_burden", "p_all", "half_width_information", "half_width_burden"} <= set(rows[0])
    with pytest.raises(SystemExit) as exc:
        cli.main(["power", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "--p-spec" not in out and "--procedure" not in out and "三つの条件" in out
