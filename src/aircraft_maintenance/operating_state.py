"""Per-flight features measured in steady cruise only, without oil sensors (D43, D44).

The whole-flight features in `features.py` mix taxi, take-off, climb, cruise and
descent. They also include the cold start at the beginning of a flight. A
difference between two flights can then come from how the flight was flown or
from the weather, not from the engine.

This file keeps only the seconds where the engine runs at a steady cruise power
in level flight, and summarises the engine sensors over those seconds. It also
compares the four cylinders with each other in the same second. Each cylinder
then serves as a reference for the other three in the same flight. The oil
pressure and oil temperature sensors are left out on purpose (D42, D43).

A second counts as steady cruise when all four hold:
- engine RPM is at least `MIN_RPM`;
- indicated airspeed is at least `MIN_IAS_KT`;
- the median vertical speed over a centred 30-second window is within
  `MAX_ABS_VSPD_FPM` of zero;
- the RPM range (maximum minus minimum) over the previous 60 seconds is at most
  `MAX_RPM_RANGE`. This also means the power has been steady for 60 seconds.

The limits were chosen from how many flights keep some steady seconds, before
any model was fit on these features (D44). No fitted step lives in this file.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from aircraft_maintenance.data import PROCESSED_DIR, iter_flights, load_metadata

MIN_RPM = 2000.0
MIN_IAS_KT = 65.0
MAX_ABS_VSPD_FPM = 300.0
VSPD_WINDOW_S = 30
MAX_RPM_RANGE = 150.0
RPM_WINDOW_S = 60

EGT = ("E1 EGT1", "E1 EGT2", "E1 EGT3", "E1 EGT4")
CHT = ("E1 CHT1", "E1 CHT2", "E1 CHT3", "E1 CHT4")
CONTEXT = ("E1 RPM", "IAS", "AltMSL", "OAT", "E1 FFlow")
STEADY_FILE = "features_steady.parquet"


def steady_feature_columns() -> list[str]:
    """Column names of the steady-cruise table, in a fixed order."""
    cols = ["steady__seconds", "steady__fraction"]
    cols += [f"steady__{s}__mean" for s in CONTEXT]
    cols += ["steady__E1 RPM__std", "steady__E1 FFlow__std", "steady__NormAc__std"]
    for group, sensors in (("EGT", EGT), ("CHT", CHT)):
        cols += [f"steady__{s}__mean" for s in sensors]
        cols += [f"steady__{group}_spread__mean", f"steady__{group}_spread__p95"]
        cols += [f"steady__{s}__minus_cylinder_mean" for s in sensors]
    cols += [f"steady__{s}__std" for s in EGT]
    return cols


def _column(df: pd.DataFrame, name: str) -> np.ndarray:
    if name not in df.columns:
        return np.full(len(df), np.nan)
    return df[name].to_numpy(dtype=np.float64, na_value=np.nan)


def steady_mask(df: pd.DataFrame) -> np.ndarray:
    """Boolean array, one value per second: True where the second is steady cruise.

    A second with a missing value in RPM, airspeed or vertical speed is not steady.
    The first 59 seconds of a flight are never steady, because the RPM window is
    incomplete there.
    """
    n = len(df)
    if n == 0:
        return np.zeros(0, dtype=bool)
    rpm = _column(df, "E1 RPM")
    ias = _column(df, "IAS")
    vspd = pd.Series(_column(df, "VSpd"))
    vspd_median = vspd.rolling(VSPD_WINDOW_S, min_periods=VSPD_WINDOW_S, center=True).median()
    rpm_series = pd.Series(rpm)
    window = rpm_series.rolling(RPM_WINDOW_S, min_periods=RPM_WINDOW_S)
    rpm_range = (window.max() - window.min()).to_numpy()
    with np.errstate(invalid="ignore"):
        ok = (
            (rpm >= MIN_RPM)
            & (ias >= MIN_IAS_KT)
            & (np.abs(vspd_median.to_numpy()) <= MAX_ABS_VSPD_FPM)
            & (rpm_range <= MAX_RPM_RANGE)
        )
    return np.asarray(ok, dtype=bool)


def _nanmean(x: np.ndarray) -> float:
    x = x[~np.isnan(x)]
    return float(x.mean()) if x.size else float("nan")


def _nanstd(x: np.ndarray) -> float:
    x = x[~np.isnan(x)]
    return float(x.std(ddof=0)) if x.size else float("nan")


def _nanp95(x: np.ndarray) -> float:
    x = x[~np.isnan(x)]
    return float(np.percentile(x, 95)) if x.size else float("nan")


def steady_summary(df: pd.DataFrame) -> dict[str, float]:
    """Summarise one flight's steady-cruise seconds.

    A flight with no steady second gets `steady__seconds` 0, `steady__fraction` 0
    and NaN in every other column. The model pipeline imputes those NaNs with a
    step fit on training data only.

    Cylinder comparisons use only the seconds where all four cylinders have a
    value. `spread` is the hottest minus the coolest cylinder in the same second.
    `minus_cylinder_mean` is one cylinder minus the mean of the four in the same
    second, averaged over the steady seconds.
    """
    n = len(df)
    mask = steady_mask(df)
    out: dict[str, float | np.floating] = {
        "steady__seconds": float(mask.sum()),
        "steady__fraction": float(mask.mean()) if n else 0.0,
    }
    for s in CONTEXT:
        out[f"steady__{s}__mean"] = _nanmean(_column(df, s)[mask])
    out["steady__E1 RPM__std"] = _nanstd(_column(df, "E1 RPM")[mask])
    out["steady__E1 FFlow__std"] = _nanstd(_column(df, "E1 FFlow")[mask])
    out["steady__NormAc__std"] = _nanstd(_column(df, "NormAc")[mask])
    for group, sensors in (("EGT", EGT), ("CHT", CHT)):
        block = np.column_stack([_column(df, s)[mask] for s in sensors]).reshape(-1, len(sensors))
        for i, s in enumerate(sensors):
            out[f"steady__{s}__mean"] = _nanmean(block[:, i])
        complete = block[~np.isnan(block).any(axis=1)]
        spread = complete.max(axis=1, initial=-np.inf) - complete.min(axis=1, initial=np.inf)
        out[f"steady__{group}_spread__mean"] = _nanmean(spread)
        out[f"steady__{group}_spread__p95"] = _nanp95(spread)
        centred = complete - complete.mean(axis=1, keepdims=True)
        for i, s in enumerate(sensors):
            out[f"steady__{s}__minus_cylinder_mean"] = _nanmean(centred[:, i])
    for s in EGT:
        out[f"steady__{s}__std"] = _nanstd(_column(df, s)[mask])
    return {c: float(out[c]) for c in steady_feature_columns()}


def build_steady_table(
    root: str | Path,
    processed_dir: str | Path | None = None,
    use_cache: bool = True,
) -> pd.DataFrame:
    """Build the steady-cruise table, one row per flight, indexed by `flight_id`.

    Cached to `<processed_dir>/features_steady.parquet`, like `build_feature_table`.
    """
    processed = Path(processed_dir) if processed_dir is not None else PROCESSED_DIR
    cache = processed / STEADY_FILE
    if use_cache and cache.exists():
        return pd.read_parquet(cache)
    meta = load_metadata(root)
    rows = {
        flight_id: steady_summary(flight)
        for flight_id, flight in iter_flights(root, processed_dir=processed)
    }
    missing = set(meta["flight_id"]) - set(rows)
    if missing:
        raise ValueError(f"{len(missing)} flights in the metadata have no sensor data")
    table = pd.DataFrame.from_dict(rows, orient="index", columns=steady_feature_columns())
    table.index.name = "flight_id"
    table = table.loc[meta["flight_id"].to_numpy()]
    processed.mkdir(parents=True, exist_ok=True)
    table.to_parquet(cache)
    return table
