"""統計の計算を独立実装と照合する（参加者データは使わない）．

uv run --package review-study --with statsmodels python study/scripts/verify_statistics.py
"""

from __future__ import annotations

import json

import numpy as np
import statsmodels.api as sm
from scipy.stats import t
from statsmodels.stats.proportion import proportion_confint
from statsmodels.stats.sandwich_covariance import cov_cluster_2groups

from review_study.analysis import stats, time_model


def verify(seed: int = 20261109, cases: int = 100) -> dict:
    rng = np.random.default_rng(seed)
    errors = {"coefficient": 0.0, "variance": 0.0, "time_p": 0.0, "wilson": 0.0}
    fallback = 0
    for index in range(cases):
        n = 120
        a = np.tile(np.arange(12), 10)
        b = rng.integers(0, 8, n)
        method = rng.integers(0, 2, n)
        weights = rng.uniform(0.2, 2, n) if index % 2 else np.ones(n)
        y = rng.normal(size=n) + 0.25 * method
        expected = sm.WLS(y, sm.add_constant(method), weights=weights).fit()
        combined, va, vb = cov_cluster_2groups(expected, a, b, use_correction=True)
        variance = float(combined[1, 1])
        if variance < 0:
            variance = float(max(va[1, 1], vb[1, 1]))
            fallback += 1
        actual = stats.cluster_robust_ols(
            y,
            {"method": method},
            {"buyer": a, "owner": b},
            weights=weights,
            target="method",
        )
        errors["coefficient"] = max(
            errors["coefficient"], abs(actual["estimate"] - expected.params[1])
        )
        errors["variance"] = max(errors["variance"], abs(actual["se"] ** 2 - variance))
        assert actual["df"] == 7
        assert actual["fallback"] == (combined[1, 1] < 0)
        np.testing.assert_allclose(
            actual["half_width"], t.ppf(0.975, 7) * np.sqrt(variance), atol=1e-12
        )
        product = np.tile([-1, 1, -1, 1], 3)
        order = np.tile([-1, -1, 1, 1], 3)
        difference = rng.normal(-0.3, 0.3, 12)
        reference = sm.OLS(
            difference, np.column_stack([np.ones(12), product, order])
        ).fit()
        result = time_model.effect(difference, product, order)
        errors["time_p"] = max(
            errors["time_p"], abs(result["p"] - reference.pvalues[0])
        )
        np.testing.assert_allclose(
            [result["estimate"], result["se"]],
            [reference.params[0], reference.bse[0]],
            atol=1e-12,
        )
        k = index % 31
        errors["wilson"] = max(
            errors["wilson"],
            float(
                np.max(
                    np.abs(
                        np.asarray(stats.wilson(k, 30))
                        - proportion_confint(k, 30, method="wilson")
                    )
                )
            ),
        )
    assert max(errors.values()) < 1e-12, errors
    return {
        "seed": seed,
        "cases": cases,
        "fallback_cases": fallback,
        "max_absolute_errors": errors,
    }


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
