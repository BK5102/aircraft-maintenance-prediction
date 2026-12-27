"""Score inspect-or-fly decisions by their total cost (D5).

A model gives each flight a probability that the aircraft has a problem. A flight is
sent for inspection when that probability is at or above a threshold. Two errors are
possible:

- missed problem (false negative): label 1, not inspected. Costs `cost_ratio`.
- false alarm (false positive): label 0, inspected. Costs 1.

Total cost = missed * cost_ratio + false_alarms * 1. The threshold for each cost ratio
is chosen on validation (out-of-fold) predictions from the training split, never on the
test split. The test split is then scored once at that fixed threshold.
"""

from __future__ import annotations

import warnings
from collections.abc import Iterable, Mapping

import numpy as np
import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    balanced_accuracy_score,
    brier_score_loss,
    roc_auc_score,
)

SCANIA_REFERENCE_RATIO = 50.0
EXACT_RATIOS = (5.0, 10.0, 20.0, 50.0, 100.0)
ALWAYS_INSPECT = "always inspect"
NEVER_INSPECT = "never inspect"
NO_MODEL_NAMES = (ALWAYS_INSPECT, NEVER_INSPECT)
CURVE_COLUMNS = [
    "cost_ratio",
    "threshold",
    "missed",
    "false_alarms",
    "total_cost",
    "cost_per_flight",
]


def default_cost_ratios(n: int = 25, low: float = 5.0, high: float = 100.0) -> np.ndarray:
    """Cost ratios from `low` to `high`, evenly spaced on a log scale, plus 5, 10, 20, 50, 100.

    Values are rounded to 6 decimals so that the exact points are not repeated.
    """
    grid = np.round(np.geomspace(low, high, n), 6)
    exact = [r for r in EXACT_RATIOS if low <= r <= high]
    return np.unique(np.concatenate([grid, exact]))


def _arrays(y_true, p) -> tuple[np.ndarray, np.ndarray]:
    y = np.asarray(y_true).astype(int).ravel()
    s = np.asarray(p, dtype=float).ravel()
    if y.shape != s.shape:
        raise ValueError(f"y_true has {y.size} values and p has {s.size}")
    if y.size == 0:
        raise ValueError("no flights to score")
    if not np.isin(y, (0, 1)).all():
        raise ValueError("y_true must contain only 0 and 1")
    if not np.isfinite(s).all():
        raise ValueError("p contains NaN or infinite values")
    return y, s


def confusion_at_threshold(y_true, p, threshold: float) -> dict:
    """Counts of each outcome when flights with p >= threshold are inspected.

    Keys: missed (false negatives), false_alarms (false positives), true_positives,
    true_negatives, inspected, n.
    """
    y, s = _arrays(y_true, p)
    inspect = s >= threshold
    return {
        "missed": int(np.sum((y == 1) & ~inspect)),
        "false_alarms": int(np.sum((y == 0) & inspect)),
        "true_positives": int(np.sum((y == 1) & inspect)),
        "true_negatives": int(np.sum((y == 0) & ~inspect)),
        "inspected": int(inspect.sum()),
        "n": int(y.size),
    }


def total_cost(fn: float, fp: float, cost_ratio: float) -> float:
    """Total cost: missed problems times cost_ratio plus false alarms times 1."""
    return float(fn) * float(cost_ratio) + float(fp)


def candidate_thresholds(p) -> np.ndarray:
    """Every threshold that gives a different set of inspected flights.

    These are: one value at or below the lowest score (inspect all), the midpoints
    between consecutive distinct scores, and one value above the highest score
    (inspect none). Midpoints are used so that a new flight whose score equals a
    validation score is not decided by where that single score fell.
    """
    s = np.unique(np.asarray(p, dtype=float))
    low = min(0.0, s[0])
    high = np.nextafter(max(1.0, s[-1]), np.inf)
    mids = (s[:-1] + s[1:]) / 2.0
    return np.concatenate([[low], mids, [high]])


def _costs_for_thresholds(
    y: np.ndarray, s: np.ndarray, thresholds: np.ndarray, cost_ratio: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    pos = np.sort(s[y == 1])
    neg = np.sort(s[y == 0])
    missed = np.searchsorted(pos, thresholds, side="left")
    false_alarms = neg.size - np.searchsorted(neg, thresholds, side="left")
    cost = missed * float(cost_ratio) + false_alarms
    return missed, false_alarms, cost


def best_threshold(y_true, p, cost_ratio: float) -> float:
    """The threshold that gives the lowest total cost on these predictions.

    Call this on validation (out-of-fold) predictions only, never on the test split.
    When several thresholds give the same lowest cost, the lowest threshold is
    returned. That choice inspects more flights and misses fewer problems, which is
    the cheaper error to accept when a missed problem costs more than a false alarm.
    """
    if cost_ratio <= 0:
        raise ValueError("cost_ratio must be positive")
    y, s = _arrays(y_true, p)
    thresholds = candidate_thresholds(s)
    _, _, cost = _costs_for_thresholds(y, s, thresholds, cost_ratio)
    return float(thresholds[int(np.argmin(cost))])


def thresholds_for_ratios(y_val, p_val, ratios: Iterable[float] | None = None) -> dict:
    """Best threshold for each cost ratio, chosen on validation predictions."""
    ratios = default_cost_ratios() if ratios is None else ratios
    return {float(r): best_threshold(y_val, p_val, float(r)) for r in ratios}


def cost_curve(
    y_true_test,
    p_test,
    thresholds_by_ratio: Mapping[float, float],
    model: str | None = None,
) -> pd.DataFrame:
    """Score the test split at the threshold fixed in advance for each cost ratio.

    `thresholds_by_ratio` maps cost ratio to threshold and should come from
    `thresholds_for_ratios` on validation predictions. Returns one row per ratio with
    the columns in CURVE_COLUMNS, plus a `model` column if `model` is given.
    """
    y, s = _arrays(y_true_test, p_test)
    rows = []
    for ratio in sorted(thresholds_by_ratio):
        t = float(thresholds_by_ratio[ratio])
        c = confusion_at_threshold(y, s, t)
        cost = total_cost(c["missed"], c["false_alarms"], ratio)
        rows.append(
            {
                "cost_ratio": float(ratio),
                "threshold": t,
                "missed": c["missed"],
                "false_alarms": c["false_alarms"],
                "total_cost": cost,
                "cost_per_flight": cost / y.size,
            }
        )
    df = pd.DataFrame(rows, columns=CURVE_COLUMNS)
    if model is not None:
        df.insert(0, "model", model)
    return df


def no_model_costs(y_true, ratios: Iterable[float] | None = None) -> pd.DataFrame:
    """Cost of the two decisions that need no model, at each cost ratio.

    "always inspect": every flight is inspected, so every label 0 flight is a false
    alarm and nothing is missed. "never inspect": no flight is inspected, so every
    label 1 flight is missed. Same columns as `cost_curve`, with a `model` column.
    The threshold column is NaN because no score is used.
    """
    y = np.asarray(y_true).astype(int).ravel()
    if y.size == 0:
        raise ValueError("no flights to score")
    if not np.isin(y, (0, 1)).all():
        raise ValueError("y_true must contain only 0 and 1")
    n_pos = int(y.sum())
    n_neg = int(y.size - n_pos)
    ratios = default_cost_ratios() if ratios is None else ratios
    rows = []
    for ratio in sorted(float(r) for r in ratios):
        for name, missed, false_alarms in (
            (ALWAYS_INSPECT, 0, n_neg),
            (NEVER_INSPECT, n_pos, 0),
        ):
            cost = total_cost(missed, false_alarms, ratio)
            rows.append(
                {
                    "model": name,
                    "cost_ratio": ratio,
                    "threshold": np.nan,
                    "missed": missed,
                    "false_alarms": false_alarms,
                    "total_cost": cost,
                    "cost_per_flight": cost / y.size,
                }
            )
    return pd.DataFrame(rows, columns=["model", *CURVE_COLUMNS])


def standard_metrics(y_true, p) -> dict:
    """Metrics that ignore the cost ratio, reported next to the cost results.

    accuracy and balanced_accuracy use a threshold of 0.5. roc_auc and
    average_precision are NaN when the labels contain only one class.
    brier is the mean squared difference between p and the label.
    """
    y, s = _arrays(y_true, p)
    pred = (s >= 0.5).astype(int)
    two_classes = np.unique(y).size == 2
    with warnings.catch_warnings():
        # scikit-learn warns when only one class is present; the value is still defined.
        warnings.simplefilter("ignore", UserWarning)
        balanced = float(balanced_accuracy_score(y, pred))
    return {
        "accuracy": float(accuracy_score(y, pred)),
        "balanced_accuracy": balanced,
        "roc_auc": float(roc_auc_score(y, s)) if two_classes else float("nan"),
        "average_precision": float(average_precision_score(y, s)) if two_classes else np.nan,
        "brier": float(brier_score_loss(y, s)),
        "positive_rate": float(y.mean()),
        "n": int(y.size),
    }


def summarise_across_seeds(
    results: pd.DataFrame,
    value_columns: Iterable[str] = ("cost_per_flight", "total_cost", "missed", "false_alarms"),
    group_columns: Iterable[str] = ("model", "cost_ratio"),
    seed_column: str = "seed",
) -> pd.DataFrame:
    """Mean, standard deviation, minimum and maximum across seeds.

    `results` holds one row per model, cost ratio and seed (for example several
    `cost_curve` outputs joined with a `seed` column). Returns one row per group with
    columns `<value>_mean`, `<value>_std`, `<value>_min`, `<value>_max` and `n_seeds`.
    The standard deviation is the sample value (ddof=1), so it is NaN with one seed.
    """
    group_columns = list(group_columns)
    value_columns = [c for c in value_columns if c in results.columns]
    missing = [c for c in [*group_columns, seed_column] if c not in results.columns]
    if missing:
        raise ValueError(f"results has no columns {missing}")
    if not value_columns:
        raise ValueError("results has none of the value columns")
    grouped = results.groupby(group_columns, sort=True)
    out = grouped[value_columns].agg(["mean", "std", "min", "max"])
    out.columns = [f"{col}_{stat}" for col, stat in out.columns]
    out["n_seeds"] = grouped[seed_column].nunique()
    return out.reset_index()


COMPLEX_ALWAYS_CHEAPER = "complex model cheaper at every cost ratio tested"
COMPLEX_NEVER_CHEAPER = "complex model never cheaper at any cost ratio tested"
CROSSES = "the cheaper model changes within the range tested"


def cost_difference(
    curves: pd.DataFrame,
    complex_model: str,
    simple_model: str,
    value_column: str = "cost_per_flight",
) -> pd.DataFrame:
    """Cost of the complex model minus cost of the simple model, at each cost ratio.

    `curves` has columns `model`, `cost_ratio` and `value_column`, one row per model and
    ratio (one seed). A negative difference means the complex model's decisions cost less.
    """
    wide = curves.pivot_table(index="cost_ratio", columns="model", values=value_column)
    for name in (complex_model, simple_model):
        if name not in wide.columns:
            raise ValueError(f"curves has no model named {name!r}")
    diff = (wide[complex_model] - wide[simple_model]).rename("difference")
    return diff.reset_index().sort_values("cost_ratio", ignore_index=True)


def break_even_ratio(ratios, differences) -> dict:
    """Find the cost ratio at which the complex model starts to cost less (D15).

    `differences` is complex cost minus simple cost at each ratio in `ratios`. Returns:
    - `status`: one of COMPLEX_ALWAYS_CHEAPER, COMPLEX_NEVER_CHEAPER, CROSSES.
    - `break_even`: the first ratio, interpolated linearly between the two grid points
      around the change, at which the difference goes from zero or positive (simple model
      as cheap or cheaper) to negative (complex model cheaper). None if that never happens.
    - `crossings`: every ratio where the cheaper model changes, with the direction.

    A difference of exactly zero counts as "not cheaper", because a complex model that only
    ties the simple one does not justify its extra cost.
    """
    r = np.asarray(ratios, dtype=float)
    d = np.asarray(differences, dtype=float)
    if r.shape != d.shape or r.size == 0:
        raise ValueError("ratios and differences must be non-empty and the same length")
    order = np.argsort(r)
    r, d = r[order], d[order]
    cheaper = d < 0
    crossings = []
    for i in range(1, r.size):
        if cheaper[i] == cheaper[i - 1]:
            continue
        d0, d1 = d[i - 1], d[i]
        if d0 == d1:
            point = r[i]
        else:
            point = r[i - 1] + (r[i] - r[i - 1]) * (d0 / (d0 - d1))
        direction = "complex becomes cheaper" if cheaper[i] else "simple becomes as cheap"
        crossings.append({"cost_ratio": float(point), "direction": direction})
    if cheaper.all():
        status = COMPLEX_ALWAYS_CHEAPER
    elif not cheaper.any():
        status = COMPLEX_NEVER_CHEAPER
    else:
        status = CROSSES
    first = next(
        (c["cost_ratio"] for c in crossings if c["direction"] == "complex becomes cheaper"),
        None,
    )
    return {"status": status, "break_even": first, "crossings": crossings}


def break_even_by_seed(
    curves: pd.DataFrame,
    complex_model: str,
    simple_model: str,
    seed_column: str = "seed",
    value_column: str = "cost_per_flight",
) -> pd.DataFrame:
    """Break-even cost ratio for each seed, plus one row for the mean curve across seeds.

    Returns columns `seed` ("mean curve" for the across-seed row), `status`, `break_even`
    and `n_crossings`.
    """
    rows = []
    for seed, part in curves.groupby(seed_column, sort=True):
        diff = cost_difference(part, complex_model, simple_model, value_column)
        res = break_even_ratio(diff["cost_ratio"], diff["difference"])
        rows.append(
            {
                "seed": seed,
                "status": res["status"],
                "break_even": res["break_even"],
                "n_crossings": len(res["crossings"]),
            }
        )
    mean_curves = curves.groupby(["model", "cost_ratio"], as_index=False)[value_column].mean()
    diff = cost_difference(mean_curves, complex_model, simple_model, value_column)
    res = break_even_ratio(diff["cost_ratio"], diff["difference"])
    rows.append(
        {
            "seed": "mean curve",
            "status": res["status"],
            "break_even": res["break_even"],
            "n_crossings": len(res["crossings"]),
        }
    )
    return pd.DataFrame(rows, columns=["seed", "status", "break_even", "n_crossings"])


def prevalence_weight(pi_data: float, pi_real: float) -> float:
    """Factor that converts the cost ratio from the data's problem rate to a real rate (D16).

    The data has a share `pi_data` of flights before maintenance. A real fleet has a share
    `pi_real`. Scoring at the real rate is the same as scoring the data with each missed
    problem weighted by w = pi_real (1 - pi_data) / (pi_data (1 - pi_real)). So a cost ratio
    R at the real rate behaves like an effective ratio R x w on the data.
    """
    for name, value in (("pi_data", pi_data), ("pi_real", pi_real)):
        if not 0 < value < 1:
            raise ValueError(f"{name} must be strictly between 0 and 1, got {value}")
    return pi_real * (1 - pi_data) / (pi_data * (1 - pi_real))


def cost_per_flight_at_rate(
    missed: float, false_alarms: float, n_pos: int, n_neg: int, cost_ratio: float, pi_real: float
) -> float:
    """Expected cost per flight in a fleet whose share of problem flights is `pi_real` (D16).

    Uses the miss rate among problem flights (missed / n_pos) and the false alarm rate among
    healthy flights (false_alarms / n_neg) measured on the data:
    cost = cost_ratio x pi_real x miss rate + (1 - pi_real) x false alarm rate.
    """
    if n_pos <= 0 or n_neg <= 0:
        raise ValueError("both classes must be present")
    return cost_ratio * pi_real * (missed / n_pos) + (1 - pi_real) * (false_alarms / n_neg)


def threshold_probability(cost_ratio: float) -> float:
    """The probability threshold that decision curve analysis uses for cost ratio R (S16).

    Acting (inspecting) is worth it when the probability of a problem is above 1 / (1 + R).
    """
    if cost_ratio <= 0:
        raise ValueError("cost_ratio must be positive")
    return 1.0 / (1.0 + cost_ratio)


# ---------------------------------------------------------------------------
# Costs at assumed real shares of problem flights (D16, D22)
# ---------------------------------------------------------------------------

# Assumed shares of problem flights, about evenly spaced on a log scale from 1% to 40%
# (D26). The data's own share (49%) is the main result and is not repeated here.
REAL_SHARES = (0.01, 0.02, 0.03, 0.05, 0.075, 0.10, 0.15, 0.20, 0.30, 0.40)
# Shares that get their own cost curve plot; the rest are in the CSV files only.
PLOTTED_SHARES = (0.01, 0.05, 0.10)
REAL_SHARE_FOLD_COLUMNS = [
    "share",
    "cost_ratio",
    "effective_ratio",
    "threshold",
    "missed",
    "false_alarms",
    "n_pos",
    "n_neg",
]


def share_label(share: float) -> str:
    """Short text for a share, used in file names: 0.01 gives "1pct", 0.025 gives "2.5pct"."""
    return f"{100 * float(share):g}pct"


def best_thresholds(y_true, p, ratios: Iterable[float]) -> np.ndarray:
    """The lowest-cost threshold for each cost ratio in `ratios`, in the given order.

    Gives the same thresholds as calling `best_threshold` once per ratio, including the
    rule that ties go to the lowest threshold. The counts are computed once, so this is
    faster for many ratios. Call it on validation (out-of-fold) predictions only.
    """
    ratios = np.asarray(list(ratios), dtype=float)
    if (ratios <= 0).any():
        raise ValueError("every cost ratio must be positive")
    y, s = _arrays(y_true, p)
    thresholds = candidate_thresholds(s)
    missed, false_alarms, _ = _costs_for_thresholds(y, s, thresholds, 1.0)
    out = np.empty(ratios.size)
    for i, ratio in enumerate(ratios):
        cost = missed * float(ratio) + false_alarms
        out[i] = thresholds[int(np.argmin(cost))]
    return out


def real_share_thresholds(
    y_train, p_oof, ratios: Iterable[float], shares: Iterable[float] = REAL_SHARES
) -> dict:
    """Thresholds for each assumed real share and cost ratio, chosen on training predictions.

    The share of problem flights in `y_train` is pi_train. At a real share pi, cost ratio R
    ranks thresholds the same way as the effective ratio R x w on the training flights,
    with w = prevalence_weight(pi_train, pi). This holds exactly for the training class
    counts. Returns a dict that maps (share, ratio) to (effective_ratio, threshold).
    """
    y = np.asarray(y_train).astype(int).ravel()
    pi_train = float(y.mean())
    ratios = [float(r) for r in ratios]
    out = {}
    for share in shares:
        w = prevalence_weight(pi_train, float(share))
        effective = [r * w for r in ratios]
        chosen = best_thresholds(y, p_oof, effective)
        for r, e, t in zip(ratios, effective, chosen, strict=True):
            out[(float(share), r)] = (e, float(t))
    return out


def real_share_fold_costs(y_test, p_test, thresholds: Mapping) -> pd.DataFrame:
    """Counts on one test fold at the thresholds from `real_share_thresholds`.

    One row per (share, cost ratio) with the columns in REAL_SHARE_FOLD_COLUMNS. The
    costs at the real share are computed after pooling the folds
    (`pool_real_share_costs`), because they need the miss and false alarm rates.
    """
    y, s = _arrays(y_test, p_test)
    n_pos = int(y.sum())
    rows = []
    for share, ratio in sorted(thresholds):
        effective, t = thresholds[(share, ratio)]
        c = confusion_at_threshold(y, s, t)
        rows.append(
            {
                "share": float(share),
                "cost_ratio": float(ratio),
                "effective_ratio": float(effective),
                "threshold": float(t),
                "missed": c["missed"],
                "false_alarms": c["false_alarms"],
                "n_pos": n_pos,
                "n_neg": int(y.size - n_pos),
            }
        )
    return pd.DataFrame(rows, columns=REAL_SHARE_FOLD_COLUMNS)


def add_real_share_costs(df: pd.DataFrame) -> pd.DataFrame:
    """Add miss_rate, false_alarm_rate and cost_per_flight at each row's real share.

    `df` has columns share, cost_ratio, missed, false_alarms, n_pos and n_neg.
    cost_per_flight = cost_ratio x share x miss rate + (1 - share) x false alarm rate,
    in units of one false alarm (`cost_per_flight_at_rate`).
    """
    out = df.copy()
    out["miss_rate"] = out["missed"] / out["n_pos"]
    out["false_alarm_rate"] = out["false_alarms"] / out["n_neg"]
    out["cost_per_flight"] = [
        cost_per_flight_at_rate(m, f, p, n, r, s)
        for m, f, p, n, r, s in zip(
            out["missed"],
            out["false_alarms"],
            out["n_pos"],
            out["n_neg"],
            out["cost_ratio"],
            out["share"],
            strict=True,
        )
    ]
    return out


def real_share_no_model_costs(
    y_true, ratios: Iterable[float], shares: Iterable[float] = REAL_SHARES
) -> pd.DataFrame:
    """Cost of "always inspect" and "never inspect" at each real share and cost ratio.

    Always inspect: every healthy flight is a false alarm, so the cost per flight is
    1 - share. Never inspect: every problem flight is missed, so it is ratio x share.
    The counts are those of `y_true`; `effective_ratio` and `threshold` are NaN.
    """
    y = np.asarray(y_true).astype(int).ravel()
    n_pos = int(y.sum())
    n_neg = int(y.size - n_pos)
    if n_pos == 0 or n_neg == 0:
        raise ValueError("both classes must be present")
    rows = []
    for share in shares:
        for ratio in sorted(float(r) for r in ratios):
            for name, missed, false_alarms in (
                (ALWAYS_INSPECT, 0, n_neg),
                (NEVER_INSPECT, n_pos, 0),
            ):
                rows.append(
                    {
                        "model": name,
                        "share": float(share),
                        "cost_ratio": ratio,
                        "effective_ratio": np.nan,
                        "threshold": np.nan,
                        "missed": missed,
                        "false_alarms": false_alarms,
                        "n_pos": n_pos,
                        "n_neg": n_neg,
                    }
                )
    return add_real_share_costs(pd.DataFrame(rows))
