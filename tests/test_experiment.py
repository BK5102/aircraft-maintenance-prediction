import json

import numpy as np
import pandas as pd
import pytest

from aircraft_maintenance import experiment as E
from aircraft_maintenance import models as M
from aircraft_maintenance.scoring import ALWAYS_INSPECT, NEVER_INSPECT
from aircraft_maintenance.splits import SCHEMES, SplitIntegrityError

QUICK = E.RunConfig(seeds=(0,), quick=True, n_jobs=1, permutation_repeats=1, top_k=3)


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

    top = pd.read_csv(paths["top_features"])
    assert set(top["model"]) == set(M.MODEL_NAMES)
    assert (top.groupby("model").size() == 3).all()

    info = json.loads(paths["run_info"].read_text())
    assert info["n_flights"] == n
    assert info["folds_fingerprint"] == json.loads(paths["folds"].read_text())["fingerprint"]
