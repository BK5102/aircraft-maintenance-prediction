import numpy as np
import pandas as pd
import pytest

from aircraft_maintenance import operating_state as O
from aircraft_maintenance.data import SENSORS
from aircraft_maintenance.features import (
    FEATURE_SET_NO_OIL,
    OIL_SENSORS,
    drop_oil,
    feature_columns,
    load_feature_set,
)


def _cruise(n=200, rpm=2300.0):
    df = pd.DataFrame({s: np.full(n, 1.0) for s in SENSORS})
    df["E1 RPM"] = rpm
    df["IAS"] = 100.0
    df["VSpd"] = 0.0
    for i, s in enumerate(O.EGT):
        df[s] = 1300.0 + 20.0 * i
    for i, s in enumerate(O.CHT):
        df[s] = 300.0 + 10.0 * i
    return df


def test_steady_mask_needs_a_full_rpm_window_and_level_flight():
    df = _cruise()
    mask = O.steady_mask(df)
    assert not mask[: O.RPM_WINDOW_S - 1].any()
    assert mask[100]
    climb = df.copy()
    climb["VSpd"] = 700.0
    assert not O.steady_mask(climb).any()
    slow = _cruise(rpm=1500.0)
    assert not O.steady_mask(slow).any()


def test_steady_mask_drops_seconds_after_a_power_change():
    df = _cruise(n=300)
    df.loc[150:, "E1 RPM"] = 2500.0
    mask = O.steady_mask(df)
    assert mask[140]
    # The 60-second window holds both power settings until second 209.
    assert not mask[150:209].any()
    assert mask[220]


def test_steady_summary_compares_cylinders_in_the_same_second():
    out = O.steady_summary(_cruise())
    assert list(out) == O.steady_feature_columns()
    assert out["steady__EGT_spread__mean"] == pytest.approx(60.0)
    assert out["steady__CHT_spread__p95"] == pytest.approx(30.0)
    assert out["steady__E1 EGT1__minus_cylinder_mean"] == pytest.approx(-30.0)
    assert out["steady__E1 EGT4__minus_cylinder_mean"] == pytest.approx(30.0)
    assert out["steady__E1 CHT2__minus_cylinder_mean"] == pytest.approx(-5.0)
    assert out["steady__E1 RPM__mean"] == pytest.approx(2300.0)
    assert out["steady__seconds"] == float(O.steady_mask(_cruise()).sum())


def test_steady_summary_leaves_out_oil_sensors():
    assert not any("Oil" in c for c in O.steady_feature_columns())


def test_flight_without_steady_seconds_gets_nan_and_zero_seconds():
    out = O.steady_summary(_cruise(rpm=1000.0))
    assert out["steady__seconds"] == 0.0
    assert out["steady__fraction"] == 0.0
    assert np.isnan(out["steady__EGT_spread__mean"])
    assert np.isnan(out["steady__E1 EGT1__std"])


def test_drop_oil_removes_both_oil_sensors_only():
    table = pd.DataFrame(columns=feature_columns())
    kept = drop_oil(table)
    assert len(table.columns) - len(kept.columns) == 14
    assert not any(c.split("__")[0] in OIL_SENSORS for c in kept.columns)
    assert FEATURE_SET_NO_OIL == "no_oil"


def test_unknown_feature_set_is_refused(tmp_path):
    with pytest.raises(ValueError, match="unknown feature set"):
        load_feature_set("everything", tmp_path)
