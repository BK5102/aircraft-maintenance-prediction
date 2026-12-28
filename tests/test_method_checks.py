import numpy as np
import pandas as pd
import pytest

from aircraft_maintenance import models as M
from aircraft_maintenance.method_checks import (
    healthy_score_drift,
    index_order_checks,
    real_share_sensitivity,
    recall_by_position,
)


def ordered_meta(n_repairs=40):
    """Two types; each repair's 5 before flights are in index order 4, 3, 2, 1, 0."""
    rows = []
    fid = 0
    for t in ("a", "b"):
        for _ in range(n_repairs):
            for position in (4, 3, 2, 1, 0):
                rows.append(
                    {"flight_id": fid, "label": 1, "maintenance_type": t,
                     "number_flights_before": position, "days_from_maintenance": -1}
                )  # fmt: skip
                fid += 1
            rows.append(
                {"flight_id": fid, "label": 0, "maintenance_type": t,
                 "number_flights_before": -1, "days_from_maintenance": 1}
            )  # fmt: skip
            fid += 1
    return pd.DataFrame(rows)


def test_index_order_checks_detect_a_countdown_and_a_slow_sensor():
    meta = ordered_meta()
    # A sensor that changes slowly with the index, as a seasonal temperature would.
    temp = np.sin(np.arange(len(meta)) / 50.0)
    features = pd.DataFrame({"OAT__mean": temp}, index=pd.Index(meta["flight_id"]))
    out = index_order_checks(meta, features).set_index("maintenance_type")
    assert list(out.index) == ["a", "b", "all types"]
    assert out.loc["a", "countdown_share_index_order"] == pytest.approx(160 / 199)
    assert out.loc["all types", "countdown_share_index_order"] > 0.75
    assert out.loc["all types", "countdown_share_shuffled"] < 0.4
    assert out.loc["all types", "sensor_lag1_index_order"] > 0.95
    assert abs(out.loc["all types", "sensor_lag1_shuffled"]) < 0.3


def test_index_order_checks_without_the_sensor_column():
    meta = ordered_meta(5)
    out = index_order_checks(meta, pd.DataFrame(index=pd.Index(meta["flight_id"])))
    assert out["sensor_lag1_index_order"].isna().all()
    assert out["countdown_share_index_order"].notna().all()


def predictions_by_position(meta):
    """Scores equal to the position / 4, so a 0.5 cutoff inspects positions 2, 3 and 4."""
    rows = []
    for model in M.MODEL_NAMES:
        for r in meta.itertuples(index=False):
            p = r.number_flights_before / 4 if r.label == 1 else 0.0
            if r.label == 0 and r.days_from_maintenance == 2:
                p = 0.9
            rows.append(
                {"scheme": "main", "model": model, "seed": 0, "fold": r.flight_id % 2,
                 "flight_id": r.flight_id, "label": r.label, "p": p}
            )  # fmt: skip
    return pd.DataFrame(rows)


def cutoffs(ratios, shares=None):
    rows = []
    for model in M.MODEL_NAMES:
        for fold in (0, 1):
            for ratio in ratios:
                for share in shares or [None]:
                    row = {"scheme": "main", "model": model, "seed": 0, "fold": fold,
                           "cost_ratio": ratio, "threshold": 0.5}  # fmt: skip
                    if share is not None:
                        row["share"] = share
                    rows.append(row)
    return pd.DataFrame(rows)


def test_recall_by_position_uses_each_fold_cutoff():
    meta = ordered_meta(10)
    pred = predictions_by_position(meta)
    out = recall_by_position(pred, cutoffs([5.0]), cutoffs([5.0], [0.05]), meta, [5.0])
    data = out[out["share"] == "data"].set_index(["model", "position"])["recall_mean"]
    for model in M.MODEL_NAMES:
        assert [data[(model, k)] for k in range(5)] == [0, 0, 1, 1, 1]
    assert set(out["share"]) == {"data", 0.05}
    assert (out["n_flights"] == 20).all()


def test_recall_by_position_refuses_missing_cutoffs():
    meta = ordered_meta(4)
    pred = predictions_by_position(meta)
    fc = cutoffs([5.0])
    fc = fc[~((fc["fold"] == 1) & (fc["model"] == M.BOOSTING))]
    with pytest.raises(ValueError):
        recall_by_position(pred, fc, None, meta, [5.0])


def test_healthy_score_drift_and_real_share_sensitivity():
    meta = ordered_meta(10)
    # Half the healthy flights are 2 days after the repair.
    healthy = meta.index[meta["label"] == 0]
    meta.loc[healthy[::2], "days_from_maintenance"] = 2
    pred = predictions_by_position(meta)

    drift = healthy_score_drift(pred, meta)
    assert len(drift) == len(M.MODEL_NAMES)
    assert np.allclose(drift["auc_2_days_vs_1_day"], 1.0)  # 2-day flights score 0.9, others 0

    sens = real_share_sensitivity(pred, cutoffs([50.0], [0.05]), meta, [50.0])
    row = sens.iloc[0]
    assert row["miss_rate"] == pytest.approx(0.4)  # positions 0 and 1 are missed
    assert row["false_alarm_rate_all"] == pytest.approx(0.5)  # the 2-day half is inspected
    assert row["false_alarm_rate_2_days"] == pytest.approx(1.0)
    assert row["cost_all"] == pytest.approx(50 * 0.05 * 0.4 + 0.95 * 0.5)
    assert row["cost_2_days"] == pytest.approx(50 * 0.05 * 0.4 + 0.95 * 1.0)
