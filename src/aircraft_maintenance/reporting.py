"""Tables that put the results in terms a maintenance manager uses (D27, D28).

- `repair_interval_table`: what an assumed share of problem flights means in flight hours
  between unscheduled repairs, using only this dataset's own counts.
- `decisions_per_1000`: for each decision rule, how many of 1,000 flights are inspected,
  how many problems are caught or missed, and how many inspections are false alarms.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd

DECISION_QUANTITIES = ("problems", "inspected", "caught", "missed", "false_alarms", "cost")


def repair_interval_table(meta: pd.DataFrame, shares: Iterable[float]) -> pd.DataFrame:
    """Flights and flight hours between unscheduled repairs at each assumed share (D27).

    The share of problem flights is (flights in the 2 days before a repair) divided by
    (all flights). So the number of flights between two repairs is b / share, where b is
    the average number of flights in the 2 days before a repair. b is counted from the
    data: `number_flights_before` is 0 on the last flight before a repair, so the number
    of flights with value 0 is the number of repairs seen. Flight hours between repairs are
    b / share times the mean flight length.

    `meta` has label, number_flights_before and flight_length_s. The data stores at most
    5 flights before each repair, so b is a lower bound.
    """
    before = meta[meta["label"] == 1]
    repairs_seen = int((before["number_flights_before"] == 0).sum())
    if repairs_seen == 0:
        raise ValueError("no flight has number_flights_before == 0")
    per_repair = len(before) / repairs_seen
    mean_hours = float(meta["flight_length_s"].mean()) / 3600.0
    rows = []
    for share in shares:
        share = float(share)
        if not 0 < share < 1:
            raise ValueError("every share must be between 0 and 1")
        rows.append(
            {
                "share": share,
                "flights_between_repairs": per_repair / share,
                "flight_hours_between_repairs": per_repair * mean_hours / share,
                "before_flights": len(before),
                "repairs_seen": repairs_seen,
                "flights_before_per_repair": per_repair,
                "mean_flight_hours": mean_hours,
            }
        )
    return pd.DataFrame(rows)


def _per_1000(problems, missed, false_alarms, ratio) -> dict:
    caught = problems - missed
    return {
        "problems": problems,
        "inspected": caught + false_alarms,
        "caught": caught,
        "missed": missed,
        "false_alarms": false_alarms,
        "cost": ratio * missed + false_alarms,
    }


def decisions_per_1000(
    curves: pd.DataFrame,
    real_costs: pd.DataFrame | None,
    n_pos: int,
    n_neg: int,
    ratios: Iterable[float],
) -> pd.DataFrame:
    """Decisions of every rule per 1,000 flights, mean and range across seeds (D28).

    At the data's own share (from `curves`, the pooled cost curves) the counts are scaled
    to 1,000 flights. At an assumed share pi (from `real_costs`), 1,000 x pi flights are
    problem flights; missed = problems x miss rate and false alarms = 1,000 x (1 - pi) x
    false alarm rate. Inspected = caught + false alarms, and cost = R x missed + false
    alarms, in units of one false alarm. Only the cost ratios in `ratios` are kept.
    """
    keep = np.array(sorted(float(r) for r in ratios))
    n = n_pos + n_neg
    rows = []
    c = curves[np.isclose(curves["cost_ratio"].to_numpy()[:, None], keep).any(axis=1)]
    for row in c.itertuples(index=False):
        rows.append(
            {
                "scheme": row.scheme,
                "share": n_pos / n,
                "share_source": "data",
                "model": row.model,
                "seed": row.seed,
                "cost_ratio": row.cost_ratio,
                **_per_1000(
                    1000 * n_pos / n,
                    1000 * row.missed / n,
                    1000 * row.false_alarms / n,
                    row.cost_ratio,
                ),
            }
        )
    if real_costs is not None:
        r = real_costs[np.isclose(real_costs["cost_ratio"].to_numpy()[:, None], keep).any(axis=1)]
        for row in r.itertuples(index=False):
            problems = 1000 * row.share
            rows.append(
                {
                    "scheme": row.scheme,
                    "share": row.share,
                    "share_source": "assumed",
                    "model": row.model,
                    "seed": row.seed,
                    "cost_ratio": row.cost_ratio,
                    **_per_1000(
                        problems,
                        problems * row.miss_rate,
                        1000 * (1 - row.share) * row.false_alarm_rate,
                        row.cost_ratio,
                    ),
                }
            )
    long = pd.DataFrame(rows).melt(
        id_vars=["scheme", "share", "share_source", "model", "seed", "cost_ratio"],
        value_vars=list(DECISION_QUANTITIES),
        var_name="quantity",
    )
    keys = ["scheme", "share", "share_source", "model", "cost_ratio", "quantity"]
    out = (
        long.groupby(keys, sort=False)["value"]
        .agg(mean="mean", min="min", max="max", n_seeds="count")
        .reset_index()
    )
    order = ["scheme", "share", "cost_ratio", "model", "quantity"]
    return out.sort_values(order, ignore_index=True)
