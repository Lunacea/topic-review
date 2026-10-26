"""研究2の検出力のシミュレーション."""

import numpy as np

from review_study import cli, power


def test_the_t_distribution_and_holm_match_known_values():
    p = power.t_upper(np.array([2.0, 0.0, -1.0]), np.array([10.0, 7.0, 5.0]))
    assert abs(p[0] - 0.03669) < 1e-4 and abs(p[1] - 0.5) < 1e-9 and abs(p[2] - 0.8184) < 1e-3
    rejected = power.holm(np.array([[0.01, 0.02, 0.2], [0.03, 0.001, 0.012]]))
    assert rejected.tolist() == [[False, False, False], [False, True, True]]


def test_the_non_inferiority_test_keeps_its_level_when_the_true_loss_equals_the_margin():
    # 変量効果を0にすると，全体の割合の差が基準の確率の差と一致する
    sc = power.Scenario(p_role=0.45, p_free=0.55, sd_buyer=0, sd_need=0, sd_owner=0)
    r = power.simulate(sc, 30, 0.10, procedure="sequence", reps=3000, seed=3)
    assert r.power_h3 <= 0.04


def test_more_buyers_give_more_power_and_the_command_prints_rows(capsys):
    small = power.simulate(power.Scenario(), 8, 0.15, reps=500)
    large = power.simulate(power.Scenario(), 40, 0.15, reps=500)
    assert large.power_h3 > small.power_h3 and large.owners > small.owners
    assert cli.main(["power", "--n", "8", "--delta", "0.2", "--reps", "200", "--procedure", "sequence"]) == 0
    assert '"procedure": "sequence"' in capsys.readouterr().out


def test_the_within_simulation_keeps_its_level_under_the_null_and_gains_power_with_more_needs(capsys):
    null = power.simulate_within(power.WithinScenario(p_spec=0.45, p_blind=0.45, time_ratio=1.0), 20, 20, reps=3000, seed=1)
    assert null["power_h2"] <= 0.05 and null["power_h4"] <= 0.05  # 両側5%・Holm
    few = power.simulate_within(power.WithinScenario(insufficient=2), 20, 20, reps=1000, seed=2)
    many = power.simulate_within(power.WithinScenario(insufficient=6), 20, 20, reps=1000, seed=2)
    assert many["power_h2"] > few["power_h2"]
    assert few["answers_needed"] == 2 * 20 * power.WithinScenario().frames
    assert cli.main(["power", "--within", "--n", "8", "--reps", "200"]) == 0
    assert '"power_h2_and_h4"' in capsys.readouterr().out
