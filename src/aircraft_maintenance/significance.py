"""Is one decision rule cheaper than another beyond chance? A paired block bootstrap (D29).

The test folds give every flight one decision per model, seed and cost ratio, made with a
threshold chosen on training data only. The bootstrap keeps those decisions fixed and
resamples the test flights, to measure how much the cost difference between two rules
depends on which flights happen to be in the data.

Flights are resampled in blocks, not one by one, because flights of the same repair are not
independent and resampling single flights would make the interval too narrow. The flight
index is in no time or repair order (D33), so a repair's flights are spread over the
authors' folds but always share one maintenance type. The main blocks are therefore whole
maintenance types (19 blocks), which keep every repair together (D34). Blocks of one type
within one fold (95 blocks) are also computed, as a less cautious comparison. Both rules are
scored on the same resampled flights (paired). Decisions are averaged over the seeds first,
so the interval measures the variation from the data, with the seed-to-seed variation
averaged out.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd

from aircraft_maintenance import models as M

LOGISTIC = M.LOGISTIC
BOOSTING = M.BOOSTING
CHEAPER_RULE = "cheaper of always and never inspect"
COMPARISONS = (
    (BOOSTING, LOGISTIC),
    (BOOSTING, CHEAPER_RULE),
    (LOGISTIC, CHEAPER_RULE),
)
# The cost ratio at which the main question is answered with a test (D29). Other ratios are
# described with their intervals but not counted as tests.
TEST_RATIO = 50.0
DATA_SHARE = "data"
# Block definitions: name in the output, and the metadata columns that define a block.
BLOCKS = {
    "maintenance type": ("maintenance_type",),
    "maintenance type x fold": ("maintenance_type", "original_fold"),
}


def holm(p_values) -> np.ndarray:
    """Holm-adjusted p-values, in the input order. NaN stays NaN."""
    p = np.asarray(p_values, dtype=float)
    out = np.full(p.shape, np.nan)
    ok = ~np.isnan(p)
    vals = p[ok]
    m = vals.size
    if m == 0:
        return out
    order = np.argsort(vals, kind="stable")
    adjusted = np.empty(m)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * vals[i]))
        adjusted[i] = running
    out[ok] = adjusted
    return out


def _cells(ratios: Iterable[float], shares: Iterable[float]) -> list[tuple[float, float]]:
    """(share, ratio) pairs; share NaN means the data's own share."""
    ratios = sorted(float(r) for r in ratios)
    cells = [(np.nan, r) for r in ratios]
    for s in sorted(float(s) for s in shares):
        cells += [(s, r) for r in ratios]
    return cells


def _key(share: float, ratio: float) -> tuple:
    """Lookup key for a cell; rounding absorbs float noise from reading CSV values."""
    share = float(share)
    return ("data" if np.isnan(share) else round(share, 12), round(float(ratio), 12))


def _threshold_table(fold_costs, real_fold_costs, scheme) -> pd.DataFrame:
    a = fold_costs[fold_costs["scheme"] == scheme]
    a = a[a["model"].isin(M.MODEL_NAMES)][["model", "seed", "fold", "cost_ratio", "threshold"]]
    a = a.assign(share=np.nan)
    parts = [a]
    if real_fold_costs is not None and len(real_fold_costs):
        b = real_fold_costs[real_fold_costs["scheme"] == scheme]
        parts.append(b[["model", "seed", "fold", "share", "cost_ratio", "threshold"]])
    return pd.concat(parts, ignore_index=True)


def block_counts(
    predictions: pd.DataFrame,
    fold_costs: pd.DataFrame,
    real_fold_costs: pd.DataFrame | None,
    meta: pd.DataFrame,
    ratios: Iterable[float],
    shares: Iterable[float],
    scheme: str = "main",
    blocks: str = "maintenance type",
):
    """Per-block counts behind every cost in one scheme.

    Returns (cells, n_pos, n_neg, missed, false_alarms). `n_pos` and `n_neg` have one value
    per block. `missed[model]` and `false_alarms[model]` have shape (blocks, cells) and hold
    the seed-averaged counts at each cell's threshold, fold by fold.
    """
    cells = _cells(ratios, shares)
    index = {_key(s, r): k for k, (s, r) in enumerate(cells)}
    meta_i = meta.set_index("flight_id")
    columns = BLOCKS[blocks]
    key = meta_i[columns[0]].astype(str)
    for column in columns[1:]:
        key = key + "|" + meta_i[column].astype(str)
    codes, names = pd.factorize(key, sort=True)
    block_of = pd.Series(codes, index=meta_i.index)
    label = meta_i["label"].to_numpy().astype(int)
    n_blocks = len(names)
    n_pos = np.bincount(codes, weights=label, minlength=n_blocks)
    n_neg = np.bincount(codes, weights=1 - label, minlength=n_blocks)

    thr = _threshold_table(fold_costs, real_fold_costs, scheme)
    pred = predictions[predictions["scheme"] == scheme]
    missed: dict[str, np.ndarray] = {}
    false_alarms: dict[str, np.ndarray] = {}
    for model in M.MODEL_NAMES:
        mp = pred[pred["model"] == model]
        seeds = sorted(mp["seed"].unique())
        if not seeds:
            raise ValueError(f"no predictions for {model} in scheme {scheme}")
        acc_m = np.zeros((n_blocks, len(cells)))
        acc_f = np.zeros((n_blocks, len(cells)))
        for seed in seeds:
            for fold, part in mp[mp["seed"] == seed].groupby("fold"):
                t = thr[(thr["model"] == model) & (thr["seed"] == seed) & (thr["fold"] == fold)]
                vec = np.full(len(cells), np.nan)
                for s, r, value in zip(t["share"], t["cost_ratio"], t["threshold"], strict=True):
                    k = index.get(_key(s, r))
                    if k is not None:
                        vec[k] = value
                if np.isnan(vec).any():
                    raise ValueError(f"missing thresholds for {model}, seed {seed}, fold {fold}")
                p = part["p"].to_numpy()
                y = part["label"].to_numpy().astype(int)
                b = block_of.loc[part["flight_id"]].to_numpy()
                inspect = p[:, None] >= vec[None, :]
                np.add.at(acc_m, b, ((y == 1)[:, None] & ~inspect).astype(float))
                np.add.at(acc_f, b, ((y == 0)[:, None] & inspect).astype(float))
        missed[model] = acc_m / len(seeds)
        false_alarms[model] = acc_f / len(seeds)
    return cells, n_pos, n_neg, missed, false_alarms


def _costs(cells, n_pos, n_neg, missed, false_alarms) -> np.ndarray:
    """Cost per flight for each row of totals (draws x cells), in units of one false alarm."""
    share = np.array([s for s, _ in cells])
    ratio = np.array([r for _, r in cells])
    data = np.isnan(share)
    n_pos = n_pos[:, None]
    n_neg = n_neg[:, None]
    at_data = (ratio * missed + false_alarms) / (n_pos + n_neg)
    pi = np.where(data, 0.5, share)
    at_share = ratio * pi * missed / n_pos + (1 - pi) * false_alarms / n_neg
    return np.where(data, at_data, at_share)


def bootstrap_cost_differences(
    predictions: pd.DataFrame,
    fold_costs: pd.DataFrame,
    real_fold_costs: pd.DataFrame | None,
    meta: pd.DataFrame,
    ratios: Iterable[float],
    shares: Iterable[float],
    scheme: str = "main",
    n_boot: int = 4000,
    seed: int = 0,
    blocks: str = "maintenance type",
) -> pd.DataFrame:
    """Cost difference between two rules, with a 95% block bootstrap interval (D29, D34).

    One row per comparison, share and cost ratio. `difference` is the first rule's cost
    per flight minus the second's (negative: the first is cheaper), on all flights.
    `ci_low` and `ci_high` are the 2.5th and 97.5th percentiles over `n_boot` resamples
    of the blocks. `p_value` is two-sided: twice the smaller share of resamples on either
    side of zero, at least 1 / n_boot. `p_holm` is set only at TEST_RATIO and adjusts for
    the number of shares tested in that comparison.
    """
    cells, n_pos, n_neg, missed, fa = block_counts(
        predictions, fold_costs, real_fold_costs, meta, ratios, shares, scheme, blocks
    )
    n_blocks = n_pos.size
    rng = np.random.default_rng(seed)
    weights = rng.multinomial(n_blocks, np.full(n_blocks, 1 / n_blocks), size=n_boot)
    weights = np.vstack([np.ones(n_blocks), weights]).astype(float)

    tot_pos = weights @ n_pos
    tot_neg = weights @ n_neg
    cost = {
        m: _costs(cells, tot_pos, tot_neg, weights @ missed[m], weights @ fa[m])
        for m in M.MODEL_NAMES
    }
    zeros = np.zeros((weights.shape[0], len(cells)))
    always = _costs(cells, tot_pos, tot_neg, zeros, zeros + tot_neg[:, None])
    never = _costs(cells, tot_pos, tot_neg, zeros + tot_pos[:, None], zeros)
    cost[CHEAPER_RULE] = np.minimum(always, never)

    rows = []
    for first, second in COMPARISONS:
        diff = cost[first] - cost[second]
        point, draws = diff[0], diff[1:]
        low, high = np.percentile(draws, [2.5, 97.5], axis=0)
        below = (draws <= 0).mean(axis=0)
        above = (draws >= 0).mean(axis=0)
        p = np.maximum(np.minimum(1.0, 2 * np.minimum(below, above)), 1 / n_boot)
        for k, (share, ratio) in enumerate(cells):
            rows.append(
                {
                    "scheme": scheme,
                    "blocks": blocks,
                    "comparison": f"{first} minus {second}",
                    "share": DATA_SHARE if np.isnan(share) else share,
                    "cost_ratio": ratio,
                    "difference": point[k],
                    "ci_low": low[k],
                    "ci_high": high[k],
                    "p_value": p[k],
                    "n_blocks": n_blocks,
                    "n_boot": n_boot,
                }
            )
    out = pd.DataFrame(rows)
    out["p_holm"] = np.nan
    tested = np.isclose(out["cost_ratio"], TEST_RATIO)
    for _, idx in out[tested].groupby("comparison").groups.items():
        out.loc[idx, "p_holm"] = holm(out.loc[idx, "p_value"])
    return out


def significance_table(
    predictions: pd.DataFrame,
    fold_costs: pd.DataFrame,
    real_fold_costs: pd.DataFrame | None,
    meta: pd.DataFrame,
    ratios: Iterable[float],
    shares: Iterable[float],
    schemes: Iterable[str],
    n_boot: int = 4000,
    seed: int = 0,
) -> pd.DataFrame:
    """`bootstrap_cost_differences` for every scheme in `schemes` and every block definition.

    Holm adjustment is done within one scheme, block definition and comparison.
    """
    parts = [
        bootstrap_cost_differences(
            predictions, fold_costs, real_fold_costs, meta, ratios, shares,
            scheme=scheme, n_boot=n_boot, seed=seed, blocks=blocks,
        )
        for scheme in schemes
        for blocks in BLOCKS
    ]  # fmt: skip
    return pd.concat(parts, ignore_index=True)


def compare_feature_sets(
    significance_by_set: dict[str, pd.DataFrame], ratio: float = TEST_RATIO
) -> pd.DataFrame:
    """The tested rows of each feature set's significance table, with one more Holm step.

    Keeps gradient boosting minus logistic regression at `ratio` with whole maintenance
    types as blocks (the D38 rows) and adds `feature_set`. `p_holm` is the adjustment
    within one feature set and scheme (11 shares, D38). `p_holm_all_sets` adjusts again
    across every feature set of the same scheme, for a reader who asks whether any
    feature set shows a difference (D43).
    """
    parts = []
    for name, sig in significance_by_set.items():
        part = sig[
            np.isclose(sig["cost_ratio"].astype(float), ratio)
            & (sig["blocks"] == "maintenance type")
            & sig["comparison"].str.startswith("gradient boosting minus logistic")
        ].copy()
        part.insert(0, "feature_set", name)
        parts.append(part)
    out = pd.concat(parts, ignore_index=True)
    out["p_holm_all_sets"] = np.nan
    for _, idx in out.groupby("scheme").groups.items():
        out.loc[idx, "p_holm_all_sets"] = holm(out.loc[idx, "p_value"])
    return out
