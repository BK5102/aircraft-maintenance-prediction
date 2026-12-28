"""Per-flight summary features for the baseline and gradient boosting models.

Each flight becomes one row. For each of the 23 sensors the row holds the mean,
standard deviation, minimum, maximum, 5th percentile, 95th percentile and the
fraction of seconds where the sensor is missing. One more column holds the
flight duration in seconds.

Missing values:
- Statistics are computed over the seconds where the sensor has a value. A
  missing second is skipped, not replaced by zero.
- If a sensor has no value at all in a flight, its six statistics are NaN and
  its missing fraction is 1.0. The model pipeline must impute these NaNs, and
  the imputer must be fit on training data only.
- The standard deviation uses ddof=0 (population form), so a sensor with one
  recorded second has standard deviation 0.0 instead of NaN.

No fitted step lives in this file. Scaling and imputation belong inside the
model pipeline, so they are fit on the training split only.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from aircraft_maintenance.data import (
    PROCESSED_DIR,
    SENSORS,
    iter_flights,
    load_metadata,
)

STATS = ("mean", "std", "min", "max", "p05", "p95", "missing_frac")
# Feature sets compared in D43. "all": the 162 whole-flight features. "no_oil": the same
# without the oil pressure and oil temperature sensors (148 columns). "steady_no_oil":
# steady-cruise engine features without oil sensors (`operating_state.py`).
FEATURE_SET_ALL = "all"
FEATURE_SET_NO_OIL = "no_oil"
FEATURE_SET_STEADY = "steady_no_oil"
FEATURE_SETS = (FEATURE_SET_ALL, FEATURE_SET_NO_OIL, FEATURE_SET_STEADY)
OIL_SENSORS = ("E1 OilT", "E1 OilP")
DURATION_COLUMN = "duration_s"
FEATURES_FILE = "features.parquet"


def feature_columns() -> list[str]:
    """Return the feature column names in a fixed order."""
    cols = [f"{sensor}__{stat}" for sensor in SENSORS for stat in STATS]
    return [*cols, DURATION_COLUMN]


def flight_summary(df: pd.DataFrame) -> dict[str, float]:
    """Summarise one flight's per-second readings.

    `df` has one row per second and one column per sensor (the names in
    `SENSORS`). Extra columns are ignored. A sensor column that is absent is
    treated as fully missing. Duration is the number of rows, because the
    recordings are sampled once per second.
    """
    n = len(df)
    out: dict[str, float] = {}
    for sensor in SENSORS:
        if sensor in df.columns:
            values = df[sensor].to_numpy(dtype=np.float64, na_value=np.nan)
        else:
            values = np.full(n, np.nan)
        present = values[~np.isnan(values)]
        out[f"{sensor}__missing_frac"] = 1.0 if n == 0 else float(1.0 - present.size / n)
        if present.size == 0:
            for stat in ("mean", "std", "min", "max", "p05", "p95"):
                out[f"{sensor}__{stat}"] = float("nan")
            continue
        p05, p95 = np.percentile(present, [5, 95])
        out[f"{sensor}__mean"] = float(present.mean())
        out[f"{sensor}__std"] = float(present.std(ddof=0))
        out[f"{sensor}__min"] = float(present.min())
        out[f"{sensor}__max"] = float(present.max())
        out[f"{sensor}__p05"] = float(p05)
        out[f"{sensor}__p95"] = float(p95)
    out[DURATION_COLUMN] = float(n)
    return {col: out[col] for col in feature_columns()}


def build_feature_table(
    root: str | Path,
    processed_dir: str | Path | None = None,
    use_cache: bool = True,
) -> pd.DataFrame:
    """Build the feature table, one row per flight, indexed by `flight_id`.

    The table is cached to `<processed_dir>/features.parquet`. When the cache
    exists and `use_cache` is true, it is read instead of being rebuilt.
    `processed_dir` defaults to `data/processed/`.
    """
    processed = Path(processed_dir) if processed_dir is not None else PROCESSED_DIR
    cache = processed / FEATURES_FILE
    if use_cache and cache.exists():
        return pd.read_parquet(cache)

    meta = load_metadata(root)
    rows: dict[int, dict[str, float]] = {}
    for flight_id, flight in iter_flights(root, processed_dir=processed):
        rows[flight_id] = flight_summary(flight)
    missing = set(meta["flight_id"]) - set(rows)
    if missing:
        raise ValueError(f"{len(missing)} flights in the metadata have no sensor data")

    table = pd.DataFrame.from_dict(rows, orient="index", columns=feature_columns())
    table.index.name = "flight_id"
    table = table.loc[meta["flight_id"].to_numpy()]
    processed.mkdir(parents=True, exist_ok=True)
    table.to_parquet(cache)
    return table


def drop_oil(table: pd.DataFrame) -> pd.DataFrame:
    """Return `table` without the columns of the oil sensors in `OIL_SENSORS`."""
    oil = [c for c in table.columns if str(c).split("__")[0] in OIL_SENSORS]
    return table.drop(columns=oil)


def load_feature_set(
    name: str,
    root: str | Path,
    processed_dir: str | Path | None = None,
    use_cache: bool = True,
) -> pd.DataFrame:
    """Return the feature table of one feature set in `FEATURE_SETS` (D43)."""
    if name == FEATURE_SET_ALL:
        return build_feature_table(root, processed_dir=processed_dir, use_cache=use_cache)
    if name == FEATURE_SET_NO_OIL:
        table = build_feature_table(root, processed_dir=processed_dir, use_cache=use_cache)
        return drop_oil(table)
    if name == FEATURE_SET_STEADY:
        from aircraft_maintenance.operating_state import build_steady_table

        return build_steady_table(root, processed_dir=processed_dir, use_cache=use_cache)
    raise ValueError(f"unknown feature set '{name}'; expected one of {FEATURE_SETS}")
