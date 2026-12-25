import math
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from aircraft_maintenance.data import SENSORS, load_flight
from aircraft_maintenance.features import (
    DURATION_COLUMN,
    build_feature_table,
    feature_columns,
    flight_summary,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "2days"


@pytest.fixture
def raw_root(tmp_path):
    root = tmp_path / "raw" / "2days"
    shutil.copytree(FIXTURE, root)
    return root


def _flight(n=5):
    df = pd.DataFrame({s: np.arange(n, dtype=np.float32) for s in SENSORS})
    df.insert(0, "timestep", np.arange(n))
    return df


def test_summary_has_every_column_in_order():
    out = flight_summary(_flight())
    assert list(out) == feature_columns()
    assert len(out) == len(SENSORS) * 7 + 1


def test_summary_values():
    df = _flight(5)
    df["E1 RPM"] = [1000.0, 2000.0, 3000.0, 4000.0, 5000.0]
    out = flight_summary(df)
    assert out["E1 RPM__mean"] == 3000.0
    assert out["E1 RPM__min"] == 1000.0
    assert out["E1 RPM__max"] == 5000.0
    assert out["E1 RPM__std"] == pytest.approx(np.std([1000, 2000, 3000, 4000, 5000]))
    assert out["E1 RPM__p05"] == pytest.approx(1200.0)
    assert out["E1 RPM__p95"] == pytest.approx(4800.0)
    assert out["E1 RPM__missing_frac"] == 0.0
    assert out[DURATION_COLUMN] == 5.0


def test_missing_seconds_are_skipped_not_zero_filled():
    df = _flight(4)
    df["volt1"] = [28.0, np.nan, 30.0, np.nan]
    out = flight_summary(df)
    assert out["volt1__mean"] == 29.0
    assert out["volt1__min"] == 28.0
    assert out["volt1__missing_frac"] == 0.5


def test_fully_missing_sensor_gives_nan_stats():
    df = _flight(4)
    df["volt2"] = np.nan
    out = flight_summary(df)
    for stat in ("mean", "std", "min", "max", "p05", "p95"):
        assert math.isnan(out[f"volt2__{stat}"])
    assert out["volt2__missing_frac"] == 1.0


def test_absent_sensor_column_is_fully_missing():
    df = _flight(3).drop(columns=["AltMSL"])
    out = flight_summary(df)
    assert math.isnan(out["AltMSL__mean"])
    assert out["AltMSL__missing_frac"] == 1.0


def test_single_value_has_zero_std():
    df = _flight(3)
    df["OAT"] = [np.nan, 15.0, np.nan]
    assert flight_summary(df)["OAT__std"] == 0.0


def test_build_feature_table(raw_root, tmp_path):
    processed = tmp_path / "processed"
    table = build_feature_table(raw_root, processed_dir=processed)
    assert table.index.name == "flight_id"
    assert table.index.tolist() == [1, 2, 7, 9, 11, 20]
    assert list(table.columns) == feature_columns()
    assert (processed / "features.parquet").exists()
    assert table.loc[11, DURATION_COLUMN] == 12.0
    assert table.loc[9, "volt2__missing_frac"] == 1.0
    assert table.loc[11, "volt1__missing_frac"] == pytest.approx(2 / 12)

    # Each row depends only on its own flight: no fitted step across flights.
    single = flight_summary(load_flight(raw_root, 7, processed_dir=processed))
    assert table.loc[7].to_dict() == pytest.approx(single, nan_ok=True)


def test_build_feature_table_reads_cache(raw_root, tmp_path):
    processed = tmp_path / "processed"
    first = build_feature_table(raw_root, processed_dir=processed)
    shutil.rmtree(raw_root)
    second = build_feature_table(raw_root, processed_dir=processed)
    pd.testing.assert_frame_equal(first, second)
