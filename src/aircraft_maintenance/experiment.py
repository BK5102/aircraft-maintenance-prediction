"""Nested cross-validation of both models under three split schemes (D5, D8, D12, D14).

For each scheme, seed and outer fold:

1. The outer fold's flights are the test part. The other flights are the training part.
2. Inner folds are drawn inside the training part with the same rule as the outer folds
   (splits.inner_folds). Every setting in a model's grid is fit on each inner fit part
   and predicts its inner validation part. This gives one out-of-fold prediction for
   every training flight and every setting.
3. The setting with the lowest out-of-fold log loss is kept. Its out-of-fold predictions
   are used to choose one threshold per cost ratio (scoring.thresholds_for_ratios, D8).
4. The kept setting is refit on the whole training part and predicts the test part. The
   thresholds from step 3 are applied unchanged.

No test flight is used in steps 2 and 3. `plan_folds` builds every index set in advance
and `check_plan` verifies this before any model is fit.

The test predictions of the 5 outer folds are pooled per scheme, model and seed, so each
flight has exactly one test prediction per seed. Pooled cost at a cost ratio is the sum
of the 5 fold costs, each at its own fold's threshold.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
import time
import warnings
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from joblib import Parallel, delayed
from sklearn.exceptions import ConvergenceWarning
from sklearn.inspection import permutation_importance
from sklearn.metrics import log_loss
from threadpoolctl import threadpool_limits

from aircraft_maintenance import models as M
from aircraft_maintenance.analysis import (
    auc_by_days_before,
    auc_by_maintenance_type,
    summarise_auc_by_type,
)
from aircraft_maintenance.data import REPO_ROOT
from aircraft_maintenance.fault_checks import (
    buildup_check,
    low_score_likelihood_ratios,
    oil_by_position,
    oil_change_tests,
    oil_step_by_type,
)
from aircraft_maintenance.method_checks import (
    healthy_score_drift,
    index_order_checks,
    real_share_sensitivity,
    recall_by_position,
)
from aircraft_maintenance.plots import plot_cost_curves
from aircraft_maintenance.reporting import decisions_per_1000, repair_interval_table
from aircraft_maintenance.scoring import (
    ALWAYS_INSPECT,
    EXACT_RATIOS,
    NEVER_INSPECT,
    PLOTTED_SHARES,
    REAL_SHARES,
    add_real_share_costs,
    break_even_by_seed,
    cost_curve,
    default_cost_ratios,
    no_model_costs,
    real_share_fold_costs,
    real_share_no_model_costs,
    real_share_thresholds,
    share_label,
    standard_metrics,
    summarise_across_seeds,
    thresholds_for_ratios,
)
from aircraft_maintenance.severity import severity_costs, summarise_severity
from aircraft_maintenance.significance import significance_table
from aircraft_maintenance.splits import (
    SCHEME_MAIN,
    SCHEME_NEW_TYPES,
    SCHEME_RANDOM,
    SCHEMES,
    SplitIntegrityError,
    fold_assignment_fingerprint,
    inner_folds,
    original_folds,
    outer_folds,
    split_fingerprint,
)

FOLDS_FORMAT_VERSION = 1
METRIC_COLUMNS = ("accuracy", "balanced_accuracy", "roc_auc", "average_precision", "brier")
DIFF_MODEL = f"{M.BOOSTING} minus {M.LOGISTIC}"
SCHEME_TITLES = {
    SCHEME_MAIN: "Authors' folds (main result)",
    SCHEME_RANDOM: "Random flight-level folds (leakage check)",
    SCHEME_NEW_TYPES: "Whole maintenance types held out (new problem types)",
}


@dataclass(frozen=True)
class RunConfig:
    """Settings of one experiment run. `quick` is for smoke tests only."""

    schemes: tuple[str, ...] = SCHEMES
    seeds: tuple[int, ...] = (0, 1, 2, 3, 4)
    n_outer: int = 5
    n_inner: int = 4
    cost_ratios: tuple[float, ...] = tuple(float(r) for r in default_cost_ratios())
    # Assumed real shares of problem flights for the reweighted costs (D16, D22).
    real_shares: tuple[float, ...] = REAL_SHARES
    # Resamples in the block bootstrap of the cost differences (D29).
    n_boot: int = 4000
    quick: bool = False
    n_jobs: int = -1
    permutation_repeats: int = 5
    top_k: int = 15
    # Which feature table the run uses (D43). Recorded in run_info.json.
    feature_set: str = "all"

    def grid(self, name: str) -> list[dict]:
        """The tuning grid of one model. Quick mode uses a reduced grid."""
        if not self.quick:
            return M.param_grid(name)
        if name == M.LOGISTIC:
            return [{"C": 0.1}, {"C": 1.0}]
        return [{"learning_rate": 0.1, "max_leaf_nodes": 15, "l2_regularization": 0.0}]


@dataclass
class FoldPlan:
    """Row positions (into the aligned feature table) used by one outer fold."""

    scheme: str
    seed: int
    fold: int
    train_idx: np.ndarray
    test_idx: np.ndarray
    inner: list[tuple[np.ndarray, np.ndarray]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Inputs and fold plans
# ---------------------------------------------------------------------------


def align_inputs(features: pd.DataFrame, meta: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return the feature table and metadata in the same row order (metadata order).

    The feature table is indexed by flight_id. Raises if a flight is missing on
    either side, or if a metadata column is also a feature: the label, the days and
    flights to the repair, the maintenance type and the folds are all known only from
    the future repair, so none of them may be a model input (D37).
    """
    shared = sorted(set(map(str, features.columns)) & (set(map(str, meta.columns)) - {"flight_id"}))
    if shared:
        raise ValueError(f"metadata columns found among the features: {shared}")
    meta = meta.reset_index(drop=True)
    ids = meta["flight_id"].to_numpy()
    missing = set(ids) - set(features.index)
    extra = set(features.index) - set(ids)
    if missing or extra:
        raise ValueError(
            f"feature table and metadata differ: {len(missing)} flights missing from the "
            f"features, {len(extra)} extra"
        )
    return features.loc[ids], meta


def plan_folds(
    meta: pd.DataFrame, scheme: str, seed: int, n_outer: int = 5, n_inner: int = 4
) -> list[FoldPlan]:
    """Build the outer and inner row positions for one scheme and seed."""
    outer = outer_folds(meta, scheme, seed=seed, n_splits=n_outer)
    plans = []
    for k in range(n_outer):
        test_idx = np.flatnonzero(outer == k)
        train_idx = np.flatnonzero(outer != k)
        inner = inner_folds(meta.iloc[train_idx], scheme, seed=seed, n_splits=n_inner)
        splits = []
        for j in np.unique(inner):
            splits.append((train_idx[inner != j], train_idx[inner == j]))
        plans.append(FoldPlan(scheme, seed, k, train_idx, test_idx, splits))
    check_plan(plans, len(meta))
    return plans


def check_plan(plans: list[FoldPlan], n_rows: int) -> None:
    """Raise if any fold plan could let a test row reach tuning or threshold choice.

    Checks: every row is tested exactly once; train and test parts are disjoint and
    cover all rows; every inner fit and validation part lies inside the training part;
    inner validation parts cover the training part exactly once.
    """
    tested = np.zeros(n_rows, dtype=int)
    for plan in plans:
        tested[plan.test_idx] += 1
        if np.intersect1d(plan.train_idx, plan.test_idx).size:
            raise AssertionError(f"fold {plan.fold}: a row is in both train and test")
        if plan.train_idx.size + plan.test_idx.size != n_rows:
            raise AssertionError(f"fold {plan.fold}: train and test do not cover all rows")
        train = set(plan.train_idx.tolist())
        validated = np.zeros(n_rows, dtype=int)
        for fit_idx, val_idx in plan.inner:
            if not set(fit_idx.tolist()) <= train or not set(val_idx.tolist()) <= train:
                raise AssertionError(f"fold {plan.fold}: an inner part uses a non-training row")
            if np.intersect1d(fit_idx, val_idx).size:
                raise AssertionError(f"fold {plan.fold}: inner fit and validation overlap")
            validated[val_idx] += 1
        if not (validated[plan.train_idx] == 1).all() or validated.sum() != plan.train_idx.size:
            raise AssertionError(f"fold {plan.fold}: inner validation does not cover train once")
    if not (tested == 1).all():
        raise AssertionError("not every row is tested exactly once")


# ---------------------------------------------------------------------------
# Fold record, written before any model is fit
# ---------------------------------------------------------------------------


def fold_record(meta: pd.DataFrame, config: RunConfig) -> dict:
    """Describe every outer fold assignment of the run, with SHA-256 fingerprints.

    For each scheme and seed: the fold number of every flight (as a string of digits in
    the order of `flight_ids`), a fingerprint of the whole assignment, and per outer fold
    the test size, the number of label 1 flights, a fingerprint of the test flight IDs
    and a fingerprint of the inner fold assignment. The top-level `fingerprint` covers
    all of these and the flight IDs.
    """
    ids = meta["flight_id"].tolist()
    y = meta["label"].to_numpy().astype(int)
    schemes: dict = {}
    for scheme in config.schemes:
        per_seed = {}
        for seed in config.seeds:
            outer = outer_folds(meta, scheme, seed=seed, n_splits=config.n_outer)
            folds_info = []
            for k in range(config.n_outer):
                test = outer == k
                train_pos = np.flatnonzero(~test)
                inner = inner_folds(
                    meta.iloc[train_pos], scheme, seed=seed, n_splits=config.n_inner
                )
                folds_info.append(
                    {
                        "fold": k,
                        "n_test": int(test.sum()),
                        "n_test_label_1": int(y[test].sum()),
                        "test_sha256": split_fingerprint(meta.loc[test, "flight_id"]),
                        "n_inner_folds": int(len(np.unique(inner))),
                        "inner_assignment_sha256": fold_assignment_fingerprint(
                            meta["flight_id"].to_numpy()[train_pos], inner
                        ),
                    }
                )
            per_seed[str(seed)] = {
                "folds": "".join(str(int(f)) for f in outer),
                "assignment_sha256": fold_assignment_fingerprint(ids, outer),
                "outer_folds": folds_info,
            }
        schemes[scheme] = per_seed
    body = {
        "format_version": FOLDS_FORMAT_VERSION,
        "n_flights": len(ids),
        "n_outer": config.n_outer,
        "n_inner": config.n_inner,
        "flight_ids_sha256": split_fingerprint(ids),
        "schemes": schemes,
        "flight_ids": ids,
    }
    fingerprint = hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()
    return {"fingerprint": fingerprint, **body}


def write_fold_record(meta: pd.DataFrame, config: RunConfig, path: Path, force: bool) -> str:
    """Write folds.json unless an identical record exists. Returns the fingerprint.

    If the file exists with a different fingerprint, raise SplitIntegrityError unless
    `force` is true. An identical file is left untouched, so its creation time stays
    earlier than every result.
    """
    record = fold_record(meta, config)
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        if old.get("fingerprint") == record["fingerprint"]:
            return record["fingerprint"]
        if not force:
            raise SplitIntegrityError(
                f"{path} exists with fingerprint {old.get('fingerprint')}, but this run's "
                f"folds give {record['fingerprint']}. Use force to replace it."
            )
    record = {"created_utc": datetime.now(UTC).isoformat(timespec="seconds"), **record}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    return record["fingerprint"]


# ---------------------------------------------------------------------------
# Model fitting jobs
# ---------------------------------------------------------------------------


def _fit_predict_job(
    name: str,
    params: dict,
    seed: int,
    quick: bool,
    X: np.ndarray,
    y: np.ndarray,
    fit_idx: np.ndarray,
    pred_idx: np.ndarray,
    single_thread: bool,
    permutation_repeats: int = 0,
) -> dict:
    """Fit one model on rows `fit_idx` and predict rows `pred_idx`.

    If `permutation_repeats` > 0, also compute permutation importance on the predicted
    rows, scored by ROC AUC. Returns the probabilities, the number of boosting rounds
    and the number of convergence warnings.
    """
    limit = 1 if single_thread else None
    with threadpool_limits(limits=limit), warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConvergenceWarning)
        model = M.make_model(name, params, seed=seed, quick=quick)
        model.fit(X[fit_idx], y[fit_idx])
        p = model.predict_proba(X[pred_idx])[:, 1]
        perm = None
        if permutation_repeats > 0:
            result = permutation_importance(
                model,
                X[pred_idx],
                y[pred_idx],
                scoring="roc_auc",
                n_repeats=permutation_repeats,
                random_state=seed,
                n_jobs=1,
            )
            perm = result.importances_mean
    n_warn = sum(issubclass(w.category, ConvergenceWarning) for w in caught)
    return {
        "p": p,
        "n_iter": M.n_boosting_rounds(model),
        "convergence_warnings": n_warn,
        "perm": perm,
    }


def _run_jobs(jobs: list, n_jobs: int) -> list:
    if n_jobs == 1:
        return [fn(*args, **kwargs) for fn, args, kwargs in jobs]
    return Parallel(n_jobs=n_jobs)(jobs)


def _log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


def run_nested_cv(
    X: np.ndarray,
    y: np.ndarray,
    meta: pd.DataFrame,
    feature_names: list[str],
    config: RunConfig,
) -> dict:
    """Run every scheme, seed, outer fold and model. Returns raw per-fold results.

    Keys of the result: `fold_costs`, `fold_metrics`, `tuning` (DataFrames),
    `predictions` (DataFrame of test predictions), `permutation` (DataFrame of
    gradient boosting permutation importances on the main scheme's test folds for the
    first seed) and `convergence_warnings` (int).

    Also `real_share_fold_costs`: test-fold counts at the thresholds chosen for each
    assumed real share and cost ratio (D16, D22), and `oof_predictions`: the
    out-of-fold predictions of the chosen setting on every training flight of every
    plan, which choose both kinds of threshold.
    """
    plans = [
        plan
        for scheme in config.schemes
        for seed in config.seeds
        for plan in plan_folds(meta, scheme, seed, config.n_outer, config.n_inner)
    ]
    single_thread = config.n_jobs != 1
    ratios = list(config.cost_ratios)

    # Stage 1: inner fits for tuning and out-of-fold predictions. Gradient boosting jobs
    # go first because they take longest.
    keys, jobs = [], []
    for name in (M.BOOSTING, M.LOGISTIC):
        grid = config.grid(name)
        for pi, plan in enumerate(plans):
            for gi, params in enumerate(grid):
                for ii, (fit_idx, val_idx) in enumerate(plan.inner):
                    keys.append((pi, name, gi, ii))
                    jobs.append(
                        delayed(_fit_predict_job)(
                            name, params, plan.seed, config.quick, X, y,
                            fit_idx, val_idx, single_thread,
                        )
                    )  # fmt: skip
    _log(f"stage 1: {len(jobs)} inner fits")
    inner_out = _run_jobs(jobs, config.n_jobs)
    n_warn = sum(o["convergence_warnings"] for o in inner_out)

    oof: dict = {}
    for (pi, name, gi, ii), out in zip(keys, inner_out, strict=True):
        arr = oof.setdefault((pi, name, gi), np.full(len(y), np.nan))
        arr[plans[pi].inner[ii][1]] = out["p"]

    tuning_rows, chosen, thresholds, share_thresholds, oof_frames = [], {}, {}, {}, []
    flight_ids = meta["flight_id"].to_numpy()
    for pi, plan in enumerate(plans):
        for name in M.MODEL_NAMES:
            grid = config.grid(name)
            losses = []
            for gi in range(len(grid)):
                p_train = oof[(pi, name, gi)][plan.train_idx]
                if not np.isfinite(p_train).all():
                    raise AssertionError("an out-of-fold prediction is missing")
                losses.append(log_loss(y[plan.train_idx], p_train, labels=[0, 1]))
            best = int(np.argmin(losses))
            chosen[(pi, name)] = best
            best_oof = oof[(pi, name, best)][plan.train_idx]
            thresholds[(pi, name)] = thresholds_for_ratios(y[plan.train_idx], best_oof, ratios)
            if config.real_shares:
                share_thresholds[(pi, name)] = real_share_thresholds(
                    y[plan.train_idx], best_oof, ratios, config.real_shares
                )
            oof_frames.append(
                pd.DataFrame(
                    {
                        "scheme": plan.scheme,
                        "seed": plan.seed,
                        "fold": plan.fold,
                        "model": name,
                        "flight_id": flight_ids[plan.train_idx],
                        "label": y[plan.train_idx],
                        "p": best_oof.astype(np.float32),
                    }
                )
            )
            for gi, params in enumerate(grid):
                tuning_rows.append(
                    {
                        "scheme": plan.scheme,
                        "seed": plan.seed,
                        "fold": plan.fold,
                        "model": name,
                        "params": json.dumps(params, sort_keys=True),
                        "inner_log_loss": losses[gi],
                        "chosen": gi == best,
                    }
                )

    # Stage 2: refit the chosen setting on the whole training part, predict the test part.
    perm_seed = config.seeds[0]
    keys, jobs = [], []
    for name in (M.BOOSTING, M.LOGISTIC):
        for pi, plan in enumerate(plans):
            params = config.grid(name)[chosen[(pi, name)]]
            repeats = (
                config.permutation_repeats
                if name == M.BOOSTING and plan.scheme == SCHEME_MAIN and plan.seed == perm_seed
                else 0
            )
            keys.append((pi, name))
            jobs.append(
                delayed(_fit_predict_job)(
                    name, params, plan.seed, config.quick, X, y,
                    plan.train_idx, plan.test_idx, single_thread, repeats,
                )
            )  # fmt: skip
    _log(f"stage 2: {len(jobs)} refits")
    outer_out = _run_jobs(jobs, config.n_jobs)
    n_warn += sum(o["convergence_warnings"] for o in outer_out)

    cost_frames, metric_rows, pred_frames, perm_rows, share_frames = [], [], [], [], []
    for (pi, name), out in zip(keys, outer_out, strict=True):
        plan = plans[pi]
        y_test, p_test = y[plan.test_idx], out["p"]
        ident = {"scheme": plan.scheme, "model": name, "seed": plan.seed, "fold": plan.fold}
        curve = cost_curve(y_test, p_test, thresholds[(pi, name)])
        curve["n"] = len(y_test)
        for col, val in reversed(ident.items()):
            curve.insert(0, col, val)
        cost_frames.append(curve)
        if config.real_shares:
            shares = real_share_fold_costs(y_test, p_test, share_thresholds[(pi, name)])
            for col, val in reversed(ident.items()):
                shares.insert(0, col, val)
            share_frames.append(shares)
        metrics = standard_metrics(y_test, p_test)
        metrics["log_loss"] = float(log_loss(y_test, p_test, labels=[0, 1]))
        metric_rows.append(
            {
                **ident,
                **metrics,
                "params": json.dumps(config.grid(name)[chosen[(pi, name)]], sort_keys=True),
                "boosting_rounds": out["n_iter"],
            }
        )
        pred_frames.append(
            pd.DataFrame(
                {
                    **ident,
                    "flight_id": flight_ids[plan.test_idx],
                    "label": y_test,
                    "p": p_test.astype(np.float32),
                }
            )
        )
        if out["perm"] is not None:
            for feat, imp in zip(feature_names, out["perm"], strict=True):
                perm_rows.append({"fold": plan.fold, "feature": feat, "importance": imp})

    return {
        "fold_costs": pd.concat(cost_frames, ignore_index=True),
        "fold_metrics": pd.DataFrame(metric_rows),
        "tuning": pd.DataFrame(tuning_rows),
        "predictions": pd.concat(pred_frames, ignore_index=True),
        "permutation": pd.DataFrame(perm_rows, columns=["fold", "feature", "importance"]),
        "convergence_warnings": int(n_warn),
        "real_share_fold_costs": (
            pd.concat(share_frames, ignore_index=True) if share_frames else pd.DataFrame()
        ),
        "oof_predictions": pd.concat(oof_frames, ignore_index=True),
    }


# ---------------------------------------------------------------------------
# Pooling and summaries
# ---------------------------------------------------------------------------


def pooled_metrics(predictions: pd.DataFrame, n_flights: int) -> pd.DataFrame:
    """Standard metrics on the pooled test predictions of each scheme, model and seed.

    Raises if any flight is missing or appears more than once in a pool.
    """
    rows = []
    for (scheme, name, seed), part in predictions.groupby(["scheme", "model", "seed"], sort=True):
        if len(part) != n_flights or part["flight_id"].nunique() != n_flights:
            raise AssertionError(
                f"{scheme}, {name}, seed {seed}: {len(part)} test predictions for "
                f"{part['flight_id'].nunique()} distinct flights, expected {n_flights}"
            )
        m = standard_metrics(part["label"], part["p"].astype(float))
        rows.append({"scheme": scheme, "model": name, "seed": seed, **m})
    return pd.DataFrame(rows)


def pooled_costs(fold_costs: pd.DataFrame, y: np.ndarray, config: RunConfig) -> pd.DataFrame:
    """Pooled cost curves per scheme, model and seed, plus the two no-model decisions.

    Missed problems, false alarms and total cost are sums over the outer folds.
    `threshold` is the mean of the 5 fold thresholds; `threshold_min` and
    `threshold_max` give their range. The no-model rows are repeated for every seed so
    that every model has the same seed structure.
    """
    keys = ["scheme", "model", "seed", "cost_ratio"]
    g = fold_costs.groupby(keys, sort=True)
    pooled = g[["missed", "false_alarms", "total_cost", "n"]].sum()
    pooled["threshold"] = g["threshold"].mean()
    pooled["threshold_min"] = g["threshold"].min()
    pooled["threshold_max"] = g["threshold"].max()
    pooled = pooled.reset_index()
    if not (pooled["n"] == len(y)).all():
        raise AssertionError("a pooled cost curve does not cover every flight")
    pooled["cost_per_flight"] = pooled["total_cost"] / pooled["n"]
    frames = [pooled]
    base = no_model_costs(y, config.cost_ratios)
    for scheme in config.schemes:
        for seed in config.seeds:
            nm = base.copy()
            nm.insert(0, "scheme", scheme)
            nm.insert(2, "seed", seed)
            nm["n"] = len(y)
            frames.append(nm)
    cols = [
        "scheme", "model", "seed", "cost_ratio", "threshold", "threshold_min",
        "threshold_max", "missed", "false_alarms", "total_cost", "cost_per_flight", "n",
    ]  # fmt: skip
    out = pd.concat(frames, ignore_index=True)
    return out[cols].sort_values(["scheme", "model", "seed", "cost_ratio"], ignore_index=True)


def _exact(series: pd.Series) -> pd.Series:
    return np.isclose(series.to_numpy()[:, None], np.array(EXACT_RATIOS)[None, :]).any(axis=1)


def _long(stats: pd.DataFrame, quantity: str, group_cols: list[str]) -> pd.DataFrame:
    out = stats[group_cols].copy()
    out["quantity"] = quantity
    for stat in ("mean", "std", "min", "max"):
        out[stat] = stats[f"{quantity}_{stat}"]
    out["n_seeds"] = stats["n_seeds"]
    return out


def build_summary(
    cost_curves: pd.DataFrame,
    fold_costs: pd.DataFrame,
    metrics: pd.DataFrame,
    fold_metrics: pd.DataFrame,
) -> pd.DataFrame:
    """Across-seed summary in long format: one row per scheme, model, quantity and ratio.

    Quantities: cost_per_flight, missed and false_alarms at cost ratios 5, 10, 20, 50 and
    100, and the five standard metrics (cost_ratio empty). Rows with model
    "gradient boosting minus logistic regression" hold paired differences per seed:
    cost per flight (negative means gradient boosting is cheaper) and ROC AUC (positive
    means gradient boosting ranks better). For those rows `n_seeds_gb_better` counts the
    seeds where gradient boosting is better, and `n_folds_gb_better`, `n_folds_tied` and
    `n_folds` do the same for single outer folds.
    """
    frames = []
    cc = cost_curves[_exact(cost_curves["cost_ratio"])]
    group = ["scheme", "model", "cost_ratio"]
    stats = summarise_across_seeds(
        cc, ("cost_per_flight", "missed", "false_alarms"), group_columns=group
    )
    for q in ("cost_per_flight", "missed", "false_alarms"):
        frames.append(_long(stats, q, group))

    stats = summarise_across_seeds(metrics, METRIC_COLUMNS, group_columns=["scheme", "model"])
    for q in METRIC_COLUMNS:
        part = _long(stats, q, ["scheme", "model"])
        part.insert(2, "cost_ratio", np.nan)
        frames.append(part)

    # Paired differences, gradient boosting minus logistic regression.
    models_only = cc[cc["model"].isin(M.MODEL_NAMES)]
    wide = models_only.pivot_table(
        index=["scheme", "seed", "cost_ratio"], columns="model", values="cost_per_flight"
    ).reset_index()
    wide["diff"] = wide[M.BOOSTING] - wide[M.LOGISTIC]
    fc = fold_costs[_exact(fold_costs["cost_ratio"])]
    fwide = fc.pivot_table(
        index=["scheme", "seed", "fold", "cost_ratio"], columns="model", values="cost_per_flight"
    ).reset_index()
    fwide["diff"] = fwide[M.BOOSTING] - fwide[M.LOGISTIC]
    for (scheme, ratio), part in wide.groupby(["scheme", "cost_ratio"], sort=True):
        fpart = fwide[(fwide["scheme"] == scheme) & np.isclose(fwide["cost_ratio"], ratio)]
        frames.append(
            pd.DataFrame(
                [
                    {
                        "scheme": scheme,
                        "model": DIFF_MODEL,
                        "cost_ratio": ratio,
                        "quantity": "cost_per_flight",
                        "mean": part["diff"].mean(),
                        "std": part["diff"].std(ddof=1),
                        "min": part["diff"].min(),
                        "max": part["diff"].max(),
                        "n_seeds": part["seed"].nunique(),
                        "n_seeds_gb_better": int((part["diff"] < 0).sum()),
                        "n_folds_gb_better": int((fpart["diff"] < 0).sum()),
                        "n_folds_tied": int((fpart["diff"] == 0).sum()),
                        "n_folds": len(fpart),
                    }
                ]
            )
        )
    awide = metrics.pivot_table(index=["scheme", "seed"], columns="model", values="roc_auc")
    awide = awide.reset_index()
    fawide = fold_metrics.pivot_table(
        index=["scheme", "seed", "fold"], columns="model", values="roc_auc"
    ).reset_index()
    for scheme, part in awide.groupby("scheme", sort=True):
        d = part[M.BOOSTING] - part[M.LOGISTIC]
        fpart = fawide[fawide["scheme"] == scheme]
        fd = fpart[M.BOOSTING] - fpart[M.LOGISTIC]
        frames.append(
            pd.DataFrame(
                [
                    {
                        "scheme": scheme,
                        "model": DIFF_MODEL,
                        "cost_ratio": np.nan,
                        "quantity": "roc_auc",
                        "mean": d.mean(),
                        "std": d.std(ddof=1),
                        "min": d.min(),
                        "max": d.max(),
                        "n_seeds": part["seed"].nunique(),
                        "n_seeds_gb_better": int((d > 0).sum()),
                        "n_folds_gb_better": int((fd > 0).sum()),
                        "n_folds_tied": int((fd == 0).sum()),
                        "n_folds": len(fd),
                    }
                ]
            )
        )
    out = pd.concat(frames, ignore_index=True)
    scheme_order = {s: i for i, s in enumerate(SCHEMES)}
    model_order = {
        M.LOGISTIC: 0, M.BOOSTING: 1, DIFF_MODEL: 2, ALWAYS_INSPECT: 3, NEVER_INSPECT: 4
    }  # fmt: skip
    quantity_order = {
        q: i for i, q in enumerate(["cost_per_flight", "missed", "false_alarms", *METRIC_COLUMNS])
    }
    out = out.assign(
        _s=out["scheme"].map(scheme_order),
        _m=out["model"].map(model_order),
        _q=out["quantity"].map(quantity_order),
    ).sort_values(["_s", "_q", "_m", "cost_ratio"], kind="stable")
    cols = [
        "scheme", "model", "quantity", "cost_ratio", "mean", "std", "min", "max", "n_seeds",
        "n_seeds_gb_better", "n_folds_gb_better", "n_folds_tied", "n_folds",
    ]  # fmt: skip
    out = out.drop(columns=["_s", "_m", "_q"]).reindex(columns=cols)
    for col in ("n_seeds_gb_better", "n_folds_gb_better", "n_folds_tied", "n_folds"):
        out[col] = out[col].astype("Int64")
    return out.reset_index(drop=True)


def break_even_table(cost_curves: pd.DataFrame) -> pd.DataFrame:
    """Break-even cost ratio per scheme and seed, and for the mean curve (D15).

    Uses the pooled per-seed cost curves over the full ratio grid. The break-even ratio
    is the cost ratio at which gradient boosting first costs less per flight than
    logistic regression (scoring.break_even_by_seed).
    """
    frames = []
    models_only = cost_curves[cost_curves["model"].isin(M.MODEL_NAMES)]
    for scheme in [s for s in SCHEMES if s in set(models_only["scheme"])]:
        part = models_only[models_only["scheme"] == scheme]
        table = break_even_by_seed(part, complex_model=M.BOOSTING, simple_model=M.LOGISTIC)
        table.insert(0, "scheme", scheme)
        frames.append(table)
    columns = ["scheme", "seed", "status", "break_even", "n_crossings"]
    return (
        pd.concat(frames, ignore_index=True)[columns] if frames else pd.DataFrame(columns=columns)
    )


def top_features(
    X: np.ndarray,
    y: np.ndarray,
    meta: pd.DataFrame,
    feature_names: list[str],
    permutation: pd.DataFrame,
    config: RunConfig,
) -> pd.DataFrame:
    """The largest logistic regression coefficients and gradient boosting importances.

    Logistic regression: C is chosen by cross-validated log loss over the authors' 5
    folds on all flights, then the pipeline is refit on all flights. Coefficients are on
    standardised features, so they are comparable across features. A positive value
    means a higher feature value raises the predicted chance of "before maintenance".

    Gradient boosting: permutation importance (drop in ROC AUC when one feature's values
    are shuffled) on each test fold of the main scheme, first seed; the mean and standard
    deviation are taken across the 5 folds.
    """
    folds = original_folds(meta)
    grid = config.grid(M.LOGISTIC)
    losses = []
    for params in grid:
        p = np.full(len(y), np.nan)
        for k in np.unique(folds):
            fit, val = folds != k, folds == k
            model = M.make_model(M.LOGISTIC, params, quick=config.quick)
            model.fit(X[fit], y[fit])
            p[val] = model.predict_proba(X[val])[:, 1]
        losses.append(log_loss(y, p, labels=[0, 1]))
    best = grid[int(np.argmin(losses))]
    model = M.make_model(M.LOGISTIC, best, quick=config.quick).fit(X, y)
    coef = model[-1].coef_[0]
    order = np.argsort(-np.abs(coef), kind="stable")[: config.top_k]
    rows = [
        {
            "model": M.LOGISTIC,
            "measure": "coefficient on standardised feature",
            "rank": r + 1,
            "feature": feature_names[i],
            "value": float(coef[i]),
            "std_across_folds": np.nan,
            "setting": json.dumps(best),
        }
        for r, i in enumerate(order)
    ]
    if not permutation.empty:
        agg = permutation.groupby("feature")["importance"].agg(["mean", "std"])
        agg = agg.reindex(feature_names)
        agg = agg.iloc[np.argsort(-agg["mean"].to_numpy(), kind="stable")][: config.top_k]
        for r, (feat, row) in enumerate(agg.iterrows()):
            rows.append(
                {
                    "model": M.BOOSTING,
                    "measure": "permutation importance, mean drop in test-fold ROC AUC",
                    "rank": r + 1,
                    "feature": feat,
                    "value": float(row["mean"]),
                    "std_across_folds": float(row["std"]),
                    "setting": f"main scheme, seed {config.seeds[0]}, "
                    f"{config.permutation_repeats} repeats per fold",
                }
            )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Costs at assumed real shares of problem flights (D16, D22)
# ---------------------------------------------------------------------------

REAL_SHARE_COLUMNS = [
    "scheme", "share", "model", "seed", "cost_ratio", "effective_ratio", "threshold",
    "threshold_min", "threshold_max", "missed", "false_alarms", "n_pos", "n_neg",
    "miss_rate", "false_alarm_rate", "cost_per_flight",
]  # fmt: skip


def pool_real_share_costs(
    share_fold_costs: pd.DataFrame, y: np.ndarray, config: RunConfig
) -> pd.DataFrame:
    """Pooled costs at each assumed real share, per scheme, model, seed and cost ratio.

    Counts (missed, false alarms, problem and healthy flights) are summed over the outer
    folds. The miss rate and false alarm rate come from the pooled counts, and
    cost_per_flight is the expected cost per flight at the real share
    (scoring.add_real_share_costs). `effective_ratio` and `threshold` are means over the
    folds, because each fold's training part has a slightly different share of problem
    flights. The two no-model decisions are added for every scheme and seed.
    """
    keys = ["scheme", "share", "model", "seed", "cost_ratio"]
    g = share_fold_costs.groupby(keys, sort=True)
    pooled = g[["missed", "false_alarms", "n_pos", "n_neg"]].sum()
    pooled["effective_ratio"] = g["effective_ratio"].mean()
    pooled["threshold"] = g["threshold"].mean()
    pooled["threshold_min"] = g["threshold"].min()
    pooled["threshold_max"] = g["threshold"].max()
    pooled = pooled.reset_index()
    n_pos, n_neg = int(y.sum()), int(len(y) - y.sum())
    if not ((pooled["n_pos"] == n_pos) & (pooled["n_neg"] == n_neg)).all():
        raise AssertionError("a pooled real-share cost does not cover every flight")
    frames = [add_real_share_costs(pooled)]
    base = real_share_no_model_costs(y, config.cost_ratios, config.real_shares)
    for scheme in config.schemes:
        for seed in config.seeds:
            nm = base.copy()
            nm.insert(0, "scheme", scheme)
            nm["seed"] = seed
            nm["threshold_min"] = np.nan
            nm["threshold_max"] = np.nan
            frames.append(nm)
    out = pd.concat(frames, ignore_index=True)[REAL_SHARE_COLUMNS]
    return out.sort_values(["scheme", "share", "model", "seed", "cost_ratio"], ignore_index=True)


def build_real_share_summary(real_costs: pd.DataFrame) -> pd.DataFrame:
    """Across-seed summary of the real-share costs at cost ratios 5, 10, 20, 50 and 100.

    Long format: one row per scheme, share, model, quantity and cost ratio. Quantities:
    cost_per_flight, miss_rate and false_alarm_rate. Rows with model
    "gradient boosting minus logistic regression" hold the paired difference in cost per
    flight per seed (negative means gradient boosting is cheaper), and
    `n_seeds_gb_better` counts the seeds where gradient boosting is cheaper.
    """
    quantities = ("cost_per_flight", "miss_rate", "false_alarm_rate")
    cc = real_costs[_exact(real_costs["cost_ratio"])]
    group = ["scheme", "share", "model", "cost_ratio"]
    stats = summarise_across_seeds(cc, quantities, group_columns=group)
    frames = [_long(stats, q, group) for q in quantities]

    models_only = cc[cc["model"].isin(M.MODEL_NAMES)]
    wide = models_only.pivot_table(
        index=["scheme", "share", "seed", "cost_ratio"], columns="model", values="cost_per_flight"
    ).reset_index()
    if not wide.empty:
        wide["diff"] = wide[M.BOOSTING] - wide[M.LOGISTIC]
        rows = []
        for (scheme, share, ratio), part in wide.groupby(
            ["scheme", "share", "cost_ratio"], sort=True
        ):
            rows.append(
                {
                    "scheme": scheme,
                    "share": share,
                    "model": DIFF_MODEL,
                    "cost_ratio": ratio,
                    "quantity": "cost_per_flight",
                    "mean": part["diff"].mean(),
                    "std": part["diff"].std(ddof=1),
                    "min": part["diff"].min(),
                    "max": part["diff"].max(),
                    "n_seeds": part["seed"].nunique(),
                    "n_seeds_gb_better": int((part["diff"] < 0).sum()),
                }
            )
        frames.append(pd.DataFrame(rows))
    out = pd.concat(frames, ignore_index=True)
    scheme_order = {s: i for i, s in enumerate(SCHEMES)}
    model_order = {
        M.LOGISTIC: 0, M.BOOSTING: 1, DIFF_MODEL: 2, ALWAYS_INSPECT: 3, NEVER_INSPECT: 4
    }  # fmt: skip
    quantity_order = {q: i for i, q in enumerate(quantities)}
    out = out.assign(
        _s=out["scheme"].map(scheme_order),
        _m=out["model"].map(model_order),
        _q=out["quantity"].map(quantity_order),
    ).sort_values(["_s", "share", "_q", "_m", "cost_ratio"], kind="stable")
    cols = [
        "scheme", "share", "model", "quantity", "cost_ratio", "mean", "std", "min", "max",
        "n_seeds", "n_seeds_gb_better",
    ]  # fmt: skip
    out = out.drop(columns=["_s", "_m", "_q"]).reindex(columns=cols)
    out["n_seeds_gb_better"] = out["n_seeds_gb_better"].astype("Int64")
    return out.reset_index(drop=True)


def real_share_break_even_table(real_costs: pd.DataFrame) -> pd.DataFrame:
    """Break-even cost ratio per scheme, real share and seed, and for the mean curve (D15).

    Same rule as `break_even_table`, applied to the cost per flight at each real share
    over the cost ratio grid of the run.
    """
    frames = []
    models_only = real_costs[real_costs["model"].isin(M.MODEL_NAMES)]
    for scheme in [s for s in SCHEMES if s in set(models_only["scheme"])]:
        for share in sorted(set(models_only["share"])):
            part = models_only[
                (models_only["scheme"] == scheme) & np.isclose(models_only["share"], share)
            ]
            table = break_even_by_seed(part, complex_model=M.BOOSTING, simple_model=M.LOGISTIC)
            table.insert(0, "share", share)
            table.insert(0, "scheme", scheme)
            frames.append(table)
    columns = ["scheme", "share", "seed", "status", "break_even", "n_crossings"]
    return (
        pd.concat(frames, ignore_index=True)[columns] if frames else pd.DataFrame(columns=columns)
    )


# ---------------------------------------------------------------------------
# Provenance and the full run
# ---------------------------------------------------------------------------


def _git_commit() -> dict:
    def run(*args: str) -> str | None:
        try:
            out = subprocess.run(
                ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True
            )
        except (OSError, subprocess.CalledProcessError):
            return None
        return out.stdout.strip()

    status = run("status", "--porcelain")
    return {"commit": run("rev-parse", "HEAD"), "uncommitted_changes": bool(status)}


def _versions() -> dict:
    import joblib
    import matplotlib
    import sklearn

    return {
        "python": sys.version.split()[0],
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "scikit-learn": sklearn.__version__,
        "matplotlib": matplotlib.__version__,
        "joblib": joblib.__version__,
    }


def _data_checksum() -> str | None:
    path = REPO_ROOT / "data" / "checksums.md5"
    return path.read_text(encoding="utf-8").strip() if path.exists() else None


def feature_table_sha256(features: pd.DataFrame) -> str:
    """SHA-256 of the feature table's values, index and column names."""
    h = hashlib.sha256()
    h.update("\n".join(map(str, features.columns)).encode("utf-8"))
    h.update(pd.util.hash_pandas_object(features, index=True).to_numpy().tobytes())
    return h.hexdigest()


def run_experiment(
    features: pd.DataFrame,
    meta: pd.DataFrame,
    results_dir: str | Path,
    config: RunConfig | None = None,
    predictions_path: str | Path | None = None,
    force_folds: bool = False,
    oof_path: str | Path | None = None,
) -> dict:
    """Run the whole experiment and write every output file into `results_dir`.

    `results_dir/folds.json` is written (or checked) before any model is fit. The test
    predictions go to `predictions_path` and the chosen setting's inner out-of-fold
    predictions go to `oof_path`, when given (Parquet files; too large for the results
    folder). Returns a dict of output paths.
    """
    config = config or RunConfig()
    started = time.time()
    started_utc = datetime.now(UTC).isoformat(timespec="seconds")
    # Read before any output is written: the run's own files would otherwise count as
    # uncommitted changes, and a commit made during the run would be recorded (D24).
    git_state = _git_commit()
    results = Path(results_dir)
    results.mkdir(parents=True, exist_ok=True)
    features, meta = align_inputs(features, meta)
    X = features.to_numpy(dtype=np.float64)
    y = meta["label"].to_numpy().astype(int)
    names = [str(c) for c in features.columns]

    paths: dict[str, Path] = {"folds": results / "folds.json"}
    folds_fp = write_fold_record(meta, config, paths["folds"], force=force_folds)
    _log(f"folds.json fingerprint {folds_fp}")

    raw = run_nested_cv(X, y, meta, names, config)
    metrics = pooled_metrics(raw["predictions"], len(y))
    curves = pooled_costs(raw["fold_costs"], y, config)
    summary = build_summary(curves, raw["fold_costs"], metrics, raw["fold_metrics"])
    break_even = break_even_table(curves)
    _log("computing feature rankings")
    top = top_features(X, y, meta, names, raw["permutation"], config)
    # Checks on the pooled test predictions of what the models detect (D17, D23).
    by_type = auc_by_maintenance_type(raw["predictions"], meta)
    real_costs = None
    if config.real_shares:
        real_costs = pool_real_share_costs(raw["real_share_fold_costs"], y, config)

    outputs = {
        "break_even": break_even,
        "metrics": metrics,
        "fold_metrics": raw["fold_metrics"],
        "cost_curves": curves,
        "fold_costs": raw["fold_costs"],
        "tuning": raw["tuning"],
        "summary": summary,
        "top_features": top,
        "auc_by_days_before": auc_by_days_before(raw["predictions"], meta),
        "auc_by_type": by_type,
        "auc_by_type_summary": summarise_auc_by_type(by_type),
    }
    n_pos = int(y.sum())
    outputs["decisions_per_1000"] = decisions_per_1000(
        curves, real_costs, n_pos, len(y) - n_pos, EXACT_RATIOS
    )
    # Checks of the assumptions behind the comparison (D33, D35, D36).
    outputs["index_order"] = index_order_checks(meta, features)
    outputs["healthy_score_drift"] = healthy_score_drift(raw["predictions"], meta)
    real_fold = raw.get("real_share_fold_costs")
    if SCHEME_MAIN in config.schemes:
        outputs["recall_by_position"] = recall_by_position(
            raw["predictions"], raw["fold_costs"], real_fold, meta, EXACT_RATIOS, SCHEME_MAIN
        )
        if real_fold is not None and len(real_fold):
            outputs["real_share_sensitivity"] = real_share_sensitivity(
                raw["predictions"], real_fold, meta, EXACT_RATIOS, SCHEME_MAIN
            )
    # What the models detect: a change made at the shop visit or a developing fault (D41,
    # D42, D46). The oil table needs the oil columns, so it is skipped without them.
    oil_steps = oil_step_by_type(meta, features)
    if len(oil_steps):
        outputs["oil_step_by_type"] = oil_steps
        # Oil pressure by flight position, and whether it builds up or steps at the visit
        # (D50). These use the oil readings only, not the models.
        outputs["oil_by_position"] = oil_by_position(meta, features)
        outputs["oil_change_tests"] = oil_change_tests(meta, features)
    outputs["buildup_check"] = buildup_check(raw["predictions"], meta)
    outputs["low_score_likelihood_ratio"] = low_score_likelihood_ratios(raw["predictions"])
    tested = [s for s in (SCHEME_MAIN, SCHEME_NEW_TYPES) if s in config.schemes]
    if tested and len(raw["oof_predictions"]):
        # Costs with a heavier cost for missed engine and cylinder problems (D45).
        _log("costs by severity class (D45)")
        severity = severity_costs(
            raw["predictions"][raw["predictions"]["scheme"].isin(tested)],
            raw["oof_predictions"][raw["oof_predictions"]["scheme"].isin(tested)],
            meta,
            EXACT_RATIOS,
        )
        outputs["severity_costs"] = severity
        outputs["severity_summary"] = summarise_severity(severity)
    if tested:
        _log("bootstrap of the cost differences (D29, D34)")
        outputs["significance"] = significance_table(
            raw["predictions"],
            raw["fold_costs"],
            real_fold,
            meta,
            config.cost_ratios,
            config.real_shares,
            schemes=tested,
            n_boot=config.n_boot,
        )
    if real_costs is not None:
        outputs["repair_intervals"] = repair_interval_table(meta, config.real_shares)
        outputs["real_share_costs"] = real_costs
        outputs["real_share_fold_costs"] = raw["real_share_fold_costs"]
        outputs["real_share_summary"] = build_real_share_summary(real_costs)
        outputs["real_share_break_even"] = real_share_break_even_table(real_costs)
    for key, df in outputs.items():
        paths[key] = results / f"{key}.csv"
        df.to_csv(paths[key], index=False, float_format="%.10g", lineterminator="\n")

    for scheme in config.schemes:
        part = curves[curves["scheme"] == scheme]
        stats = summarise_across_seeds(part, ("cost_per_flight",))
        paths[f"plot_{scheme}"] = plot_cost_curves(
            stats,
            results / f"cost_curves_{scheme}.png",
            title=f"{SCHEME_TITLES.get(scheme, scheme)}: mean and range over "
            f"{len(config.seeds)} seeds",
        )

    if real_costs is not None and SCHEME_MAIN in config.schemes:
        main = real_costs[real_costs["scheme"] == SCHEME_MAIN]
        for share in config.real_shares:
            if not np.isclose(share, PLOTTED_SHARES).any():
                continue
            part = main[np.isclose(main["share"], share)]
            stats = summarise_across_seeds(part, ("cost_per_flight",))
            key = f"plot_main_share_{share_label(share)}"
            paths[key] = plot_cost_curves(
                stats,
                results / f"cost_curves_main_share_{share_label(share)}.png",
                title=f"Authors' folds, assumed {100 * share:g}% problem flights: "
                f"mean and range over {len(config.seeds)} seeds",
            )

    if oof_path is not None:
        oof_path = Path(oof_path)
        oof_path.parent.mkdir(parents=True, exist_ok=True)
        raw["oof_predictions"].to_parquet(oof_path, index=False)
        paths["oof_predictions"] = oof_path

    if predictions_path is not None:
        predictions_path = Path(predictions_path)
        predictions_path.parent.mkdir(parents=True, exist_ok=True)
        raw["predictions"].to_parquet(predictions_path, index=False)
        paths["predictions"] = predictions_path

    info = {
        "started_utc": started_utc,
        "finished_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "run_time_s": round(time.time() - started, 1),
        "config": {**asdict(config), "grids": {n: config.grid(n) for n in M.MODEL_NAMES}},
        "model_settings": {
            "logistic_max_iter": M.LOGISTIC_MAX_ITER,
            "boosting_max_iter": M.BOOSTING_MAX_ITER,
            "boosting_validation_fraction": M.BOOSTING_VALIDATION_FRACTION,
            "boosting_n_iter_no_change": M.BOOSTING_N_ITER_NO_CHANGE,
        },
        "convergence_warnings": raw["convergence_warnings"],
        "folds_fingerprint": folds_fp,
        "n_flights": len(y),
        "n_label_1": int(y.sum()),
        "n_features": len(names),
        "feature_table_sha256": feature_table_sha256(features),
        "data_checksum": _data_checksum(),
        "git": git_state,
        "versions": _versions(),
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
    }
    paths["run_info"] = results / "run_info.json"
    paths["run_info"].write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    _log(f"done in {info['run_time_s']} s")
    return paths
