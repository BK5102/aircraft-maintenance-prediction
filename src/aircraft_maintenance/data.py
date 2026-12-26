"""Load the NGAFID 2days subset: flight metadata and per-second sensor readings.

The archive `2days.tar.gz` (Zenodo record 6624956) extracts to a folder `2days/`
with three files:

- `flight_header.csv`: one row per flight, keyed by `Master Index`.
- `flight_data.pkl`: a Python pickle of a dict that maps `Master Index` to a
  float16 array of shape (seconds, 23), one column per sensor, in the order of
  `SENSORS`.
- `stats.csv`: the per-sensor maximum (row 0) and minimum (row 1) that the
  dataset authors used for min-max scaling. Not used here, because scaling is
  fit on training data inside the model pipeline.

See `docs/data.md` for the counts and the data quality checks.
"""

from __future__ import annotations

import pickle
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "data" / "raw" / "ngafid" / "2days"
PROCESSED_DIR = REPO_ROOT / "data" / "processed"

HEADER_FILE = "flight_header.csv"
DATA_FILE = "flight_data.pkl"
STATS_FILE = "stats.csv"
METADATA_CACHE = "metadata.parquet"
FLIGHTS_CACHE = "flights.parquet"

# Column order of every array in flight_data.pkl. Taken from the header of
# stats.csv (columns 1 to 23) and Table 1 of the paper (arXiv 2210.07317).
SENSORS: tuple[str, ...] = (
    "volt1",
    "volt2",
    "amp1",
    "amp2",
    "FQtyL",
    "FQtyR",
    "E1 FFlow",
    "E1 OilT",
    "E1 OilP",
    "E1 RPM",
    "E1 CHT1",
    "E1 CHT2",
    "E1 CHT3",
    "E1 CHT4",
    "E1 EGT1",
    "E1 EGT2",
    "E1 EGT3",
    "E1 EGT4",
    "OAT",
    "IAS",
    "VSpd",
    "NormAc",
    "AltMSL",
)

METADATA_COLUMNS: tuple[str, ...] = (
    "flight_id",
    "aircraft_id",
    "event_id",
    "label",
    "maintenance_type",
    "maintenance_group",
    "days_from_maintenance",
    "number_flights_before",
    "flight_length_s",
    "original_fold",
)

# Flights per Parquet row group. Each row group holds whole flights, so a
# reader can process one row group at a time without splitting a flight.
FLIGHTS_PER_ROW_GROUP = 200


def resolve_root(root: str | Path) -> Path:
    """Return the folder that holds `flight_header.csv`.

    Accepts either that folder or its parent (the folder that holds `2days/`).
    """
    root = Path(root)
    if (root / HEADER_FILE).exists():
        return root
    if (root / "2days" / HEADER_FILE).exists():
        return root / "2days"
    raise FileNotFoundError(f"{HEADER_FILE} not found in {root} or {root / '2days'}")


def load_metadata(root: str | Path = RAW_DIR) -> pd.DataFrame:
    """Return one row per flight, sorted by `flight_id`.

    Columns:
    - `flight_id`: the dataset's `Master Index`.
    - `aircraft_id`: always missing. The public release removes the aircraft
      serial number (paper, Section 3.5).
    - `event_id`: always missing. The header has no maintenance event key, and
      the order of `Master Index` does not identify events (see docs/data.md).
    - `label`: 1 = flight before maintenance (the aircraft had a problem that
      was later fixed), 0 = flight after maintenance. From `before_after`.
    - `maintenance_type`: the maintenance issue type (header column `label`).
      After-maintenance flights carry the type of the maintenance they follow.
    - `maintenance_group`: header column `hierarchy` (baffle, cylinder, engine,
      oil); missing values are the paper's fifth group, "other".
    - `days_from_maintenance`: header column `date_diff` (-2, -1, 1 or 2). This
      is the only time information; the release has no calendar dates.
    - `number_flights_before`: copied from the header; -1 on after-maintenance
      flights. Its exact definition is not documented (UNVERIFIED).
    - `flight_length_s`: header column `flight_length`, in seconds (one row per
      second). Equal to the array length in flight_data.pkl for every flight.
    - `original_fold`: the dataset's 5-fold column `fold`.
    """
    root = resolve_root(root)
    raw = pd.read_csv(root / HEADER_FILE)
    required = {
        "Master Index",
        "before_after",
        "date_diff",
        "flight_length",
        "label",
        "hierarchy",
        "fold",
        "number_flights_before",
    }
    missing = required - set(raw.columns)
    if missing:
        raise ValueError(f"{HEADER_FILE} is missing columns: {sorted(missing)}")
    if not raw["Master Index"].is_unique:
        raise ValueError("Master Index is not unique")
    if not raw["before_after"].isin([0, 1]).all():
        raise ValueError("before_after has values other than 0 and 1")
    before = raw["before_after"] == 1
    if not ((raw["date_diff"] < 0) == before).all():
        raise ValueError("before_after does not match the sign of date_diff")

    meta = pd.DataFrame(
        {
            "flight_id": raw["Master Index"].astype("int64"),
            "aircraft_id": pd.Series(np.nan, index=raw.index, dtype="float64"),
            "event_id": pd.Series(np.nan, index=raw.index, dtype="float64"),
            "label": raw["before_after"].astype("int8"),
            "maintenance_type": raw["label"].astype("string"),
            # Cast before filling: an all-missing column is read as float64, and filling a
            # float column with text is deprecated in pandas.
            "maintenance_group": raw["hierarchy"].astype("string").fillna("other"),
            "days_from_maintenance": raw["date_diff"].astype("int8"),
            "number_flights_before": raw["number_flights_before"].astype("int8"),
            "flight_length_s": raw["flight_length"].astype("int64"),
            "original_fold": raw["fold"].astype("int8"),
        }
    )
    return meta.sort_values("flight_id", ignore_index=True)


class _NumpyOnlyUnpickler(pickle.Unpickler):
    """Unpickler that only rebuilds numpy arrays.

    A pickle can run arbitrary code when loaded. This class refuses every
    global except the three that numpy arrays need, so a tampered file fails
    instead of running code.
    """

    _ALLOWED = {
        ("numpy.core.multiarray", "_reconstruct"),
        ("numpy._core.multiarray", "_reconstruct"),
        ("numpy", "ndarray"),
        ("numpy", "dtype"),
    }

    def find_class(self, module: str, name: str):
        if (module, name) not in self._ALLOWED:
            raise pickle.UnpicklingError(f"refusing to load {module}.{name}")
        if module == "numpy.core.multiarray":
            module = "numpy._core.multiarray"
        return super().find_class(module, name)


def read_flight_arrays(root: str | Path = RAW_DIR) -> dict[int, np.ndarray]:
    """Read flight_data.pkl into a dict of flight_id to (seconds, 23) arrays.

    Needs about 3 GB of memory for the 2days subset.
    """
    root = resolve_root(root)
    with open(root / DATA_FILE, "rb") as f:
        arrays = _NumpyOnlyUnpickler(f).load()
    if not isinstance(arrays, dict):
        raise ValueError(f"{DATA_FILE} does not hold a dict")
    for flight_id, arr in arrays.items():
        if not isinstance(arr, np.ndarray) or arr.ndim != 2 or arr.shape[1] != len(SENSORS):
            raise ValueError(f"flight {flight_id}: expected a (seconds, 23) array")
    return {int(k): v for k, v in arrays.items()}


def _array_to_frame(arr: np.ndarray) -> pd.DataFrame:
    df = pd.DataFrame(arr.astype(np.float32), columns=list(SENSORS))
    df.insert(0, "timestep", np.arange(len(df), dtype=np.int32))
    return df


def cache_processed(
    root: str | Path = RAW_DIR,
    processed_dir: str | Path | None = None,
    overwrite: bool = False,
) -> dict[str, Path]:
    """Write `metadata.parquet` and `flights.parquet` into `processed_dir`.

    `flights.parquet` is in long format: one row per flight second, with
    columns `flight_id`, `timestep` (seconds from the start of the recording)
    and the 23 sensors as float32. The source values are float16, so the
    conversion to float32 is exact. Rows are sorted by flight_id and timestep.
    Existing files are kept unless `overwrite` is true.
    """
    processed = Path(processed_dir) if processed_dir is not None else PROCESSED_DIR
    processed.mkdir(parents=True, exist_ok=True)
    meta_path = processed / METADATA_CACHE
    flights_path = processed / FLIGHTS_CACHE

    meta = load_metadata(root)
    if overwrite or not meta_path.exists():
        meta.to_parquet(meta_path, index=False)

    if overwrite or not flights_path.exists():
        arrays = read_flight_arrays(root)
        ids = meta["flight_id"].tolist()
        if set(ids) != set(arrays):
            raise ValueError("flight ids in the header and in flight_data.pkl differ")
        schema = pa.schema(
            [("flight_id", pa.int64()), ("timestep", pa.int32())]
            + [(s, pa.float32()) for s in SENSORS]
        )
        tmp_path = flights_path.with_suffix(".parquet.tmp")
        with pq.ParquetWriter(tmp_path, schema, compression="zstd") as writer:
            for start in range(0, len(ids), FLIGHTS_PER_ROW_GROUP):
                frames = []
                for flight_id in ids[start : start + FLIGHTS_PER_ROW_GROUP]:
                    df = _array_to_frame(arrays[flight_id])
                    df.insert(0, "flight_id", np.int64(flight_id))
                    frames.append(df)
                batch = pd.concat(frames, ignore_index=True)
                table = pa.Table.from_pandas(batch, schema=schema, preserve_index=False)
                writer.write_table(table, row_group_size=len(batch))
        tmp_path.replace(flights_path)

    return {"metadata": meta_path, "flights": flights_path}


def load_flight(
    root: str | Path,
    flight_id: int,
    processed_dir: str | Path | None = None,
) -> pd.DataFrame:
    """Return one flight's per-second readings.

    Columns: `timestep` and the 23 sensors in `SENSORS` (float32, NaN where
    the sensor has no value). Reads `flights.parquet` when it exists, which is
    fast. Otherwise it reads the whole pickle, which takes seconds and about
    3 GB of memory; run `cache_processed` first when loading many flights.
    """
    processed = Path(processed_dir) if processed_dir is not None else PROCESSED_DIR
    cache = processed / FLIGHTS_CACHE
    if cache.exists():
        table = pq.read_table(cache, filters=[("flight_id", "==", int(flight_id))])
        if table.num_rows == 0:
            raise KeyError(f"flight {flight_id} not found")
        df = table.to_pandas().drop(columns="flight_id")
        return df.sort_values("timestep", ignore_index=True)
    arrays = read_flight_arrays(root)
    if int(flight_id) not in arrays:
        raise KeyError(f"flight {flight_id} not found")
    return _array_to_frame(arrays[int(flight_id)])


def iter_flights(
    root: str | Path = RAW_DIR,
    processed_dir: str | Path | None = None,
) -> Iterator[tuple[int, pd.DataFrame]]:
    """Yield (flight_id, readings) for every flight, in flight_id order.

    Uses `flights.parquet` one row group at a time when it exists, so memory
    stays low. Otherwise reads the pickle.
    """
    processed = Path(processed_dir) if processed_dir is not None else PROCESSED_DIR
    cache = processed / FLIGHTS_CACHE
    if cache.exists():
        pf = pq.ParquetFile(cache)
        for i in range(pf.num_row_groups):
            group = pf.read_row_group(i).to_pandas()
            for flight_id, df in group.groupby("flight_id", sort=True):
                yield int(flight_id), df.drop(columns="flight_id").reset_index(drop=True)
        return
    arrays = read_flight_arrays(root)
    for flight_id in sorted(arrays):
        yield flight_id, _array_to_frame(arrays[flight_id])
