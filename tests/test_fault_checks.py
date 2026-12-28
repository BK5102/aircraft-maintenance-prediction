import numpy as np
import pandas as pd
import pytest

from aircraft_maintenance.fault_checks import (
    buildup_check,
    low_score_likelihood_ratios,
    oil_step_by_type,
    skip_limit,
)


def _meta(n_types=4, per_type=20):
    rows = []
    for t in range(n_types):
        for i in range(per_type):
            label = int(i < per_type // 2)
            rows.append(
                {
                    "flight_id": t * 100 + i,
                    "label": label,
                    "maintenance_type": f"type {t}",
                    "maintenance_group": "engine" if t == 0 else None,
                    "number_flights_before": i % 5 if label else -1,
                }
            )
    return pd.DataFrame(rows)


def test_oil_step_is_after_minus_before_with_lower_read_as_before():
    meta = _meta()
    oil = np.where(meta["label"] == 1, 70.0, 72.0) + 0.01 * np.arange(len(meta))
    features = pd.DataFrame({"E1 OilP__p95": oil}, index=meta["flight_id"])
    table = oil_step_by_type(meta, features)
    assert set(table["column"]) == {"E1 OilP__p95"}
    every = table[table["maintenance_type"] == "all types"].iloc[0]
    assert every["step"] == pytest.approx(2.0, abs=0.5)
    assert every["auc_lower_before"] == pytest.approx(1.0)
    assert len(table) == 1 + 4
    assert table.loc[table["maintenance_type"] == "type 1", "maintenance_group"].iloc[0] == "other"


def test_oil_step_is_empty_without_oil_columns():
    meta = _meta()
    features = pd.DataFrame({"x": np.zeros(len(meta))}, index=meta["flight_id"])
    assert oil_step_by_type(meta, features).empty


def _preds(meta, score):
    frames = []
    for seed in (0, 1):
        frames.append(
            pd.DataFrame(
                {
                    "scheme": "main",
                    "model": "gradient boosting",
                    "seed": seed,
                    "flight_id": meta["flight_id"],
                    "label": meta["label"],
                    "p": score,
                }
            )
        )
    return pd.concat(frames, ignore_index=True)


def test_buildup_check_is_one_when_scores_rise_towards_the_repair():
    meta = _meta()
    score = np.where(meta["number_flights_before"].isin([0, 1]), 0.9, 0.1)
    out = buildup_check(_preds(meta, score), meta, n_boot=50).iloc[0]
    assert out["auc"] == pytest.approx(1.0)
    assert out["ci_low"] == pytest.approx(1.0)
    assert out["n_types"] == 4
    # After-repair flights and position 2 are left out.
    before = meta[meta["label"] == 1]
    assert out["n_near"] == before["number_flights_before"].isin([0, 1]).sum()
    assert out["n_far"] == before["number_flights_before"].isin([3, 4]).sum()


def test_buildup_check_is_half_when_scores_do_not_depend_on_position():
    meta = _meta()
    out = buildup_check(_preds(meta, np.full(len(meta), 0.5)), meta, n_boot=20).iloc[0]
    assert out["auc"] == pytest.approx(0.5)


def test_low_score_likelihood_ratio():
    meta = _meta(n_types=1, per_type=20)
    # The lowest 10% (2 flights) are one problem and one healthy flight: ratio 1.
    score = np.linspace(0, 1, 20)
    score[[0, 10]] = [-1.0, -0.5]
    out = low_score_likelihood_ratios(_preds(meta, score), fractions=[0.1])
    assert out["likelihood_ratio"].iloc[0] == pytest.approx(1.0)
    assert out["n_problem"].iloc[0] == 1


def test_skip_limit():
    assert skip_limit(0.05, 50.0) == pytest.approx(0.38)
    assert skip_limit(0.5, 50.0) == pytest.approx(0.02)
    with pytest.raises(ValueError):
        skip_limit(0.0, 50.0)
