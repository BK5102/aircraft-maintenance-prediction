import numpy as np
import pandas as pd
import pytest

from aircraft_maintenance import models as M
from aircraft_maintenance.significance import (
    bootstrap_cost_differences,
    holm,
    significance_table,
)


def test_holm_adjusts_in_input_order_and_keeps_nan():
    out = holm([0.01, 0.04, np.nan, 0.03])
    assert np.allclose(out[[0, 1, 3]], [0.03, 0.06, 0.06])
    assert np.isnan(out[2])


def perfect_and_inspect_all(n_types=4, per_cell=6):
    """Gradient boosting scores exactly the problem flights; logistic regression scores 1."""
    meta_rows, pred_rows = [], []
    fid = 0
    for t in range(n_types):
        for fold in range(5):
            for i in range(per_cell):
                label = i % 2
                meta_rows.append(
                    {
                        "flight_id": fid,
                        "label": label,
                        "maintenance_type": f"t{t}",
                        "original_fold": fold,
                    }
                )
                for model, p in ((M.BOOSTING, float(label)), (M.LOGISTIC, 1.0)):
                    pred_rows.append(
                        {
                            "scheme": "main",
                            "model": model,
                            "seed": 0,
                            "fold": fold,
                            "flight_id": fid,
                            "label": label,
                            "p": p,
                        }
                    )
                fid += 1
    ratios = [5.0, 50.0]
    folds = [
        {"scheme": "main", "model": m, "seed": 0, "fold": f, "cost_ratio": r, "threshold": 0.5}
        for m in M.MODEL_NAMES
        for f in range(5)
        for r in ratios
    ]
    real = [
        {
            "scheme": "main",
            "model": m,
            "seed": 0,
            "fold": f,
            "share": 0.1,
            "cost_ratio": r,
            "threshold": 0.5,
        }
        for m in M.MODEL_NAMES
        for f in range(5)
        for r in ratios
    ]
    return (
        pd.DataFrame(meta_rows),
        pd.DataFrame(pred_rows),
        pd.DataFrame(folds),
        pd.DataFrame(real),
        ratios,
    )


def test_bootstrap_finds_a_clear_difference_and_its_exact_size():
    meta, pred, folds, real, ratios = perfect_and_inspect_all()
    out = bootstrap_cost_differences(pred, folds, real, meta, ratios, [0.1], n_boot=300)
    gb_lr = out[out["comparison"] == f"{M.BOOSTING} minus {M.LOGISTIC}"]
    # Gradient boosting costs 0; inspecting everything costs the healthy share.
    data = gb_lr[gb_lr["share"] == "data"]
    assert np.allclose(data["difference"], -0.5)
    share = gb_lr[gb_lr["share"] == 0.1]
    assert np.allclose(share["difference"], -0.9)
    assert (gb_lr["ci_high"] < 0).all()
    assert np.allclose(gb_lr["p_value"], 1 / 300)
    assert gb_lr["p_holm"].notna().sum() == 2  # only R = 50, at the data share and 10%
    assert out["n_blocks"].iloc[0] == 4  # default blocks: whole maintenance types
    finer = bootstrap_cost_differences(
        pred, folds, real, meta, ratios, [0.1], n_boot=50, blocks="maintenance type x fold"
    )
    assert finer["n_blocks"].iloc[0] == 20
    assert np.allclose(finer["difference"], out["difference"])


def test_bootstrap_refuses_missing_thresholds():
    meta, pred, folds, real, ratios = perfect_and_inspect_all()
    folds = folds[~((folds["fold"] == 2) & (folds["model"] == M.LOGISTIC))]
    with pytest.raises(ValueError):
        bootstrap_cost_differences(pred, folds, real, meta, ratios, [0.1], n_boot=10)


def test_significance_table_covers_each_scheme_and_block_definition():
    meta, pred, folds, real, ratios = perfect_and_inspect_all()
    pred2 = pred.assign(scheme="new_types")
    folds2 = folds.assign(scheme="new_types")
    real2 = real.assign(scheme="new_types")
    out = significance_table(
        pd.concat([pred, pred2]), pd.concat([folds, folds2]), pd.concat([real, real2]),
        meta, ratios, [0.1], schemes=["main", "new_types"], n_boot=50,
    )  # fmt: skip
    assert out.groupby(["scheme", "blocks"]).size().nunique() == 1
    assert len(out.groupby(["scheme", "blocks"])) == 4
    # Holm is applied within each scheme, block definition and comparison: 2 shares tested.
    counts = out.dropna(subset=["p_holm"]).groupby(["scheme", "blocks", "comparison"]).size()
    assert (counts == 2).all()


def test_compare_feature_sets_adds_a_holm_step_across_sets():
    from aircraft_maintenance.significance import compare_feature_sets

    def table(p):
        return pd.DataFrame(
            {
                "scheme": ["main", "main"],
                "blocks": ["maintenance type", "maintenance type x fold"],
                "comparison": ["gradient boosting minus logistic regression"] * 2,
                "share": ["data", "data"],
                "cost_ratio": [50.0, 50.0],
                "difference": [-0.01, -0.01],
                "p_value": [p, p],
                "p_holm": [p, p],
            }
        )

    out = compare_feature_sets({"all": table(0.01), "no_oil": table(0.04)})
    assert list(out["feature_set"]) == ["all", "no_oil"]
    assert np.allclose(out["p_holm_all_sets"], [0.02, 0.04])
