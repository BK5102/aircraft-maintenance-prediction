"""The held-out draw and split (D35, D39). Every table and seed here is synthetic."""

from __future__ import annotations

import ast
import hashlib
import itertools
import json
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest
import yaml
from cleanroom.provenance import file_sha256

from footnote import holdout
from footnote.comparability import FIELDS, TableError, entry_for_agent, load_table, parse_table
from footnote.config import ROOT
from footnote.holdout import (
    ELIGIBLE,
    HoldoutError,
    announce_draw,
    draw_category,
    load_holdout,
    round_at,
    round_time,
    shared_evidence,
    split_draft,
)
from footnote.schema import COMPANIES, METRICS

NOW = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(hours=24)


# Synthetic content. The accessions, words and quotes are invented and describe no real filing.
def raw_table() -> dict:
    words = {
        "revenue_basis": ["full_ticket", "fee_only"],
        "presentation_format": ["step_layout"],
        "revenue_components": ["token_sales", "ticket_fees"],
        "non_operating_items": ["kite_gains"],
    }
    companies = {}
    for company in COMPANIES:
        values = {
            "revenue_basis": "full_ticket" if company == "XYZ" else "fee_only",
            "presentation_format": "step_layout",
            "fiscal_year_end": "06-30" if company == "AFRM" else "12-31",
            "revenue_components": ["token_sales" if company == "XYZ" else "ticket_fees"],
            "non_operating_items": ["kite_gains"],
        }
        companies[company] = {
            field: {
                "value": value,
                "description": f"Invented description {i}.",
                "category": FIELDS[field],
                "affects": list(METRICS),
                "citation": {
                    "accession": f"0000000000-00-00000{i}",
                    "section": f"Invented section {i}",
                    "quote": f"Invented quote {i}.",
                },
            }
            for i, (field, value) in enumerate(values.items())
        }
    vocabulary = {f: {w: "Invented meaning." for w in ws} for f, ws in words.items()}
    return {"version": 1, "vocabulary": vocabulary, "companies": companies}


def seed(i: int) -> str:
    return hashlib.sha256(f"synthetic {i}".encode()).hexdigest()


def reply(number: int, i: int = 0) -> dict:
    signature = f"{i:08x}"
    return {
        "round": number,
        "signature": signature,
        "randomness": hashlib.sha256(bytes.fromhex(signature)).hexdigest(),
    }


@pytest.fixture
def paths(tmp_path):
    sealed = tmp_path / "comparability" / "sealed"
    sealed.mkdir(parents=True)
    draft = sealed / "draft.yaml"
    draft.write_text("# a private note\n" + yaml.safe_dump(raw_table()), encoding="utf-8")
    return {
        "draft_path": draft,
        "announcement_path": sealed.parent / "draw_announcement.json",
        "table_path": sealed.parent / "companies.yaml",
        "holdout_path": sealed / "holdout.yaml",
    }


def announce(paths, **kwargs):
    return announce_draw(paths["draft_path"], paths["announcement_path"], LATER, now=NOW, **kwargs)


# The draw


def test_the_draw_ignores_list_order():
    for i in range(50):
        assert len({draw_category(p, seed(i)) for p in itertools.permutations(ELIGIBLE)}) == 1


def test_the_draw_can_be_redone_by_hand():
    s = seed(0)
    digests = {
        c: hashlib.sha256(f"footnote-holdout-v1|{s}|{c}".encode()).hexdigest() for c in ELIGIBLE
    }
    assert draw_category(ELIGIBLE, s) == min(digests, key=digests.get)


def test_each_category_is_drawn_about_a_third_of_the_time():
    counts = Counter(draw_category(ELIGIBLE, seed(i)) for i in range(6000))
    assert all(1850 < counts[c] < 2150 for c in ELIGIBLE)  # 2000 expected, SD about 37


def test_removing_a_category_that_lost_does_not_change_the_draw():
    for i in range(50):
        winner = draw_category(ELIGIBLE, seed(i))
        for loser in set(ELIGIBLE) - {winner}:
            assert draw_category(set(ELIGIBLE) - {loser}, seed(i)) == winner


@pytest.mark.parametrize(
    "pool",
    [
        [],
        ["revenue_basis"],
        ["revenue_basis", "revenue_basis"],
        ["revenue_basis", "fiscal_calendar"],
        ["revenue_basis", "presentation_format"],
    ],
)
def test_the_draw_rejects_a_bad_pool(pool):
    with pytest.raises(HoldoutError, match="two or more different"):
        draw_category(pool, seed(0))


@pytest.mark.parametrize("bad", [42, "42", "", seed(0).upper(), seed(0) + "\n"])
def test_the_draw_rejects_a_hand_made_seed(bad):
    with pytest.raises(HoldoutError, match="64 lower-case hex"):
        draw_category(ELIGIBLE, bad)


def test_round_numbers_follow_the_beacon_clock():
    genesis = datetime.fromtimestamp(holdout.GENESIS, UTC)
    assert round_at(genesis) == 1
    assert round_at(genesis + timedelta(seconds=1)) == 2
    assert round_at(genesis + timedelta(seconds=3)) == 2
    for number in (1, 2, 1_000_000):
        assert round_at(round_time(number)) == number


def test_a_real_beacon_reply_passes_the_hash_check():
    # Public round 1000000 of drand quicknet, fetched 2026-12-18. Already past, so unusable here.
    real = {
        "round": 1000000,
        "randomness": "b22aad4794f7451896f7a371aa46106fd84d919f3f569acd5b2fddf1d1440af3",
        "signature": "83ad29e4c409f9470fc2ef02f90214df49e02b441a1a241a82d622d9f608ef98"
        "fd8b11a029f1bee9d9e83b45088abe72",
    }
    assert holdout._seed(real, 1000000) == real["randomness"]


# The announcement


def test_the_announcement_fixes_the_draft_the_pool_and_a_future_round(paths):
    record = announce(paths)
    assert record["draft_sha256"] == file_sha256(paths["draft_path"])
    assert record["eligible"] == sorted(ELIGIBLE)
    assert round_time(record["round"]) >= LATER
    assert json.loads(paths["announcement_path"].read_text(encoding="utf-8")) == record
    with pytest.raises(HoldoutError, match="refusing to overwrite"):
        announce(paths)


@pytest.mark.parametrize(
    "when", [NOW - timedelta(days=1), NOW + timedelta(minutes=59), LATER.replace(tzinfo=None)]
)
def test_a_round_that_is_past_or_too_soon_is_refused(paths, when):
    with pytest.raises(HoldoutError, match="draw_at"):
        announce_draw(paths["draft_path"], paths["announcement_path"], when, now=NOW)


def test_leaving_a_category_out_of_the_draw_needs_a_reason(paths):
    with pytest.raises(HoldoutError, match="written reason"):
        announce(paths, excluded={"revenue_basis": " "})
    with pytest.raises(HoldoutError, match="drawable"):
        announce(paths, excluded={"fiscal_calendar": "Invented."})
    with pytest.raises(HoldoutError, match="fewer than two"):
        announce(paths, excluded={"revenue_basis": "a", "non_operating_items": "b"})
    record = announce(paths, excluded={"revenue_basis": "Invented reason."})
    assert record["eligible"] == ["non_operating_items", "revenue_composition"]


def test_a_dropped_category_must_be_declared(paths):
    raw = raw_table()
    del raw["vocabulary"]["non_operating_items"]
    for entries in raw["companies"].values():
        del entries["non_operating_items"]
    paths["draft_path"].write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(HoldoutError, match="non_operating_items"):
        announce(paths)
    record = announce(paths, dropped={"non_operating_items": "Invented reason."})
    assert record["eligible"] == ["revenue_basis", "revenue_composition"]


def test_the_draft_must_live_in_a_sealed_folder(paths, tmp_path):
    loose = tmp_path / "draft.yaml"
    loose.write_text(yaml.safe_dump(raw_table()), encoding="utf-8")
    with pytest.raises(HoldoutError, match="sealed folder"):
        announce_draw(loose, paths["announcement_path"], LATER, now=NOW)


# The split


@pytest.mark.parametrize("category", ELIGIBLE)
def test_the_split_moves_one_category_and_hides_which(paths, category):
    number = announce(paths)["round"]
    drawn = (
        reply(number, i)
        for i in range(99)
        if draw_category(ELIGIBLE, reply(number, i)["randomness"]) == category
    )
    hashes = split_draft(**paths, beacon=next(drawn))

    table, held = load_table(paths["table_path"]), load_holdout(paths["holdout_path"])
    (field,) = (f for f, c in FIELDS.items() if c == category)
    assert held.category == category
    assert held.table.fields == (field,)
    assert table.fields == tuple(f for f in FIELDS if f != field)
    full = parse_table(raw_table())
    for c in COMPANIES:
        assert {**table.companies[c], **held.table.companies[c]} == full.companies[c]

    public = paths["table_path"].read_text(encoding="utf-8")
    shown = public + json.dumps([entry_for_agent(table, c) for c in COMPANIES]) + str(hashes)
    for word in (category, field, "private note", "seed", "eligible", "holdout_version"):
        assert word not in shown

    assert hashes["table"] == file_sha256(paths["table_path"])
    assert hashes["holdout"] == file_sha256(paths["holdout_path"])
    assert b"\r" not in paths["table_path"].read_bytes() + paths["holdout_path"].read_bytes()


def test_the_split_runs_once(paths):
    number = announce(paths)["round"]
    split_draft(**paths, beacon=reply(number))
    before = paths["holdout_path"].read_bytes()
    with pytest.raises(HoldoutError, match="refusing to overwrite"):
        split_draft(**paths, beacon=reply(number, 1))
    paths["table_path"].unlink()
    with pytest.raises(HoldoutError, match="refusing to overwrite"):
        split_draft(**paths, beacon=reply(number, 1))
    assert paths["holdout_path"].read_bytes() == before
    assert not paths["table_path"].exists()


def test_the_split_refuses_a_changed_draft(paths):
    number = announce(paths)["round"]
    with paths["draft_path"].open("a", encoding="utf-8") as f:
        f.write("# edited\n")
    with pytest.raises(HoldoutError, match="draft changed"):
        split_draft(**paths, beacon=reply(number))
    assert not paths["holdout_path"].exists()


def test_the_split_refuses_another_round_or_a_mistyped_reply(paths):
    number = announce(paths)["round"]
    with pytest.raises(HoldoutError, match="need beacon round"):
        split_draft(**paths, beacon=reply(number + 1))
    with pytest.raises(HoldoutError, match="not the hash of its signature"):
        split_draft(**paths, beacon=reply(number) | {"randomness": seed(1)})
    with pytest.raises(HoldoutError, match="no usable signature"):
        split_draft(**paths, beacon={"round": number, "randomness": seed(1)})


def test_the_split_refuses_the_wrong_folders(paths):
    number = announce(paths)["round"]
    swapped = paths | {"holdout_path": paths["table_path"], "table_path": paths["holdout_path"]}
    with pytest.raises(HoldoutError, match="sealed folder"):
        split_draft(**swapped, beacon=reply(number))


def test_load_holdout_rejects_an_edited_draw(paths):
    number = announce(paths)["round"]
    split_draft(**paths, beacon=reply(number))
    good = yaml.safe_load(paths["holdout_path"].read_text(encoding="utf-8"))
    other = next(c for c in ELIGIBLE if c != good["category"])
    paths["holdout_path"].write_text(yaml.safe_dump(good | {"category": other}), encoding="utf-8")
    with pytest.raises(HoldoutError, match="do not match"):
        load_holdout(paths["holdout_path"])
    fake = next(s for s in map(seed, range(99)) if draw_category(ELIGIBLE, s) == other)
    edited = good | {"draw": good["draw"] | {"seed": fake}}
    paths["holdout_path"].write_text(yaml.safe_dump(edited), encoding="utf-8")
    with pytest.raises(HoldoutError, match="does not give"):
        load_holdout(paths["holdout_path"])


def test_shared_evidence_points_at_fields_that_give_each_other_away():
    raw = raw_table()
    assert shared_evidence(parse_table(raw)) == []
    raw["companies"]["XYZ"]["revenue_basis"]["description"] = "Records token sales in full."
    cited = raw["companies"]["SOFI"]
    cited["revenue_basis"]["citation"] |= {
        k: cited["presentation_format"]["citation"][k] for k in ("accession", "section")
    }
    assert shared_evidence(parse_table(raw)) == [
        "SOFI: presentation_format may reveal revenue_basis, same filing section or quote",
        "XYZ: revenue_basis may reveal revenue_components, its text says 'token sales'",
    ]


# Nothing agent-facing can reach it


def imports(module: str) -> set[str]:
    """Every footnote module the given one imports, directly or through others."""
    found: set[str] = set()
    queue = [module]
    while queue:
        name = queue.pop()
        base = ROOT / "src" / name.replace(".", "/")
        path = base / "__init__.py" if base.is_dir() else base.with_suffix(".py")
        if name in found or not path.is_file():  # no file: a function or class, not a module
            continue
        found.add(name)
        package = name if base.is_dir() else name.rpartition(".")[0]
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                source = node.module or ""
                if node.level:
                    parts = package.split(".")
                    parts = parts[: len(parts) - node.level + 1]
                    source = ".".join([*parts, *filter(None, [source])])
                names = [source, *(f"{source}.{a.name}" for a in node.names)]
            queue += [n for n in names if n.split(".")[0] == "footnote"]
    return found


def agent_facing() -> list[str]:
    src = ROOT / "src"
    files = sorted((src / "footnote" / "agents").glob("**/*.py"))
    names = [f.relative_to(src).with_suffix("").as_posix() for f in files]
    agents = [n.removesuffix("/__init__").replace("/", ".") for n in names]
    return [*agents, "footnote.comparability", "footnote.references", "footnote.schema"]


def test_the_import_walker_sees_real_imports():
    assert {"footnote.comparability", "footnote.schema"} <= imports("footnote.holdout")


@pytest.mark.parametrize("module", agent_facing())
def test_agent_facing_code_cannot_reach_the_holdout_loader_or_the_scorer(module):
    reached = imports(module)
    assert module in reached
    assert "footnote.holdout" not in reached
    assert not any(name.startswith("footnote.scoring") for name in reached)


def test_importing_the_table_and_the_rule_does_not_load_the_holdout_module():
    code = (
        "import sys, footnote.comparability, footnote.references;"
        "print([m for m in sys.modules if 'holdout' in m or 'scoring' in m])"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


def test_agent_code_does_not_name_the_sealed_table_files():
    for path in (ROOT / "src" / "footnote" / "agents").glob("**/*.py"):
        text = path.read_text(encoding="utf-8")
        assert "holdout.yaml" not in text and "comparability/sealed" not in text, path


def test_the_table_loader_cannot_open_the_sealed_files(paths):
    number = announce(paths)["round"]
    split_draft(**paths, beacon=reply(number))
    for sealed in (paths["holdout_path"], paths["draft_path"]):
        with pytest.raises(TableError):
            load_table(sealed)
