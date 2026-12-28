"""The `amp` command line.

amp features   build the processed caches and the per-flight feature tables
amp run        run the nested cross-validation experiment and write results/
               (--feature-set no_oil or steady_no_oil writes results/feature_sets/NAME)
amp report     print the main numbers from results/summary.csv
amp compare    compare the feature sets and write results/feature_set_*.csv
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from aircraft_maintenance.data import PROCESSED_DIR, RAW_DIR, REPO_ROOT, cache_processed
from aircraft_maintenance.data import load_metadata as _load_metadata
from aircraft_maintenance.features import (
    FEATURE_SET_ALL,
    FEATURE_SET_STEADY,
    FEATURE_SETS,
    build_feature_table,
    load_feature_set,
)
from aircraft_maintenance.scoring import EXACT_RATIOS
from aircraft_maintenance.splits import SCHEMES

RESULTS_DIR = REPO_ROOT / "results"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"
QUICK_DIR = ARTIFACTS_DIR / "quick"


def _add_data_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--root", type=Path, default=RAW_DIR, help="folder with flight_header.csv")
    p.add_argument(
        "--processed-dir", type=Path, default=PROCESSED_DIR, help="folder for the caches"
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="amp", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("features", help="build the caches and the per-flight feature table")
    _add_data_args(p)
    p.add_argument("--rebuild", action="store_true", help="rebuild the feature tables")

    p = sub.add_parser("run", help="run the experiment")
    _add_data_args(p)
    p.add_argument("--seeds", type=int, nargs="+", default=None, help="seeds (default 0 1 2 3 4)")
    p.add_argument(
        "--schemes", nargs="+", choices=SCHEMES, default=list(SCHEMES), help="split schemes"
    )
    p.add_argument(
        "--quick",
        action="store_true",
        help="smoke run: seed 0, reduced grids and iteration limits; writes to artifacts/quick",
    )
    p.add_argument("--results-dir", type=Path, default=None, help="output folder")
    p.add_argument(
        "--predictions", type=Path, default=None, help="Parquet file for test predictions"
    )
    p.add_argument(
        "--oof-predictions",
        type=Path,
        default=None,
        help="Parquet file for the chosen settings' inner out-of-fold predictions",
    )
    p.add_argument(
        "--feature-set",
        choices=FEATURE_SETS,
        default=FEATURE_SET_ALL,
        help="feature set (D43); a set other than 'all' writes to results/feature_sets/NAME",
    )
    p.add_argument("--n-jobs", type=int, default=-1, help="parallel jobs (-1 = all cores)")
    p.add_argument("--force-folds", action="store_true", help="replace a folds.json that differs")

    p = sub.add_parser("report", help="print the main numbers from summary.csv")
    p.add_argument("--results-dir", type=Path, default=RESULTS_DIR)

    p = sub.add_parser(
        "compare", help="compare the feature sets' runs and write results/feature_set_*.csv"
    )
    p.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    return parser


def feature_set_dirs(results_dir: Path) -> dict[str, Path]:
    """Results folder of each feature set: results/ for 'all', results/feature_sets/NAME else."""
    return {
        name: results_dir if name == FEATURE_SET_ALL else results_dir / "feature_sets" / name
        for name in FEATURE_SETS
    }


def feature_set_metrics(dirs: dict[str, Path]) -> pd.DataFrame:
    """ROC AUC (mean, min, max over seeds) and the build-up check of each feature set."""
    rows = []
    for name, folder in dirs.items():
        metrics = pd.read_csv(folder / "metrics.csv")
        auc = metrics.groupby(["scheme", "model"])["roc_auc"].agg(["mean", "min", "max"])
        auc.columns = [f"roc_auc_{c}" for c in auc.columns]
        auc = auc.reset_index()
        buildup = pd.read_csv(folder / "buildup_check.csv")[
            ["scheme", "model", "auc", "ci_low", "ci_high"]
        ].rename(
            columns={"auc": "buildup_auc", "ci_low": "buildup_ci_low", "ci_high": "buildup_ci_high"}
        )
        part = auc.merge(buildup, on=["scheme", "model"], how="left")
        part.insert(0, "feature_set", name)
        rows.append(part)
    return pd.concat(rows, ignore_index=True)


def cmd_compare(args: argparse.Namespace) -> int:
    from aircraft_maintenance.significance import compare_feature_sets

    dirs = feature_set_dirs(Path(args.results_dir))
    missing = [
        str(d / "significance.csv") for d in dirs.values() if not (d / "significance.csv").exists()
    ]
    if missing:
        print("missing: " + ", ".join(missing) + "; run each feature set first", file=sys.stderr)
        return 1
    table = compare_feature_sets({n: pd.read_csv(d / "significance.csv") for n, d in dirs.items()})
    metrics = feature_set_metrics(dirs)
    out = Path(args.results_dir)
    table.to_csv(
        out / "feature_set_significance.csv", index=False, float_format="%.10g", lineterminator="\n"
    )
    metrics.to_csv(
        out / "feature_set_metrics.csv", index=False, float_format="%.10g", lineterminator="\n"
    )
    print(metrics.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    print()
    cols = [
        "feature_set",
        "scheme",
        "share",
        "difference",
        "ci_low",
        "ci_high",
        "p_holm",
        "p_holm_all_sets",
    ]
    print(table[cols].to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    return 0


def cmd_features(args: argparse.Namespace) -> int:
    cache_processed(args.root, processed_dir=args.processed_dir)
    table = build_feature_table(
        args.root, processed_dir=args.processed_dir, use_cache=not args.rebuild
    )
    print(f"feature table: {table.shape[0]} flights, {table.shape[1]} columns")
    steady = load_feature_set(
        FEATURE_SET_STEADY, args.root, processed_dir=args.processed_dir, use_cache=not args.rebuild
    )
    n_none = int((steady["steady__seconds"] == 0).sum())
    print(
        f"steady-cruise table: {steady.shape[0]} flights, {steady.shape[1]} columns, "
        f"{n_none} flights with no steady second"
    )
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from aircraft_maintenance.experiment import RunConfig, run_experiment

    seeds = tuple(args.seeds) if args.seeds else ((0,) if args.quick else (0, 1, 2, 3, 4))
    config = RunConfig(
        schemes=tuple(args.schemes),
        seeds=seeds,
        quick=args.quick,
        n_jobs=args.n_jobs,
        permutation_repeats=2 if args.quick else 5,
        feature_set=args.feature_set,
    )
    results_default, artifacts = RESULTS_DIR, ARTIFACTS_DIR
    if args.feature_set != FEATURE_SET_ALL:
        results_default = RESULTS_DIR / "feature_sets" / args.feature_set
        artifacts = ARTIFACTS_DIR / "feature_sets" / args.feature_set
    results_dir = args.results_dir or (QUICK_DIR if args.quick else results_default)
    predictions = args.predictions or (
        results_dir / "predictions.parquet" if args.quick else artifacts / "predictions.parquet"
    )
    oof = args.oof_predictions or (
        results_dir / "oof_predictions.parquet"
        if args.quick
        else artifacts / "oof_predictions.parquet"
    )
    meta = _load_metadata(args.root)
    features = load_feature_set(args.feature_set, args.root, processed_dir=args.processed_dir)
    paths = run_experiment(
        features,
        meta,
        results_dir,
        config=config,
        predictions_path=predictions,
        force_folds=args.force_folds,
        oof_path=oof,
    )
    for key, path in paths.items():
        print(f"{key}: {path}")
    return 0


def format_report(summary: pd.DataFrame) -> str:
    """Plain-text table of the main numbers in summary.csv."""
    lines = []
    cost = summary[summary["quantity"] == "cost_per_flight"]
    for scheme in [s for s in SCHEMES if s in set(summary["scheme"])]:
        lines.append(f"Scheme: {scheme}. Cost per flight, mean (std) [min, max] over seeds")
        part = cost[cost["scheme"] == scheme]
        header = f"  {'model':<46}" + "".join(f"{f'R={r:g}':>24}" for r in EXACT_RATIOS)
        lines.append(header)
        for model, rows in part.groupby("model", sort=False):
            cells = []
            for r in EXACT_RATIOS:
                row = rows[(rows["cost_ratio"] - r).abs() < 1e-9]
                if row.empty:
                    cells.append(f"{'':>24}")
                    continue
                row = row.iloc[0]
                text = f"{row['mean']:.4f} ({row['std']:.4f})"
                if pd.notna(row.get("n_seeds_gb_better")):
                    text += f" {int(row['n_seeds_gb_better'])}/{int(row['n_seeds'])}s"
                cells.append(f"{text:>24}")
            lines.append(f"  {model:<46}" + "".join(cells))
        auc = summary[(summary["scheme"] == scheme) & (summary["quantity"] == "roc_auc")]
        for _, row in auc.iterrows():
            lines.append(
                f"  ROC AUC {row['model']}: {row['mean']:.4f} (std {row['std']:.4f}, "
                f"range {row['min']:.4f} to {row['max']:.4f})"
            )
        lines.append("")
    lines.append(
        "Rows 'gradient boosting minus logistic regression': negative cost means gradient "
        "boosting is cheaper; 'k/ns' = seeds where gradient boosting is better."
    )
    return "\n".join(lines)


def format_break_even(break_even: pd.DataFrame) -> str:
    """Plain-text table of break_even.csv (D15)."""
    lines = [
        "Break-even cost ratio: the R at which gradient boosting first costs less than "
        "logistic regression (D15)"
    ]
    for _, row in break_even.iterrows():
        value = "none" if pd.isna(row["break_even"]) else f"{float(row['break_even']):.2f}"
        lines.append(
            f"  {row['scheme']:<10} seed {str(row['seed']):<11} {row['status']:<28} "
            f"break-even {value:<8} changes of the cheaper model: {int(row['n_crossings'])}"
        )
    return "\n".join(lines)


def format_real_share(summary: pd.DataFrame, scheme: str = "main") -> str:
    """Plain-text table of real_share_summary.csv for one scheme (D16, D22)."""
    part = summary[(summary["scheme"] == scheme) & (summary["quantity"] == "cost_per_flight")]
    lines = [
        f"Assumed real share of problem flights, scheme {scheme}. Cost per flight, "
        "mean (std) over seeds"
    ]
    for share in sorted(set(part["share"])):
        lines.append(f"  Share {100 * float(share):g}%")
        lines.append(f"    {'model':<46}" + "".join(f"{f'R={r:g}':>24}" for r in EXACT_RATIOS))
        rows_share = part[(part["share"] - share).abs() < 1e-12]
        for model, rows in rows_share.groupby("model", sort=False):
            cells = []
            for r in EXACT_RATIOS:
                row = rows[(rows["cost_ratio"] - r).abs() < 1e-9]
                if row.empty:
                    cells.append(f"{'':>24}")
                    continue
                row = row.iloc[0]
                text = f"{row['mean']:.4f} ({row['std']:.4f})"
                if pd.notna(row.get("n_seeds_gb_better")):
                    text += f" {int(row['n_seeds_gb_better'])}/{int(row['n_seeds'])}s"
                cells.append(f"{text:>24}")
            lines.append(f"    {model:<46}" + "".join(cells))
    return "\n".join(lines)


def format_real_share_break_even(break_even: pd.DataFrame) -> str:
    """Plain-text table of real_share_break_even.csv (D15, D22)."""
    lines = ["Break-even cost ratio at each assumed real share of problem flights"]
    for _, row in break_even.iterrows():
        value = "none" if pd.isna(row["break_even"]) else f"{float(row['break_even']):.2f}"
        lines.append(
            f"  {row['scheme']:<10} share {100 * float(row['share']):>4g}% "
            f"seed {str(row['seed']):<11} {row['status']:<28} break-even {value:<8} "
            f"changes of the cheaper model: {int(row['n_crossings'])}"
        )
    return "\n".join(lines)


def format_significance(sig: pd.DataFrame, ratio: float = 50.0) -> str:
    """Plain-text table of significance.csv at one cost ratio (D29, D34).

    Shows the tested rows: each scheme, with whole maintenance types as blocks.
    """
    part = sig[np.isclose(sig["cost_ratio"].astype(float), ratio)]
    if "blocks" in part.columns:
        part = part[part["blocks"] == "maintenance type"]
    lines = [
        f"Cost difference per flight at R = {ratio:g}, with a 95% block bootstrap interval "
        "(blocks: whole maintenance types). Negative: the first rule is cheaper. "
        "Holm-adjusted p-value."
    ]
    for (scheme, comparison), rows in part.groupby(["scheme", "comparison"], sort=False):
        lines.append(f"  {scheme} split: {comparison}")
        for _, row in rows.iterrows():
            share = row["share"]
            label = "data" if share == "data" else f"{100 * float(share):g}%"
            lines.append(
                f"    share {label:>5}  {row['difference']:+.4f}  "
                f"({row['ci_low']:+.4f} to {row['ci_high']:+.4f})  p_holm {row['p_holm']:.4f}"
            )
    return "\n".join(lines)


def cmd_report(args: argparse.Namespace) -> int:
    path = Path(args.results_dir) / "summary.csv"
    if not path.exists():
        print(f"{path} not found; run `amp run` first", file=sys.stderr)
        return 1
    print(format_report(pd.read_csv(path)))
    be_path = Path(args.results_dir) / "break_even.csv"
    if be_path.exists():
        print()
        print(format_break_even(pd.read_csv(be_path)))
    rs_path = Path(args.results_dir) / "real_share_summary.csv"
    if rs_path.exists():
        print()
        print(format_real_share(pd.read_csv(rs_path)))
    rsb_path = Path(args.results_dir) / "real_share_break_even.csv"
    if rsb_path.exists():
        print()
        print(format_real_share_break_even(pd.read_csv(rsb_path)))
    sig_path = Path(args.results_dir) / "significance.csv"
    if sig_path.exists():
        print()
        print(format_significance(pd.read_csv(sig_path)))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    handlers = {
        "features": cmd_features,
        "run": cmd_run,
        "report": cmd_report,
        "compare": cmd_compare,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
