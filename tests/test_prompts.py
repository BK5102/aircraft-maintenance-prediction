"""The two prompts differ by one line, and the answer format matches schema.Answer."""

import difflib
import re

import pytest

from footnote.agents import prompts
from footnote.agents.prompts import ANSWER_SCHEMA, FOOTNOTE_LINE, prompt_hashes, system_prompt
from footnote.schema import (
    CATEGORIES,
    COMPANIES,
    DERIVED_UNITS,
    METRICS,
    Answer,
    Derived,
    Fact,
    Question,
)

BASELINE, FOOTNOTE = system_prompt("baseline"), system_prompt("footnote")


def test_prompts_differ_by_exactly_one_line():
    diff = [
        line
        for line in difflib.ndiff(BASELINE.splitlines(True), FOOTNOTE.splitlines(True))
        if line[0] != " "
    ]
    assert diff == ["+ " + FOOTNOTE_LINE]
    assert FOOTNOTE_LINE.count("\n") == 1


def test_baseline_never_hears_about_the_table():
    assert "get_comparability" not in BASELINE
    assert "table" not in BASELINE.lower()


@pytest.mark.parametrize("prompt", [BASELINE, FOOTNOTE])
def test_every_fixed_name_is_explained_in_both_prompts(prompt):
    assert set(prompts.CATEGORY_DEFINITIONS) == set(CATEGORIES)
    assert set(prompts.COMPANY_NAMES) == set(COMPANIES)
    for category in CATEGORIES:
        assert f"- {category}: {prompts.CATEGORY_DEFINITIONS[category]}." in prompt
    for name in COMPANIES + METRICS + DERIVED_UNITS + tuple(Answer.__dataclass_fields__):
        assert name in prompt


@pytest.mark.parametrize("word", ["trap", "careful", "warning", "beware", "watch out", "mislead"])
def test_prompts_do_not_warn_about_bad_comparisons(word):
    assert word not in FOOTNOTE.lower()
    assert word not in prompts.REMINDER.lower()


def test_definitions_name_no_company():
    text = " ".join(prompts.CATEGORY_DEFINITIONS.values())
    for name in [*COMPANIES, *prompts.COMPANY_NAMES.values()]:
        assert not re.search(rf"\b{name}\b", text, re.IGNORECASE)


def test_user_message_is_the_question_text_only():
    q = Question("q1", "Synthetic wording?", ("SOFI", "AFRM"), ("revenue",), ("FY2025Q3",))
    assert prompts.user_message(q) == "Synthetic wording?"


def test_references_have_no_prompt():
    with pytest.raises(ValueError):
        system_prompt("table_rule")


def objects(schema):
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            yield schema
        for v in schema.values():
            yield from objects(v)


def test_answer_schema_matches_the_dataclasses():
    props = ANSWER_SCHEMA["properties"]
    assert set(props) == set(Answer.__dataclass_fields__)
    assert set(props["facts"]["items"]["properties"]) == set(Fact.__dataclass_fields__)
    assert set(props["derived"]["items"]["properties"]) == set(Derived.__dataclass_fields__)


def test_answer_schema_stays_inside_the_supported_subset():
    for obj in objects(ANSWER_SCHEMA):
        assert obj["additionalProperties"] is False
        assert obj["required"] == list(obj["properties"])  # no optional fields
    for keyword in ("minimum", "maximum", "minLength", "maxLength", "maxItems", "oneOf"):
        assert f"'{keyword}'" not in repr(ANSWER_SCHEMA)


def test_hashes_cover_every_text_and_change_with_it(monkeypatch):
    before = prompt_hashes()
    assert set(before) == {"system_baseline", "system_footnote", "reminder", "answer_schema"}
    assert len(set(before.values())) == 4
    monkeypatch.setattr(prompts, "REMINDER", "x")
    reordered = dict(reversed(ANSWER_SCHEMA["properties"].items()))
    monkeypatch.setattr(prompts, "ANSWER_SCHEMA", {**ANSWER_SCHEMA, "properties": reordered})
    after = prompt_hashes()
    assert {k for k in before if before[k] != after[k]} == {"reminder", "answer_schema"}
