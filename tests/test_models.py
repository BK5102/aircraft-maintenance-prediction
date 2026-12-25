import numpy as np
import pytest
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.pipeline import Pipeline

from aircraft_maintenance import models as M


def _data(n=300, seed=0):
    rng = np.random.default_rng(seed)
    y = rng.integers(0, 2, n)
    X = rng.normal(size=(n, 5)) + y[:, None] * np.array([1.0, 0.5, 0.0, 0.0, 0.0])
    X[rng.random(n) < 0.1, 2] = np.nan
    return X, y


def test_grids():
    assert M.logistic_grid() == [{"C": 0.01}, {"C": 0.1}, {"C": 1.0}, {"C": 10.0}]
    grid = M.boosting_grid()
    assert len(grid) == 8
    assert {g["learning_rate"] for g in grid} == {0.05, 0.1}
    assert {g["max_leaf_nodes"] for g in grid} == {15, 31}
    assert {g["l2_regularization"] for g in grid} == {0.0, 1.0}
    with pytest.raises(ValueError):
        M.param_grid("svm")


def test_logistic_pipeline_fits_with_missing_values():
    X, y = _data()
    model = M.make_model(M.LOGISTIC, {"C": 1.0})
    assert isinstance(model, Pipeline)
    assert [name for name, _ in model.steps] == ["impute", "scale", "model"]
    assert model[-1].class_weight is None
    model.fit(X, y)
    p = model.predict_proba(X)[:, 1]
    assert p.shape == (len(y),) and np.all((p >= 0) & (p <= 1))
    assert np.mean((p >= 0.5) == y) > 0.6
    assert M.n_boosting_rounds(model) is None


def test_logistic_alpha_is_inverse_of_c():
    model = M.make_logistic(C=0.1)
    assert model[-1].alpha == pytest.approx(10.0)
    with pytest.raises(ValueError):
        M.make_logistic(C=0)


def test_boosting_fits_with_missing_values_and_early_stopping():
    X, y = _data()
    params = {"learning_rate": 0.1, "max_leaf_nodes": 15, "l2_regularization": 1.0}
    model = M.make_model(M.BOOSTING, params, seed=3)
    assert isinstance(model, HistGradientBoostingClassifier)
    assert model.early_stopping is True
    assert model.random_state == 3
    model.fit(X, y)
    p = model.predict_proba(X)[:, 1]
    assert p.shape == (len(y),)
    rounds = M.n_boosting_rounds(model)
    assert 1 <= rounds < M.BOOSTING_MAX_ITER


def test_boosting_seed_makes_fit_repeatable():
    X, y = _data()
    params = {"learning_rate": 0.1, "max_leaf_nodes": 15, "l2_regularization": 0.0}
    a = M.make_model(M.BOOSTING, params, seed=1).fit(X, y).predict_proba(X)
    b = M.make_model(M.BOOSTING, params, seed=1).fit(X, y).predict_proba(X)
    np.testing.assert_array_equal(a, b)
