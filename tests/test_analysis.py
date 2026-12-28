import numpy as np
import pandas as pd
import pytest

from aircraft_maintenance.analysis import (
    auc_by_days_before,
    auc_by_maintenance_type,
    summarise_auc_by_type,
)


def test_auc_by_days_before_separates_the_two_groups():
    meta = pd.DataFrame(
        {"flight_id": [1, 2, 3, 4, 5, 6], "days_from_maintenance": [-1, -1, -2, -2, 1, 2]}
    )
    # Flights 1 day before score above every after flight; 2 days before score in between.
    preds = pd.DataFrame(
        {
            "scheme": "main",
            "model": "m",
            "seed": 0,
            "flight_id": [1, 2, 3, 4, 5, 6],
            "label": [1, 1, 1, 1, 0, 0],
            "p": [0.9, 0.8, 0.5, 0.2, 0.6, 0.3],
        }
    )
    out = auc_by_days_before(preds, meta)
    assert out.loc[0, "auc_1_day_before"] == pytest.approx(1.0)
    assert out.loc[0, "auc_2_days_before"] == pytest.approx(0.25)
    assert out.loc[0, "n_1_day_before"] == 2
    assert out.loc[0, "difference"] == pytest.approx(0.75)


def test_auc_by_days_before_rejects_unknown_flights():
    meta = pd.DataFrame({"flight_id": [1], "days_from_maintenance": [-1]})
    preds = pd.DataFrame(
        {
            "scheme": "main",
            "model": "m",
            "seed": 0,
            "flight_id": [1, 2],
            "label": [1, 0],
            "p": [0.5, 0.4],
        }
    )
    with pytest.raises(ValueError):
        auc_by_days_before(preds, meta)


def _type_meta() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "flight_id": [1, 2, 3, 4, 5, 6, 7],
            "maintenance_type": ["a", "a", "a", "a", "b", "b", "c"],
            "maintenance_group": [
                "engine",
                "engine",
                "engine",
                "engine",
                "engine",
                "engine",
                "oil",
            ],
        }
    )


def _type_preds(seed: int = 0, p=(0.9, 0.8, 0.2, 0.1, 0.3, 0.6, 0.5)) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "scheme": "main",
            "model": "m",
            "seed": seed,
            "flight_id": [1, 2, 3, 4, 5, 6, 7],
            "label": [1, 1, 0, 0, 1, 0, 1],
            "p": list(p),
        }
    )


def test_auc_by_maintenance_type_within_each_type():
    out = auc_by_maintenance_type(_type_preds(), _type_meta())
    types = out[out["level"] == "type"].set_index("name")
    # Type a: both before flights score above both after flights.
    assert types.loc["a", "auc"] == pytest.approx(1.0)
    assert types.loc["a", "n_before"] == 2
    assert types.loc["a", "n_after"] == 2
    # Type b: the before flight scores below the after flight.
    assert types.loc["b", "auc"] == pytest.approx(0.0)
    # Type c has only a before flight, so its AUC is not defined.
    assert np.isnan(types.loc["c", "auc"])
    assert types.loc["c", "n_after"] == 0


def test_auc_by_maintenance_type_group_level_pools_its_types():
    out = auc_by_maintenance_type(_type_preds(), _type_meta())
    groups = out[out["level"] == "group"].set_index("name")
    # Engine holds types a and b: before 0.9, 0.8, 0.3 against after 0.2, 0.1, 0.6.
    # Pairs won: 0.9 and 0.8 beat all 3; 0.3 beats 0.2 and 0.1. So 8 of 9.
    assert groups.loc["engine", "auc"] == pytest.approx(8 / 9)
    assert groups.loc["engine", "n_before"] == 3
    assert groups.loc["engine", "n_after"] == 3
    assert np.isnan(groups.loc["oil", "auc"])
    assert set(out.columns) == {
        "scheme",
        "model",
        "seed",
        "level",
        "name",
        "auc",
        "n_before",
        "n_after",
    }


def test_auc_by_maintenance_type_rejects_unknown_flights():
    preds = _type_preds()
    preds.loc[0, "flight_id"] = 99
    with pytest.raises(ValueError):
        auc_by_maintenance_type(preds, _type_meta())


def test_summarise_auc_by_type_across_seeds():
    preds = pd.concat(
        [
            _type_preds(seed=0),
            # Seed 1: type a is only half separated (0.8 > 0.2 and 0.1; 0.15 > 0.1 only).
            _type_preds(seed=1, p=(0.15, 0.8, 0.2, 0.1, 0.3, 0.6, 0.5)),
        ]
    )
    summary = summarise_auc_by_type(auc_by_maintenance_type(preds, _type_meta()))
    row = summary[(summary["level"] == "type") & (summary["name"] == "a")].iloc[0]
    assert row["auc_min"] == pytest.approx(0.75)
    assert row["auc_max"] == pytest.approx(1.0)
    assert row["auc_mean"] == pytest.approx(0.875)
    assert row["n_seeds"] == 2
    c = summary[(summary["level"] == "type") & (summary["name"] == "c")].iloc[0]
    assert c["n_seeds"] == 0
    # Within one level, rows are sorted by mean AUC, highest first.
    types = summary[summary["level"] == "type"]
    assert types["name"].tolist()[:2] == ["a", "b"]


def test_auc_by_days_before_is_nan_when_a_day_group_is_empty():
    import warnings

    preds = pd.DataFrame(
        {
            "scheme": "main",
            "model": "m",
            "seed": 0,
            "flight_id": [1, 2, 3, 4],
            "label": [1, 1, 0, 0],
            "p": [0.9, 0.8, 0.2, 0.1],
        }
    )
    meta = pd.DataFrame({"flight_id": [1, 2, 3, 4], "days_from_maintenance": [-1, -1, 1, 2]})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = auc_by_days_before(preds, meta)
    assert out.loc[0, "auc_1_day_before"] == 1.0
    assert np.isnan(out.loc[0, "auc_2_days_before"])
    assert out.loc[0, "n_2_days_before"] == 0
