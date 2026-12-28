"""Checks of what the models detect: a developing fault or a change made at the visit.

Recorded in D41, D42, D46 and D50.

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
- `oil_by_position` and `oil_change_tests`: oil pressure on each of the five flights
  before a repair and on the two days after it, and whether it rises before the repair
  or steps at the visit, with intervals from resampling whole maintenance types (D50).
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


BEFORE_POSITIONS = (4, 3, 2, 1, 0)
AFTER_DAYS = (1, 2)
OIL_POSITION_COLUMNS = (
    "column",
    "side",
    "number_flights_before",
    "days_from_maintenance",
    "n",
    "median",
    "ci_low",
    "ci_high",
    "n_types",
    "n_boot",
)
OIL_TEST_COLUMNS = (
    "column",
    "comparison",
    "n_first",
    "n_second",
    "median_difference",
    "diff_ci_low",
    "diff_ci_high",
    "auc",
    "auc_ci_low",
    "auc_ci_high",
    "n_types",
    "n_boot",
)
BUILDUP = "build-up: last 2 flights before minus flights 4 and 5 before"
VISIT_STEP = "visit step: day 1 after minus last 2 flights before"


def _type_members(types: np.ndarray) -> list[np.ndarray]:
    codes, uniques = pd.factorize(types)
    return [np.flatnonzero(codes == i) for i in range(len(uniques))]


def _resample(members: list[np.ndarray], rng: np.random.Generator) -> np.ndarray:
    pick = rng.integers(0, len(members), len(members))
    return np.concatenate([members[i] for i in pick])


def _oil_data(meta: pd.DataFrame, features: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    keep = ["label", "maintenance_type", "number_flights_before", "days_from_maintenance"]
    return meta.set_index("flight_id")[keep].join(features[cols], how="inner")


def oil_by_position(
    meta: pd.DataFrame, features: pd.DataFrame, n_boot: int = 2000, seed: int = 0
) -> pd.DataFrame:
    """Median oil pressure per flight position, with a 95% interval.

    Rows per oil column: before flights at `number_flights_before` 4, 3, 2, 1, 0 (0 is the
    last flight before the repair, D27), then after flights on day 1 and day 2. After
    flights have no flight count, only the day. The interval is the 2.5th and 97.5th
    percentile of the median over `n_boot` draws of whole maintenance types with
    replacement, so flights of one repair stay together. Returns an empty table without
    the oil columns.
    """
    cols = [c for c in OIL_STEP_COLUMNS if c in features.columns]
    if not cols:
        return pd.DataFrame(columns=OIL_POSITION_COLUMNS)
    data = _oil_data(meta, features, cols)
    groups = [("before", p, np.nan) for p in BEFORE_POSITIONS] + [
        ("after", np.nan, d) for d in AFTER_DAYS
    ]
    rng = np.random.default_rng(seed)
    rows = []
    for col in cols:
        for side, pos, day in groups:
            if side == "before":
                mask = (data["label"] == 1) & (data["number_flights_before"] == pos)
            else:
                mask = (data["label"] == 0) & (data["days_from_maintenance"] == day)
            part = data[mask]
            v = part[col].to_numpy(dtype=float)
            row = {
                "column": col,
                "side": side,
                "number_flights_before": pos,
                "days_from_maintenance": day,
                "n": int(v.size),
                "n_boot": n_boot,
            }
            if v.size == 0:
                rows.append({**row, "n_types": 0})
                continue
            members = _type_members(part["maintenance_type"].to_numpy())
            draws = np.array([np.nanmedian(v[_resample(members, rng)]) for _ in range(n_boot)])
            rows.append(
                {
                    **row,
                    "median": float(np.nanmedian(v)),
                    "ci_low": float(np.nanpercentile(draws, 2.5)),
                    "ci_high": float(np.nanpercentile(draws, 97.5)),
                    "n_types": len(members),
                }
            )
    return pd.DataFrame(rows, columns=OIL_POSITION_COLUMNS)


def _compare(
    first: np.ndarray, second: np.ndarray, types: np.ndarray, n_boot: int, rng
) -> dict[str, float]:
    """Median of `second` minus median of `first`, and ROC AUC with `second` as positive."""
    v = np.r_[first, second]
    y = np.r_[np.zeros(first.size, dtype=int), np.ones(second.size, dtype=int)]

    def stats(idx: np.ndarray) -> tuple[float, float]:
        vv, yy = v[idx], y[idx]
        a, b = vv[yy == 0], vv[yy == 1]
        if a.size == 0 or b.size == 0:
            return float("nan"), float("nan")
        return float(np.nanmedian(b) - np.nanmedian(a)), _auc(yy, vv)

    diff, auc = stats(np.arange(v.size))
    members = _type_members(types)
    draws = np.array([stats(_resample(members, rng)) for _ in range(n_boot)])
    return {
        "n_first": int(first.size),
        "n_second": int(second.size),
        "median_difference": diff,
        "diff_ci_low": float(np.nanpercentile(draws[:, 0], 2.5)),
        "diff_ci_high": float(np.nanpercentile(draws[:, 0], 97.5)),
        "auc": auc,
        "auc_ci_low": float(np.nanpercentile(draws[:, 1], 2.5)),
        "auc_ci_high": float(np.nanpercentile(draws[:, 1], 97.5)),
        "n_types": len(members),
        "n_boot": n_boot,
    }


def oil_change_tests(
    meta: pd.DataFrame, features: pd.DataFrame, n_boot: int = 2000, seed: int = 0
) -> pd.DataFrame:
    """Does oil pressure rise before the repair, and does it step at the visit?

    Two comparisons per oil column, on the same scale:
    - build-up: the last two flights before the repair (positions 0 and 1) against
      flights 4 and 5 before it (positions 3 and 4). No visit happens between them.
    - visit step: after flights on day 1 against the last two flights before the repair.
    Each gives the difference in medians (second group minus first) and the ROC AUC with
    the second group as positive (0.5 is no difference), each with a 95% interval from
    resampling whole maintenance types. Returns an empty table without the oil columns.
    """
    cols = [c for c in OIL_STEP_COLUMNS if c in features.columns]
    if not cols:
        return pd.DataFrame(columns=OIL_TEST_COLUMNS)
    data = _oil_data(meta, features, cols)
    before = data[data["label"] == 1]
    near = before[before["number_flights_before"].isin(NEAR_POSITIONS)]
    far = before[before["number_flights_before"].isin(FAR_POSITIONS)]
    day1 = data[(data["label"] == 0) & (data["days_from_maintenance"] == 1)]
    rng = np.random.default_rng(seed)
    rows = []
    for col in cols:
        for name, first, second in ((BUILDUP, far, near), (VISIT_STEP, near, day1)):
            types = np.r_[
                first["maintenance_type"].to_numpy(), second["maintenance_type"].to_numpy()
            ]
            out = _compare(
                first[col].to_numpy(dtype=float),
                second[col].to_numpy(dtype=float),
                types,
                n_boot,
                rng,
            )
            rows.append({"column": col, "comparison": name, **out})
    return pd.DataFrame(rows, columns=OIL_TEST_COLUMNS)


def skip_limit(share: float, cost_ratio: float) -> float:
    """Largest likelihood ratio at which skipping an inspection lowers the expected cost.

    Skip when share x LR x R < (1 - share), that is LR < (1 - share) / (R x share).
    """
    if not 0 < share < 1 or cost_ratio <= 0:
        raise ValueError("share must be in (0, 1) and cost_ratio positive")
    return (1 - share) / (cost_ratio * share)
