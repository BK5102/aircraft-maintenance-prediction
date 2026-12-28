import os
import pickle
import shutil
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from aircraft_maintenance import data
from aircraft_maintenance.data import (
    METADATA_COLUMNS,
    SENSORS,
    cache_processed,
    iter_flights,
    load_flight,
    load_metadata,
    read_flight_arrays,
    resolve_root,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "2days"
FIXTURE_IDS = [1, 2, 7, 9, 11, 20]
FIXTURE_LENGTHS = {1: 8, 2: 6, 7: 10, 9: 5, 11: 12, 20: 7}


@pytest.fixture
def raw_root(tmp_path):
    root = tmp_path / "raw" / "2days"
    shutil.copytree(FIXTURE, root)
    return root


def test_metadata_columns_and_rows():
    meta = load_metadata(FIXTURE)
    assert list(meta.columns) == list(METADATA_COLUMNS)
    assert meta["flight_id"].tolist() == FIXTURE_IDS
    assert meta["flight_id"].is_unique


def test_label_is_one_before_maintenance():
    meta = load_metadata(FIXTURE).set_index("flight_id")
    assert meta.loc[[1, 2, 9], "label"].tolist() == [1, 1, 1]
    assert meta.loc[[7, 11, 20], "label"].tolist() == [0, 0, 0]
    assert (meta["label"].eq(1) == meta["days_from_maintenance"].lt(0)).all()


def test_missing_identifiers_are_nan():
    meta = load_metadata(FIXTURE)
    assert meta["aircraft_id"].isna().all()
    assert meta["event_id"].isna().all()
    assert "date" not in meta.columns


def test_maintenance_type_group_and_fold():
    meta = load_metadata(FIXTURE).set_index("flight_id")
    assert meta.loc[7, "maintenance_type"] == "intake gasket leak/damage"
    assert meta.loc[1, "maintenance_group"] == "other"
    assert meta.loc[9, "maintenance_group"] == "baffle"
    assert meta["original_fold"].tolist() == [0, 0, 1, 2, 3, 4]
    assert meta.loc[11, "flight_length_s"] == 12


def test_resolve_root_accepts_parent_folder(raw_root):
    assert resolve_root(raw_root.parent) == raw_root
    with pytest.raises(FileNotFoundError):
        resolve_root(raw_root.parent.parent)


def test_metadata_rejects_label_that_contradicts_date_diff(raw_root):
    header = raw_root / "flight_header.csv"
    text = header.read_text().replace("\n1,1,-1,", "\n1,0,-1,")
    header.write_text(text)
    with pytest.raises(ValueError, match="date_diff"):
        load_metadata(raw_root)


def test_all_missing_hierarchy_becomes_other_without_warning(raw_root):
    header = raw_root / "flight_header.csv"
    raw = pd.read_csv(header)
    raw["hierarchy"] = np.nan
    raw.to_csv(header, index=False)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        meta = load_metadata(raw_root)
    assert (meta["maintenance_group"] == "other").all()
    assert str(meta["maintenance_group"].dtype) == "string"


def test_hierarchy_text_values_are_kept():
    raw = pd.read_csv(FIXTURE / "flight_header.csv").sort_values("Master Index")
    meta = load_metadata(FIXTURE)
    expected = raw["hierarchy"].where(raw["hierarchy"].notna(), "other").tolist()
    assert meta["maintenance_group"].tolist() == expected


def test_metadata_rejects_duplicate_index(raw_root):
    header = raw_root / "flight_header.csv"
    text = header.read_text().replace("\n2,1,-2,", "\n1,1,-2,")
    header.write_text(text)
    with pytest.raises(ValueError, match="not unique"):
        load_metadata(raw_root)


def test_read_flight_arrays_shapes():
    arrays = read_flight_arrays(FIXTURE)
    assert sorted(arrays) == FIXTURE_IDS
    for flight_id, arr in arrays.items():
        assert arr.shape == (FIXTURE_LENGTHS[flight_id], len(SENSORS))
        assert arr.dtype == np.float16


def test_flight_length_matches_array_length():
    meta = load_metadata(FIXTURE).set_index("flight_id")
    arrays = read_flight_arrays(FIXTURE)
    for flight_id, arr in arrays.items():
        assert meta.loc[flight_id, "flight_length_s"] == arr.shape[0]


class _RunsCode:
    def __reduce__(self):
        return (os.getcwd, ())


def test_unpickler_refuses_non_numpy_objects(raw_root):
    with open(raw_root / "flight_data.pkl", "wb") as f:
        pickle.dump({1: _RunsCode()}, f, protocol=3)
    with pytest.raises(pickle.UnpicklingError, match="refusing"):
        read_flight_arrays(raw_root)


def test_load_flight_without_cache(raw_root, tmp_path):
    df = load_flight(raw_root, 9, processed_dir=tmp_path / "none")
    assert list(df.columns) == ["timestep", *SENSORS]
    assert df["timestep"].tolist() == list(range(5))
    assert df["volt2"].isna().all()
    expected = read_flight_arrays(raw_root)[9].astype(np.float32)
    np.testing.assert_array_equal(df[list(SENSORS)].to_numpy(), expected)


def test_load_flight_unknown_id(raw_root, tmp_path):
    with pytest.raises(KeyError):
        load_flight(raw_root, 999, processed_dir=tmp_path / "none")


def test_cache_round_trip(raw_root, tmp_path, monkeypatch):
    monkeypatch.setattr(data, "FLIGHTS_PER_ROW_GROUP", 4)
    processed = tmp_path / "processed"
    paths = cache_processed(raw_root, processed_dir=processed)
    assert paths["metadata"].exists() and paths["flights"].exists()

    meta = pd.read_parquet(paths["metadata"])
    pd.testing.assert_frame_equal(meta, load_metadata(raw_root))

    flights = pd.read_parquet(paths["flights"])
    assert len(flights) == sum(FIXTURE_LENGTHS.values())

    arrays = read_flight_arrays(raw_root)
    seen = []
    for flight_id, df in iter_flights(raw_root, processed_dir=processed):
        seen.append(flight_id)
        np.testing.assert_array_equal(
            df[list(SENSORS)].to_numpy(), arrays[flight_id].astype(np.float32)
        )
        cached = load_flight(raw_root, flight_id, processed_dir=processed)
        pd.testing.assert_frame_equal(cached, df)
    assert seen == FIXTURE_IDS
    with pytest.raises(KeyError):
        load_flight(raw_root, 999, processed_dir=processed)


def test_cache_keeps_existing_files(raw_root, tmp_path):
    processed = tmp_path / "processed"
    paths = cache_processed(raw_root, processed_dir=processed)
    before = paths["flights"].stat().st_mtime_ns
    cache_processed(raw_root, processed_dir=processed)
    assert paths["flights"].stat().st_mtime_ns == before


def test_iter_flights_without_cache(raw_root, tmp_path):
    ids = [fid for fid, _ in iter_flights(raw_root, processed_dir=tmp_path / "none")]
    assert ids == FIXTURE_IDS
