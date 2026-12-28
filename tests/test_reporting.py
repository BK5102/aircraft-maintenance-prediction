import numpy as np
import pandas as pd
import pytest

from aircraft_maintenance.reporting import decisions_per_1000, repair_interval_table


def test_repair_interval_table_counts_flights_and_hours_between_repairs():
    # Two repairs seen (two flights with value 0), six before flights: 3 per repair.
    meta = pd.DataFrame(
        {
            "label": [1, 1, 1, 1, 1, 1, 0, 0],
            "number_flights_before": [0, 1, 2, 0, 1, 2, -1, -1],
            "flight_length_s": [5400] * 8,
        }
    )
    table = repair_interval_table(meta, [0.05, 0.10])
    assert table["repairs_seen"].tolist() == [2, 2]
    assert table["flights_before_per_repair"].tolist() == [3.0, 3.0]
    assert np.allclose(table["flights_between_repairs"], [60.0, 30.0])
    assert np.allclose(table["flight_hours_between_repairs"], [90.0, 45.0])


def test_repair_interval_table_rejects_bad_input():
    meta = pd.DataFrame(
        {"label": [1, 0], "number_flights_before": [1, -1], "flight_length_s": [3600, 3600]}
    )
    with pytest.raises(ValueError):
        repair_interval_table(meta, [0.05])
    meta.loc[0, "number_flights_before"] = 0
    with pytest.raises(ValueError):
        repair_interval_table(meta, [1.5])


def test_decisions_per_1000_at_the_data_share_and_an_assumed_share():
    # 400 problem flights and 600 healthy ones; the model misses 40 and raises 120 alarms.
    curves = pd.DataFrame(
        [
            {
                "scheme": "main",
                "model": "m",
                "seed": 0,
                "cost_ratio": 10.0,
                "missed": 40,
                "false_alarms": 120,
            }
        ]
    )
    real = pd.DataFrame(
        [
            {
                "scheme": "main",
                "model": "m",
                "seed": 0,
                "cost_ratio": 10.0,
                "share": 0.05,
                "miss_rate": 0.1,
                "false_alarm_rate": 0.2,
            }
        ]
    )
    out = decisions_per_1000(curves, real, n_pos=400, n_neg=600, ratios=[10.0])
    data = out[out["share_source"] == "data"].set_index("quantity")["mean"]
    assert data["problems"] == pytest.approx(400)
    assert data["missed"] == pytest.approx(40)
    assert data["caught"] == pytest.approx(360)
    assert data["inspected"] == pytest.approx(480)
    assert data["cost"] == pytest.approx(10 * 40 + 120)
    assumed = out[out["share_source"] == "assumed"].set_index("quantity")["mean"]
    assert assumed["problems"] == pytest.approx(50)
    assert assumed["missed"] == pytest.approx(5)
    assert assumed["false_alarms"] == pytest.approx(190)
    assert assumed["inspected"] == pytest.approx(45 + 190)
    assert assumed["cost"] == pytest.approx(10 * 5 + 190)


def test_decisions_per_1000_keeps_only_the_requested_ratios():
    curves = pd.DataFrame(
        [
            {
                "scheme": "main",
                "model": "m",
                "seed": 0,
                "cost_ratio": r,
                "missed": 1,
                "false_alarms": 1,
            }
            for r in (5.0, 7.3, 10.0)
        ]
    )
    out = decisions_per_1000(curves, None, n_pos=5, n_neg=5, ratios=[5, 10])
    assert sorted(out["cost_ratio"].unique()) == [5.0, 10.0]
