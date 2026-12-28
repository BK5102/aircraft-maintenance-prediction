import math

import numpy as np
import pandas as pd
import pytest

from aircraft_maintenance.scoring import (
    ALWAYS_INSPECT,
    CURVE_COLUMNS,
    NEVER_INSPECT,
    best_threshold,
    candidate_thresholds,
    confusion_at_threshold,
    cost_curve,
    default_cost_ratios,
    no_model_costs,
    standard_metrics,
    summarise_across_seeds,
    thresholds_for_ratios,
    total_cost,
)


def test_confusion_counts_by_hand():
    y = [1, 1, 0, 0, 1]
    p = [0.9, 0.2, 0.6, 0.1, 0.5]
    c = confusion_at_threshold(y, p, 0.5)
    assert c["true_positives"] == 2  # 0.9 and 0.5 (at the threshold counts as inspect)
    assert c["missed"] == 1  # 0.2
    assert c["false_alarms"] == 1  # 0.6
    assert c["true_negatives"] == 1  # 0.1
    assert c["inspected"] == 3
    assert c["n"] == 5


def test_total_cost():
    assert total_cost(3, 7, 50) == 157.0
    assert total_cost(0, 0, 10) == 0.0


def test_candidate_thresholds_cover_inspect_all_and_none():
    t = candidate_thresholds([0.2, 0.4, 0.4, 0.8])
    assert t[0] == 0.0
    assert t[-1] > 1.0
    np.testing.assert_allclose(t[1:-1], [0.3, 0.6])


def test_best_threshold_beats_half_on_asymmetric_example():
    # Problems tend to get scores between 0.2 and 0.45. A threshold of 0.5 misses them all.
    y = np.array([1] * 10 + [0] * 30)
    p = np.concatenate([np.linspace(0.2, 0.45, 10), np.linspace(0.0, 0.3, 30)])
    ratio = 20.0
    t = best_threshold(y, p, ratio)
    c_best = confusion_at_threshold(y, p, t)
    c_half = confusion_at_threshold(y, p, 0.5)
    cost_best = total_cost(c_best["missed"], c_best["false_alarms"], ratio)
    cost_half = total_cost(c_half["missed"], c_half["false_alarms"], ratio)
    assert t < 0.5
    assert cost_best < cost_half
    assert cost_half == 10 * ratio


def test_best_threshold_is_the_minimum_over_a_fine_grid():
    rng = np.random.default_rng(0)
    y = rng.integers(0, 2, 200)
    p = np.clip(0.3 * y + rng.normal(0.35, 0.2, 200), 0, 1)
    for ratio in (5, 20, 100):
        t = best_threshold(y, p, ratio)
        c = confusion_at_threshold(y, p, t)
        best = total_cost(c["missed"], c["false_alarms"], ratio)
        for g in np.linspace(0, 1.001, 2001):
            cg = confusion_at_threshold(y, p, g)
            assert best <= total_cost(cg["missed"], cg["false_alarms"], ratio) + 1e-9


def test_best_threshold_tie_goes_to_lower_threshold():
    # Ratio 1: inspecting both flights or neither both cost 1.
    assert best_threshold([1, 0], [0.5, 0.5], 1.0) == 0.0


def test_high_ratio_inspects_everything():
    y = [1, 0, 0, 0]
    p = [0.1, 0.5, 0.7, 0.9]
    assert best_threshold(y, p, 100) == 0.0


def test_default_ratios_include_exact_points():
    r = default_cost_ratios()
    for x in (5, 10, 20, 50, 100):
        assert x in r
    assert r.min() == 5 and r.max() == 100
    assert np.all(np.diff(r) > 0)


def test_no_model_costs_by_hand():
    y = [1, 1, 1, 0, 0, 0, 0, 0, 0, 0]  # 3 problems, 7 fine flights
    df = no_model_costs(y, ratios=[10, 50])
    always = df[df["model"] == ALWAYS_INSPECT].set_index("cost_ratio")
    never = df[df["model"] == NEVER_INSPECT].set_index("cost_ratio")
    assert always.loc[10, "total_cost"] == 7
    assert always.loc[50, "total_cost"] == 7
    assert always.loc[50, "missed"] == 0
    assert never.loc[10, "total_cost"] == 30
    assert never.loc[50, "total_cost"] == 150
    assert never.loc[50, "false_alarms"] == 0
    assert math.isclose(never.loc[50, "cost_per_flight"], 15.0)
    assert list(df.columns) == ["model", *CURVE_COLUMNS]


def make_scores(seed=0, n=300):
    rng = np.random.default_rng(seed)
    y = rng.integers(0, 2, n)
    p = np.clip(0.35 * y + rng.normal(0.3, 0.18, n), 0, 1)
    return y, p


def test_cost_curve_columns_and_monotonic_behaviour():
    y_val, p_val = make_scores(0)
    y_test, p_test = make_scores(1)
    ratios = default_cost_ratios()
    th = thresholds_for_ratios(y_val, p_val, ratios)
    df = cost_curve(y_test, p_test, th, model="logistic regression")
    assert list(df.columns) == ["model", *CURVE_COLUMNS]
    assert len(df) == len(ratios)
    assert np.all(np.diff(df["cost_ratio"]) > 0)
    # A higher cost for a missed problem never raises the chosen threshold.
    assert np.all(np.diff(df["threshold"]) <= 1e-12)
    # So on the same flights, false alarms never fall and misses never rise.
    assert np.all(np.diff(df["false_alarms"]) >= 0)
    assert np.all(np.diff(df["missed"]) <= 0)
    np.testing.assert_allclose(
        df["total_cost"], df["missed"] * df["cost_ratio"] + df["false_alarms"]
    )
    np.testing.assert_allclose(df["cost_per_flight"], df["total_cost"] / len(y_test))


def test_cost_curve_uses_given_thresholds_not_test_optimum():
    y = [1, 0, 1, 0]
    p = [0.9, 0.8, 0.3, 0.1]
    df = cost_curve(y, p, {10.0: 0.85})
    assert df.loc[0, "threshold"] == 0.85
    assert df.loc[0, "missed"] == 1
    assert df.loc[0, "false_alarms"] == 0


def test_standard_metrics_perfect_and_one_class():
    m = standard_metrics([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9])
    assert m["accuracy"] == 1.0
    assert m["balanced_accuracy"] == 1.0
    assert m["roc_auc"] == 1.0
    assert m["average_precision"] == 1.0
    assert math.isclose(m["brier"], (0.01 + 0.04 + 0.04 + 0.01) / 4)
    one = standard_metrics([1, 1], [0.6, 0.7])
    assert math.isnan(one["roc_auc"])


def test_inputs_are_checked():
    with pytest.raises(ValueError):
        confusion_at_threshold([1, 0], [0.5], 0.5)
    with pytest.raises(ValueError):
        confusion_at_threshold([1, 2], [0.5, 0.5], 0.5)
    with pytest.raises(ValueError):
        best_threshold([1, 0], [np.nan, 0.5], 10)
    with pytest.raises(ValueError):
        best_threshold([1, 0], [0.4, 0.5], 0)


def test_summarise_across_seeds():
    parts = []
    for seed, shift in enumerate([0.0, 0.1, 0.2]):
        parts.append(
            pd.DataFrame(
                {
                    "model": ["a", "a"],
                    "cost_ratio": [10.0, 50.0],
                    "cost_per_flight": [0.3 + shift, 0.5 + shift],
                    "seed": seed,
                }
            )
        )
    out = summarise_across_seeds(pd.concat(parts), value_columns=["cost_per_flight"])
    row = out[out["cost_ratio"] == 10.0].iloc[0]
    assert math.isclose(row["cost_per_flight_mean"], 0.4)
    assert math.isclose(row["cost_per_flight_std"], 0.1)
    assert math.isclose(row["cost_per_flight_min"], 0.3)
    assert math.isclose(row["cost_per_flight_max"], 0.5)
    assert row["n_seeds"] == 3


def test_break_even_interpolates_the_crossing():
    from aircraft_maintenance.scoring import CROSSES, break_even_ratio

    res = break_even_ratio([5, 10, 20, 50], [0.02, 0.01, -0.01, -0.03])
    assert res["status"] == CROSSES
    assert res["break_even"] == pytest.approx(15.0)
    assert len(res["crossings"]) == 1


def test_break_even_when_complex_never_or_always_cheaper():
    from aircraft_maintenance.scoring import (
        COMPLEX_ALWAYS_CHEAPER,
        COMPLEX_NEVER_CHEAPER,
        break_even_ratio,
    )

    never = break_even_ratio([5, 10, 20], [0.0, 0.01, 0.02])
    assert never["status"] == COMPLEX_NEVER_CHEAPER and never["break_even"] is None
    always = break_even_ratio([5, 10, 20], [-0.01, -0.02, -0.01])
    assert always["status"] == COMPLEX_ALWAYS_CHEAPER and always["break_even"] is None


def test_break_even_reports_every_change_of_sign():
    from aircraft_maintenance.scoring import break_even_ratio

    res = break_even_ratio([20, 5, 10, 50], [0.01, -0.01, 0.01, -0.02])
    assert [c["direction"] for c in res["crossings"]] == [
        "simple becomes as cheap",
        "complex becomes cheaper",
    ]
    assert res["crossings"][0]["cost_ratio"] == pytest.approx(7.5)
    assert res["break_even"] == pytest.approx(30.0)


def test_break_even_by_seed_has_a_mean_curve_row():
    from aircraft_maintenance.scoring import break_even_by_seed

    rows = []
    for seed in (0, 1):
        for r, simple, complex_ in [(5, 0.10, 0.12), (10, 0.20, 0.19), (20, 0.30, 0.25)]:
            rows.append(
                {"seed": seed, "model": "simple", "cost_ratio": r, "cost_per_flight": simple}
            )
            rows.append(
                {"seed": seed, "model": "complex", "cost_ratio": r, "cost_per_flight": complex_}
            )
    out = break_even_by_seed(pd.DataFrame(rows), "complex", "simple")
    assert list(out["seed"]) == [0, 1, "mean curve"]
    assert out["break_even"].iloc[-1] == pytest.approx(5 + 5 * (0.02 / 0.03))


def test_prevalence_weight_is_one_at_the_data_rate_and_small_for_rare_problems():
    from aircraft_maintenance.scoring import prevalence_weight

    assert prevalence_weight(0.49, 0.49) == pytest.approx(1.0)
    w = prevalence_weight(0.49, 0.01)
    assert w == pytest.approx(0.01 * 0.51 / (0.49 * 0.99))
    assert 0.010 < w < 0.011
    with pytest.raises(ValueError):
        prevalence_weight(0.0, 0.5)


def test_cost_at_rate_matches_reweighted_counts():
    from aircraft_maintenance.scoring import cost_per_flight_at_rate, prevalence_weight

    n_pos, n_neg, missed, fa, r = 40, 60, 10, 15, 20.0
    pi_data = n_pos / (n_pos + n_neg)
    pi_real = 0.05
    direct = cost_per_flight_at_rate(missed, fa, n_pos, n_neg, r, pi_real)
    # Same ranking quantity, written as an effective cost ratio on the data's counts.
    w = prevalence_weight(pi_data, pi_real)
    scale = (1 - pi_real) / n_neg
    assert direct == pytest.approx(scale * (r * w * missed + fa))
    # At the data's own rate it equals the plain cost per flight.
    plain = (r * missed + fa) / (n_pos + n_neg)
    assert cost_per_flight_at_rate(missed, fa, n_pos, n_neg, r, pi_data) == pytest.approx(plain)


def test_threshold_probability_for_cost_ratio():
    from aircraft_maintenance.scoring import threshold_probability

    assert threshold_probability(1) == pytest.approx(0.5)
    assert threshold_probability(50) == pytest.approx(1 / 51)


def test_best_thresholds_match_one_call_per_ratio():
    from aircraft_maintenance.scoring import best_thresholds

    rng = np.random.default_rng(3)
    y = rng.integers(0, 2, 300)
    p = np.round(np.clip(0.3 * y + rng.normal(0.35, 0.2, y.size), 0, 1), 2)  # many ties
    ratios = [0.05, 0.3, 1.0, 2.5, 5.0, 40.0, 100.0]
    many = best_thresholds(y, p, ratios)
    assert many.tolist() == [best_threshold(y, p, r) for r in ratios]
    with pytest.raises(ValueError):
        best_thresholds(y, p, [1.0, 0.0])


def test_real_share_thresholds_use_the_training_share():
    from aircraft_maintenance.scoring import best_thresholds, prevalence_weight
    from aircraft_maintenance.scoring import real_share_thresholds as rst

    rng = np.random.default_rng(4)
    y = (rng.random(400) < 0.3).astype(int)  # training share about 0.3, not 0.49
    p = np.clip(0.3 * y + rng.normal(0.35, 0.2, y.size), 0, 1)
    ratios = [5.0, 50.0]
    out = rst(y, p, ratios, shares=(0.01, 0.1))
    assert set(out) == {(0.01, 5.0), (0.01, 50.0), (0.1, 5.0), (0.1, 50.0)}
    for (share, ratio), (effective, threshold) in out.items():
        w = prevalence_weight(y.mean(), share)
        assert effective == pytest.approx(ratio * w)
        assert threshold == best_thresholds(y, p, [ratio * w])[0]
    # A rarer problem makes missing one matter less, so the threshold never falls.
    assert out[(0.01, 50.0)][1] >= out[(0.1, 50.0)][1]


def test_real_share_costs_of_a_perfect_model_and_of_always_inspect():
    from aircraft_maintenance.scoring import (
        add_real_share_costs,
        real_share_fold_costs,
        real_share_no_model_costs,
        real_share_thresholds,
    )

    y = np.array([0, 0, 0, 1, 1, 0, 1, 0])
    p = y * 0.8 + 0.1
    th = real_share_thresholds(y, p, [5.0, 100.0], shares=(0.01, 0.05))
    fold = real_share_fold_costs(y, p, th)
    assert (fold["n_pos"] == 3).all() and (fold["n_neg"] == 5).all()
    costs = add_real_share_costs(fold)
    assert np.allclose(costs["cost_per_flight"], 0.0)

    nm = real_share_no_model_costs(y, [5.0, 100.0], shares=(0.01, 0.05))
    assert len(nm) == 2 * 2 * 2
    always = nm[nm["model"] == ALWAYS_INSPECT]
    assert np.allclose(always["cost_per_flight"], 1 - always["share"])
    assert np.allclose(always["false_alarm_rate"], 1.0) and (always["missed"] == 0).all()
    never = nm[nm["model"] == NEVER_INSPECT]
    assert np.allclose(never["cost_per_flight"], never["cost_ratio"] * never["share"])
    assert np.allclose(never["miss_rate"], 1.0)
    with pytest.raises(ValueError):
        real_share_no_model_costs(np.zeros(4), [5.0])


def test_share_label():
    from aircraft_maintenance.scoring import share_label

    assert share_label(0.01) == "1pct"
    assert share_label(0.1) == "10pct"
    assert share_label(0.025) == "2.5pct"


def test_real_share_grid_is_sorted_and_contains_the_plotted_shares():
    from aircraft_maintenance.scoring import PLOTTED_SHARES, REAL_SHARES

    assert list(REAL_SHARES) == sorted(REAL_SHARES)
    assert all(0 < s < 0.49 for s in REAL_SHARES)
    assert set(PLOTTED_SHARES) <= set(REAL_SHARES)
