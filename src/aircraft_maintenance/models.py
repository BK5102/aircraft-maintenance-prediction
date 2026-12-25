"""The two models compared in this project, and their tuning grids (D3, D13).

Both models take the same per-flight feature table (features.py) and return the
probability that a flight is before maintenance (label 1).

- Logistic regression: median imputation, standard scaling, then L2-penalised logistic
  regression. Every step is fit on the training rows passed to `fit`.
- Gradient boosting: scikit-learn's HistGradientBoostingClassifier. It accepts missing
  values directly, so it has no imputation step. The number of boosting rounds is chosen
  by early stopping on a validation part that `fit` takes from its own training rows.

The grids are small on purpose. They are searched by inner cross-validation inside the
training folds only (experiment.py).
"""

from __future__ import annotations

from itertools import product

from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

LOGISTIC = "logistic regression"
BOOSTING = "gradient boosting"
MODEL_NAMES = (LOGISTIC, BOOSTING)

# Inverse penalty strength. scikit-learn 1.10 deprecates `C` in favour of `alpha`;
# alpha = 1 / C gives the same model, so the grid is written in the familiar C values.
LOGISTIC_C_GRID = (0.01, 0.1, 1.0, 10.0)
LOGISTIC_MAX_ITER = 10_000

BOOSTING_LEARNING_RATES = (0.05, 0.1)
BOOSTING_MAX_LEAF_NODES = (15, 31)
BOOSTING_L2 = (0.0, 1.0)
# Upper limit on boosting rounds. Early stopping ends training before this in practice.
BOOSTING_MAX_ITER = 1000
BOOSTING_VALIDATION_FRACTION = 0.1
BOOSTING_N_ITER_NO_CHANGE = 20


def logistic_grid() -> list[dict]:
    """The logistic regression settings searched by inner cross-validation."""
    return [{"C": c} for c in LOGISTIC_C_GRID]


def boosting_grid() -> list[dict]:
    """The gradient boosting settings searched by inner cross-validation (8 settings)."""
    return [
        {"learning_rate": lr, "max_leaf_nodes": leaves, "l2_regularization": l2}
        for lr, leaves, l2 in product(BOOSTING_LEARNING_RATES, BOOSTING_MAX_LEAF_NODES, BOOSTING_L2)
    ]


def param_grid(name: str) -> list[dict]:
    """The tuning grid of one model."""
    if name == LOGISTIC:
        return logistic_grid()
    if name == BOOSTING:
        return boosting_grid()
    raise ValueError(f"unknown model '{name}'; expected one of {MODEL_NAMES}")


def make_logistic(C: float = 1.0, max_iter: int = LOGISTIC_MAX_ITER) -> Pipeline:
    """Median imputation, standard scaling and L2 logistic regression.

    class_weight is None: the two classes are close to balanced (5,602 before and 5,844
    after), and the cost ratio is applied through the decision threshold (D8), not
    through the training loss.
    """
    if C <= 0:
        raise ValueError("C must be positive")
    return Pipeline(
        [
            ("impute", SimpleImputer(strategy="median")),
            ("scale", StandardScaler()),
            (
                "model",
                LogisticRegression(
                    alpha=1.0 / C,
                    l1_ratio=0.0,
                    solver="lbfgs",
                    max_iter=max_iter,
                    class_weight=None,
                ),
            ),
        ]
    )


def make_boosting(
    learning_rate: float = 0.1,
    max_leaf_nodes: int = 31,
    l2_regularization: float = 0.0,
    seed: int = 0,
    max_iter: int = BOOSTING_MAX_ITER,
) -> HistGradientBoostingClassifier:
    """Histogram gradient boosting with early stopping.

    Early stopping holds out `BOOSTING_VALIDATION_FRACTION` of the rows given to `fit`
    (a stratified random part chosen with `seed`) and stops when the validation log loss
    has not improved for `BOOSTING_N_ITER_NO_CHANGE` rounds. The held-out rows come from
    the training data only.
    """
    return HistGradientBoostingClassifier(
        learning_rate=learning_rate,
        max_leaf_nodes=max_leaf_nodes,
        l2_regularization=l2_regularization,
        max_iter=max_iter,
        early_stopping=True,
        validation_fraction=BOOSTING_VALIDATION_FRACTION,
        n_iter_no_change=BOOSTING_N_ITER_NO_CHANGE,
        scoring="loss",
        random_state=seed,
    )


def make_model(name: str, params: dict, seed: int = 0, quick: bool = False):
    """Build an unfitted model from its name and one setting of its grid.

    `quick` lowers the iteration limits for smoke tests; it is never used for results.
    """
    if name == LOGISTIC:
        return make_logistic(C=params["C"], max_iter=1000 if quick else LOGISTIC_MAX_ITER)
    if name == BOOSTING:
        return make_boosting(
            learning_rate=params["learning_rate"],
            max_leaf_nodes=params["max_leaf_nodes"],
            l2_regularization=params["l2_regularization"],
            seed=seed,
            max_iter=50 if quick else BOOSTING_MAX_ITER,
        )
    raise ValueError(f"unknown model '{name}'; expected one of {MODEL_NAMES}")


def n_boosting_rounds(model) -> int | None:
    """Number of boosting rounds a fitted gradient boosting model kept, else None."""
    if isinstance(model, HistGradientBoostingClassifier):
        return int(model.n_iter_)
    return None
