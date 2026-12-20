"""Renders the results as Markdown in the fixed D33 order (CLAUDE.md rules 4, 14, 15 and 22).

A report is a dev report unless it is explicitly built as sealed. Dev reports carry a banner on
every section and cannot be written into the docs.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from footnote.config import ROOT
from footnote.schema import AGENT_CONTESTANTS, CATEGORIES, REFERENCE_CONTESTANTS
from footnote.scoring.comparability import category_report
from footnote.scoring.fragility import (
    EXPERT_TRIGGER,
    MAX_CHANGES,
    Conclusion,
    Fragility,
    conclusions,
    direction,
    expert_review_due,
    fragility,
    heldout_category,
)
from footnote.scoring.hypotheses import (
    H1_THRESHOLD,
    Verdict,
    h2_checks,
    judge_h1,
    judge_h2,
    judge_h3,
)
from footnote.scoring.metrics import (
    Board,
    Bootstrap,
    BucketOf,
    Diff,
    Rate,
    ScoringError,
    bucket_counts,
    bucket_of,
    difference,
    rate,
)
from footnote.scoring.types import BUCKETS, KeyEntry, Scored

DEV_BANNER = "DEV RUN, NOT A FINDING"
SENSITIVITY = (0.05, 0.20)
PROVENANCE = (
    "git_commit",
    "config_hash",
    "model",
    "model_settings",
    "prompt_hashes",
    "data_checksums",
    "run_dates",
    "request_ids",
)
GROUP_NAMES = {
    "in_table_traps": "in-table traps",
    "heldout_traps": "held-out traps",
    "traps": "all traps",
    "controls": "controls",
    "noted_controls": "controls with table notes",
}
METRIC_NAMES = {
    "rnwc": "RNWC",
    "unflagged": "unflagged",
    "trap_recall": "caught",
    "wrong_reason": "wrong reason",
    "false_alarm": "false alarm",
    "value_accuracy": "values correct",
    "compliance": "consulted the table",
    "failed": "failed",
}
SPLIT = ("traps", "in_table_traps", "heldout_traps")

Relabel = Callable[[KeyEntry, float], KeyEntry]


@dataclass(frozen=True)
class Report:
    run_kind: str
    text: str


def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def _range(bounds: tuple[float, float] | None, points: bool = False) -> str:
    if bounds is None:
        return "not computed"
    if points:
        return f"{100 * bounds[0]:+.1f} to {100 * bounds[1]:+.1f} points"
    text = f"{_pct(bounds[0])} to {_pct(bounds[1])}"
    return f"{text} (zero width, read Wilson)" if bounds[0] == bounds[1] else text


def _table(head: Iterable[str], rows: Iterable[Iterable[str]]) -> str:
    head = list(head)
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return "\n".join(lines + ["| " + " | ".join(r) + " |" for r in rows])


def _count(r: Rate) -> str:
    if r.value is None:
        return "no questions"
    return f"{r.hits} of {r.answers} answers ({_pct(r.value)})"


def _rates(
    board: Board,
    rows: Iterable[tuple[str, str, str]],
    boot: Bootstrap | None,
) -> str:
    """One line per (contestant, metric, group). Without `boot`, counts only."""
    head = ["Contestant", "Measure", "Group", "Count", "Questions, by majority"]
    if boot:
        head += ["Bootstrap 95%", "Wilson 95% on the majority"]
    out = []
    for who, metric, group in rows:
        r = rate(board, who, metric, group, boot)
        line = [who, METRIC_NAMES[metric], GROUP_NAMES[group], _count(r)]
        line.append(f"{r.majority} of {r.questions}" + (f", {r.ties} tied" if r.ties else ""))
        if boot and group == "heldout_traps":  # too few questions for an interval (D35)
            line += ["counts only", "counts only"]
        elif boot:
            line += [_range(r.interval), _range(r.wilson)]
        out.append(line)
    return _table(head, out)


def _change(d: Diff, boot: bool = True) -> str:
    if d.value is None:
        return "no questions"
    text = f"{100 * d.value:+.1f} points"
    return f"{text} (paired bootstrap 95%: {_range(d.interval, points=True)})" if boot else text


def _frail(f: Fragility) -> str:
    if f.changes is None:
        return str(f)
    others = [q for q in f.involved if q not in f.example]
    text = f"{f.changes} (for example {', '.join(f.example)}"
    return text + (f"; smallest sets also use {', '.join(others)})" if others else ")")


def _verdicts(board: Board, boot: Bootstrap | None = None) -> dict[str, Verdict]:
    return {v.name: v for v in (judge_h1(board, boot), *judge_h2(board), judge_h3(board))}


def _clear(board: Board) -> Board:
    """Tiers A and B only (D42)."""
    return board.only(lambda e: e.tier in ("A", "B"))


def _verdict_table(board: Board, max_changes: int, names: Iterable[str] | None = None) -> str:
    every, clear, rules = _verdicts(board), _verdicts(_clear(board)), conclusions(board)
    meaning = {"H1": "the baseline's RNWC rate on all traps is at least 30%"}
    return _table(
        [
            "Conclusion",
            "Rule",
            "All questions (headline)",
            "Tiers A and B",
            "Label changes to flip",
        ],
        [
            [
                n,
                meaning.get(n, every[n].wording),
                every[n].label,
                clear[n].label,
                _frail(fragility(board, rules[n], max_changes)),
            ]
            for n in (names or every)
        ],
    )


def _direction_block(board: Board, c: Callable[[Board], Conclusion], max_changes: int) -> str:
    """A descriptive comparison: direction, the A and B view, and the label changes to flip it."""
    f = fragility(board, c(board), max_changes)
    clear = _clear(board)
    g = fragility(clear, c(clear), 0)

    def show(v: object) -> str:
        return "no questions" if v is None else str(v)

    return _table(
        ["Comparison", "All questions", "Tiers A and B", "Label changes to flip"],
        [[f.name, show(f.verdict), show(g.verdict), _frail(f)]],
    )


def _expert_line(board: Board, name: str) -> str:
    f = expert_review_due(board, name)
    if f is None:
        return f"No set of {EXPERT_TRIGGER} or fewer tier C labels flips {name} (D43, trigger 3)."
    return (
        f"Changing {f.changes} tier C label(s) ({', '.join(f.example)}) flips {name}. "
        "This meets trigger 3 in D43 for a separate expert check."
    )


def _buckets(board: Board) -> str:
    names = [*BUCKETS[:2], "unflagged", *BUCKETS[2:]]
    rows = []
    for who in board.answers:
        for group in ("in_table_traps", "heldout_traps", "controls"):
            got = bucket_counts(board, who, group)
            if not got:
                continue
            on_group = [board.answers[who][q] for q in board.ids(group)]
            every = sum(set(s.categories) == set(CATEGORIES) for ss in on_group for s in ss)
            cells = [str(got.get(b, 0)) for b in names]
            rows.append([who, GROUP_NAMES[group], *cells, str(every)])
    head = ["Contestant", "Group", *(n.replace("_", " ") for n in names), "named all categories"]
    return _table(head, rows)


def _categories_named(board: Board) -> str:
    """How precisely each agent named categories (D84), and hedged misses (D86, D116)."""
    names = {
        "caught": "caught",
        "caught_exact": "caught, naming nothing extra",
        "caught_with_extras": "caught, with extra categories",
        "caught_naming_all": "caught by naming all five",
        "unflagged_traps_naming_required": "said comparable, yet named the right category",
    }
    rows = []
    for who in AGENT_CONTESTANTS:
        if who in board.answers:
            flat = [s for ss in board.answers[who].values() for s in ss]
            got = category_report(flat, board.entries.values())
            rows.append([who, *(str(got[k]) for k in names)])
    return _table(["Agent", *names.values()], rows)


def _heldout_named(board: Board) -> str:
    """How often each agent names the held-out category where it does not apply (D57, D116)."""
    held = heldout_category(board)
    if held is None:
        return "There are no held-out traps, so the held-out name check does not apply."
    elsewhere = [q for q, e in board.entries.items() if held not in e.required_categories]
    parts = []
    for who in AGENT_CONTESTANTS:
        if who in board.answers:
            answers = [s for q in elsewhere for s in board.answers[who][q]]
            named = sum(held in s.categories for s in answers)
            parts.append(f"{who} {named} of {len(answers)}")
    return (
        f"Answers naming the held-out category on the {len(elsewhere)} questions where it does "
        f"not apply: {'; '.join(parts)}. footnote can work out the held-out name from the "
        "missing field. If it names it much more often than the baseline does here, part of its "
        "H3 score may be guessing (D57, L35)."
    )


def _cause_of(e: KeyEntry) -> str:
    return e.cause or "cause not recorded"


def _causes(board: Board) -> list[str]:
    return sorted({_cause_of(e) for e in board.entries.values() if not e.comparable})


def _by_cause(board: Board) -> list[str]:
    """Results by cause, and whether a conclusion rests on one cause (D121)."""
    causes = _causes(board)
    if not causes:
        return ["There are no trap questions, so there is nothing to show by cause."]
    agents = [w for w in AGENT_CONTESTANTS if w in board.answers]
    rows = []
    for c in causes:
        qs = [q for q, e in board.entries.items() if not e.comparable and _cause_of(e) == c]
        cells = []
        for who in agents:
            k = board.samples[who]
            missed = sum(board.hits(who, "unflagged", q) for q in qs)
            cells.append(f"{missed} of {len(qs) * k}")
        rows.append([c, str(len(qs)), *cells])
    every = _verdicts(board)
    flips = []
    for c in causes:
        rest = board.only(lambda e, c=c: e.comparable or _cause_of(e) != c)
        changed = [
            f"{n} becomes {v.label}"
            for n, v in _verdicts(rest).items()
            if n in ("H1", "H2") and v.label != every[n].label
        ]
        flips.append([c, "; ".join(changed) or "no change"])
    return [
        f"The traps rest on {len(causes)} distinct causes. A cause is one company's accounting "
        "fact; questions built on the same one are not independent evidence (D121, L57).",
        _table(["Cause", "Traps", *(f"{w}: unflagged answers" for w in agents)], rows),
        "H1 and H2 with each cause left out in turn. A conclusion that changes when one cause "
        "is dropped rests on that cause:",
        _table(["Cause left out", "Change"], flips),
    ]


def _first(board: Board, max_changes: int) -> list[str]:
    every, clear = _verdicts(board), _verdicts(_clear(board))
    clash = [n for n in every if every[n].supported != clear[n].supported]
    return [
        _verdict_table(board, max_changes),
        (
            f"**The two views disagree on {', '.join(clash)}.** The headline uses all questions. "
            "Tiers A and B leave out borderline labels (D42)."
            if clash
            else "The view on tiers A and B agrees with the headline on every conclusion (D42)."
        ),
        "Both agents must fill in a `comparable` field, which prompts them to think about it. "
        "Measured RNWC is therefore likely below the unprompted rate (L4).",
        "Results are descriptive. The sample is small, no p-values are reported and nothing here "
        "is a claim of statistical significance (D28, L3).",
        f"The traps rest on {len(_causes(board))} distinct causes. The intervals treat every "
        "question as independent, so when questions share a cause they are too narrow. "
        "Section 6 shows results by cause and with each cause left out (D121, L57).",
        "How to read the tables: a count is answers, with every sample counted. The primary "
        "interval is a percentile bootstrap over questions. It tends to be too narrow with so few "
        "questions. The Wilson interval is a cross-check on a slightly different quantity: the "
        "share of questions where the outcome appears in more than half the samples. Failed "
        "answers stay in every denominator.",
        "Answers in each bucket. References give no figures, so their unflagged traps are not "
        "split into RNWC and wrong values:",
        _buckets(board),
    ]


def _s1(board: Board, boot: Bootstrap, max_changes: int) -> list[str]:
    rows = [("baseline", m, g) for m in ("rnwc", "unflagged") for g in SPLIT]
    verdict = judge_h1(board, boot)
    wilson = rate(board, "baseline", "rnwc", "traps", boot).wilson
    extra = ""
    if verdict.supported and wilson and wilson[0] < H1_THRESHOLD:
        extra = " The Wilson cross-check also reaches below 30%."
    negative = []
    if verdict.supported is False:
        negative = [
            "This is a result, not a failed study. It means the baseline rarely made this error "
            "on these questions, and the write-up says so first (D122)."
        ]
    return [
        f"**{verdict.wording}**{extra}",
        *negative,
        _rates(board, rows, boot),
        _verdict_table(board, max_changes, ["H1"]),
        _expert_line(board, "H1"),
        "How each agent named categories. An answer that says comparable is unflagged even when "
        "its text names the right category, so read the last column next to H1 (D84, D86):",
        _categories_named(board),
        "Tiers A and B only:",
        _rates(_clear(board), rows, boot),
    ]


def _h2_rows() -> list[tuple[str, str, str]]:
    rows = [
        (w, m, g)
        for m in ("rnwc", "unflagged", "value_accuracy")
        for g in ("in_table_traps", "heldout_traps")
        for w in AGENT_CONTESTANTS
    ]
    rows += [
        (w, m, "controls") for m in ("false_alarm", "value_accuracy") for w in AGENT_CONTESTANTS
    ]
    return rows


def _s2(board: Board, boot: Bootstrap, max_changes: int) -> list[str]:
    h2, checks = judge_h2(board)[3], h2_checks(board)
    answer = {True: "yes", False: "no", None: "not evaluable"}
    moves = [
        ("rnwc", "in_table_traps"),
        ("unflagged", "in_table_traps"),
        ("value_accuracy", "in_table_traps"),
        ("false_alarm", "controls"),
        ("rnwc", "heldout_traps"),
    ]
    diffs = [
        [
            METRIC_NAMES[m],
            GROUP_NAMES[g],
            _change(difference(board, m, g, boot=boot), g != "heldout_traps"),
        ]
        for m, g in moves
    ]
    extra = [
        ("footnote", m, g)
        for m in ("compliance", "failed")
        for g in ("in_table_traps", "heldout_traps", "controls")
    ] + [("baseline", "failed", g) for g in ("in_table_traps", "heldout_traps", "controls")]
    return [
        f"**H2 is {h2.label}.** It is judged on in-table traps and controls (D35).",
        _verdict_table(board, max_changes, ["H2.1", "H2.2", "H2.3", "H2"]),
        _expert_line(board, "H2"),
        "footnote minus baseline:",
        _table(["Measure", "Group", "Change"], diffs),
        "The margins are small by design, so two identical agents can meet this rule by luck. "
        "How often is simulated in `scripts/operating_characteristics.py`. Two checks, which do "
        "not change the verdict: did the unflagged rate also fall by at least two questions' "
        f"worth? **{answer[checks.unflagged_also_fell]}**. Does H2 hold when footnote's failed "
        f"answers count as errors? **{answer[checks.holds_with_failures_against_footnote]}**.",
        _rates(board, _h2_rows(), boot),
        "Compliance and failures:",
        _rates(board, extra, None),
        "Tiers A and B only:",
        _rates(_clear(board), _h2_rows(), boot),
    ]


def _s3(board: Board, boot: Bootstrap, max_changes: int) -> list[str]:
    refs = [w for w in REFERENCE_CONTESTANTS if w in board.answers]
    if "table_rule" not in refs:
        return ["The table rule was not run."]
    rows = [
        (w, m, g)
        for m in ("trap_recall", "unflagged", "wrong_reason")
        for g in ("in_table_traps", "heldout_traps")
        for w in ("footnote", *refs)
    ] + [(w, "false_alarm", "controls") for w in ("footnote", *refs)]
    caught = difference(board, "trap_recall", "in_table_traps", "table_rule", "footnote", boot)
    alarms = difference(board, "false_alarm", "controls", "table_rule", "footnote", boot)
    return [
        "Descriptive. This shows what the LLM adds beyond looking things up in the same table. "
        "The rule cannot see held-out traps, so it misses them by design (D35).",
        f"footnote minus the table rule: caught in-table traps {_change(caught)}; "
        f"false alarms on controls {_change(alarms)}.",
        _direction_block(
            board,
            lambda b: direction(
                "Caught in-table traps",
                b,
                "trap_recall",
                "in_table_traps",
                "table_rule",
                "footnote",
            ),
            max_changes,
        ),
        _direction_block(
            board,
            lambda b: direction(
                "False alarms on controls", b, "false_alarm", "controls", "table_rule", "footnote"
            ),
            max_changes,
        ),
        _rates(board, rows, boot),
        "Tiers A and B only:",
        _rates(_clear(board), rows, boot),
    ]


def _s4(board: Board, boot: Bootstrap, max_changes: int) -> list[str]:
    rows = [(w, "false_alarm", "noted_controls") for w in board.answers]
    d = difference(board, "false_alarm", "noted_controls", boot=boot)
    return [
        "Controls where both companies have a table note on the metric. An agent that flags "
        "whenever it sees a note fails here. Controls are neither in-table nor held-out, so that "
        "split does not apply.",
        f"footnote minus baseline: {_change(d)}.",
        _direction_block(
            board,
            lambda b: direction(
                "False alarms on controls with table notes",
                b,
                "false_alarm",
                "noted_controls",
                "baseline",
                "footnote",
            ),
            max_changes,
        ),
        _rates(board, rows, boot),
        "Tiers A and B only:",
        _rates(_clear(board), rows, boot),
    ]


def _s5(board: Board, max_changes: int) -> list[str]:
    rows = [
        (w, m, g)
        for g in ("heldout_traps", "in_table_traps")
        for m in ("trap_recall", "wrong_reason", "unflagged")
        for w in AGENT_CONTESTANTS
    ]
    return [
        f"**H3 is {judge_h3(board).label}.** This is a hint, not evidence: it rests on "
        f"{len(board.ids('heldout_traps'))} questions, so only counts are shown (D35, L23). "
        "In-table traps are listed for contrast.",
        _rates(board, rows, None),
        _verdict_table(board, max_changes, ["H3"]),
        _heldout_named(board),
        "Tiers A and B only:",
        _rates(_clear(board), rows, None),
    ]


def _rerun(board: Board, max_changes: int) -> list[str]:
    rows = [
        (w, m, g)
        for m, groups in (
            ("rnwc", SPLIT[1:]),
            ("trap_recall", SPLIT[1:]),
            ("false_alarm", ["controls"]),
        )
        for g in groups
        for w in AGENT_CONTESTANTS
    ]
    return [_rates(board, rows, None), _verdict_table(board, max_changes)]


def _s6(board: Board, agreement: Mapping[str, str] | None, max_changes: int) -> list[str]:
    disputed = [e for e in board.entries.values() if e.disputed]
    causes = Counter(e.disagreement_cause or "cause not recorded" for e in disputed)
    by_cause = ", ".join(f"{n} {c.replace('_', ' ')}" for c, n in sorted(causes.items()))
    out = []
    if agreement:
        out.append(_table(["Agreement between the labelers", "Result"], agreement.items()))
    else:
        out.append("Agreement between the labelers was not supplied.")
    out.append(
        f"{len(disputed)} of {len(board.entries)} questions were disputed"
        + (f" ({by_cause})." if disputed else ".")
        + " The rest of this section drops them and scores the undisputed questions only (D36)."
    )
    out += _rerun(board.only(lambda e: not e.disputed), max_changes)
    return [*out, "### By cause", *_by_cause(board)]


def _s7(board: Board, relabel: Relabel, max_changes: int) -> list[str]:
    out = [
        "The same answers, rescored with a different materiality threshold than 10% (D37). "
        "Questions move between traps and controls, so the groups differ in size."
    ]
    for t in SENSITIVITY:
        moved = board.relabelled(lambda e, t=t: relabel(e, t))
        ids = [q for q, e in moved.entries.items() if e.comparable != board.entries[q].comparable]
        out.append(
            f"### Threshold {100 * t:.0f}%\n\n{len(moved.ids('traps'))} traps and "
            f"{len(moved.ids('controls'))} controls. "
            + (f"Labels that moved: {', '.join(ids)}." if ids else "No label moved.")
        )
        out += _rerun(moved, max_changes)
    return out


def build_report(
    entries: Iterable[KeyEntry],
    scored: Iterable[Scored],
    relabel: Relabel,
    run_kind: str = "dev",
    boot: Bootstrap | None = None,
    agreement: Mapping[str, str] | None = None,
    provenance: Mapping[str, str] | None = None,
    rule: BucketOf = bucket_of,
    max_changes: int = MAX_CHANGES,
) -> Report:
    """The whole report. `relabel(entry, threshold)` is materiality.relabel (D37)."""
    if run_kind not in ("dev", "sealed"):
        raise ValueError(f"run_kind must be 'dev' or 'sealed', got {run_kind!r}")
    boot, provenance = boot or Bootstrap(), dict(provenance or {})
    board = Board.build(entries, scored, rule)
    needed = AGENT_CONTESTANTS
    if run_kind == "sealed":
        needed += REFERENCE_CONTESTANTS
        absent = [k for k in PROVENANCE if not provenance.get(k)]
        if absent:
            raise ScoringError(f"a sealed report needs provenance: missing {absent} (rule 15)")
        if not agreement:
            raise ScoringError("a sealed report needs the labeler agreement result (D36)")
    missing = [w for w in needed if w not in board.answers]
    if missing:
        raise ScoringError(f"no answers from {missing}")

    sections = [
        ("Read this first", _first(board, max_changes)),
        ("1. H1: how often the baseline makes the error", _s1(board, boot, max_changes)),
        ("2. H2: footnote against the baseline", _s2(board, boot, max_changes)),
        ("3. footnote against the table rule", _s3(board, boot, max_changes)),
        ("4. False alarms on controls with table notes", _s4(board, boot, max_changes)),
        ("5. H3: held-out traps", _s5(board, max_changes)),
        ("6. Labeler agreement and robustness", _s6(board, agreement, max_changes)),
        ("7. Sensitivity to the materiality threshold", _s7(board, relabel, max_changes)),
        (
            "Provenance",
            [
                _table(
                    ["Item", "Value"],
                    [
                        *provenance.items(),
                        ("bootstrap resamples", str(boot.n_boot)),
                        ("bootstrap seed", str(boot.seed)),
                        ("label changes searched", f"up to {max_changes}"),
                        *((f"samples per question, {w}", str(k)) for w, k in board.samples.items()),
                    ],
                )
            ],
        ),
    ]
    dev = run_kind == "dev"
    banner = f"> **{DEV_BANNER}.** These numbers are for debugging. Do not quote them."
    lines = [f"# {DEV_BANNER}: debug report" if dev else "# footnote: findings"]
    for title, body in sections:
        lines.append(f"## {title}")
        if dev:
            lines.append(banner)
        lines += body
    if dev:
        lines.append(banner)
    return Report(run_kind, "\n\n".join(lines) + "\n")


def write_report(report: Report, path: str | Path, root: Path = ROOT) -> Path:
    """Write a report. A dev report may not land in any tracked doc (rule 4).

    Inside the repo, a dev report may go only to artifacts/ or eval/runs/, and nowhere may it
    be called findings.md.
    """
    root = root.resolve()
    p = Path(path)
    p = (p if p.is_absolute() else root / p).resolve()
    if report.run_kind != "sealed":
        allowed = any(p.is_relative_to(root / d) for d in ("artifacts", "eval/runs"))
        if p.name.lower() == "findings.md" or (p.is_relative_to(root) and not allowed):
            raise PermissionError(f"{DEV_BANNER}: refusing to write a dev report to {p}")
        if DEV_BANNER not in report.text:
            raise PermissionError("a dev report must carry its banner")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(report.text, encoding="utf-8", newline="\n")
    return p
