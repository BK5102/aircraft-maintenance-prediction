# START HERE

footnote checks whether an AI analyst agent notices when two fintech companies' numbers are not comparable, even when every number is cited correctly. Read `README.md` for the question, the design and its limits.

**Current state (2026-12-19):** the code for days 1 to 5 is built and tested on invented data. The SEC snapshot has not been downloaded, and there are no agent runs or results. If you are the owner, go to `TODO.md`. See `CHANGELOG.md` for details.

## Setup

You need [uv](https://docs.astral.sh/uv/) and Git. Python 3.12 is installed by uv if missing.

```
git clone https://github.com/BK5102/footnote.git
cd footnote
uv sync
uv run pytest -q          # offline tests, no keys needed (a few minutes)
```

## Get the data

The SEC asks automated clients to identify themselves with a name and contact email.

1. Copy `.env.example` to `.env` (gitignored).
2. Set `SEC_USER_AGENT` in `.env` to your own project name and email. The placeholder is refused.
3. Run, in order:

```
uv run footnote ciks        # look up the five companies' CIKs
uv run footnote download    # take the frozen snapshot (needs snapshot.freeze_date and CIKs in configs/default.yaml)
uv run footnote verify      # check the files against data/checksums.sha256
uv run footnote load        # load them into data/footnote.duckdb (table raw_facts)
```

A download on a different date gives different files. Compare your checksums with `data/checksums.sha256` to see whether you have the same snapshot as the published results.

## See the whole path without any data

`tests/test_workflow.py` runs the real commands from invented filings to a scored dev report. `tests/test_rehearsal.py` runs the rest, from a draft table to a findings document, with a scripted API. Reading the second one top to bottom is the quickest way to understand the order of the project.

```
uv run pytest -q tests/test_workflow.py tests/test_rehearsal.py
```

## Where to read next

| File | What it is |
|---|---|
| `README.md` | The question, why it matters, the design table, threats to validity, the risk register |
| `PLAN.md` | What gets built, and the day plan with status |
| `docs/decisions.md` | Every design decision with pros, cons, alternatives and limits |
| `docs/sources.md` | Every cited claim and how it was verified |
| `docs/methods.md` | What was built, how, and why, step by step, with sources |
| `TODO.md` | What only the owner can do, in order, and the open questions |
| `CHANGELOG.md` | What was done, by date |
