import pandas as pd
import pytest

from aircraft_maintenance.analysis import auc_by_days_before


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
