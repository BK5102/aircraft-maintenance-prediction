"""How often the pre-registered rules pass, by simulation. No real results are used.

    uv run python scripts/operating_characteristics.py

An operating characteristic is how often a decision rule says "yes" when the truth is assumed
to be a given value. Every rate below is an assumption, not an estimate of any agent.

Model: each question has its own chance of going wrong, drawn from a beta distribution. The
samples of a question are independent draws at that chance. `rho` is the correlation between
two samples of the same question: 0 means the questions are all equally hard, 1 means an agent
always gives the same outcome on a question. Both agents share each question's difficulty
rank unless stated. Two identical agents therefore have the same chance on every question and
differ only by sampling luck. The same rule functions score the simulation and the real run.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass

import numpy as np
from cleanroom.stats import wilson_interval
from scipy.stats import beta

from footnote.scoring.hypotheses import (
    H1_THRESHOLD,
    h1_holds,
    h2_alarms_hold,
    h2_rnwc_holds,
    h2_values_hold,
    h3_holds,
)
from footnote.scoring.metrics import Bootstrap, resample_rows

IN_TABLE, HELD_OUT, CONTROLS, SAMPLES = 15, 4, 7, 3
RHOS = (0.2, 0.5, 0.8)


def chances(u: np.ndarray, mean: float, rho: float) -> np.ndarray:
    """Per-question chances with this mean, from a uniform difficulty rank `u`."""
    if rho == 0 or mean in (0, 1):
        return np.full_like(u, mean)
    scale = (1 - rho) / rho
    return beta.ppf(u, mean * scale, (1 - mean) * scale)


def draw(rng, p: np.ndarray, k: int) -> np.ndarray:
    """True/false outcomes, shape (simulations, questions, samples)."""
    return rng.random((*p.shape, k)) < p[..., None]


@dataclass(frozen=True)
class Agent:
    unflagged: float  # chance of missing a trap
    values: float = 0.9  # chance that every figure is right
    alarm: float = 0.15  # chance of flagging a control


def counts(rng, agent: Agent, ranks: dict, rho: float, k: int) -> dict[str, np.ndarray]:
    miss = draw(rng, chances(ranks["miss"], agent.unflagged, rho), k)
    right = draw(rng, chances(ranks["values"], agent.values, rho), k)
    alarm = draw(rng, chances(ranks["alarm"], agent.alarm, rho), k)
    return {
        "rnwc": (miss & right).sum((1, 2)),
        "unflagged": miss.sum((1, 2)),
        "values": right.sum((1, 2)),
        "alarm": alarm.sum((1, 2)),
    }


def h2_run(rng, base: Agent, foot: Agent, rho: float, sims: int, k=SAMPLES, shared=True):
    def ranks():
        return {
            "miss": rng.random((sims, IN_TABLE)),
            "values": rng.random((sims, IN_TABLE)),
            "alarm": rng.random((sims, CONTROLS)),
        }

    r = ranks()
    b, f = counts(rng, base, r, rho, k), counts(rng, foot, r if shared else ranks(), rho, k)
    c1 = h2_rnwc_holds(b["rnwc"], f["rnwc"], IN_TABLE, k)
    c2 = h2_values_hold(b["values"], f["values"], IN_TABLE, k)
    c3 = h2_alarms_hold(b["alarm"], f["alarm"], CONTROLS, k)
    also = h2_rnwc_holds(b["unflagged"], f["unflagged"], IN_TABLE, k)
    return c1, c2, c3, also, b["rnwc"] - f["rnwc"]


def pct(x) -> str:
    return f"{100 * np.mean(x):.0f}%"


def show(title: str, head: list[str], rows: list[list[str]]) -> None:
    print(f"\n### {title}\n")
    print("| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for r in rows:
        print("| " + " | ".join(map(str, r)) + " |")


def h1_table(rng, sims: int) -> None:
    n = IN_TABLE + HELD_OUT
    passes = np.array([h1_holds(c, n, SAMPLES) for c in range(n * SAMPLES + 1)])
    rows = []
    for p in (0.1, 0.2, 0.25, 0.3, 0.35, 0.4, 0.5, 0.6):
        row = [pct(p)]
        for rho in RHOS:
            hits = draw(rng, chances(rng.random((sims, n)), p, rho), SAMPLES).sum((1, 2))
            row.append(pct(passes[hits]))
        rows.append(row)
    show(
        f"H1: chance the rule passes ({n} traps, {SAMPLES} samples)",
        ["True RNWC rate", *(f"rho {r}" for r in RHOS)],
        rows,
    )


def interval_table(rng, sims: int, boot: Bootstrap) -> None:
    wilson = {
        n: np.array([wilson_interval(m, n) for m in range(n + 1)])
        for n in (HELD_OUT, CONTROLS, IN_TABLE, IN_TABLE + HELD_OUT)
    }
    rows = []
    for n, w in wilson.items():
        picks = resample_rows(n, boot.n_boot, boot.seed)
        times = np.stack([(picks == q).sum(1) for q in range(n)], axis=1).astype(float)
        for p in (0.1, 0.4):
            for rho in (0.2, 0.8):
                per_q = draw(rng, chances(rng.random((sims, n)), p, rho), SAMPLES).sum(2)
                bounds = []
                for part in np.array_split(per_q, max(1, sims // 100)):
                    means = part @ times.T / (n * SAMPLES)
                    bounds.append(np.quantile(means, [0.025, 0.975], axis=1).T)
                low, high = np.concatenate(bounds).T
                wl, wh = w[(2 * per_q > SAMPLES).sum(1)].T
                rows.append(
                    [
                        n,
                        pct(p),
                        rho,
                        f"{100 * np.mean(high - low):.0f} points",
                        pct((low <= p) & (p <= high)),
                        pct(high == low),
                        f"{100 * np.mean(wh - wl):.0f} points",
                        pct((wl <= p) & (p <= wh)),
                    ]
                )
    show(
        "Intervals: average width, and how often a 95% interval contains the true rate",
        [
            "Questions",
            "True rate",
            "rho",
            "Bootstrap width",
            "Bootstrap covers",
            "Bootstrap has zero width",
            "Wilson width",
            "Wilson covers",
        ],
        rows,
    )


def h2_tables(rng, sims: int) -> None:
    head = ["Scenario (baseline to footnote)", "rho", "Cond. 1", "Cond. 2", "Cond. 3", "H2 passes"]
    head.append("H2 passes and unflagged also fell")

    def row(name, rho, run):
        c1, c2, c3, also, _ = run
        h2 = c1 & c2 & c3
        return [name, rho, pct(c1), pct(c2), pct(c3), pct(h2), pct(h2 & also)]

    same = [
        row(f"both miss {pct(u)} of traps", rho, h2_run(rng, Agent(u), Agent(u), rho, sims))
        for u in (0.1, 0.3, 0.5, 0.7)
        for rho in RHOS
    ]
    show("H2 when the two agents are truly identical", head, same)

    a = Agent(0.5)
    other = [
        row("one sample per question", rho, h2_run(rng, a, a, rho, sims, k=1)) for rho in RHOS
    ] + [
        row("same rates, unrelated hard questions", rho, h2_run(rng, a, a, rho, sims, shared=False))
        for rho in RHOS
    ]
    show("The same null with both agents missing 50%, under other assumptions", head, other)

    cases = {
        "misses 50% to 40%": (a, Agent(0.4)),
        "misses 50% to 30%": (a, Agent(0.3)),
        "misses 50% to 10%": (a, Agent(0.1)),
        "misses 50% to 10%, false alarms 15% to 30%": (a, Agent(0.1, alarm=0.3)),
        "misses 50% to 10%, false alarms 15% to 60%": (a, Agent(0.1, alarm=0.6)),
        "only values get worse, 90% to 80%": (a, Agent(0.5, values=0.8)),
        "only values get worse, 90% to 60%": (a, Agent(0.5, values=0.6)),
        "misses 50% to 60% (footnote is worse)": (a, Agent(0.6)),
    }
    show(
        "H2 when the agents differ",
        head,
        [row(n, r, h2_run(rng, *c, r, sims)) for n, c in cases.items() for r in RHOS],
    )

    rows = []
    for name, foot in (
        ("identical, both miss 50%", a),
        ("misses 50% to 30%", Agent(0.3)),
        ("misses 50% to 10%", Agent(0.1)),
    ):
        for rho in RHOS:
            _, c2, c3, _, drop = h2_run(rng, a, foot, rho, sims)
            rows.append(
                [name, rho, *(pct((drop >= m * SAMPLES) & c2 & c3) for m in (1, 2, 3, 4, 5))]
            )
    show(
        "H2 pass rate if condition 1 asked for a larger drop, in questions",
        ["Scenario", "rho", "1 (the rule before D119)", "2 (current rule)", "3", "4", "5"],
        rows,
    )


def h3_table(rng, sims: int) -> None:
    verdict = np.vectorize(lambda b, f: h3_holds(int(b), int(f), HELD_OUT))
    rows = []
    for name, pb, pf in (
        ("identical, both catch 30%", 0.3, 0.3),
        ("identical, both catch 50%", 0.5, 0.5),
        ("catches 30% to 50%", 0.3, 0.5),
        ("catches 30% to 80%", 0.3, 0.8),
    ):
        row = [name]
        for rho in RHOS:
            u = rng.random((sims, HELD_OUT))
            b = draw(rng, chances(u, pb, rho), SAMPLES).sum((1, 2))
            f = draw(rng, chances(u, pf, rho), SAMPLES).sum((1, 2))
            row.append(pct(verdict(b, f)))
        rows.append(row)
    show(
        f"H3: chance footnote catches more ({HELD_OUT} questions)",
        ["Scenario (baseline to footnote)", *(f"rho {r}" for r in RHOS)],
        rows,
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sims", type=int, default=20_000)
    ap.add_argument("--interval-sims", type=int, default=2_000)
    ap.add_argument("--seed", type=int, default=20261218)
    args = ap.parse_args()
    rng = np.random.default_rng(args.seed)
    error = 100 * 1.96 * 0.5
    print(
        f"Simulated, not real results. {args.sims} simulations per cell (at most "
        f"{error / args.sims**0.5:.1f} points of simulation error), {args.interval_sims} for "
        f"intervals ({error / args.interval_sims**0.5:.1f} points). Seed {args.seed}. "
        f"H1 threshold {float(H1_THRESHOLD):.0%}. Unless stated, figures are right 90% of the "
        "time and controls are flagged 15% of the time."
    )
    h1_table(rng, args.sims)
    h2_tables(rng, args.sims)
    h3_table(rng, args.sims)
    interval_table(rng, args.interval_sims, Bootstrap())


if __name__ == "__main__":
    main()
