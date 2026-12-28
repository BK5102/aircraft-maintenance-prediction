"""Costs when a missed problem costs more for some maintenance types than others (D45).

The main cost counts every missed problem flight at the same cost ratio R. A
missed engine failure and a missed loose baffle screw then cost the same. This
file repeats the cost comparison with a heavier cost for a missed problem in the
severe class:

- severe class: maintenance group "engine" or "cylinder" (the dataset's own
  `hierarchy` column, `maintenance_group` here);
- other class: every other group (baffle, oil, other).

With severity weight k, a missed severe problem costs k x R and any other missed
problem costs R. A false alarm costs 1. k = 1 is the main cost.

The threshold of each model is chosen again for every k, on the inner
out-of-fold predictions of the outer training set only, as in the main run.
So a model is allowed to trade more false alarms for fewer severe misses. The
type of a flight is used only to weight the cost; the decision itself uses the
score alone, because the type is not known before the inspection.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd

from aircraft_maintenance.models import BOOSTING, LOGISTIC
from aircraft_maintenance.scoring import (
    ALWAYS_INSPECT,
    NEVER_INSPECT,
    candidate_thresholds,
    prevalence_weight,
)

SEVERE_GROUPS = ("engine", "cylinder")
SEVERITY_WEIGHTS = (1.0, 3.0, 10.0)
# None is the data's own share of problem flights; the others are assumed real shares.
SEVERITY_SHARES: tuple[float | None, ...] = (None, 0.01, 0.05, 0.10)
DATA_SHARE = "data"

SEVERITY_COLUMNS = [
    "scheme",
    "model",
    "seed",
    "share",
    "severity_weight",
    "cost_ratio",
    "missed_severe",
    "missed_other",
    "false_alarms",
    "n_pos_severe",
    "n_pos_other",
    "n_neg",
    "miss_rate_severe",
    "miss_rate_other",
    "false_alarm_rate",
    "inspected_share",
    "cost_per_flight",
]


def severe_flags(meta: pd.DataFrame) -> pd.Series:
    """True for flights whose maintenance group is in `SEVERE_GROUPS`, indexed by flight_id."""
    groups = meta["maintenance_group"].astype("string").str.lower()
    flags = groups.isin(SEVERE_GROUPS).fillna(False).astype(bool)
    return pd.Series(flags.to_numpy(), index=meta["flight_id"].to_numpy(), name="severe")


def weighted_best_thresholds(
    y: np.ndarray, p: np.ndarray, miss_weight: np.ndarray, ratios: Iterable[float]
) -> np.ndarray:
    """Lowest-cost threshold for each ratio when each missed problem has its own weight.

    Flights with p >= threshold are inspected. The cost of a threshold is
    ratio x (sum of `miss_weight` over missed problem flights) + false alarms.
    Ties go to the lowest threshold, as in `scoring.best_thresholds`. With every
    weight equal to 1 the result equals `scoring.best_thresholds`.
    """
    y = np.asarray(y).astype(int)
    p = np.asarray(p, dtype=float)
    w = np.asarray(miss_weight, dtype=float)
    thresholds = candidate_thresholds(p)
    pos = y == 1
    order = np.argsort(p[pos], kind="stable")
    pos_scores = p[pos][order]
    cum = np.concatenate([[0.0], np.cumsum(w[pos][order])])
    missed_w = cum[np.searchsorted(pos_scores, thresholds, side="left")]
    neg = np.sort(p[~pos])
    false_alarms = neg.size - np.searchsorted(neg, thresholds, side="left")
    out = []
    for ratio in ratios:
        cost = float(ratio) * missed_w + false_alarms
        out.append(thresholds[int(np.argmin(cost))])
    return np.asarray(out, dtype=float)


def _share_label(share: float | None) -> str:
    return DATA_SHARE if share is None else f"{float(share):g}"


def _cost(row: dict, share: float | None) -> float:
    k, r = row["severity_weight"], row["cost_ratio"]
    weighted_missed = k * row["missed_severe"] + row["missed_other"]
    n_pos = row["n_pos_severe"] + row["n_pos_other"]
    if share is None:
        return (r * weighted_missed + row["false_alarms"]) / (n_pos + row["n_neg"])
    return r * share * weighted_missed / n_pos + (1 - share) * row["false_alarms"] / row["n_neg"]


def _finish(row: dict, share: float | None) -> dict:
    n_pos = row["n_pos_severe"] + row["n_pos_other"]
    n = n_pos + row["n_neg"]
    inspected = row.pop("_inspected")
    row["miss_rate_severe"] = row["missed_severe"] / max(row["n_pos_severe"], 1)
    row["miss_rate_other"] = row["missed_other"] / max(row["n_pos_other"], 1)
    row["false_alarm_rate"] = row["false_alarms"] / row["n_neg"]
    row["inspected_share"] = inspected / n
    row["cost_per_flight"] = _cost(row, share)
    return row


def severity_costs(
    predictions: pd.DataFrame,
    oof: pd.DataFrame,
    meta: pd.DataFrame,
    ratios: Iterable[float],
    shares: Iterable[float | None] = SEVERITY_SHARES,
    weights: Iterable[float] = SEVERITY_WEIGHTS,
) -> pd.DataFrame:
    """Pooled test-fold costs for each scheme, model, seed, share, weight and cost ratio.

    `predictions` are the outer test predictions and `oof` the inner out-of-fold
    predictions of the chosen settings (columns scheme, seed, fold, model,
    flight_id, label, p). Thresholds come from `oof` of the same scheme, seed,
    fold and model, so the test fold never informs its own threshold. Rows for
    "always inspect" and "never inspect" are added per scheme and seed.
    """
    ratios = [float(r) for r in ratios]
    shares = list(shares)
    weights = [float(k) for k in weights]
    severe = severe_flags(meta)
    keys = ["scheme", "seed", "model"]
    pooled: dict[tuple, dict] = {}
    oof_groups = dict(iter(oof.groupby(keys + ["fold"], sort=False)))
    for (scheme, seed, model, fold), test in predictions.groupby(keys + ["fold"], sort=True):
        train = oof_groups.get((scheme, seed, model, fold))
        if train is None or train.empty:
            raise ValueError(f"no out-of-fold predictions for {scheme}, {seed}, {model}, {fold}")
        y_tr = train["label"].to_numpy().astype(int)
        p_tr = train["p"].to_numpy(dtype=float)
        sev_tr = severe.reindex(train["flight_id"].to_numpy()).to_numpy(dtype=bool)
        y_te = test["label"].to_numpy().astype(int)
        p_te = test["p"].to_numpy(dtype=float)
        sev_te = severe.reindex(test["flight_id"].to_numpy()).to_numpy(dtype=bool)
        pi_train = float(y_tr.mean())
        for share in shares:
            w_share = 1.0 if share is None else prevalence_weight(pi_train, float(share))
            for k in weights:
                miss_weight = np.where(sev_tr, k, 1.0)
                chosen = weighted_best_thresholds(
                    y_tr, p_tr, miss_weight, [r * w_share for r in ratios]
                )
                for r, t in zip(ratios, chosen, strict=True):
                    inspect = p_te >= t
                    key = (scheme, model, seed, _share_label(share), k, r)
                    row = pooled.setdefault(
                        key,
                        {
                            "scheme": scheme,
                            "model": model,
                            "seed": seed,
                            "share": _share_label(share),
                            "severity_weight": k,
                            "cost_ratio": r,
                            "missed_severe": 0,
                            "missed_other": 0,
                            "false_alarms": 0,
                            "n_pos_severe": 0,
                            "n_pos_other": 0,
                            "n_neg": 0,
                            "_inspected": 0,
                            "_share": share,
                        },
                    )
                    pos = y_te == 1
                    row["missed_severe"] += int(np.sum(pos & sev_te & ~inspect))
                    row["missed_other"] += int(np.sum(pos & ~sev_te & ~inspect))
                    row["false_alarms"] += int(np.sum(~pos & inspect))
                    row["n_pos_severe"] += int(np.sum(pos & sev_te))
                    row["n_pos_other"] += int(np.sum(pos & ~sev_te))
                    row["n_neg"] += int(np.sum(~pos))
                    row["_inspected"] += int(np.sum(inspect))
    rows = []
    for row in pooled.values():
        share = row.pop("_share")
        rows.append(_finish(row, share))
    # The no-model rules, from the pooled counts of one model per scheme and seed.
    first_model = predictions["model"].iloc[0] if len(predictions) else None
    for row in [r for r in rows if r["model"] == first_model]:
        share = None if row["share"] == DATA_SHARE else float(row["share"])
        n_neg = row["n_neg"]
        n_sev, n_oth = row["n_pos_severe"], row["n_pos_other"]
        for name, ms, mo, fa, ins in (
            (ALWAYS_INSPECT, 0, 0, n_neg, n_sev + n_oth + n_neg),
            (NEVER_INSPECT, n_sev, n_oth, 0, 0),
        ):
            extra = {
                **{c: row[c] for c in ("scheme", "seed", "share", "severity_weight")},
                "cost_ratio": row["cost_ratio"],
                "model": name,
                "missed_severe": ms,
                "missed_other": mo,
                "false_alarms": fa,
                "n_pos_severe": n_sev,
                "n_pos_other": n_oth,
                "n_neg": n_neg,
                "_inspected": ins,
            }
            rows.append(_finish(extra, share))
    out = pd.DataFrame(rows, columns=SEVERITY_COLUMNS)
    return out.sort_values(
        ["scheme", "share", "severity_weight", "cost_ratio", "model", "seed"], ignore_index=True
    )


def summarise_severity(costs: pd.DataFrame) -> pd.DataFrame:
    """Mean, minimum and maximum across seeds of cost and miss rates, per setting and model.

    Also adds one row per setting for gradient boosting minus logistic regression,
    computed seed by seed before the mean, minimum and maximum are taken.
    """
    setting = ["scheme", "share", "severity_weight", "cost_ratio"]
    values = ["cost_per_flight", "miss_rate_severe", "miss_rate_other", "false_alarm_rate"]
    stats = (
        costs.groupby([*setting, "model"], sort=True)[values]
        .agg(["mean", "min", "max"])
        .reset_index()
    )
    stats.columns = ["_".join(c).rstrip("_") if isinstance(c, tuple) else c for c in stats.columns]
    wide = costs.pivot_table(
        index=[*setting, "seed"], columns="model", values="cost_per_flight"
    ).reset_index()
    if {BOOSTING, LOGISTIC} <= set(wide.columns):
        wide["difference"] = wide[BOOSTING] - wide[LOGISTIC]
        diff = wide.groupby(setting, sort=True)["difference"].agg(["mean", "min", "max"])
        diff.columns = [f"cost_per_flight_{c}" for c in diff.columns]
        diff = diff.reset_index()
        diff["model"] = f"{BOOSTING} minus {LOGISTIC}"
        stats = pd.concat([stats, diff], ignore_index=True)
    return stats.sort_values([*setting, "model"], ignore_index=True)
