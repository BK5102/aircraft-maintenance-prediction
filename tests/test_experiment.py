import json

import numpy as np
import pandas as pd
import pytest

from aircraft_maintenance import experiment as E
from aircraft_maintenance import models as M
from aircraft_maintenance.scoring import (
    ALWAYS_INSPECT,
    EXACT_RATIOS,
    NEVER_INSPECT,
    PLOTTED_SHARES,
    prevalence_weight,
    real_share_thresholds,
    share_label,
)
from aircraft_maintenance.splits import SCHEMES, SplitIntegrityError

QUICK = E.RunConfig(seeds=(0,), quick=True, n_jobs=1, permutation_repeats=1, top_k=3, n_boot=200)


def synthetic(n_types=8, per_type=30, seed=0):
    """Metadata and features shaped like the real data, with a weak label signal.

    Within each maintenance type the authors' folds are contiguous blocks, as in the
    real files. Flight IDs are not 0..n-1, so positions and IDs cannot be confused.
    """
    rng = np.random.default_rng(seed)
    rows = []
    fid = 100
    for t in range(n_types):
        for i in range(per_type):
            rows.append(
                {
                    "flight_id": fid,
                    "aircraft_id": np.nan,
                    "event_id": np.nan,
                    "label": i % 2,
                    "maintenance_type": f"type {t}",
                    "maintenance_group": f"group {t % 3}",
                    "days_from_maintenance": (1 if (i // 2) % 2 == 0 else 2) * (1 - 2 * (i % 2)),
                    "number_flights_before": (i // 2) % 3 if i % 2 == 1 else -1,
                    "flight_length_s": 3600 + 60 * (i % 7),
                    "original_fold": i * 5 // per_type,
                }
            )
            fid += 3
    meta = pd.DataFrame(rows)
    y = meta["label"].to_numpy()
    X = rng.normal(size=(len(meta), 6))
    X[:, 0] += 1.2 * y
    X[:, 1] += 0.6 * y
    X[rng.random(len(meta)) < 0.05, 2] = np.nan
    features = pd.DataFrame(
        X, index=pd.Index(meta["flight_id"], name="flight_id"), columns=[f"f{i}" for i in range(6)]
    )
    return features, meta


@pytest.mark.parametrize("scheme", SCHEMES)
def test_plans_keep_test_rows_out_of_inner_folds(scheme):
    _, meta = synthetic()
    plans = E.plan_folds(meta, scheme, seed=2)
    assert len(plans) == 5
    for plan in plans:
        test = set(plan.test_idx.tolist())
        assert len(plan.inner) == 4
        for fit_idx, val_idx in plan.inner:
            assert not test & set(fit_idx.tolist())
            assert not test & set(val_idx.tolist())


def test_main_inner_folds_are_the_remaining_authors_folds():
    _, meta = synthetic()
    folds = meta["original_fold"].to_numpy()
    for plan in E.plan_folds(meta, "main", seed=0):
        assert set(folds[plan.test_idx]) == {plan.fold}
        inner_sets = sorted(tuple(sorted(set(folds[v]))) for _, v in plan.inner)
        assert inner_sets == [(k,) for k in range(5) if k != plan.fold]


def test_new_types_scheme_holds_out_whole_types():
    _, meta = synthetic()
    types = meta["maintenance_type"].to_numpy()
    for plan in E.plan_folds(meta, "new_types", seed=1):
        assert not set(types[plan.test_idx]) & set(types[plan.train_idx])
        for fit_idx, val_idx in plan.inner:
            assert not set(types[fit_idx]) & set(types[val_idx])


def test_check_plan_rejects_a_leaking_plan():
    _, meta = synthetic()
    plans = E.plan_folds(meta, "random", seed=0)
    fit_idx, val_idx = plans[0].inner[0]
    plans[0].inner[0] = (np.append(fit_idx, plans[0].test_idx[0]), val_idx)
    with pytest.raises(AssertionError):
        E.check_plan(plans, len(meta))


def test_nested_cv_never_fits_or_thresholds_on_test_rows(monkeypatch):
    features, meta = synthetic()
    X, y = features.to_numpy(), meta["label"].to_numpy()
    calls, threshold_inputs = [], []
    real_job, real_thresholds = E._fit_predict_job, E.thresholds_for_ratios

    def recording_job(name, params, seed, quick, X_, y_, fit_idx, pred_idx, *args, **kw):
        calls.append((seed, fit_idx.copy(), pred_idx.copy()))
        return real_job(name, params, seed, quick, X_, y_, fit_idx, pred_idx, *args, **kw)

    def recording_thresholds(y_val, p_val, ratios=None):
        threshold_inputs.append(len(y_val))
        return real_thresholds(y_val, p_val, ratios)

    monkeypatch.setattr(E, "_fit_predict_job", recording_job)
    monkeypatch.setattr(E, "thresholds_for_ratios", recording_thresholds)
    config = E.RunConfig(schemes=("main", "random"), seeds=(0,), quick=True, n_jobs=1)
    E.run_nested_cv(X, y, meta, list(features.columns), config)

    plans = [p for s in config.schemes for p in E.plan_folds(meta, s, 0)]
    allowed_inner, allowed_refit = set(), set()
    for plan in plans:
        test = frozenset(plan.test_idx.tolist())
        for fit_idx, val_idx in plan.inner:
            # An inner fit never sees the outer test rows of its own plan.
            assert not test & set(fit_idx.tolist())
            allowed_inner.add((frozenset(fit_idx.tolist()), frozenset(val_idx.tolist())))
        allowed_refit.add((frozenset(plan.train_idx.tolist()), test))
    n_refit = 0
    for _, fit_idx, pred_idx in calls:
        pair = (frozenset(fit_idx.tolist()), frozenset(pred_idx.tolist()))
        # Each call is either an inner fit of some plan or the refit of some plan on
        # exactly its training rows, predicting exactly its test rows.
        assert pair in allowed_inner or pair in allowed_refit
        n_refit += pair in allowed_refit
    assert n_refit == len(plans) * len(M.MODEL_NAMES)
    # Thresholds are chosen on out-of-fold predictions of training rows only.
    n_train = {len(p.train_idx) for p in plans}
    assert threshold_inputs and set(threshold_inputs) <= n_train
    assert len(threshold_inputs) == len(plans) * len(M.MODEL_NAMES)


def test_fold_record_fingerprint_is_stable_and_sensitive():
    _, meta = synthetic()
    a = E.fold_record(meta, QUICK)
    b = E.fold_record(meta, QUICK)
    assert a["fingerprint"] == b["fingerprint"]
    assert a["schemes"]["main"]["0"]["folds"] == "".join(map(str, meta["original_fold"]))
    changed = meta.copy()
    changed.loc[0, "original_fold"] = 4
    assert E.fold_record(changed, QUICK)["fingerprint"] != a["fingerprint"]
    other_seed = E.RunConfig(seeds=(1,), quick=True)
    assert E.fold_record(meta, other_seed)["fingerprint"] != a["fingerprint"]


def test_write_fold_record_refuses_a_different_file(tmp_path):
    _, meta = synthetic()
    path = tmp_path / "folds.json"
    fp = E.write_fold_record(meta, QUICK, path, force=False)
    created = json.loads(path.read_text())["created_utc"]
    assert E.write_fold_record(meta, QUICK, path, force=False) == fp
    assert json.loads(path.read_text())["created_utc"] == created
    other = E.RunConfig(seeds=(1,), quick=True)
    with pytest.raises(SplitIntegrityError):
        E.write_fold_record(meta, other, path, force=False)
    assert E.write_fold_record(meta, other, path, force=True) != fp


def test_align_inputs_rejects_columns_known_only_from_the_future_repair():
    features, meta = synthetic()
    for column in ("label", "days_from_maintenance", "number_flights_before", "original_fold"):
        leaked = features.assign(**{column: meta.set_index("flight_id")[column]})
        with pytest.raises(ValueError, match=column):
            E.align_inputs(leaked, meta)


def test_align_inputs_reorders_and_rejects_missing():
    features, meta = synthetic()
    shuffled = features.sample(frac=1.0, random_state=0)
    f2, m2 = E.align_inputs(shuffled, meta)
    assert (f2.index.to_numpy() == m2["flight_id"].to_numpy()).all()
    with pytest.raises(ValueError):
        E.align_inputs(features.iloc[1:], meta)


def test_run_experiment_writes_consistent_outputs(tmp_path):
    features, meta = synthetic()
    n = len(meta)
    n_neg = int((meta["label"] == 0).sum())
    paths = E.run_experiment(
        features, meta, tmp_path / "results", QUICK, predictions_path=tmp_path / "p.parquet"
    )
    for key in ("folds", "metrics", "cost_curves", "summary", "top_features", "run_info"):
        assert paths[key].exists()
    for scheme in SCHEMES:
        assert (tmp_path / "results" / f"cost_curves_{scheme}.png").exists()

    preds = pd.read_parquet(paths["predictions"])
    for _, part in preds.groupby(["scheme", "model", "seed"]):
        assert len(part) == n and part["flight_id"].nunique() == n

    curves = pd.read_csv(paths["cost_curves"])
    always = curves[curves["model"] == ALWAYS_INSPECT]
    assert np.allclose(always["cost_per_flight"], n_neg / n)
    never = curves[curves["model"] == NEVER_INSPECT]
    assert np.allclose(never["cost_per_flight"], never["cost_ratio"] * (n - n_neg) / n)
    models = curves[curves["model"].isin(M.MODEL_NAMES)]
    assert (models["missed"] + models["false_alarms"] <= n).all()

    fold_costs = pd.read_csv(paths["fold_costs"])
    summed = fold_costs.groupby(["scheme", "model", "seed", "cost_ratio"])["total_cost"].sum()
    merged = models.set_index(["scheme", "model", "seed", "cost_ratio"])["total_cost"]
    assert np.allclose(summed.loc[merged.index], merged)

    summary = pd.read_csv(paths["summary"])
    diff = summary[summary["model"] == E.DIFF_MODEL]
    assert set(diff["quantity"]) == {"cost_per_flight", "roc_auc"}
    assert (diff["n_folds"] == 5).all()

    break_even = pd.read_csv(paths["break_even"])
    assert list(break_even.columns) == ["scheme", "seed", "status", "break_even", "n_crossings"]
    assert set(break_even["scheme"]) == set(SCHEMES)
    assert (break_even["seed"].astype(str) == "mean curve").sum() == len(SCHEMES)

    days = pd.read_csv(paths["auc_by_days_before"])
    assert len(days) == len(SCHEMES) * len(M.MODEL_NAMES) * len(QUICK.seeds)
    assert days["auc_1_day_before"].between(0, 1).all()
    by_type = pd.read_csv(paths["auc_by_type"])
    assert set(by_type["level"]) == {"type", "group"}
    assert (by_type.loc[by_type["level"] == "type", "name"].nunique()) == 8
    type_summary = pd.read_csv(paths["auc_by_type_summary"])
    assert (type_summary["n_seeds"] == len(QUICK.seeds)).all()

    decisions = pd.read_csv(paths["decisions_per_1000"])
    wide = decisions.pivot_table(
        index=["scheme", "share", "model", "cost_ratio"], columns="quantity", values="mean"
    )
    assert np.allclose(wide["inspected"], wide["caught"] + wide["false_alarms"])
    assert np.allclose(wide["caught"] + wide["missed"], wide["problems"])

    sig = pd.read_csv(paths["significance"])
    n_cells = (1 + len(QUICK.real_shares)) * len(QUICK.cost_ratios)
    # Two tested splits (main, new_types), two block definitions, three comparisons.
    assert set(sig["scheme"]) == {"main", "new_types"}
    assert set(sig["blocks"]) == {"maintenance type", "maintenance type x fold"}
    assert len(sig) == 2 * 2 * 3 * n_cells
    assert (sig["ci_low"] <= sig["ci_high"]).all()
    assert sig["p_holm"].notna().sum() == 2 * 2 * 3 * (1 + len(QUICK.real_shares))
    by_blocks = sig.groupby("blocks")["n_blocks"].first()
    assert by_blocks["maintenance type"] == meta["maintenance_type"].nunique()
    # On all flights, the bootstrap's estimate is the pooled cost difference, for any blocks.
    for scheme in ("main", "new_types"):
        for blocks in ("maintenance type", "maintenance type x fold"):
            gb_lr = sig[
                (sig["scheme"] == scheme)
                & (sig["blocks"] == blocks)
                & (sig["comparison"] == "gradient boosting minus logistic regression")
            ]
            at_data = gb_lr[gb_lr["share"] == "data"].set_index("cost_ratio")["difference"]
            pooled = curves[curves["scheme"] == scheme].pivot_table(
                index="cost_ratio", columns="model", values="cost_per_flight"
            )
            expected = pooled["gradient boosting"] - pooled["logistic regression"]
            assert np.allclose(at_data.sort_index(), expected.sort_index())

    order = pd.read_csv(paths["index_order"])
    assert order["maintenance_type"].iloc[-1] == "all types"
    assert len(order) == meta["maintenance_type"].nunique() + 1

    drift = pd.read_csv(paths["healthy_score_drift"])
    assert len(drift) == len(SCHEMES) * len(M.MODEL_NAMES) * len(QUICK.seeds)
    assert drift["auc_2_days_vs_1_day"].between(0, 1).all()

    recall = pd.read_csv(paths["recall_by_position"])
    assert set(recall["position"]) == {0, 1, 2}
    assert set(recall["share"].astype(str)) >= {"data"}
    assert recall["recall_mean"].between(0, 1).all()

    sens = pd.read_csv(paths["real_share_sensitivity"])
    real = pd.read_csv(paths["real_share_costs"])
    real = real[real["scheme"] == "main"]
    keys = ["model", "seed", "share", "cost_ratio"]
    for frame in (sens, real):
        frame["seed"] = frame["seed"].astype(int)
        frame["share"] = frame["share"].astype(float).round(12)
        frame["cost_ratio"] = frame["cost_ratio"].astype(float).round(12)
    merged = sens.merge(real, on=keys)
    assert len(merged) == len(sens) > 0
    # With every healthy flight, the sensitivity table repeats the committed costs.
    assert np.allclose(merged["cost_all"], merged["cost_per_flight"])

    intervals = pd.read_csv(paths["repair_intervals"])
    assert len(intervals) == len(QUICK.real_shares)

    top = pd.read_csv(paths["top_features"])
    assert set(top["model"]) == set(M.MODEL_NAMES)
    assert (top.groupby("model").size() == 3).all()

    # Checks of what the models detect (D41, D42, D46). No oil columns in the toy data.
    assert "oil_step_by_type" not in paths
    assert "oil_by_position" not in paths and "oil_change_tests" not in paths
    buildup = pd.read_csv(paths["buildup_check"])
    assert set(buildup["scheme"]) == set(SCHEMES)
    assert set(buildup["model"]) == set(M.MODEL_NAMES)
    lr_low = pd.read_csv(paths["low_score_likelihood_ratio"])
    assert (lr_low["likelihood_ratio"] >= 0).all()

    # Severity weight 1 repeats the main costs at the assumed shares (D45).
    severity = pd.read_csv(paths["severity_costs"])
    assert set(severity["scheme"]) == {"main", "new_types"}
    k1 = severity[(severity["severity_weight"] == 1) & (severity["share"] != "data")].copy()
    real_all = pd.read_csv(paths["real_share_costs"])
    for frame in (k1, real_all):
        frame["share"] = frame["share"].astype(float).round(12)
        frame["cost_ratio"] = frame["cost_ratio"].astype(float).round(9)
    both = k1.merge(real_all, on=["scheme", "model", "seed", "share", "cost_ratio"])
    assert len(both) == len(k1) > 0
    assert np.allclose(both["cost_per_flight_x"], both["cost_per_flight_y"])
    assert (pd.read_csv(paths["severity_summary"])["cost_per_flight_mean"].notna()).all()

    info = json.loads(paths["run_info"].read_text())
    assert info["n_flights"] == n
    assert info["config"]["real_shares"] == list(QUICK.real_shares)
    assert info["config"]["feature_set"] == "all"
    assert info["folds_fingerprint"] == json.loads(paths["folds"].read_text())["fingerprint"]


def test_run_info_records_the_git_state_from_the_start_of_the_run(tmp_path, monkeypatch):
    events = []
    real_nested_cv = E.run_nested_cv

    def fake_git():
        events.append("git")
        return {"commit": f"read {events.count('git')}", "uncommitted_changes": False}

    def recording_nested_cv(*args, **kwargs):
        events.append("models")
        return real_nested_cv(*args, **kwargs)

    monkeypatch.setattr(E, "_git_commit", fake_git)
    monkeypatch.setattr(E, "run_nested_cv", recording_nested_cv)
    features, meta = synthetic()
    paths = E.run_experiment(features, meta, tmp_path / "results", QUICK)
    info = json.loads(paths["run_info"].read_text())
    assert events == ["git", "models"]
    assert info["git"] == {"commit": "read 1", "uncommitted_changes": False}


def test_real_share_thresholds_use_each_plans_training_share():
    features, meta = synthetic()
    # Unbalance the labels so that training shares differ from fold to fold.
    meta = meta.copy()
    meta.loc[meta.index % 7 == 0, "label"] = 1
    X, y = features.to_numpy(), meta["label"].to_numpy()
    config = E.RunConfig(schemes=("random",), seeds=(1,), quick=True, n_jobs=1)
    raw = E.run_nested_cv(X, y, meta, list(features.columns), config)
    fold_costs = raw["real_share_fold_costs"]
    plans = E.plan_folds(meta, "random", seed=1)
    for plan in plans:
        pi_train = y[plan.train_idx].mean()
        part = fold_costs[fold_costs["fold"] == plan.fold]
        assert len(part) == len(M.MODEL_NAMES) * len(config.real_shares) * len(config.cost_ratios)
        expected = part["cost_ratio"] * [prevalence_weight(pi_train, s) for s in part["share"]]
        assert np.allclose(part["effective_ratio"], expected)
        # Test counts come from the test fold only.
        assert (part["n_pos"] == y[plan.test_idx].sum()).all()
        assert (part["n_pos"] + part["n_neg"] == len(plan.test_idx)).all()

    # The thresholds are chosen on the saved out-of-fold predictions of training flights.
    oof = raw["oof_predictions"]
    fids = meta["flight_id"].to_numpy()
    for plan in plans:
        for name in M.MODEL_NAMES:
            part = oof[(oof["fold"] == plan.fold) & (oof["model"] == name)]
            assert sorted(part["flight_id"]) == sorted(fids[plan.train_idx])
            share, ratio = config.real_shares[0], config.cost_ratios[0]
            chosen = real_share_thresholds(
                part["label"].to_numpy(), part["p"].to_numpy(dtype=float), [ratio], [share]
            )[(share, ratio)][1]
            row = fold_costs[
                (fold_costs["fold"] == plan.fold)
                & (fold_costs["model"] == name)
                & np.isclose(fold_costs["share"], share)
                & np.isclose(fold_costs["cost_ratio"], ratio)
            ]
            # p is stored as float32, so allow for the rounding of the midpoints.
            assert row["threshold"].iloc[0] == pytest.approx(chosen, abs=1e-6)


def test_run_experiment_writes_real_share_outputs(tmp_path):
    features, meta = synthetic()
    n_pos = int(meta["label"].sum())
    n_neg = len(meta) - n_pos
    results = tmp_path / "results"
    paths = E.run_experiment(features, meta, results, QUICK, oof_path=tmp_path / "oof.parquet")

    costs = pd.read_csv(paths["real_share_costs"])
    assert list(costs.columns) == E.REAL_SHARE_COLUMNS
    assert np.allclose(sorted(set(costs["share"])), sorted(QUICK.real_shares))
    models = costs[costs["model"].isin(M.MODEL_NAMES)]
    assert (models["n_pos"] == n_pos).all() and (models["n_neg"] == n_neg).all()
    n_cells = len(SCHEMES) * len(QUICK.seeds) * len(QUICK.real_shares) * len(QUICK.cost_ratios)
    assert len(models) == n_cells * len(M.MODEL_NAMES)
    expected = (
        models["cost_ratio"] * models["share"] * models["missed"] / n_pos
        + (1 - models["share"]) * models["false_alarms"] / n_neg
    )
    assert np.allclose(models["cost_per_flight"], expected)
    always = costs[costs["model"] == ALWAYS_INSPECT]
    assert np.allclose(always["cost_per_flight"], 1 - always["share"])
    never = costs[costs["model"] == NEVER_INSPECT]
    assert np.allclose(never["cost_per_flight"], never["cost_ratio"] * never["share"])

    # The pooled counts equal the sums of the fold counts.
    folds = pd.read_csv(paths["real_share_fold_costs"])
    keys = ["scheme", "share", "model", "seed", "cost_ratio"]
    summed = folds.groupby(keys)["missed"].sum()
    assert np.array_equal(summed.loc[models.set_index(keys).index], models["missed"])

    summary = pd.read_csv(paths["real_share_summary"])
    diff = summary[summary["model"] == E.DIFF_MODEL]
    assert set(diff["quantity"]) == {"cost_per_flight"}
    assert len(diff) == len(SCHEMES) * len(QUICK.real_shares) * len(EXACT_RATIOS)
    assert set(summary["quantity"]) == {"cost_per_flight", "miss_rate", "false_alarm_rate"}

    be = pd.read_csv(paths["real_share_break_even"])
    assert list(be.columns) == ["scheme", "share", "seed", "status", "break_even", "n_crossings"]
    assert (be["seed"].astype(str) == "mean curve").sum() == len(SCHEMES) * len(QUICK.real_shares)
    for share in QUICK.real_shares:
        plotted = share in PLOTTED_SHARES
        assert (results / f"cost_curves_main_share_{share_label(share)}.png").exists() == plotted

    oof = pd.read_parquet(paths["oof_predictions"])
    assert list(oof.columns) == ["scheme", "seed", "fold", "model", "flight_id", "label", "p"]
    assert oof["p"].dtype == np.float32
    for _, part in oof.groupby(["scheme", "seed", "fold", "model"]):
        assert part["flight_id"].is_unique
    # Every training flight of every outer fold has one prediction: 4 of 5 parts.
    per_pool = oof.groupby(["scheme", "seed", "model"]).size()
    assert (per_pool == 4 * len(meta)).all()


def test_no_real_shares_skips_the_real_share_outputs(tmp_path):
    features, meta = synthetic()
    config = E.RunConfig(
        schemes=("main",), seeds=(0,), quick=True, n_jobs=1, real_shares=(), top_k=2
    )
    paths = E.run_experiment(features, meta, tmp_path, config)
    assert "real_share_costs" not in paths
    assert not (tmp_path / "real_share_costs.csv").exists()
    assert (tmp_path / "summary.csv").exists()
