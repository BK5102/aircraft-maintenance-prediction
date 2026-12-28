"""Checks of three assumptions behind the cost comparison (D33, D35, D36).

- `index_order_checks`: does the flight index follow time, or keep each repair's flights
  together? If it did, neighbouring flights would have similar outside air temperatures, and
  consecutive before-repair flights would count down towards the repair (D33).
- `recall_by_position`: the share of before-repair flights inspected at each position before
  the repair (0 = the last flight). Scoring each flight on its own counts every uninspected
  flight as missed; the positions show whether the early flights, which matter most when one
  inspection would stop the later flights, are caught (D35).
- `healthy_score_drift` and `real_share_sensitivity`: do healthy flights score differently
  2 days after a repair than 1 day after, and do the costs at assumed shares change when the
  false alarm rate is measured on the 2-day flights only (D36)?
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from aircraft_maintenance import models as M


def _lag1_correlation(x: np.ndarray) -> float:
    """Correlation of each value with the next one, over pairs where both are present."""
    a, b = x[:-1], x[1:]
    ok = ~(np.isnan(a) | np.isnan(b))
    if ok.sum() < 3 or np.std(a[ok]) == 0 or np.std(b[ok]) == 0:
        return float("nan")
    return float(np.corrcoef(a[ok], b[ok])[0, 1])


def _countdown_share(values: np.ndarray) -> float:
    """Share of consecutive pairs where the value drops by exactly 1 (4, 3, 2, 1, 0 order)."""
    if values.size < 2:
        return float("nan")
    return float(np.mean(values[:-1] - values[1:] == 1))


def index_order_checks(
    meta: pd.DataFrame, features: pd.DataFrame, sensor: str = "OAT__mean", seed: int = 0
) -> pd.DataFrame:
    """Index-order statistics per maintenance type and for all types, with shuffled baselines.

    For each type, flights are sorted by `flight_id`. `sensor_lag1_*` is the correlation of
    the sensor's per-flight value with the next flight's value. `countdown_share_*` is the
    share of consecutive before-repair flights whose `number_flights_before` drops by 1.
    The `_shuffled` columns repeat each statistic after shuffling the flights within each
    type, which is what the statistic looks like when the order carries no information.
    The "all types" row pools the pairs of every type. If `sensor` is not a column of
    `features`, the sensor columns are NaN.
    """
    rng = np.random.default_rng(seed)
    df = meta.set_index("flight_id").sort_index()
    has_sensor = sensor in features.columns
    if has_sensor:
        df = df.join(features[[sensor]])
    rows = []
    pooled = {"x": [], "xs": [], "b": [], "bs": []}
    for mtype, d in df.groupby("maintenance_type", sort=True):
        x = d[sensor].to_numpy(dtype=float) if has_sensor else np.full(len(d), np.nan)
        xs = rng.permutation(x)
        b = d.loc[d["label"] == 1, "number_flights_before"].to_numpy()
        b = b[b >= 0]
        bs = rng.permutation(b)
        rows.append(
            {
                "maintenance_type": mtype,
                "n_flights": len(d),
                "n_before": int(b.size),
                "sensor_lag1_index_order": _lag1_correlation(x),
                "sensor_lag1_shuffled": _lag1_correlation(xs),
                "countdown_share_index_order": _countdown_share(b),
                "countdown_share_shuffled": _countdown_share(bs),
            }
        )
        # A NaN between types stops pairs from crossing a type boundary.
        for key, arr in (("x", x), ("xs", xs), ("b", b.astype(float)), ("bs", bs.astype(float))):
            pooled[key].append(np.append(arr, np.nan))
    x, xs, b, bs = (np.concatenate(pooled[k]) for k in ("x", "xs", "b", "bs"))
    pairs_b = ~(np.isnan(b[:-1]) | np.isnan(b[1:]))
    pairs_bs = ~(np.isnan(bs[:-1]) | np.isnan(bs[1:]))
    rows.append(
        {
            "maintenance_type": "all types",
            "n_flights": len(df),
            "n_before": int(sum(r["n_before"] for r in rows)),
            "sensor_lag1_index_order": _lag1_correlation(x),
            "sensor_lag1_shuffled": _lag1_correlation(xs),
            "countdown_share_index_order": float(np.mean((b[:-1] - b[1:])[pairs_b] == 1)),
            "countdown_share_shuffled": float(np.mean((bs[:-1] - bs[1:])[pairs_bs] == 1)),
        }
    )
    return pd.DataFrame(rows)


def _fold_thresholds(table: pd.DataFrame, keys: list[tuple], key_columns: list[str]) -> dict:
    """Map (model, seed, fold) to a vector of thresholds, one per key, in the order of `keys`."""
    out: dict = {}
    lookup = {k: i for i, k in enumerate(keys)}
    for (model, seed, fold), part in table.groupby(["model", "seed", "fold"]):
        vec = np.full(len(keys), np.nan)
        for row in part.itertuples(index=False):
            k = tuple(round(float(getattr(row, c)), 12) for c in key_columns)
            if k in lookup:
                vec[lookup[k]] = row.threshold
        out[(model, int(seed), int(fold))] = vec
    return out


def recall_by_position(
    predictions: pd.DataFrame,
    fold_costs: pd.DataFrame,
    real_fold_costs: pd.DataFrame | None,
    meta: pd.DataFrame,
    ratios: Iterable[float],
    scheme: str = "main",
) -> pd.DataFrame:
    """Share of before-repair flights inspected at each position before the repair (D35).

    Position is `number_flights_before`: 0 is the last flight before the repair, 4 the
    earliest one kept in the data. Uses each fold's threshold at each cost ratio in `ratios`,
    at the data's own share (`share` = "data") and at each assumed share. Returns the mean,
    minimum and maximum over seeds, and the flight count.
    """
    ratios = [float(r) for r in ratios]
    fc = fold_costs[(fold_costs["scheme"] == scheme) & fold_costs["model"].isin(M.MODEL_NAMES)]
    fc = fc.assign(share=-1.0)  # -1 marks the data's own share inside this function
    parts = [fc[["model", "seed", "fold", "share", "cost_ratio", "threshold"]]]
    if real_fold_costs is not None and len(real_fold_costs):
        r = real_fold_costs[real_fold_costs["scheme"] == scheme]
        parts.append(r[["model", "seed", "fold", "share", "cost_ratio", "threshold"]])
    table = pd.concat(parts, ignore_index=True)
    table = table[np.isclose(table["cost_ratio"].to_numpy()[:, None], ratios).any(axis=1)]
    keys = sorted({(round(float(s), 12), round(float(c), 12)) for s, c in
                   zip(table["share"], table["cost_ratio"], strict=True)})  # fmt: skip
    thresholds = _fold_thresholds(table, keys, ["share", "cost_ratio"])
    position = meta.set_index("flight_id")["number_flights_before"]
    pred = predictions[(predictions["scheme"] == scheme) & (predictions["label"] == 1)].copy()
    pred["position"] = pred["flight_id"].map(position).to_numpy()
    pred = pred[pred["position"] >= 0]
    counts = []
    for (model, seed, fold), part in pred.groupby(["model", "seed", "fold"]):
        vec = thresholds.get((model, int(seed), int(fold)))
        if vec is None or np.isnan(vec).any():
            raise ValueError(f"missing thresholds for {model}, seed {seed}, fold {fold}")
        inspect = part["p"].to_numpy()[:, None] >= vec[None, :]
        pos = part["position"].to_numpy().astype(int)
        for value in np.unique(pos):
            rows = pos == value
            counts.append((model, int(seed), value, inspect[rows].sum(axis=0), rows.sum()))
    per_seed = []
    for (model, seed, value), group in pd.DataFrame(
        counts, columns=["model", "seed", "position", "hits", "n"]
    ).groupby(["model", "seed", "position"]):
        hits = np.sum(np.stack(group["hits"].to_list()), axis=0)
        n = int(group["n"].sum())
        for j, (share, ratio) in enumerate(keys):
            per_seed.append(
                {"model": model, "seed": seed, "share": share, "cost_ratio": ratio,
                 "position": value, "recall": hits[j] / n, "n": n}
            )  # fmt: skip
    per_seed = pd.DataFrame(per_seed)
    out = (
        per_seed.groupby(["model", "share", "cost_ratio", "position"])
        .agg(
            recall_mean=("recall", "mean"),
            recall_min=("recall", "min"),
            recall_max=("recall", "max"),
            n_flights=("n", "first"),
        )
        .reset_index()
    )
    out["share"] = out["share"].map(lambda s: "data" if s < 0 else s).astype(object)
    out.insert(0, "scheme", scheme)
    return out


def healthy_score_drift(predictions: pd.DataFrame, meta: pd.DataFrame) -> pd.DataFrame:
    """ROC AUC of healthy flights 2 days after a repair against healthy flights 1 day after.

    0.5 means the two groups get the same scores. Below 0.5, flights further from the repair
    score lower. One row per scheme, model and seed (D36).
    """
    days = meta.set_index("flight_id")["days_from_maintenance"]
    rows = []
    healthy = predictions[predictions["label"] == 0]
    for (scheme, model, seed), part in healthy.groupby(["scheme", "model", "seed"]):
        d = part["flight_id"].map(days).to_numpy()
        two = d == 2
        defined = two.any() and (d == 1).any()
        rows.append(
            {
                "scheme": scheme,
                "model": model,
                "seed": seed,
                "auc_2_days_vs_1_day": roc_auc_score(two, part["p"]) if defined else np.nan,
                "n_1_day": int((d == 1).sum()),
                "n_2_days": int(two.sum()),
            }
        )
    return pd.DataFrame(rows)


def real_share_sensitivity(
    predictions: pd.DataFrame,
    real_fold_costs: pd.DataFrame,
    meta: pd.DataFrame,
    ratios: Iterable[float],
    scheme: str = "main",
) -> pd.DataFrame:
    """Costs at each assumed share with the false alarm rate from all healthy flights, and from
    healthy flights 2 days after a repair only (D36).

    Thresholds are the ones chosen for each share inside the training folds (D22); only the
    healthy flights used to measure the false alarm rate change. Cost per flight = R x share
    x miss rate + (1 - share) x false alarm rate. One row per model, seed, share and ratio.
    """
    rfc = real_fold_costs[
        (real_fold_costs["scheme"] == scheme)
        & np.isclose(real_fold_costs["cost_ratio"].to_numpy()[:, None], list(ratios)).any(axis=1)
    ]
    keys = sorted({(round(float(s), 12), round(float(r), 12)) for s, r in
                   zip(rfc["share"], rfc["cost_ratio"], strict=True)})  # fmt: skip
    thresholds = _fold_thresholds(rfc, keys, ["share", "cost_ratio"])
    days = meta.set_index("flight_id")["days_from_maintenance"]
    pred = predictions[predictions["scheme"] == scheme]
    totals: dict = {}
    for (model, seed, fold), part in pred.groupby(["model", "seed", "fold"]):
        if model not in M.MODEL_NAMES:
            continue
        vec = thresholds.get((model, int(seed), int(fold)))
        if vec is None or np.isnan(vec).any():
            raise ValueError(f"missing thresholds for {model}, seed {seed}, fold {fold}")
        inspect = part["p"].to_numpy()[:, None] >= vec[None, :]
        y = part["label"].to_numpy()
        d = part["flight_id"].map(days).to_numpy()
        pos, neg, neg2 = y == 1, y == 0, (y == 0) & (d == 2)
        add = np.stack(
            [
                (pos[:, None] & ~inspect).sum(axis=0),
                (neg[:, None] & inspect).sum(axis=0),
                (neg2[:, None] & inspect).sum(axis=0),
            ]
        ).astype(float)
        counts = np.array([pos.sum(), neg.sum(), neg2.sum()], dtype=float)
        key = (model, int(seed))
        if key in totals:
            totals[key][0] += add
            totals[key][1] += counts
        else:
            totals[key] = [add, counts]
    rows = []
    for (model, seed), (add, counts) in sorted(totals.items()):
        missed, fa_all, fa_2 = add
        n_pos, n_neg, n_neg2 = counts
        for j, (share, ratio) in enumerate(keys):
            miss_rate = missed[j] / n_pos
            fa_rate_all = fa_all[j] / n_neg
            fa_rate_2 = fa_2[j] / n_neg2 if n_neg2 else np.nan
            rows.append(
                {
                    "scheme": scheme,
                    "model": model,
                    "seed": seed,
                    "share": share,
                    "cost_ratio": ratio,
                    "miss_rate": miss_rate,
                    "false_alarm_rate_all": fa_rate_all,
                    "false_alarm_rate_2_days": fa_rate_2,
                    "cost_all": ratio * share * miss_rate + (1 - share) * fa_rate_all,
                    "cost_2_days": ratio * share * miss_rate + (1 - share) * fa_rate_2,
                    "n_pos": int(n_pos),
                    "n_neg": int(n_neg),
                    "n_neg_2_days": int(n_neg2),
                }
            )
    return pd.DataFrame(rows)
