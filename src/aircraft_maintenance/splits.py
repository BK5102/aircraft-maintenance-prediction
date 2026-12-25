"""Train and test splits that keep each aircraft (or maintenance event) on one side.

The test split is made once, saved with a SHA-256 fingerprint of its flight IDs, and
committed before any model is tuned (CLAUDE.md rule 3). Tuning and threshold choice use
group-aware folds inside the training split only. A plain random split exists only to
measure how much leakage raises scores (D6).

Input contract: a metadata DataFrame with one row per flight and the columns
`flight_id`, `aircraft_id` (may be all missing), `event_id` and `label`
(1 = flight before maintenance, 0 = flight after maintenance).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import StratifiedGroupKFold, train_test_split

GROUP_COLUMNS = ("aircraft_id", "event_id")
SPLIT_FORMAT_VERSION = 1


class SplitIntegrityError(ValueError):
    """A saved split file does not match its own fingerprint or is malformed."""


def _check_meta(meta: pd.DataFrame) -> None:
    for col in ("flight_id", "label"):
        if col not in meta.columns:
            raise ValueError(f"metadata has no '{col}' column")
    if meta["flight_id"].isna().any():
        raise ValueError("metadata has missing flight_id values")
    if meta["flight_id"].duplicated().any():
        dupes = meta.loc[meta["flight_id"].duplicated(), "flight_id"].head(5).tolist()
        raise ValueError(f"flight_id is not unique; examples: {dupes}")
    labels = set(pd.unique(meta["label"]))
    if not labels <= {0, 1}:
        raise ValueError(f"label must be 0 or 1; found {sorted(labels, key=str)}")


def group_column(meta: pd.DataFrame) -> str:
    """Return the column that defines a group: `aircraft_id` if usable, else `event_id`.

    `aircraft_id` is used when the column exists and has at least one value. If it has
    some values but not all, this raises, because a flight with no aircraft cannot be
    placed safely. The data step must fill or drop those rows first.
    """
    if "aircraft_id" in meta.columns and meta["aircraft_id"].notna().any():
        n_missing = int(meta["aircraft_id"].isna().sum())
        if n_missing:
            raise ValueError(
                f"aircraft_id is missing for {n_missing} of {len(meta)} flights; "
                "fill or drop these rows before splitting"
            )
        return "aircraft_id"
    if "event_id" in meta.columns:
        n_missing = int(meta["event_id"].isna().sum())
        if n_missing:
            raise ValueError(
                f"aircraft_id is unusable and event_id is missing for {n_missing} flights"
            )
        return "event_id"
    raise ValueError(
        "metadata has neither a usable 'aircraft_id' column nor an 'event_id' column; "
        "a group split is not possible"
    )


def _groups(meta: pd.DataFrame, col: str) -> np.ndarray:
    # Cast to str so that mixed or numeric IDs sort the same way inside scikit-learn.
    return meta[col].astype(str).to_numpy()


def _n_splits_for(test_fraction: float) -> int:
    if not 0.0 < test_fraction < 1.0:
        raise ValueError("test_fraction must be between 0 and 1")
    n_splits = int(round(1.0 / test_fraction))
    if n_splits < 2:
        raise ValueError("test_fraction is too large; it must be at most 0.5")
    return n_splits


def make_test_split(
    meta: pd.DataFrame, test_fraction: float = 0.2, seed: int = 0
) -> tuple[list, list]:
    """Split flights into train and test so that no group is on both sides.

    Uses StratifiedGroupKFold with round(1 / test_fraction) folds and takes the first
    fold as the test set. This keeps the share of label 1 close on both sides. The test
    share is therefore close to test_fraction but not exact; `leakage_report` gives the
    real share.

    Returns two lists of flight IDs: (train_ids, test_ids).
    """
    _check_meta(meta)
    col = group_column(meta)
    groups = _groups(meta, col)
    n_splits = _n_splits_for(test_fraction)
    n_groups = len(np.unique(groups))
    if n_groups < n_splits:
        raise ValueError(
            f"only {n_groups} distinct {col} values; at least {n_splits} are needed "
            f"for test_fraction={test_fraction}"
        )
    splitter = StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=seed)
    ids = meta["flight_id"].to_numpy()
    y = meta["label"].to_numpy().astype(int)
    train_pos, test_pos = next(splitter.split(ids, y, groups))
    return _native(ids[train_pos]), _native(ids[test_pos])


def group_folds(
    meta_train: pd.DataFrame, n_splits: int = 5, seed: int = 0
) -> list[tuple[np.ndarray, np.ndarray]]:
    """Group-aware cross-validation folds inside the training split.

    Returns a list of (fit_positions, validation_positions). The positions index the
    rows of `meta_train` in its current order, so the list can be passed directly as
    `cv=` to scikit-learn functions when the feature rows are in the same order.
    No group appears in both parts of any fold.
    """
    _check_meta(meta_train)
    col = group_column(meta_train)
    groups = _groups(meta_train, col)
    n_groups = len(np.unique(groups))
    if n_groups < n_splits:
        raise ValueError(f"only {n_groups} distinct {col} values for {n_splits} folds")
    splitter = StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=seed)
    y = meta_train["label"].to_numpy().astype(int)
    return [(fit, val) for fit, val in splitter.split(np.zeros(len(y)), y, groups)]


def random_split(
    meta: pd.DataFrame, test_fraction: float = 0.2, seed: int = 0
) -> tuple[list, list]:
    """Plain random split by flight, stratified by label. It ignores groups.

    Use this only to measure how much leakage raises scores (D6). Never use it to
    report a model's result.
    """
    _check_meta(meta)
    ids = meta["flight_id"].to_numpy()
    y = meta["label"].to_numpy().astype(int)
    train_ids, test_ids = train_test_split(
        ids, test_size=test_fraction, random_state=seed, stratify=y
    )
    return _native(train_ids), _native(test_ids)


def split_fingerprint(ids: Iterable) -> str:
    """SHA-256 of the flight IDs, sorted as text and joined by newlines.

    Order does not matter. Each ID is converted with str() first, so the integer 7 and
    the text "7" give the same fingerprint, and 7 and 7.0 do not.
    """
    text = "\n".join(sorted(str(i) for i in ids))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _native(values: Sequence | np.ndarray) -> list:
    # Convert numpy scalars to plain Python values so the IDs can be written as JSON.
    return [v.item() if isinstance(v, np.generic) else v for v in values]


def save_split(path: str | Path, train_ids: Iterable, test_ids: Iterable) -> str:
    """Write the split to JSON with fingerprints of both sides. Returns the test fingerprint.

    Refuses to save if a flight ID is on both sides or appears twice.
    """
    train = _native(list(train_ids))
    test = _native(list(test_ids))
    _check_disjoint(train, test)
    record = {
        "format_version": SPLIT_FORMAT_VERSION,
        "n_train": len(train),
        "n_test": len(test),
        "test_fingerprint": split_fingerprint(test),
        "train_fingerprint": split_fingerprint(train),
        "test_ids": sorted(test, key=str),
        "train_ids": sorted(train, key=str),
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    return record["test_fingerprint"]


def load_split(path: str | Path, expected_test_fingerprint: str | None = None) -> tuple[list, list]:
    """Read a split saved by `save_split` and check it. Returns (train_ids, test_ids).

    Raises SplitIntegrityError if a fingerprint does not match the IDs in the file,
    if the counts are wrong, if a flight is on both sides, or if the test fingerprint
    differs from `expected_test_fingerprint` (for example the one committed in git).
    """
    try:
        record = json.loads(Path(path).read_text(encoding="utf-8"))
        train = record["train_ids"]
        test = record["test_ids"]
        stored_test = record["test_fingerprint"]
        stored_train = record["train_fingerprint"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise SplitIntegrityError(f"split file {path} is malformed: {exc}") from exc
    if record.get("n_train") != len(train) or record.get("n_test") != len(test):
        raise SplitIntegrityError("split file counts do not match its ID lists")
    if split_fingerprint(test) != stored_test:
        raise SplitIntegrityError("test IDs do not match the stored test fingerprint")
    if split_fingerprint(train) != stored_train:
        raise SplitIntegrityError("train IDs do not match the stored train fingerprint")
    if expected_test_fingerprint is not None and stored_test != expected_test_fingerprint:
        raise SplitIntegrityError(
            "test fingerprint differs from the expected value: "
            f"{stored_test} != {expected_test_fingerprint}"
        )
    try:
        _check_disjoint(train, test)
    except ValueError as exc:
        raise SplitIntegrityError(str(exc)) from exc
    return train, test


def _check_disjoint(train: list, test: list) -> None:
    train_s = {str(i) for i in train}
    test_s = {str(i) for i in test}
    if len(train_s) != len(train) or len(test_s) != len(test):
        raise ValueError("a flight ID appears more than once within one side of the split")
    both = train_s & test_s
    if both:
        raise ValueError(f"{len(both)} flight IDs are in both train and test")


def leakage_report(meta: pd.DataFrame, train_ids: Iterable, test_ids: Iterable) -> dict:
    """Count how many groups appear on both sides of a split.

    `n_shared_groups` uses the column from `group_column`. It must be 0 for a group
    split. `shared_by_column` repeats the count for every group column that has values,
    so a split by aircraft also shows shared maintenance events. The report also gives
    the real test share and the share of label 1 on each side.
    """
    _check_meta(meta)
    train_s = {str(i) for i in train_ids}
    test_s = {str(i) for i in test_ids}
    key = meta["flight_id"].astype(str)
    in_train = key.isin(train_s).to_numpy()
    in_test = key.isin(test_s).to_numpy()
    unknown = (train_s | test_s) - set(key)
    if unknown:
        raise ValueError(f"{len(unknown)} split flight IDs are not in the metadata")

    col = group_column(meta)
    shared_by_column = {}
    for c in GROUP_COLUMNS:
        if c in meta.columns and meta[c].notna().any():
            g = meta[c].astype(str).to_numpy()
            shared = set(g[in_train]) & set(g[in_test])
            shared_by_column[c] = len(shared)
    groups = _groups(meta, col)
    shared_main = sorted(set(groups[in_train]) & set(groups[in_test]))
    y = meta["label"].to_numpy().astype(int)
    n_train, n_test = int(in_train.sum()), int(in_test.sum())
    return {
        "group_column": col,
        "n_train": n_train,
        "n_test": n_test,
        "test_share": n_test / (n_train + n_test) if n_train + n_test else float("nan"),
        "n_flights_in_both": len(train_s & test_s),
        "n_groups_train": len(set(groups[in_train])),
        "n_groups_test": len(set(groups[in_test])),
        "n_shared_groups": len(shared_main),
        "shared_groups_sample": shared_main[:10],
        "shared_by_column": shared_by_column,
        "label_rate_train": float(y[in_train].mean()) if n_train else float("nan"),
        "label_rate_test": float(y[in_test].mean()) if n_test else float("nan"),
    }
