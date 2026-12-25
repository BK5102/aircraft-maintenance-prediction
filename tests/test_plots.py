import numpy as np
import pandas as pd
import pytest

from aircraft_maintenance.plots import plot_cost_curves
from aircraft_maintenance.scoring import (
    cost_curve,
    default_cost_ratios,
    no_model_costs,
    summarise_across_seeds,
    thresholds_for_ratios,
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def curves_for_seeds(seeds=(0, 1, 2)):
    ratios = default_cost_ratios()
    parts = []
    for seed in seeds:
        rng = np.random.default_rng(seed)
        y = rng.integers(0, 2, 400)
        for name, signal in (("logistic regression", 0.3), ("gradient boosting", 0.35)):
            p = np.clip(signal * y + rng.normal(0.3, 0.2, y.size), 0, 1)
            th = thresholds_for_ratios(y[:200], p[:200], ratios)
            parts.append(cost_curve(y[200:], p[200:], th, model=name).assign(seed=seed))
        parts.append(no_model_costs(y[200:], ratios).assign(seed=seed))
    return pd.concat(parts, ignore_index=True)


def test_plot_writes_png_for_one_run(tmp_path):
    df = curves_for_seeds(seeds=(0,))
    out = plot_cost_curves(df, tmp_path / "figs" / "cost.png")
    assert out.exists()
    assert out.read_bytes()[:8] == PNG_SIGNATURE


def test_plot_writes_png_with_seed_band(tmp_path):
    summary = summarise_across_seeds(curves_for_seeds())
    assert "cost_per_flight_min" in summary.columns
    out = plot_cost_curves(summary, tmp_path / "cost_band.png", title="Synthetic data")
    assert out.stat().st_size > 1000


def test_plot_rejects_missing_columns(tmp_path):
    with pytest.raises(ValueError, match="model"):
        plot_cost_curves(pd.DataFrame({"cost_ratio": [5.0]}), tmp_path / "x.png")
