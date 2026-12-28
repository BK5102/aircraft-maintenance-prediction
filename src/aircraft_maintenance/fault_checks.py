"""Checks of what the models detect: a developing fault or a change made at the visit.

Recorded in D41, D42 and D46.

- `oil_step_by_type`: the oil pressure after the repair minus before it, per maintenance
  type, and how well oil pressure alone separates before from after. A step of the same
  size across repair types with no physical link to oil pressure points to something done
  at the visit itself, not to the fault (D42).
- `buildup_check`: among flights before a repair only, does the score rise as the repair
  gets closer? No shop visit happens between these flights, so a change made at the visit
  cannot produce a difference. A rise is a sign of a developing fault. No rise does not
  prove the models miss the fault: a fault that is present at the same level on all five
  flights also gives no rise (D46).
- `low_score_likelihood_ratios`: how much rarer problem flights are than healthy flights
  among the lowest-scored flights. Skipping an inspection pays only where that ratio is
  low enough for the share of problem flights and the cost ratio (D41).
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

OIL_STEP_COLUMNS = ("E1 OilP__p95", "E1 OilP__mean")
NEAR_POSITIONS = (0, 1)
FAR_POSITIONS = (3, 4)
BOTTOM_FRACTIONS = (0.01, 0.02, 0.05, 0.10)


def _auc(y: np.ndarray, s: np.ndarray) -> float:
    ok = ~np.isnan(s)
    y, s = y[ok], s[ok]
    if y.min() == y.max():
        return float("nan")
    return float(roc_auc_score(y, s))


def oil_step_by_type(meta: pd.DataFrame, features: pd.DataFrame) -> pd.DataFrame:
    """One row per maintenance type and oil column, plus an "all types" row per column.

    Columns: column, maintenance_type, maintenance_group, n_before, n_after,
    median_before, median_after, step (median after minus median before), and
    auc_lower_before: the ROC AUC of the label when a lower value is read as "before".
    Returns an empty table when the oil columns are absent (feature sets without oil).
    """
    cols = [c for c in OIL_STEP_COLUMNS if c in features.columns]
    out_cols = [
        "column",
        "maintenance_type",
        "maintenance_group",
        "n_before",
        "n_after",
        "median_before",
        "median_after",
        "step",
        "auc_lower_before",
    ]
    if not cols:
        return pd.DataFrame(columns=out_cols)
    data = meta.set_index("flight_id")[["label", "maintenance_type", "maintenance_group"]]
    data = data.join(features[cols], how="inner")
    rows = []
    for col in cols:
        parts = [("all types", None, data)]
        for (mtype, group), part in data.groupby(
            ["maintenance_type", "maintenance_group"], dropna=False, sort=True
        ):
            parts.append((mtype, group, part))
        for mtype, group, part in parts:
            y = part["label"].to_numpy().astype(int)
            v = part[col].to_numpy(dtype=float)
            before, after = v[y == 1], v[y == 0]
            med_b = float(np.nanmedian(before)) if before.size else float("nan")
            med_a = float(np.nanmedian(after)) if after.size else float("nan")
            rows.append(
                {
                    "column": col,
                    "maintenance_type": mtype,
                    "maintenance_group": group if isinstance(group, str) else "other",
                    "n_before": int(before.size),
                    "n_after": int(after.size),
                    "median_before": med_b,
                    "median_after": med_a,
                    "step": med_a - med_b,
                    "auc_lower_before": _auc(y, -v),
                }
            )
    return pd.DataFrame(rows, columns=out_cols)


def _seed_mean_scores(predictions: pd.DataFrame) -> pd.DataFrame:
    return (
        predictions.groupby(["scheme", "model", "flight_id"], sort=True)["p"].mean().reset_index()
    )


def buildup_check(
    predictions: pd.DataFrame,
    meta: pd.DataFrame,
    n_boot: int = 2000,
    seed: int = 0,
) -> pd.DataFrame:
    """ROC AUC of the score for the last two flights before a repair against flights 4 and 5.

    Only flights before a repair are used. `number_flights_before` 0 and 1 are "near"
    (positive class); 3 and 4 are "far". Position 2 is left out so the two groups do not
    touch. An AUC above 0.5 means the score is higher close to the repair.

    Columns: scheme, model, n_near, n_far, auc (on the seed-averaged score), auc_seed_min,
    auc_seed_max, ci_low, ci_high (95% percentile interval from resampling whole
    maintenance types with replacement), n_types, n_boot.
    """
    info = meta.set_index("flight_id")[["label", "number_flights_before", "maintenance_type"]]
    before = info[info["label"] == 1]
    pos = before["number_flights_before"]
    near = before.index[pos.isin(NEAR_POSITIONS)]
    far = before.index[pos.isin(FAR_POSITIONS)]
    target = pd.Series(
        np.r_[np.ones(len(near), dtype=int), np.zeros(len(far), dtype=int)],
        index=np.r_[near.to_numpy(), far.to_numpy()],
    )
    types = before["maintenance_type"].reindex(target.index)
    rng = np.random.default_rng(seed)
    rows = []
    for (scheme, model), part in predictions.groupby(["scheme", "model"], sort=True):
        per_seed = []
        for _, sp in part.groupby("seed", sort=True):
            s = sp.set_index("flight_id")["p"].reindex(target.index).to_numpy(dtype=float)
            per_seed.append(_auc(target.to_numpy(), s))
        mean_score = (
            part.groupby("flight_id")["p"].mean().reindex(target.index).to_numpy(dtype=float)
        )
        y = target.to_numpy()
        if y.size == 0 or y.min() == y.max():
            # No near or no far flights: nothing to compare.
            rows.append(
                {
                    "scheme": scheme,
                    "model": model,
                    "n_near": int(y.sum()),
                    "n_far": int((y == 0).sum()),
                    "n_types": 0,
                    "n_boot": 0,
                }
            )
            continue
        auc = _auc(y, mean_score)
        codes, uniques = pd.factorize(types.to_numpy())
        members = [np.flatnonzero(codes == i) for i in range(len(uniques))]
        draws = np.empty(n_boot)
        for b in range(n_boot):
            pick = rng.integers(0, len(members), len(members))
            idx = np.concatenate([members[i] for i in pick])
            draws[b] = _auc(y[idx], mean_score[idx])
        rows.append(
            {
                "scheme": scheme,
                "model": model,
                "n_near": int(y.sum()),
                "n_far": int((y == 0).sum()),
                "auc": auc,
                "auc_seed_min": float(np.nanmin(per_seed)),
                "auc_seed_max": float(np.nanmax(per_seed)),
                "ci_low": float(np.nanpercentile(draws, 2.5)),
                "ci_high": float(np.nanpercentile(draws, 97.5)),
                "n_types": len(uniques),
                "n_boot": n_boot,
            }
        )
    columns = [
        "scheme",
        "model",
        "n_near",
        "n_far",
        "auc",
        "auc_seed_min",
        "auc_seed_max",
        "ci_low",
        "ci_high",
        "n_types",
        "n_boot",
    ]
    return pd.DataFrame(rows, columns=columns)


def low_score_likelihood_ratios(
    predictions: pd.DataFrame, fractions: Iterable[float] = BOTTOM_FRACTIONS
) -> pd.DataFrame:
    """Likelihood ratio of a problem among the lowest-scored flights, per scheme, model, seed.

    For the lowest fraction q of scores: likelihood_ratio = (share of all problem flights
    that fall in it) / (share of all healthy flights that fall in it). A value of 0.1 means
    problem flights are 10 times rarer there than among healthy flights. Skipping the
    inspection of those flights lowers the expected cost only if the ratio is below
    (1 - s) / (R x s), for share of problem flights s and cost ratio R (`skip_limit`).
    """
    rows = []
    for (scheme, model, seed), part in predictions.groupby(["scheme", "model", "seed"]):
        y = part["label"].to_numpy().astype(int)
        p = part["p"].to_numpy(dtype=float)
        order = np.argsort(p, kind="stable")
        n_pos, n_neg = int(y.sum()), int((y == 0).sum())
        for q in fractions:
            k = max(1, int(round(q * y.size)))
            low = y[order[:k]]
            n_low_pos = int(low.sum())
            ratio = (n_low_pos / n_pos) / max((k - n_low_pos) / n_neg, 1e-12)
            rows.append(
                {
                    "scheme": scheme,
                    "model": model,
                    "seed": seed,
                    "bottom_fraction": float(q),
                    "n_flights": k,
                    "n_problem": n_low_pos,
                    "likelihood_ratio": ratio,
                }
            )
    return pd.DataFrame(rows)


def skip_limit(share: float, cost_ratio: float) -> float:
    """Largest likelihood ratio at which skipping an inspection lowers the expected cost.

    Skip when share x LR x R < (1 - share), that is LR < (1 - share) / (R x share).
    """
    if not 0 < share < 1 or cost_ratio <= 0:
        raise ValueError("share must be in (0, 1) and cost_ratio positive")
    return (1 - share) / (cost_ratio * share)
