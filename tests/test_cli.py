import pickle
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

from aircraft_maintenance.cli import (
    format_break_even,
    format_real_share,
    format_real_share_break_even,
    format_report,
    main,
)
from aircraft_maintenance.data import SENSORS

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "2days"
HEADER_COLUMNS = (
    "Master Index,before_after,date_diff,flight_length,label,hierarchy,fold,class,"
    "target_class,hclass,number_flights_before"
)


def write_synthetic_2days(root: Path, n_types=8, per_type=30, seconds=20, seed=0) -> Path:
    """Write a 2days folder in the real file layout, large enough for nested CV.

    The six-flight fixture in tests/fixtures is too small for 5 outer and 4 inner folds,
    so this writes 240 synthetic flights with the same header columns and pickle layout.
    Label 1 flights have a slightly higher engine RPM.
    """
    rng = np.random.default_rng(seed)
    root.mkdir(parents=True)
    lines, arrays = [HEADER_COLUMNS], {}
    fid = 1
    rpm = SENSORS.index("E1 RPM")
    for t in range(n_types):
        for i in range(per_type):
            before = i % 2
            date_diff = -1 if before else 1
            fold = i * 5 // per_type
            target = t + 1 if before else 0
            nfb = 0 if before else -1
            lines.append(
                f"{fid},{before},{date_diff},{seconds}.0,type {t},,{fold},{t + 1},{target},0,{nfb}"
            )
            values = rng.normal(100.0, 10.0, size=(seconds, len(SENSORS)))
            values[:, rpm] += 15.0 * before
            arrays[fid] = np.asfortranarray(values.astype(np.float16))
            fid += 1
    (root / "flight_header.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    shutil.copy(FIXTURE / "stats.csv", root / "stats.csv")
    with open(root / "flight_data.pkl", "wb") as f:
        pickle.dump(arrays, f, protocol=3)
    return root


def test_features_command_on_the_fixture(tmp_path, capsys):
    root = tmp_path / "raw" / "2days"
    shutil.copytree(FIXTURE, root)
    processed = tmp_path / "processed"
    assert main(["features", "--root", str(root), "--processed-dir", str(processed)]) == 0
    assert "6 flights" in capsys.readouterr().out
    assert (processed / "features.parquet").exists()


def test_quick_run_and_report_end_to_end(tmp_path, capsys):
    root = write_synthetic_2days(tmp_path / "raw" / "2days")
    processed = tmp_path / "processed"
    results = tmp_path / "results"
    common = ["--root", str(root), "--processed-dir", str(processed)]
    assert main(["features", *common]) == 0
    code = main(
        ["run", *common, "--quick", "--n-jobs", "1", "--results-dir", str(results),
         "--predictions", str(tmp_path / "predictions.parquet")]
    )  # fmt: skip
    assert code == 0
    for name in (
        "folds.json", "metrics.csv", "cost_curves.csv", "summary.csv", "break_even.csv",
        "top_features.csv", "run_info.json", "cost_curves_main.png",
        "cost_curves_random.png", "cost_curves_new_types.png", "real_share_costs.csv",
        "real_share_summary.csv", "real_share_break_even.csv",
        "cost_curves_main_share_1pct.png", "oof_predictions.parquet", "significance.csv",
        "decisions_per_1000.csv", "repair_intervals.csv", "index_order.csv",
        "healthy_score_drift.csv", "recall_by_position.csv", "real_share_sensitivity.csv",
    ):  # fmt: skip
        assert (results / name).exists(), name
    metrics = pd.read_csv(results / "metrics.csv")
    assert (metrics["n"] == 240).all()
    assert len(metrics) == 3 * 2  # three schemes, two models, one seed

    capsys.readouterr()
    assert main(["report", "--results-dir", str(results)]) == 0
    out = capsys.readouterr().out
    assert "Scheme: main" in out and "ROC AUC" in out and "Break-even" in out
    assert "Share 1%" in out and "Share 10%" in out
    assert "at each assumed real share" in out
    assert "block bootstrap" in out and "share  data" in out
    assert "main split:" in out and "new_types split:" in out


def test_report_without_results_fails(tmp_path, capsys):
    assert main(["report", "--results-dir", str(tmp_path)]) == 1
    assert "not found" in capsys.readouterr().err


def test_format_helpers():
    summary = pd.DataFrame(
        {
            "scheme": ["main"] * 2,
            "model": ["logistic regression", "gradient boosting minus logistic regression"],
            "quantity": ["cost_per_flight"] * 2,
            "cost_ratio": [50.0, 50.0],
            "mean": [0.5, -0.01],
            "std": [0.0, 0.002],
            "min": [0.5, -0.012],
            "max": [0.5, -0.008],
            "n_seeds": [5, 5],
            "n_seeds_gb_better": [np.nan, 5],
        }
    )
    text = format_report(summary)
    assert "0.5000 (0.0000)" in text and "5/5s" in text
    be = pd.DataFrame(
        {
            "scheme": ["main"],
            "seed": ["mean curve"],
            "status": ["complex never cheaper"],
            "break_even": [np.nan],
            "n_crossings": [0],
        }
    )
    assert "break-even none" in format_break_even(be)


def test_format_real_share_helpers():
    summary = pd.DataFrame(
        {
            "scheme": ["main", "main", "main"],
            "share": [0.01, 0.01, 0.05],
            "model": [
                "always inspect",
                "gradient boosting minus logistic regression",
                "always inspect",
            ],
            "quantity": ["cost_per_flight"] * 3,
            "cost_ratio": [5.0, 5.0, 5.0],
            "mean": [0.99, -0.002, 0.95],
            "std": [0.0, 0.001, 0.0],
            "min": [0.99, -0.003, 0.95],
            "max": [0.99, -0.001, 0.95],
            "n_seeds": [5, 5, 5],
            "n_seeds_gb_better": [np.nan, 4, np.nan],
        }
    )
    text = format_real_share(summary)
    assert "Share 1%" in text and "Share 5%" in text
    assert "0.9900 (0.0000)" in text and "4/5s" in text
    be = pd.DataFrame(
        {
            "scheme": ["main"],
            "share": [0.05],
            "seed": ["mean curve"],
            "status": ["complex never cheaper"],
            "break_even": [np.nan],
            "n_crossings": [0],
        }
    )
    line = format_real_share_break_even(be)
    assert "share    5%" in line and "break-even none" in line


def test_compare_needs_every_feature_set_run(tmp_path, capsys):
    from aircraft_maintenance.cli import feature_set_dirs, main

    dirs = feature_set_dirs(tmp_path)
    assert dirs["all"] == tmp_path
    assert dirs["no_oil"] == tmp_path / "feature_sets" / "no_oil"
    assert main(["compare", "--results-dir", str(tmp_path)]) == 1
    assert "run each feature set first" in capsys.readouterr().err
