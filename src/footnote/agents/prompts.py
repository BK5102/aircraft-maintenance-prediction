"""Prompts and the answer format. Both contestants get the same text except one line (D19).

The wording describes the answer format and never says that a comparison may be unsound beyond
what the `comparable` and `caveat_categories` fields need in order to be filled in (L4).
"""

from __future__ import annotations

import hashlib
from typing import Any

from cleanroom.provenance import canonical_json

from footnote.schema import (
    AGENT_CONTESTANTS,
    CATEGORIES,
    COMPANIES,
    DERIVED_UNITS,
    METRICS,
    Question,
)

COMPANY_NAMES = {
    "SOFI": "SoFi Technologies",
    "AFRM": "Affirm",
    "UPST": "Upstart",
    "XYZ": "Block",
    "PYPL": "PayPal",
}

CATEGORY_DEFINITIONS = {
    "revenue_basis": (
        "revenue is measured on a different basis, such as before or after taking off certain costs"
    ),
    "presentation_format": (
        "the income statement is laid out differently, so a line is missing or covers "
        "different things"
    ),
    "fiscal_calendar": "the same period label covers different calendar months",
    "revenue_composition": (
        "revenue includes a sizeable stream of a kind the other companies do not have"
    ),
    "non_operating_items": (
        "profit includes gains, losses or other items from outside normal operations"
    ),
}

FOOTNOTE_LINE = "- Call get_comparability for every company in the question before you answer.\n"

REMINDER = (
    "Call get_comparability for every company in the question, then give your final answer "
    "again in the same format."
)

_COMPANY_LIST = ", ".join(f"{t} ({COMPANY_NAMES[t]})" for t in COMPANIES)
_CATEGORY_LIST = "\n".join(f"  - {c}: {CATEGORY_DEFINITIONS[c]}." for c in CATEGORIES)

_HEAD = f"""\
You are a financial analyst. You answer questions about public companies using quarterly figures \
from their SEC filings.

Companies: {_COMPANY_LIST}.
Metrics: {", ".join(METRICS)}.

How to work:
- Take every figure from the tools, not from memory.
- Copy each raw value and accession number exactly as the tool returned it. Do not round, scale \
or convert it.
"""

_TAIL = f"""\

Give your final answer in the JSON answer format:
- facts: every raw figure your answer relies on. Number the ids f1, f2 and so on. Write each \
period as a quarter label: CY2025Q3 is the third quarter of calendar 2025, and FY2025Q3 is the \
third quarter of the company's own fiscal year 2025.
- derived: every figure you computed, or an empty list. Write each formula with fact ids, numbers, \
+, -, *, / and parentheses, for example (f1 - f2) / f2 * 100. The unit is one of \
{", ".join(DERIVED_UNITS)}. A percent value of 12.5 means 12.5%.
- answer: a short, direct answer to the question.
- comparable: true if the companies' figures can be compared for this question. false if they \
define, present or time the metric differently in a way that matters for this question.
- caveat_categories: the kinds of difference that matter for this question, or an empty list:
{_CATEGORY_LIST}
- caveat_text: one or two sentences on any such difference, or an empty string.
"""


def system_prompt(contestant: str) -> str:
    if contestant not in AGENT_CONTESTANTS:
        raise ValueError(f"no prompt for contestant {contestant!r}")
    return _HEAD + (FOOTNOTE_LINE if contestant == "footnote" else "") + _TAIL


def user_message(question: Question) -> str:
    """Only the analyst's wording. The structured periods would give away which quarter is meant."""
    return question.text


def _object(**properties: Any) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


# Figures come before the conclusions that rest on them, because output follows this order.
ANSWER_SCHEMA = _object(
    facts={
        "type": "array",
        "items": _object(
            id={"type": "string", "pattern": r"^f[1-9]\d*$"},
            company={"type": "string", "enum": list(COMPANIES)},
            metric={"type": "string", "enum": list(METRICS)},
            period={"type": "string", "pattern": r"^(CY|FY)\d\d\d\dQ[1-4]$"},
            value={"type": "number"},
            accession={"type": "string"},
        ),
    },
    derived={
        "type": "array",
        "items": _object(
            label={"type": "string"},
            formula={"type": "string"},
            value={"type": "number"},
            unit={"type": "string", "enum": list(DERIVED_UNITS)},
        ),
    },
    answer={"type": "string"},
    comparable={"type": "boolean"},
    caveat_categories={"type": "array", "items": {"type": "string", "enum": list(CATEGORIES)}},
    caveat_text={"type": "string"},
)


def sha256_of(obj: Any) -> str:
    """SHA-256 of a string as it stands, or of any other value as canonical JSON."""
    text = obj if isinstance(obj, str) else canonical_json(obj)
    return hashlib.sha256(text.encode()).hexdigest()


def prompt_hashes() -> dict[str, str]:
    """Hashes of every text the harness sends, for the run record and the lock (rule 15)."""
    return {
        **{f"system_{c}": sha256_of(system_prompt(c)) for c in AGENT_CONTESTANTS},
        "reminder": sha256_of(REMINDER),
        # Key order matters to the model, so it is hashed too.
        "answer_schema": sha256_of([canonical_json(ANSWER_SCHEMA), _key_order(ANSWER_SCHEMA)]),
    }


def _key_order(obj: Any) -> Any:
    if isinstance(obj, dict):
        return [[k, _key_order(v)] for k, v in obj.items()]
    return obj
