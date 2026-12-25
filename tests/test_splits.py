import json

import numpy as np
import pandas as pd
import pytest

from aircraft_maintenance.splits import (
    SplitIntegrityError,
    fold_assignment_fingerprint,
    group_column,
    group_folds,
    inner_folds,
    leakage_report,
    load_split,
    make_test_split,
    original_folds,
    outer_folds,
    random_folds,
    random_split,
    save_split,
    split_fingerprint,
    type_folds,
)


def make_meta(n_aircraft=30, events_per_aircraft=3, flights_per_side=4, with_aircraft=True):
    """Synthetic metadata: each event has flights before (label 1) and after (label 0)."""
    rows = []
    fid = 0
    for a in range(n_aircraft):
        for e in range(events_per_aircraft):
            for label in (1, 0):
                for _ in range(flights_per_side):
                    rows.append(
                        {
                            "flight_id": fid,
                            "aircraft_id": f"N{a:03d}" if with_aircraft else np.nan,
                            "event_id": f"E{a:03d}_{e}",
                            "label": label,
                        }
                    )
                    fid += 1
    return pd.DataFrame(rows)


def test_group_column_prefers_aircraft():
    assert group_column(make_meta()) == "aircraft_id"


def test_group_column_falls_back_to_event_when_aircraft_all_missing():
    assert group_column(make_meta(with_aircraft=False)) == "event_id"
    assert group_column(make_meta().drop(columns="aircraft_id")) == "event_id"


def test_group_column_errors():
    meta = make_meta().drop(columns=["aircraft_id", "event_id"])
    with pytest.raises(ValueError, match="neither"):
        group_column(meta)
    partial = make_meta()
    partial.loc[0, "aircraft_id"] = np.nan
    with pytest.raises(ValueError, match="missing for 1"):
        group_column(partial)


@pytest.mark.parametrize("with_aircraft", [True, False])
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_group_split_never_shares_a_group(with_aircraft, seed):
    meta = make_meta(with_aircraft=with_aircraft)
    train, test = make_test_split(meta, test_fraction=0.2, seed=seed)
    assert set(train).isdisjoint(test)
    assert len(train) + len(test) == len(meta)
    report = leakage_report(meta, train, test)
    assert report["n_shared_groups"] == 0
    assert report["n_flights_in_both"] == 0
    assert all(v == 0 for v in report["shared_by_column"].values())
    assert 0.1 < report["test_share"] < 0.3
    assert abs(report["label_rate_train"] - report["label_rate_test"]) < 0.1


def test_group_split_is_repeatable_for_a_seed():
    meta = make_meta()
    assert make_test_split(meta, seed=3) == make_test_split(meta, seed=3)


def test_group_split_needs_enough_groups():
    with pytest.raises(ValueError, match="distinct"):
        make_test_split(make_meta(n_aircraft=3), test_fraction=0.2)


def test_random_split_shares_groups():
    meta = make_meta()
    train, test = random_split(meta, test_fraction=0.2, seed=0)
    assert set(train).isdisjoint(test)
    report = leakage_report(meta, train, test)
    assert report["n_shared_groups"] > 0
    assert report["shared_by_column"]["event_id"] > 0


def test_group_folds_keep_groups_apart():
    meta = make_meta()
    train, _ = make_test_split(meta, seed=0)
    meta_train = meta[meta["flight_id"].isin(train)].reset_index(drop=True)
    folds = group_folds(meta_train, n_splits=5, seed=0)
    assert len(folds) == 5
    seen_val = np.concatenate([val for _, val in folds])
    assert sorted(seen_val) == list(range(len(meta_train)))
    groups = meta_train["aircraft_id"].to_numpy()
    for fit, val in folds:
        assert set(groups[fit]).isdisjoint(groups[val])


def test_fingerprint_is_stable_and_order_free():
    ids = [5, 3, 9, 1]
    assert split_fingerprint(ids) == split_fingerprint([1, 3, 5, 9])
    assert split_fingerprint(ids) == split_fingerprint(np.array(ids))
    assert len(split_fingerprint(ids)) == 64


def test_fingerprint_changes_when_ids_change():
    assert split_fingerprint([1, 3, 5, 9]) != split_fingerprint([1, 3, 5, 10])
    assert split_fingerprint([1, 3, 5, 9]) != split_fingerprint([1, 3, 5])


def test_save_and_load_round_trip(tmp_path):
    meta = make_meta()
    train, test = make_test_split(meta, seed=0)
    path = tmp_path / "split.json"
    fp = save_split(path, np.array(train), np.array(test))
    assert fp == split_fingerprint(test)
    train2, test2 = load_split(path, expected_test_fingerprint=fp)
    assert sorted(train2) == sorted(train)
    assert sorted(test2) == sorted(test)


def _tamper(path, change):
    record = json.loads(path.read_text(encoding="utf-8"))
    change(record)
    path.write_text(json.dumps(record), encoding="utf-8")


def test_load_rejects_tampered_test_ids(tmp_path):
    path = tmp_path / "split.json"
    save_split(path, [1, 2, 3, 4], [5, 6])

    def swap(r):
        r["test_ids"] = [5, 7]

    _tamper(path, swap)
    with pytest.raises(SplitIntegrityError, match="test fingerprint"):
        load_split(path)


def test_load_rejects_tampered_train_ids(tmp_path):
    path = tmp_path / "split.json"
    save_split(path, [1, 2, 3, 4], [5, 6])

    def swap(r):
        r["train_ids"] = [1, 2, 3, 8]

    _tamper(path, swap)
    with pytest.raises(SplitIntegrityError, match="train fingerprint"):
        load_split(path)


def test_load_rejects_wrong_expected_fingerprint(tmp_path):
    path = tmp_path / "split.json"
    save_split(path, [1, 2, 3, 4], [5, 6])
    with pytest.raises(SplitIntegrityError, match="expected"):
        load_split(path, expected_test_fingerprint=split_fingerprint([5, 7]))


def test_load_rejects_malformed_file(tmp_path):
    path = tmp_path / "split.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(SplitIntegrityError, match="malformed"):
        load_split(path)


def test_save_refuses_overlap(tmp_path):
    with pytest.raises(ValueError, match="both"):
        save_split(tmp_path / "split.json", [1, 2, 3], [3, 4])


def test_meta_with_duplicate_flight_ids_is_rejected():
    meta = make_meta()
    meta.loc[1, "flight_id"] = meta.loc[0, "flight_id"]
    with pytest.raises(ValueError, match="not unique"):
        make_test_split(meta)


def make_fold_meta(n_types=7, per_type=20):
    """Metadata with the authors' fold column and maintenance types, as in the real data."""
    rows = []
    for t in range(n_types):
        for i in range(per_type):
            rows.append(
                {
                    "flight_id": len(rows) * 2 + 1,
                    "label": i % 2,
                    "maintenance_type": f"type {t}",
                    "original_fold": 10 + i * 5 // per_type,
                }
            )
    return pd.DataFrame(rows)


def test_original_folds_renumber_the_authors_folds():
    meta = make_fold_meta()
    folds = original_folds(meta)
    assert set(folds) == {0, 1, 2, 3, 4}
    assert (folds == meta["original_fold"].to_numpy() - 10).all()
    assert (outer_folds(meta, "main", seed=3) == folds).all()


def test_original_folds_need_the_column():
    with pytest.raises(ValueError, match="original_fold"):
        original_folds(make_fold_meta().drop(columns="original_fold"))


def test_random_folds_are_stratified_and_seeded():
    meta = make_fold_meta()
    a = random_folds(meta, 5, seed=0)
    assert set(a) == set(range(5))
    for k in range(5):
        assert meta["label"].to_numpy()[a == k].mean() == pytest.approx(0.5, abs=0.1)
    assert (random_folds(meta, 5, seed=0) == a).all()
    assert (random_folds(meta, 5, seed=1) != a).any()


def test_type_folds_never_split_a_type():
    meta = make_fold_meta()
    for seed in range(3):
        folds = type_folds(meta, 5, seed=seed)
        per_type = pd.Series(folds).groupby(meta["maintenance_type"]).nunique()
        assert (per_type == 1).all()
        assert set(folds) == set(range(5))
    with pytest.raises(ValueError, match="distinct"):
        type_folds(meta[meta["maintenance_type"].isin(["type 0", "type 1"])], 5)


def test_inner_folds_follow_the_scheme():
    meta = make_fold_meta()
    train = meta[meta["original_fold"] != 10]
    assert len(set(inner_folds(train, "main"))) == 4
    assert len(set(inner_folds(train, "random", seed=0, n_splits=4))) == 4
    inner = inner_folds(train, "new_types", seed=0, n_splits=4)
    assert (pd.Series(inner).groupby(train["maintenance_type"].to_numpy()).nunique() == 1).all()
    with pytest.raises(ValueError, match="unknown scheme"):
        outer_folds(meta, "by_date")


def test_fold_assignment_fingerprint_is_order_free_and_sensitive():
    ids, folds = [3, 1, 2], [0, 1, 1]
    fp = fold_assignment_fingerprint(ids, folds)
    assert fp == fold_assignment_fingerprint([1, 2, 3], [1, 1, 0])
    assert fp != fold_assignment_fingerprint(ids, [0, 1, 0])
    with pytest.raises(ValueError):
        fold_assignment_fingerprint(ids, [0, 1])
