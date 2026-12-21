"""Draw the held-out trap category and split the draft table around it (D35, D39).

Owner commands and scoring only. Nothing an agent, a tool, a prompt or the table rule can
reach may import this module; tests/test_holdout.py checks that.

The order is: finish the draft, announce the draw, push the announcement, wait for the named
beacon round, split. The seed is public randomness that did not exist when the draft and the
eligible list were fixed, so nobody can try seeds until one suits.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml
from cleanroom.provenance import file_sha256

from footnote.comparability import FIELDS, NONE, Table, is_sealed, parse_table, read_yaml, to_raw
from footnote.schema import COMPANIES

# Categories whose evidence does not show in the data tools (D35).
ELIGIBLE = ("revenue_basis", "revenue_composition", "non_operating_items")

# drand "quicknet", the League of Entropy's public beacon. Round 1 was at GENESIS.
CHAIN = "52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971"
GENESIS = 1692803367
PERIOD_SECONDS = 3
BEACON_URL = f"https://api.drand.sh/{CHAIN}/public/{{round}}"

# Time to push the announcement and let a third party (the CI run) date it.
MIN_LEAD = timedelta(hours=1)
DRAW_TAG = "footnote-holdout-v1"


class HoldoutError(ValueError):
    """The draw or the split breaks a rule in D35 or D39."""


@dataclass(frozen=True)
class Holdout:
    category: str
    draw: Mapping[str, Any]
    table: Table  # the held-out field only


def draw_category(eligible: Iterable[str], seed: str) -> str:
    """Pick the category whose SHA-256 with the seed is smallest.

    The list order cannot matter, and the result does not depend on a Python version.
    """
    pool = list(eligible)
    if len(pool) < 2 or len(set(pool)) != len(pool) or set(pool) - set(ELIGIBLE):
        raise HoldoutError(f"the draw needs two or more different categories from {ELIGIBLE}")
    if not isinstance(seed, str) or not re.fullmatch(r"[0-9a-f]{64}", seed):
        raise HoldoutError("the seed must be 64 lower-case hex characters")
    return min(pool, key=lambda c: hashlib.sha256(f"{DRAW_TAG}|{seed}|{c}".encode()).hexdigest())


def round_at(when: datetime) -> int:
    """The first beacon round published at or after `when`."""
    elapsed = int(when.timestamp()) - GENESIS
    return max(0, -(-elapsed // PERIOD_SECONDS)) + 1


def round_time(number: int) -> datetime:
    return datetime.fromtimestamp(GENESIS + (number - 1) * PERIOD_SECONDS, UTC)


def shared_evidence(table: Table) -> list[str]:
    """Pairs of fields where one could give the other away if the other is held out.

    Two signs are checked: the same filing section or quote, and one field's text using a
    value word of the other. Read the list and reword before announcing the draw. An empty
    list does not prove the fields are independent.
    """
    out = []
    drawable = [f for f in table.fields if FIELDS[f] in ELIGIBLE]
    for company, entries in table.companies.items():
        for hidden in drawable:
            h = entries[hidden]
            for kept in (f for f in table.fields if f != hidden):
                k = entries[kept]
                where = f"{company}: {kept} may reveal {hidden}"
                same_place = (h.citation.accession, h.citation.section) == (
                    k.citation.accession,
                    k.citation.section,
                )
                if same_place or h.citation.quote == k.citation.quote:
                    out.append(f"{where}, same filing section or quote")
                text = f"{k.description} {k.citation.quote}".lower()
                for word in (w for w in h.value if w != NONE):
                    if word.replace("_", " ") in text:
                        out.append(f"{where}, its text says {word.replace('_', ' ')!r}")
    return out


def announce_draw(
    draft_path: str | Path,
    out_path: str | Path,
    draw_at: datetime,
    dropped: Mapping[str, str] | None = None,
    excluded: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Fix the draft, the eligible list and the beacon round. Commit and push the result.

    `dropped` gives a reason for each category the filings did not support (D11). `excluded`
    gives a reason for each category kept in the table but left out of the draw, for example
    too little support for 4 questions.
    """
    dropped, excluded = dict(dropped or {}), dict(excluded or {})
    now = now or datetime.now(UTC)
    if draw_at.tzinfo is None or draw_at - now < MIN_LEAD:
        raise HoldoutError(f"draw_at needs a time zone and must be at least {MIN_LEAD} away")
    present = {FIELDS[f] for f in _load_draft(draft_path).fields}
    if present | set(dropped) != set(FIELDS.values()) or present & set(dropped):
        absent = sorted(set(FIELDS.values()) - present)
        raise HoldoutError(f"`dropped` must give a reason for exactly the absent fields: {absent}")
    if set(excluded) - (present & set(ELIGIBLE)):
        raise HoldoutError("`excluded` may name only drawable categories that are in the draft")
    if not all(isinstance(r, str) and r.strip() for r in (*dropped.values(), *excluded.values())):
        raise HoldoutError("every dropped or excluded category needs a written reason")
    eligible = sorted((present & set(ELIGIBLE)) - set(excluded))
    if len(eligible) < 2:
        raise HoldoutError("fewer than two categories are left to draw from; this needs a decision")
    number = round_at(draw_at)
    record = {
        "draft_sha256": file_sha256(draft_path),
        "eligible": eligible,
        "dropped": dropped,
        "excluded": excluded,
        "draw_tag": DRAW_TAG,
        "chain": CHAIN,
        "round": number,
        "round_time_utc": round_time(number).isoformat(),
        "announced_utc": now.isoformat(),
    }
    _write_new(out_path, json.dumps(record, indent=2, sort_keys=True) + "\n")
    return record


def split_draft(
    draft_path: str | Path,
    announcement_path: str | Path,
    beacon: Mapping[str, Any],
    table_path: str | Path,
    holdout_path: str | Path,
) -> dict[str, str]:
    """Run the announced draw, write both files once, and return their SHA-256 hashes.

    `beacon` is the JSON the beacon returned for the announced round. The return value does
    not name the category, so it is safe to print and commit.
    """
    if not is_sealed(holdout_path) or is_sealed(table_path):
        raise HoldoutError("the held-out file goes in a sealed folder and the table does not")
    if existing := [str(p) for p in (table_path, holdout_path) if Path(p).exists()]:
        raise HoldoutError(f"refusing to overwrite {existing}")
    plan = json.loads(Path(announcement_path).read_text(encoding="utf-8"))
    if (plan["chain"], plan["draw_tag"]) != (CHAIN, DRAW_TAG):
        raise HoldoutError("the announcement names a different beacon or draw rule")
    if file_sha256(draft_path) != plan["draft_sha256"]:
        raise HoldoutError("the draft changed after the draw was announced")
    seed = _seed(beacon, plan["round"])
    category = draw_category(plan["eligible"], seed)

    full = to_raw(_load_draft(draft_path))
    (name,) = (f for f, c in FIELDS.items() if c == category)
    kept = _select(full, lambda f: f != name)
    held = {
        "holdout_version": 1,
        "category": category,
        "draw": {
            "seed": seed,
            "eligible": plan["eligible"],
            "chain": plan["chain"],
            "round": plan["round"],
            "draw_tag": plan["draw_tag"],
            "draft_sha256": plan["draft_sha256"],
            "announcement_sha256": file_sha256(announcement_path),
        },
        "table": _select(full, lambda f: f == name),
    }
    parse_table(kept)
    _parse_holdout(held)
    _write_new(holdout_path, _dump(held))
    _write_new(table_path, _dump(kept))
    return {
        "draft": plan["draft_sha256"],
        "table": file_sha256(table_path),
        "holdout": file_sha256(holdout_path),
        "announcement": held["draw"]["announcement_sha256"],
    }


def load_holdout(path: str | Path) -> Holdout:
    """Read holdout.yaml and check that its recorded draw gives its category."""
    return _parse_holdout(read_yaml(path))


def _parse_holdout(raw: Any) -> Holdout:
    if not isinstance(raw, dict) or set(raw) != {"holdout_version", "category", "draw", "table"}:
        raise HoldoutError("not a holdout file")
    table = parse_table(raw["table"])
    if [FIELDS[f] for f in table.fields] != [raw["category"]]:
        raise HoldoutError("the held-out fields do not match the recorded category")
    if draw_category(raw["draw"]["eligible"], raw["draw"]["seed"]) != raw["category"]:
        raise HoldoutError("the recorded seed does not give the recorded category")
    return Holdout(raw["category"], raw["draw"], table)


def _load_draft(path: str | Path) -> Table:
    if not is_sealed(path):
        raise HoldoutError("keep the full draft in a sealed folder; it shows the held-out category")
    return parse_table(read_yaml(path))


def _seed(beacon: Mapping[str, Any], expected_round: int) -> str:
    """The round's randomness, after checking it is the announced round and not mistyped.

    drand defines randomness as the SHA-256 of the signature. The signature itself is not
    verified here; anyone can fetch the same round and compare.
    """
    if beacon.get("round") != expected_round:
        raise HoldoutError(f"need beacon round {expected_round}, got {beacon.get('round')!r}")
    signature, randomness = beacon.get("signature"), beacon.get("randomness")
    if not isinstance(signature, str) or not re.fullmatch(r"([0-9a-f]{2})+", signature):
        raise HoldoutError("the beacon reply has no usable signature")
    if hashlib.sha256(bytes.fromhex(signature)).hexdigest() != randomness:
        raise HoldoutError("the beacon's randomness is not the hash of its signature")
    return randomness


def _select(raw: Mapping[str, Any], keep: Any) -> dict[str, Any]:
    return {
        "version": raw["version"],
        "vocabulary": {f: words for f, words in raw["vocabulary"].items() if keep(f)},
        "companies": {
            c: {f: e for f, e in raw["companies"][c].items() if keep(f)} for c in COMPANIES
        },
    }


def _dump(data: Mapping[str, Any]) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)


def _write_new(path: str | Path, text: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    try:
        # LF on every system, because the bytes are hashed.
        with Path(path).open("x", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except FileExistsError:
        raise HoldoutError(f"refusing to overwrite {path}") from None
