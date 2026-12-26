"""Checks run on the saved test predictions after the experiment (D17)."""

from __future__ import annotations

import pandas as pd
from sklearn.metrics import roc_auc_score

DAY_GROUPS = {"1 day before": -1, "2 days before": -2}


def auc_by_days_before(predictions: pd.DataFrame, meta: pd.DataFrame) -> pd.DataFrame:
    """ROC AUC of flights 1 day before maintenance, and of flights 2 days before (D17).

    Each AUC compares one group of "before" flights with all "after" flights, so the two
    numbers share the same healthy flights and differ only in how close the problem flights
    are to the maintenance. If a group has no flights in a pool, its AUC is NaN.
    `predictions` has columns scheme, model, seed, flight_id, label
    and p. `meta` has flight_id and days_from_maintenance (negative for "before" flights).
    """
    days = meta.set_index("flight_id")["days_from_maintenance"]
    df = predictions.copy()
    df["days"] = df["flight_id"].map(days)
    if df["days"].isna().any():
        raise ValueError("some predicted flights have no days_from_maintenance")
    rows = []
    for (scheme, model, seed), part in df.groupby(["scheme", "model", "seed"], sort=True):
        after = part[part["label"] == 0]
        row = {"scheme": scheme, "model": model, "seed": seed}
        for name, day in DAY_GROUPS.items():
            before = part[(part["label"] == 1) & (part["days"] == day)]
            both = pd.concat([before, after])
            defined = len(before) > 0 and len(after) > 0
            auc = roc_auc_score(both["label"], both["p"]) if defined else float("nan")
            row[f"auc_{name.replace(' ', '_')}"] = auc
            row[f"n_{name.replace(' ', '_')}"] = len(before)
        rows.append(row)
    out = pd.DataFrame(rows)
    out["difference"] = out["auc_1_day_before"] - out["auc_2_days_before"]
    return out


LEVEL_TYPE = "type"
LEVEL_GROUP = "group"
_LEVEL_COLUMNS = {LEVEL_TYPE: "maintenance_type", LEVEL_GROUP: "maintenance_group"}
AUC_BY_TYPE_COLUMNS = ["scheme", "model", "seed", "level", "name", "auc", "n_before", "n_after"]


def auc_by_maintenance_type(predictions: pd.DataFrame, meta: pd.DataFrame) -> pd.DataFrame:
    """ROC AUC within each maintenance type and within each maintenance group (D23).

    For each scheme, model and seed, and for each maintenance type, the AUC compares that
    type's "before" flights with that type's "after" flights. The same is done for each
    maintenance group (baffle, cylinder, engine, oil, other). Both levels are in one frame:
    `level` is "type" or "group" and `name` is the type or group.

    `predictions` has columns scheme, model, seed, flight_id, label and p (the pooled test
    predictions). `meta` has flight_id, maintenance_type and maintenance_group. When a type
    or group has flights of only one label in a pool, its AUC is NaN.

    Output columns: scheme, model, seed, level, name, auc, n_before, n_after.
    """
    lookup = meta.set_index("flight_id")[list(_LEVEL_COLUMNS.values())]
    df = predictions.copy()
    if not df["flight_id"].isin(lookup.index).all():
        raise ValueError("some predicted flights are not in the metadata")
    for column in _LEVEL_COLUMNS.values():
        df[column] = df["flight_id"].map(lookup[column])
        if df[column].isna().any():
            raise ValueError(f"some predicted flights have no {column}")
    rows = []
    for (scheme, model, seed), part in df.groupby(["scheme", "model", "seed"], sort=True):
        for level, column in _LEVEL_COLUMNS.items():
            for name, sub in part.groupby(column, sort=True):
                n_before = int((sub["label"] == 1).sum())
                n_after = int((sub["label"] == 0).sum())
                auc = (
                    float(roc_auc_score(sub["label"], sub["p"]))
                    if n_before and n_after
                    else float("nan")
                )
                rows.append(
                    {
                        "scheme": scheme,
                        "model": model,
                        "seed": seed,
                        "level": level,
                        "name": str(name),
                        "auc": auc,
                        "n_before": n_before,
                        "n_after": n_after,
                    }
                )
    return pd.DataFrame(rows, columns=AUC_BY_TYPE_COLUMNS)


def summarise_auc_by_type(table: pd.DataFrame) -> pd.DataFrame:
    """Mean, minimum and maximum of the AUC across seeds, from `auc_by_maintenance_type`.

    One row per scheme, model, level and name. `n_seeds` counts the seeds with a defined
    (not NaN) AUC. `n_before` and `n_after` are the largest counts across seeds; with pooled
    test predictions every seed holds every flight, so they are the same in every seed.
    Rows are sorted by scheme, model, level and then by mean AUC, highest first.
    """
    keys = ["scheme", "model", "level", "name"]
    g = table.groupby(keys, sort=True)
    out = g["auc"].agg(auc_mean="mean", auc_min="min", auc_max="max", n_seeds="count")
    out["n_before"] = g["n_before"].max()
    out["n_after"] = g["n_after"].max()
    out = out.reset_index()
    return out.sort_values(
        ["scheme", "model", "level", "auc_mean"],
        ascending=[True, True, True, False],
        kind="stable",
        ignore_index=True,
    )
