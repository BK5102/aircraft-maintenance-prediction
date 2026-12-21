"""The comparability table loader (D10). Every table here is synthetic."""

from __future__ import annotations

import copy
import json

import pytest
import yaml

from footnote.comparability import (
    FIELDS,
    TableError,
    entry_for_agent,
    load_table,
    parse_table,
    to_raw,
    unknown_accessions,
)
from footnote.config import ROOT
from footnote.schema import CATEGORIES, COMPANIES, METRICS


# Synthetic content. The accessions, words and quotes are invented and describe no real filing.
def raw_table() -> dict:
    words = {
        "revenue_basis": ["full_ticket", "fee_only"],
        "presentation_format": ["step_layout", "bank_layout"],
        "revenue_components": ["token_sales", "ticket_fees"],
        "non_operating_items": ["kite_gains"],
    }
    values = {  # one column per field, one row per company
        "SOFI": ("fee_only", "bank_layout", "12-31", ["ticket_fees"], ["none"]),
        "AFRM": ("fee_only", "step_layout", "06-30", ["ticket_fees"], ["kite_gains"]),
        "UPST": ("fee_only", "step_layout", "12-31", ["ticket_fees"], ["none"]),
        "XYZ": ("full_ticket", "step_layout", "12-31", ["ticket_fees", "token_sales"], ["none"]),
        "PYPL": ("fee_only", "step_layout", "12-31", ["ticket_fees"], ["none"]),
    }
    affects = {
        "revenue_basis": ["revenue"],
        "presentation_format": ["operating_income", "operating_expenses"],
        "fiscal_year_end": list(METRICS),
        "revenue_components": ["revenue"],
        "non_operating_items": ["net_income"],
    }
    return {
        "version": 1,
        "vocabulary": {f: {w: f"Invented meaning {w[0]}." for w in ws} for f, ws in words.items()},
        "companies": {
            company: {
                field: {
                    "value": value,
                    "description": f"Invented description {i}.",
                    "category": FIELDS[field],
                    "affects": [] if value == ["none"] else list(affects[field]),
                    "citation": {
                        "accession": f"0000000000-00-00000{i}",
                        "section": f"Invented section {i}",
                        "quote": f"Invented quote {i}.",
                    },
                }
                for i, (field, value) in enumerate(zip(FIELDS, row, strict=True))
            }
            for company, row in values.items()
        },
    }


def without(raw: dict, field: str) -> dict:
    raw = copy.deepcopy(raw)
    raw["vocabulary"].pop(field, None)
    for entries in raw["companies"].values():
        del entries[field]
    return raw


def edit(path: str, value: object) -> dict:
    """The synthetic table with one SOFI value replaced, for example 'revenue_basis.value'."""
    raw = raw_table()
    node = raw["companies"]["SOFI"]
    *parents, last = path.split(".")
    for key in parents:
        node = node[key]
    node[last] = value
    return raw


def test_each_category_has_exactly_one_field():
    assert sorted(FIELDS.values()) == sorted(CATEGORIES)


def test_a_full_table_loads_from_disk_and_round_trips(tmp_path):
    path = tmp_path / "companies.yaml"
    path.write_text(yaml.safe_dump(raw_table()), encoding="utf-8")
    table = load_table(path)
    assert table.fields == tuple(FIELDS)
    assert parse_table(to_raw(table)) == table


def test_the_template_covers_every_company_and_field_but_never_loads():
    path = ROOT / "comparability" / "TEMPLATE.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert list(raw["companies"]) == list(COMPANIES)
    for entries in raw["companies"].values():
        assert {f: e["category"] for f, e in entries.items()} == FIELDS
        assert not any(e["value"] or e["description"] or e["affects"] for e in entries.values())
        assert not any(v for e in entries.values() for v in e["citation"].values())
    with pytest.raises(TableError):
        load_table(path)


@pytest.mark.parametrize("field", FIELDS)
def test_a_table_without_one_field_loads_and_says_nothing_about_it(field):
    table = parse_table(without(raw_table(), field))
    shown = json.dumps([entry_for_agent(table, c) for c in COMPANIES]) + repr(table)
    assert field not in shown
    assert FIELDS[field] not in shown


def test_a_field_missing_for_one_company_is_rejected():
    raw = raw_table()
    del raw["companies"]["PYPL"]["revenue_basis"]
    with pytest.raises(TableError, match="PYPL: every company needs the same"):
        parse_table(raw)


def test_all_five_companies_are_required():
    raw = raw_table()
    del raw["companies"]["UPST"]
    with pytest.raises(TableError, match="UPST"):
        parse_table(raw)


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        ("revenue_basis.citation", None, "citation must be a mapping"),
        ("revenue_basis.citation.accession", "", "accession must look like"),
        ("revenue_basis.citation.accession", "000000000000000001", "accession must look like"),
        ("revenue_basis.citation.accession", "0000000000-00-00001", "accession must look like"),
        ("revenue_basis.citation.section", " ", "non-empty"),
        ("revenue_basis.citation.quote", "", "non-empty"),
        ("revenue_basis.citation.quote", "x" * 301, "under 300"),
        ("revenue_basis.citation.page", 4, "unexpected keys"),
        ("revenue_basis.note", "extra", "unexpected keys"),
        ("gmv", {}, "unknown fields"),
        ("revenue_basis.category", "revenue_composition", "category must be"),
        ("revenue_basis.category", "other", "category must be"),
        ("revenue_basis.affects", ["gmv"], "affects must be a list drawn from"),
        ("revenue_basis.affects", [], "affects must be non-empty"),
        ("revenue_basis.affects", ["revenue", "revenue"], "no repeats"),
        ("revenue_basis.value", "Fee Only", "not defined in the vocabulary"),
        ("revenue_basis.value", "none", "not defined in the vocabulary"),
        ("revenue_basis.value", ["fee_only"], "one word"),
        ("revenue_components.value", "ticket_fees", "list of words"),
        ("revenue_components.value", [], "list of words"),
        ("revenue_components.value", ["none", "ticket_fees"], "mixes"),
        ("fiscal_year_end.value", "01-31", "quarter-end"),
        ("fiscal_year_end.value", 1231, "quarter-end"),
        ("revenue_basis.description", "UNVERIFIED: fee only.", "unfinished"),
        ("revenue_basis.description", "Invented, as PayPal does.", "another company"),
        ("revenue_basis.description", "Invented, as Affirm does.", "another company"),
        ("revenue_basis.citation.quote", "Sold through Cash App.", "another company"),
        ("revenue_basis.description", "Differs from its peers.", "one company only"),
        ("revenue_basis.description", "Not comparable on revenue.", "one company only"),
        ("revenue_basis.description", "Relevant to question 4.", "one company only"),
        ("revenue_basis.description", "A revenue trap.", "one company only"),
        ("revenue_basis.description", "Reported by other companies too.", "one company only"),
    ],
)
def test_bad_fields_are_rejected(path, value, message):
    with pytest.raises(TableError, match=message):
        parse_table(edit(path, value))


@pytest.mark.parametrize(
    "text",
    [
        "SoFi records the fee it keeps.",
        "Fees rose from the comparable period in the year before.",
        "Writes to block out time and affirm receipt.",
    ],
)
def test_ordinary_one_company_text_is_accepted(text):
    parse_table(edit("revenue_basis.description", text))


@pytest.mark.parametrize("text", ["It differs from the largest lender here.", "As at Paypall."])
def test_known_gap_the_word_list_misses_paraphrase_and_misspelling(text):
    parse_table(edit("revenue_basis.description", text))


def test_vocabulary_words_are_used_and_cover_the_present_fields():
    raw = raw_table()
    raw["vocabulary"]["revenue_basis"]["half_ticket"] = "Invented."
    with pytest.raises(TableError, match="never used"):
        parse_table(raw)
    raw = without(raw_table(), "revenue_basis")
    raw["vocabulary"]["revenue_basis"] = {}
    with pytest.raises(TableError, match="vocabulary: missing keys"):
        parse_table(raw)
    raw = raw_table()
    raw["vocabulary"]["revenue_basis"]["fee_only"] = "What Venmo does."
    with pytest.raises(TableError, match="another company"):
        parse_table(raw)


def test_a_repeated_yaml_key_is_rejected(tmp_path):
    path = tmp_path / "companies.yaml"
    path.write_text("version: 1\nversion: 1\n", encoding="utf-8")
    with pytest.raises(TableError, match="duplicate key 'version' on line 2"):
        load_table(path)


def test_the_loader_refuses_a_sealed_folder(tmp_path):
    path = tmp_path / "sealed" / "companies.yaml"
    path.parent.mkdir()
    path.write_text(yaml.safe_dump(raw_table()), encoding="utf-8")
    with pytest.raises(TableError, match="sealed"):
        load_table(path)


def test_entry_for_agent_is_one_company_as_plain_json():
    raw = raw_table()
    entry = entry_for_agent(parse_table(raw), "XYZ")
    assert json.loads(json.dumps(entry)) == entry
    assert entry["company"] == "XYZ"
    assert entry["fields"] == raw["companies"]["XYZ"]
    with pytest.raises(TableError, match="unknown company"):
        entry_for_agent(parse_table(raw), "COIN")


def test_unknown_accessions_lists_citations_to_check_by_hand():
    table = parse_table(raw_table())
    known = {c: {f"0000000000-00-00000{i}" for i in range(5)} for c in COMPANIES}
    assert unknown_accessions(table, known) == []
    known["SOFI"].remove("0000000000-00-000000")
    assert unknown_accessions(table, known) == ["SOFI.revenue_basis: 0000000000-00-000000"]
