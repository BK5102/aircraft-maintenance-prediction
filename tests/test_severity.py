import numpy as np
import pandas as pd
import pytest

from aircraft_maintenance.scoring import ALWAYS_INSPECT, NEVER_INSPECT, best_thresholds
from aircraft_maintenance.severity import (
    severe_flags,
    severity_costs,
    summarise_severity,
    weighted_best_thresholds,
)


def test_weight_one_gives_the_main_thresholds():
    rng = np.random.default_rng(0)
    y = rng.integers(0, 2, 300)
    p = rng.random(300) * 0.5 + 0.3 * y
    ratios = [0.5, 1.0, 5.0, 50.0]
    got = weighted_best_thresholds(y, p, np.ones(300), ratios)
    assert np.array_equal(got, best_thresholds(y, p, ratios))


def test_heavier_weight_on_a_low_scored_problem_lowers_the_threshold():
    y = np.array([1, 0, 0, 0, 1, 1])
    p = np.array([0.1, 0.2, 0.3, 0.4, 0.8, 0.9])
    light = weighted_best_thresholds(y, p, np.ones(6), [2.0])[0]
    heavy = weighted_best_thresholds(y, p, np.array([10.0, 1, 1, 1, 1, 1]), [2.0])[0]
    assert heavy < 0.1 < light


def test_severe_flags_use_engine_and_cylinder_groups():
    meta = pd.DataFrame(
        {"flight_id": [1, 2, 3, 4], "maintenance_group": ["engine", "cylinder", "baffle", None]}
    )
    assert severe_flags(meta).tolist() == [True, True, False, False]


def _toy():
    meta = pd.DataFrame(
        {
            "flight_id": np.arange(8),
            "maintenance_group": ["engine", "baffle"] * 4,
        }
    )
    preds, oof = [], []
    for fold in (0, 1):
        test_ids = np.arange(4) + 4 * fold
        train_ids = np.arange(4) + 4 * (1 - fold)
        for model in ("gradient boosting", "logistic regression"):
            for ids, frame in ((test_ids, preds), (train_ids, oof)):
                frame.append(
                    pd.DataFrame(
                        {
                            "scheme": "main",
                            "seed": 0,
                            "fold": fold,
                            "model": model,
                            "flight_id": ids,
                            "label": [1, 1, 0, 0],
                            "p": [0.2, 0.9, 0.3, 0.1],
                        }
                    )
                )
    return pd.concat(preds), pd.concat(oof), meta


def test_severity_costs_count_misses_by_class_and_add_the_no_model_rules():
    preds, oof, meta = _toy()
    costs = severity_costs(preds, oof, meta, [0.5, 50.0], shares=[None, 0.05], weights=[1, 10])
    assert set(costs["model"]) == {
        "gradient boosting",
        "logistic regression",
        ALWAYS_INSPECT,
        NEVER_INSPECT,
    }
    row = costs[
        (costs["model"] == "gradient boosting")
        & (costs["share"] == "data")
        & (costs["severity_weight"] == 1)
        & (costs["cost_ratio"] == 0.5)
    ].iloc[0]
    # At R = 0.5 a miss is cheaper than a false alarm, so only the 0.9 score is inspected:
    # the engine flight scored 0.2 is missed and no false alarm is raised.
    assert (row["missed_severe"], row["missed_other"], row["false_alarms"]) == (2, 0, 0)
    assert row["cost_per_flight"] == pytest.approx(0.5 * 2 / 8)
    never = costs[(costs["model"] == NEVER_INSPECT) & (costs["severity_weight"] == 10)]
    data = never[never["share"] == "data"].iloc[0]
    assert data["cost_per_flight"] == pytest.approx(data["cost_ratio"] * (10 * 2 + 2) / 8)
    real = never[never["share"] == "0.05"].iloc[0]
    assert real["cost_per_flight"] == pytest.approx(real["cost_ratio"] * 0.05 * (10 * 2 + 2) / 4)
    always = costs[costs["model"] == ALWAYS_INSPECT]
    assert (always["inspected_share"] == 1.0).all()


def test_missing_out_of_fold_predictions_are_refused():
    preds, oof, meta = _toy()
    with pytest.raises(ValueError, match="no out-of-fold"):
        severity_costs(preds, oof[oof["fold"] == 0], meta, [5.0], shares=[None], weights=[1])


def test_summary_adds_the_seed_by_seed_difference():
    preds, oof, meta = _toy()
    costs = severity_costs(preds, oof, meta, [5.0], shares=[None], weights=[1])
    summary = summarise_severity(costs)
    diff = summary[summary["model"] == "gradient boosting minus logistic regression"]
    assert len(diff) == 1
    assert diff["cost_per_flight_mean"].iloc[0] == pytest.approx(0.0)
