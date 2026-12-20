"""Rendering and the dev guard. Every key and answer here is invented."""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from footnote.config import ROOT
from footnote.schema import CATEGORIES
from footnote.scoring.metrics import Bootstrap, ScoringError, bucket_of
from footnote.scoring.report import DEV_BANNER, PROVENANCE, Report, build_report, write_report
from footnote.scoring.types import Difference, Scored
from tests.test_metrics import CAT, answer, entry

BOOT = Bootstrap(n_boot=200)
SEALED = {
    "run_kind": "sealed",
    "provenance": {k: "synthetic" for k in PROVENANCE},
    "agreement": {"raw agreement": "synthetic"},
}


def relabel(e, threshold):
    """Stand-in for materiality.relabel on these entries."""
    if e.difference.kind != "size":
        return e
    comparable = e.difference.size < threshold
    return replace(e, comparable=comparable, required_categories=() if comparable else (CAT,))


def inputs(heldout=True):
    small = Difference("size", (CAT,), 0.15)
    es = [entry(f"q{i}") for i in range(4)]
    es.append(entry("q4", difference=small, tier="C"))
    if heldout:
        held = ("revenue_basis",)
        es.append(entry("q5", "held", required_categories=held, tier="B"))
    es.append(entry("q6", "control", both_noted=True))
    es.append(
        entry(
            "q7",
            "control",
            difference=Difference("size", (CAT,), 0.07),
            tier="C",
            disputed=True,
            disagreement_cause="labeler_error",
        )
    )
    scored = [answer(e, "baseline", i, c) for e in es for i, c in enumerate("RRC")]
    scored += [answer(e, "footnote", i, c) for e in es for i, c in enumerate("CRC")]
    flags = {
        "table_rule": lambda e: not e.comparable and not e.heldout,
        "always_flag": lambda e: True,
        "never_flag": lambda e: False,
    }
    for who, rule in flags.items():
        for e in es:
            s = Scored(who, e.id, 0, "", rule(e), CATEGORIES if rule(e) else ())
            scored.append(replace(s, bucket=bucket_of(e, s)))
    return es, scored


def test_sections_come_in_the_fixed_order_with_the_dev_banner_on_each():
    text = build_report(*inputs(), relabel, boot=BOOT).text
    heads = re.findall(r"^## (.*)$", text, re.M)
    keys = ["Read this", "1. H1", "2. H2", "3. footnote against the table rule", "4. False alarms"]
    keys += ["5. H3", "6. Labeler", "7. Sensitivity", "Provenance"]
    assert [h.startswith(k) for h, k in zip(heads, keys, strict=True)] == [True] * 9
    assert text.startswith(f"# {DEV_BANNER}")
    for part in text.split("\n## ")[1:]:
        assert DEV_BANNER in part
    for part in text.split("\n## ")[2:9]:
        assert "Tiers A and B" in part
        assert "Label changes to flip" in part
        assert "held-out" in part
        assert " of " in part
    assert "### Threshold 5%" in text and "### Threshold 20%" in text
    assert "1 labeler error" in text


def test_threshold_reruns_move_labels():
    text = build_report(*inputs(), relabel, boot=BOOT).text
    five, twenty = text.split("### Threshold 5%")[1].split("### Threshold 20%")
    assert "Labels that moved: q7" in five
    assert "Labels that moved: q4" in twenty


def test_no_p_values_and_no_interval_on_heldout_traps():
    text = build_report(*inputs(), relabel, boot=BOOT).text
    assert not re.search(r"p\s*[=<]\s*0", text)
    rows = [x for x in text.splitlines() if x.count("|") == 8 and "| held-out traps |" in x]
    assert rows and all(x.endswith("| counts only | counts only |") for x in rows)


def test_disagreeing_views_are_named_on_the_first_screen():
    es = [entry("q1", tier="C"), entry("q2"), entry("q3"), entry("q4"), entry("q5", "control")]
    scored = [
        answer(e, w, 0, c)
        for w in ("baseline", "footnote")
        for e, c in zip(es, "RCCCR", strict=True)
    ]
    scored[1] = answer(es[1], "baseline", 0, "R")
    es2 = [replace(e, tier="C") if e.id in ("q1", "q2") else e for e in es]
    first = build_report(es2, scored, relabel, boot=BOOT).text.split("\n## ")[1]
    assert "**The two views disagree on H1" in first


def test_a_dev_key_without_heldout_questions_still_renders():
    text = build_report(*inputs(heldout=False), relabel, boot=BOOT).text
    assert "**H3 is not evaluable.**" in text


def test_sealed_report_needs_provenance_agreement_and_every_contestant():
    es, scored = inputs()
    text = build_report(es, scored, relabel, boot=BOOT, **SEALED).text
    assert DEV_BANNER not in text
    with pytest.raises(ScoringError, match="git_commit"):
        build_report(es, scored, relabel, boot=BOOT, **{**SEALED, "provenance": {}})
    with pytest.raises(ScoringError, match="agreement"):
        build_report(es, scored, relabel, boot=BOOT, **{**SEALED, "agreement": None})
    agents = [s for s in scored if s.contestant in ("baseline", "footnote")]
    with pytest.raises(ScoringError, match="table_rule"):
        build_report(es, agents, relabel, boot=BOOT, **SEALED)
    with pytest.raises(ValueError, match="run_kind"):
        build_report(es, scored, relabel, run_kind="final")


@pytest.mark.parametrize(
    "path", ["docs/findings.md", "docs/FINDINGS.md", "docs/dev.md", "README.md", "docs/../x.md"]
)
def test_dev_reports_cannot_reach_the_docs(tmp_path, path):
    dev = Report("dev", DEV_BANNER)
    with pytest.raises(PermissionError, match="refusing"):
        write_report(dev, path, root=tmp_path)
    assert not (tmp_path / path).exists()
    with pytest.raises(PermissionError, match="refusing"):
        write_report(dev, ROOT / path)


def test_dev_reports_go_to_artifacts_and_sealed_ones_to_docs(tmp_path):
    dev = Report("dev", DEV_BANNER)
    assert write_report(dev, "artifacts/dev.md", root=tmp_path).exists()
    with pytest.raises(PermissionError, match="refusing"):
        write_report(dev, "artifacts/findings.md", root=tmp_path)
    with pytest.raises(PermissionError, match="banner"):
        write_report(Report("dev", "numbers"), "artifacts/dev.md", root=tmp_path)
    assert write_report(Report("sealed", "x"), "docs/findings.md", root=tmp_path).exists()


def test_promised_counts_are_printed():
    text = build_report(*inputs(), relabel, boot=BOOT).text
    h1 = text.split("## 1. H1")[1].split("## 2. H2")[0]
    assert "said comparable, yet named the right category" in h1  # D84, D86
    assert "caught, naming nothing extra" in h1
    h3 = text.split("## 5. H3")[1].split("## 6.")[0]
    assert "Answers naming the held-out category on the" in h3  # D57
    assert "baseline 0 of" in h3


def test_results_by_cause_and_with_each_cause_left_out():
    es, scored = inputs()
    text = build_report(es, scored, relabel, boot=BOOT).text
    assert "cause not recorded" in text
    one = [replace(e, cause=f"XYZ.{CAT}") if not e.comparable else e for e in es]
    text = build_report(one, scored, relabel, boot=BOOT).text
    assert "The traps rest on 1 distinct causes" in text
    section = text.split("### By cause")[1]
    assert f"| XYZ.{CAT} | 6 |" in section
    assert "H1 becomes not evaluable" in section  # every trap shares the one cause
