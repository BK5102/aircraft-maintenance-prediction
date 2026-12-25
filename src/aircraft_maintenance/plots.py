"""Cost curve plot: cost per flight against the cost ratio, one line per model (D5).

The figure is drawn with matplotlib's Agg canvas directly, without pyplot, so it works
on machines with no display and does not change any global matplotlib state.
"""

from __future__ import annotations

from itertools import cycle
from pathlib import Path

import pandas as pd
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import NullFormatter

from aircraft_maintenance.scoring import (
    ALWAYS_INSPECT,
    EXACT_RATIOS,
    NEVER_INSPECT,
    SCANIA_REFERENCE_RATIO,
)

# Models are told apart by line style and marker as well as colour, so the plot can be
# read in greyscale.
_MODEL_STYLES = [
    ("-", "o"),
    ("--", "s"),
    ("-.", "^"),
    (":", "D"),
    ((0, (5, 1, 1, 1, 1, 1)), "v"),
    ((0, (1, 3)), "P"),
]
_NO_MODEL_STYLES = {
    ALWAYS_INSPECT: {"color": "0.45", "linestyle": (0, (8, 3)), "linewidth": 1.5},
    NEVER_INSPECT: {"color": "0.15", "linestyle": (0, (2, 2)), "linewidth": 1.5},
}


def _pick(df: pd.DataFrame, given: str | None, options: tuple[str, ...]) -> str | None:
    if given is not None:
        if given not in df.columns:
            raise ValueError(f"column '{given}' is not in the data")
        return given
    return next((c for c in options if c in df.columns), None)


def plot_cost_curves(
    df: pd.DataFrame,
    path: str | Path,
    y_column: str | None = None,
    low_column: str | None = None,
    high_column: str | None = None,
    title: str | None = None,
    y_max: float | None = None,
) -> Path:
    """Draw cost per flight against cost ratio and save it as a PNG.

    `df` has a `model` column, a `cost_ratio` column and a cost column. It may be the
    joined output of `cost_curve` and `no_model_costs`, or the output of
    `summarise_across_seeds`. Rows named "always inspect" and "never inspect" are drawn
    in grey as the two no-model decisions.

    The cost column defaults to `cost_per_flight_mean`, then `cost_per_flight`. If
    `cost_per_flight_min` and `cost_per_flight_max` exist (or `low_column` and
    `high_column` are given), the range across seeds is shaded for each model.

    "never inspect" usually costs far more than every model, so by default the y axis
    stops at 1.15 times the highest cost of the other lines. Pass `y_max` to change it.
    Returns the path of the saved file.
    """
    for col in ("model", "cost_ratio"):
        if col not in df.columns:
            raise ValueError(f"data has no '{col}' column")
    y_col = _pick(df, y_column, ("cost_per_flight_mean", "cost_per_flight"))
    if y_col is None:
        raise ValueError("data has no cost_per_flight_mean or cost_per_flight column")
    lo_col = _pick(df, low_column, ("cost_per_flight_min",))
    hi_col = _pick(df, high_column, ("cost_per_flight_max",))
    band = lo_col is not None and hi_col is not None

    fig = Figure(figsize=(8, 5), dpi=150)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(1, 1, 1)

    model_names = [m for m in pd.unique(df["model"]) if m not in _NO_MODEL_STYLES]
    styles = cycle(_MODEL_STYLES)
    colours = cycle(f"C{i}" for i in range(10))
    tops = []
    for name in model_names:
        part = df[df["model"] == name].sort_values("cost_ratio")
        linestyle, marker = next(styles)
        colour = next(colours)
        ax.plot(
            part["cost_ratio"],
            part[y_col],
            linestyle=linestyle,
            marker=marker,
            markersize=4,
            linewidth=1.8,
            color=colour,
            label=str(name),
        )
        tops.append(part[y_col].max())
        if band:
            ax.fill_between(
                part["cost_ratio"], part[lo_col], part[hi_col], color=colour, alpha=0.18
            )
            tops.append(part[hi_col].max())
    for name, style in _NO_MODEL_STYLES.items():
        part = df[df["model"] == name].sort_values("cost_ratio")
        if part.empty:
            continue
        ax.plot(part["cost_ratio"], part[y_col], label=name, **style)
        if name == ALWAYS_INSPECT:
            tops.append(part[y_col].max())

    ax.axvline(SCANIA_REFERENCE_RATIO, color="0.3", linestyle=":", linewidth=1.2)
    ax.text(
        SCANIA_REFERENCE_RATIO * 1.03,
        0.98,
        "Scania reference (D5)",
        transform=ax.get_xaxis_transform(),
        va="top",
        ha="left",
        fontsize=8,
        color="0.2",
    )

    ax.set_xscale("log")
    ax.set_xlim(5, 100)
    ax.set_xticks(list(EXACT_RATIOS))
    ax.set_xticklabels([f"{r:g}" for r in EXACT_RATIOS])
    ax.xaxis.set_minor_formatter(NullFormatter())
    if y_max is None and tops:
        y_max = 1.15 * max(tops)
    if y_max is not None and y_max > 0:
        ax.set_ylim(0, y_max)
    ax.set_xlabel("Cost ratio: cost of a missed problem / cost of a false alarm (log scale)")
    ax.set_ylabel("Cost per flight (1 = cost of one false alarm)")
    ax.set_title(title or "Cost per flight on the test split, by cost ratio")
    ax.grid(True, which="major", color="0.88", linewidth=0.8)
    ax.legend(loc="best", fontsize=8, frameon=True)
    fig.tight_layout()

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, format="png")
    return path
