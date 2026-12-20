"""The pre-registered rules for H1, H2 and H3 (D24, D25, D33, D35).

The rules work on whole-number answer counts. "One question's worth" is one question over the
questions in the group. With k samples per question that is exactly k answers, so no rule ever
compares two rounded rates. Condition 1 of H2 asks for two questions' worth (D119).
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from footnote.scoring.metrics import Board, Bootstrap, rate

H1_THRESHOLD = Fraction(3, 10)
MARGIN_QUESTIONS = 1  # conditions 2 and 3 of H2: the most footnote may lose
H2_DROP_QUESTIONS = 2  # condition 1 of H2: the least footnote must gain (D119, amends D25)
H1_CAUTION = "consistent with H1, not distinguishable from a lower rate"


@dataclass(frozen=True)
class Verdict:
    """`supported` is None when a group the rule needs has no questions."""

    name: str
    supported: bool | None
    wording: str
    testable: bool = True  # False when there was too little baseline error to reduce (D120)

    @property
    def label(self) -> str:
        if self.supported is False and not self.testable:
            return "not supported (not testable)"
        return {True: "supported", False: "not supported", None: "not evaluable"}[self.supported]


def h1_holds(rnwc_answers: int, questions: int, samples: int) -> bool | None:
    if questions == 0:
        return None
    return Fraction(rnwc_answers, questions * samples) >= H1_THRESHOLD


def h1(
    rnwc_answers: int,
    questions: int,
    samples: int,
    low_answers: float | None = None,
    high_answers: float | None = None,
) -> Verdict:
    """H1: the baseline's RNWC rate on all traps is at least 30% (point estimate).

    The bounds are the bootstrap interval in answers, not rates.
    """
    holds = h1_holds(rnwc_answers, questions, samples)
    if holds is None:
        return Verdict("H1", None, "There are no trap questions, so H1 cannot be judged.")
    line = float(H1_THRESHOLD * questions * samples)
    if holds and low_answers is not None and low_answers < line:
        text = f"H1 meets its pre-set rule. The result is {H1_CAUTION}."
    elif holds:
        text = "H1 is supported: the rate is at least 30%."
    elif high_answers is not None and high_answers >= line:
        text = (
            "H1 is not supported. The interval reaches 30%, so a rate that high is not ruled out."
        )
    else:
        text = "H1 is not supported: the rate is below 30%."
    return Verdict("H1", holds, text)


def h2_rnwc_holds(baseline: int, footnote: int, questions: int, samples: int) -> bool | None:
    """Condition 1: footnote's RNWC rate is lower by at least two questions' worth (D119)."""
    return None if questions == 0 else baseline - footnote >= H2_DROP_QUESTIONS * samples


def h2_testable(baseline: int, questions: int, samples: int) -> bool:
    """Could condition 1 pass at all? Only if the baseline made enough errors to reduce (D120)."""
    return questions == 0 or baseline >= H2_DROP_QUESTIONS * samples


def h2_values_hold(baseline: int, footnote: int, questions: int, samples: int) -> bool | None:
    """Condition 2: footnote's value accuracy is lower by at most one question's worth."""
    return None if questions == 0 else baseline - footnote <= MARGIN_QUESTIONS * samples


def h2_alarms_hold(baseline: int, footnote: int, questions: int, samples: int) -> bool | None:
    """Condition 3: footnote's false alarm rate is higher by at most one control's worth."""
    return None if questions == 0 else footnote - baseline <= MARGIN_QUESTIONS * samples


def all_hold(*conditions: bool | None) -> bool | None:
    if False in conditions:
        return False
    return None if None in conditions else True


def h3_holds(baseline: int, footnote: int, questions: int) -> bool | None:
    """H3: footnote caught more held-out traps than the baseline. Descriptive, counts only."""
    return None if questions == 0 else footnote > baseline


def _samples(board: Board) -> int:
    a, b = board.samples["baseline"], board.samples["footnote"]
    if a != b:
        raise ValueError(f"the agents have different sample counts, {a} and {b}")
    return a


def judge_h1(board: Board, boot: Bootstrap | None = None) -> Verdict:
    r = rate(board, "baseline", "rnwc", "traps", boot)
    return h1(r.hits, r.questions, r.samples, r.low_hits, r.high_hits)


def _pair(board: Board, metric: str, group: str) -> tuple[int, int, int]:
    b = rate(board, "baseline", metric, group)
    f = rate(board, "footnote", metric, group)
    return b.hits, f.hits, b.questions


def judge_h2(board: Board) -> tuple[Verdict, Verdict, Verdict, Verdict]:
    """The three conditions, then H2 itself."""
    k = _samples(board)
    rnwc = _pair(board, "rnwc", "in_table_traps")
    c1 = h2_rnwc_holds(*rnwc, k)
    c2 = h2_values_hold(*_pair(board, "value_accuracy", "in_table_traps"), k)
    c3 = h2_alarms_hold(*_pair(board, "false_alarm", "controls"), k)
    testable = h2_testable(rnwc[0], rnwc[2], k)
    why = (
        ""
        if testable
        else ". Not testable: the baseline made fewer than two questions' worth of RNWC errors "
        "on in-table traps, so there was too little error to reduce. Read H1 first"
    )
    return (
        Verdict(
            "H2.1",
            c1,
            "footnote's RNWC rate is lower by at least two questions' worth" + why,
            testable,
        ),
        Verdict("H2.2", c2, "footnote's value accuracy is lower by at most one question's worth"),
        Verdict("H2.3", c3, "footnote's false alarm rate is higher by at most one control's worth"),
        Verdict("H2", all_hold(c1, c2, c3), "all three conditions hold" + why, testable),
    )


def judge_h3(board: Board) -> Verdict:
    _samples(board)
    holds = h3_holds(*_pair(board, "trap_recall", "heldout_traps"))
    return Verdict("H3", holds, "footnote caught more held-out traps than the baseline")


@dataclass(frozen=True)
class H2Checks:
    """Two ways H2 can pass without better flagging. Descriptive; they never change H2."""

    unflagged_also_fell: bool | None
    holds_with_failures_against_footnote: bool | None


def h2_checks(board: Board) -> H2Checks:
    """Was the pass earned by flagging, and does it survive counting lost answers as errors?

    RNWC needs correct values and an answer. So an agent can lower its RNWC rate by getting
    figures wrong, or by failing to answer.
    """
    k = _samples(board)
    unflagged = h2_rnwc_holds(*_pair(board, "unflagged", "in_table_traps"), k)

    def strict(metric: str, group: str) -> tuple[int, int, int]:
        b, f, n = _pair(board, metric, group)
        return b, f + rate(board, "footnote", "failed", group).hits, n

    worst = all_hold(
        h2_rnwc_holds(*strict("rnwc", "in_table_traps"), k),
        h2_values_hold(*_pair(board, "value_accuracy", "in_table_traps"), k),
        h2_alarms_hold(*strict("false_alarm", "controls"), k),
    )
    return H2Checks(unflagged, worst)
