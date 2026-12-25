"""Checks run on the saved test predictions after the experiment (D17)."""

from __future__ import annotations

import pandas as pd
from sklearn.metrics import roc_auc_score

DAY_GROUPS = {"1 day before": -1, "2 days before": -2}


def auc_by_days_before(predictions: pd.DataFrame, meta: pd.DataFrame) -> pd.DataFrame:
    """ROC AUC of flights 1 day before maintenance, and of flights 2 days before (D17).

    Each AUC compares one group of "before" flights with all "after" flights, so the two
    numbers share the same healthy flights and differ only in how close the problem flights
    are to the maintenance. `predictions` has columns scheme, model, seed, flight_id, label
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
            row[f"auc_{name.replace(' ', '_')}"] = roc_auc_score(both["label"], both["p"])
            row[f"n_{name.replace(' ', '_')}"] = len(before)
        rows.append(row)
    out = pd.DataFrame(rows)
    out["difference"] = out["auc_1_day_before"] - out["auc_2_days_before"]
    return out
