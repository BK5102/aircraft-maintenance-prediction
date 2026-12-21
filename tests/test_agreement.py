"""Tests for agreement between the owner and the blind labeler. All labels are synthetic."""

from __future__ import annotations

import json
from fractions import Fraction

import pytest

from footnote.labeler.prompt import Label
from footnote.scoring.agreement import (
    AgreementError,
    FlagAgreement,
    OwnerLabel,
    Settlement,
    compare_labels,
    flag_agreement,
    key_mismatches,
    load_owner_labels,
    snapshot_owner_labels,
    write_report,
)
from footnote.scoring.types import Citation, Difference, KeyEntry

QUOTE = Citation("0000000001-25-000001", "Synthetic note", "Synthetic quote.")


def mine(i: str, *cats: str, also=()) -> OwnerLabel:
    return OwnerLabel(i, not cats, cats, tuple(also))


def theirs(i: str, *cats: str) -> Label:
    return Label(i, not cats, cats, "p", QUOTE.accession, True, None, "r")


def settle(i: str, cause: str) -> Settlement:
    return Settlement(i, cause, QUOTE, "Synthetic reason.")


def key_entry(i: str, *cats: str, disputed=False, cause=None) -> KeyEntry:
    diff = Difference("categorical", cats) if cats else Difference("none")
    return KeyEntry(i, not cats, cats, (), False, False, diff, (QUOTE,), "c", "A", disputed, cause)


def test_kappa_matches_a_hand_worked_table():
    # 20 both yes, 5 yes/no, 10 no/yes, 15 both no: po = 0.7, pe = 0.5, kappa = 0.4.
    f = FlagAgreement(20, 5, 10, 15)
    assert (f.observed, f.expected, f.kappa) == (Fraction(7, 10), Fraction(1, 2), Fraction(2, 5))


def test_same_raw_agreement_can_give_very_different_kappa():
    balanced, skewed = FlagAgreement(15, 2, 2, 15), FlagAgreement(30, 2, 2, 0)
    assert balanced.observed == skewed.observed == Fraction(30, 34)
    assert balanced.kappa > Fraction(3, 4) and skewed.kappa < 0
    d = skewed.to_dict()
    assert d["prevalence_index"] == pytest.approx(30 / 34)
    assert d["agreement_on_not_comparable"] == 0


def test_kappa_is_undefined_when_both_always_give_the_same_answer():
    d = flag_agreement([(True, True)] * 5).to_dict()
    assert d["kappa"] is None and "undefined" in d["kappa_note"]
    assert d["percent_agreement"] == 1.0
    assert d["agreement_on_not_comparable"] is None
    assert flag_agreement([]).to_dict()["kappa"] is None


def test_disagreement_kinds_and_the_undisputed_subset():
    owner = [
        mine("q1"),
        mine("q2", "revenue_basis"),
        mine("q3", "revenue_basis", also=["revenue_composition"]),
        mine("q4", "fiscal_calendar"),
        mine("q5"),
    ]
    labeler = [
        theirs("q1"),
        theirs("q2", "revenue_basis"),
        theirs("q3", "revenue_composition", "revenue_basis"),
        theirs("q4"),
    ]
    r = compare_labels(owner, labeler)
    assert r.undisputed == ("q1", "q2")
    assert {d.id: d.kind for d in r.disagreements} == {
        "q3": "categories",
        "q4": "flag",
        "q5": "no_label",
    }
    s = r.summary()
    assert (s["categories_exact"], s["categories_within_accepted"]) == (0.5, 1.0)
    # The failed question counts against raw agreement over all questions.
    assert s["percent_agreement_all_questions"] == pytest.approx(3 / 5)
    assert s["flag"]["percent_agreement"] == pytest.approx(3 / 4)


def ambiguous(n: int, cause: str = "rule_ambiguity", round: int = 1):
    ids = [f"q{i}" for i in range(5)]
    return compare_labels(
        [mine(i) for i in ids],
        [theirs(i, "revenue_basis") for i in ids[:n]] + [theirs(i) for i in ids[n:]],
        [settle(i, cause) for i in ids[:n]],
        round=round,
    )


def test_gate_closes_at_three_ambiguous_disagreements():
    assert ambiguous(2).blocks() == []
    assert "relabel" in ambiguous(3).blocks()[0]
    assert "D43" in ambiguous(3, round=2).blocks()[0]
    assert ambiguous(5, cause="labeler_error").blocks() == []


def test_an_unsettled_disagreement_blocks_sealing():
    r = compare_labels([mine("q1")], [theirs("q1", "revenue_basis")])
    assert "without a settlement" in r.blocks()[0]


def test_settlements_need_evidence_and_a_real_disagreement():
    with pytest.raises(AgreementError, match="quote"):
        Settlement("q1", "owner_error", Citation(QUOTE.accession, "s", " "), "r")
    with pytest.raises(AgreementError, match="cause"):
        settle("q1", "bad_luck")
    with pytest.raises(AgreementError, match="without a disagreement"):
        compare_labels([mine("q1")], [theirs("q1")], [settle("q1", "owner_error")])
    with pytest.raises(AgreementError, match="unknown questions"):
        compare_labels([mine("q1")], [theirs("q9")])


def test_first_labels_are_frozen(tmp_path):
    path = tmp_path / "owner.jsonl"
    snapshot_owner_labels([key_entry("q1", "revenue_basis")], path)
    assert load_owner_labels(path) == [mine("q1", "revenue_basis")]
    with pytest.raises(FileExistsError):
        snapshot_owner_labels([key_entry("q1")], path)


def test_a_silent_label_change_is_found():
    owner = [mine("q1"), mine("q2")]
    r = compare_labels(
        owner,
        [theirs("q1"), theirs("q2", "revenue_basis")],
        [settle("q2", "owner_error")],
    )
    report = json.loads(json.dumps(r.to_dict()))
    fixed = key_entry("q2", "revenue_basis", disputed=True, cause="owner_error")
    assert key_mismatches([key_entry("q1"), fixed], owner, report) == []
    changed = key_mismatches([key_entry("q1", "fiscal_calendar"), fixed], owner, report)
    assert changed == ["q1: the label changed but no disagreement is recorded"]
    unmarked = key_mismatches([key_entry("q1"), key_entry("q2", "revenue_basis")], owner, report)
    assert len(unmarked) == 2


def test_summary_names_no_question_and_the_full_report_stays_sealed(tmp_path):
    r = ambiguous(2)
    assert "q0" not in json.dumps(r.summary())
    with pytest.raises(AgreementError, match="sealed"):
        write_report(r, tmp_path / "agreement.json")
    write_report(r, tmp_path / "sealed" / "agreement.json")
