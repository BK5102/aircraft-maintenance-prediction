# Changelog

What was done, by date. Newest at the top. Decisions (Dn) are in `docs/decisions.md`, risks (Ln) in the README register.

## 2026-12-20

### The SEC snapshot (2026-12-20)

- CIKs from the SEC ticker file: SOFI 1818874, AFRM 1820953, UPST 1647639, XYZ 1512673, PYPL 1633917. Fiscal year ends from the 10-K periods in the data: June for Affirm, December for the rest.
- Snapshot frozen on 2026-12-20: 5 company-facts files, 71,349 facts, checksums in `data/checksums.sha256`. A second load added nothing.
- The profile answers the open data questions: one fact per company, tag, unit and frame; no segment facts; the framed fact is always the last filed one; no discrete fourth quarter in the window, so each company has two derived quarters.
- The first build with a proposed tag map stops twice. SoFi has no operating income line (D83 is the open question). SoFi restated its 2024 nine-month noninterest expense from 1,767.3 to 1,742.5 million dollars, while the 2024 full year stayed at 2,409.8 million, so the derived fourth quarter would mix vintages (D47, D48). Both wait for the owner.

### Review of D45 to D115, and plan changes

A review checked the build decisions against the code. Four promises were not kept, and one claim was wrong. The owner approved five plan changes. Still no real data, question or label.

- **Fixed (D116 to D118).** The report now prints the category counts and the held-out name count it had promised. `label --rerun` compares two labeler runs. A written procedure covers a scoring bug found after the sealed run.
- **H2 (D119, D120).** The first condition needs a drop of two questions' worth, approved by the owner. If the baseline makes fewer errors than that, H2 reads "not supported (not testable)". The claim that more questions fix luck was wrong and is corrected.
- **Causes (D121).** Every difference names its cause, at most 4 traps per cause. The report shows results by cause and with each cause left out.
- **Negative H1 (D122)** is reported first, as a result. **Labeler pilot (D123):** `label --limit 2` times it first.

Tests: 843, offline. New risks: L57 and L58. Next: `SEC_USER_AGENT`, then the download.

## 2026-12-19

### Days 2 to 5: code built ahead of the data (2026-12-18 and 2026-12-19)

Built and tested on invented data only. No SEC data was downloaded, no table, question or label was written, no model was called, and no checkpoint was passed (D45).

- **Data layer (D46 to D53).** Quarter labels from dates, the derived fourth quarter, seven checks that stop the build, cited allowlists that must be in use, and a reconciliation the owner types by hand.
- **Comparability table (D54 to D60).** A loader that refuses uncited or pair-level text, a held-out draw that uses a public random number announced first, and the three reference contestants.
- **Sandbox (D61 to D67).** DuckDB's own settings stopped file reads but leaked the database path, and its interrupt let one query run 45 seconds. The agents' SQL now runs in a separate process that is killed at 10 seconds, after its parse tree is checked against an allowlist.
- **Agents (D68 to D76).** Tool loop, structured answers, recordings, and a cost guard that reserves the worst case before each call.
- **Scoring (D77 to D89).** Materiality rule and tiers, label re-derivation, value matching, an exact formula parser.
- **Labels and sealing (D90 to D99).** The split, agreement on frozen first labels, the blind labeler, and a lock that allows one sealed run in total.
- **Statistics (D100 to D110).** Pass rules, intervals, fragility counts, the fixed-order report, and a simulation of the rules themselves.
- **Joining it up (D111 to D115).** 20 new commands, an end-to-end dev test, and a full rehearsal of the sealed run in a throwaway repository.

What the checks turned up:
- **H2 can pass by luck** 3% to 23% of the time when the agents are identical. The rule is unchanged. The owner decides before the lock.
- **Closer prior work exists.** FinVerify (November 2026) already names comparability as an error type. The README's claim is narrower now.
- **Block's bitcoin example is verified** from its own documents. The Vals AI figure is verified for a newer version of that benchmark.
- **Corrections to the plan:** the split comes after settlement, the 5% rerun must move labels both ways, the held-out name can be inferred, and labeler reruns are promised on the same computer only.

Tests: 832, offline. New risks: L29 to L56. Next: `TODO.md`, starting with `SEC_USER_AGENT`.

## 2026-11-28

### Day 1: sources, scaffold, ingestion (in progress)

Done:
- **Sources verified (D31).** Every claim from the kickoff notes was checked against its source; the log with quotes is `docs/sources.md`.
  - The premise holds: NumTrace audits provenance within single filings, and Fin-RATE scores correctness but not whether a comparison was valid.
  - The Vals AI figure (69.47%) was contradicted by the leaderboard (64.37% top score on 4 Jun 2026) and dropped.
  - Fin-RATE's wording and one attribution in FinVerBench were corrected.
  - Three claims (Macabacus, DISE dates, SEC staff on custom tags) are confirmed through secondary sources only.
  - The README's "Why it matters" and "Related work" now use only verified wording.
- **Scaffold (D30).**
  - `pyproject.toml` with uv, ruff, pytest and Cleanroom v0.2 from the Tells repo (D29).
  - `.env.example`, `.gitignore`, `configs/default.yaml`, `data/README.md`.
  - GitHub Actions CI on Python 3.12 with no network calls. CI passed on commit `9fd89f4`.
- **Ingestion (D2 to D5, D44).**
  - A polite SEC client: refuses to run without a contact User-Agent and refuses the `.env.example` placeholder; at most 4 requests per second; retries on 429 and 5xx.
  - Commands: `footnote ciks`, `download`, `verify`, `load`.
  - The snapshot is checked to be JSON before it is written, is never overwritten, and its checksums cannot be recorded twice.
  - `raw_facts` keeps every fact with its exact original value as text, and records the source file and its hash. Loads skip accessions already stored.
- **Tests.** 18 offline tests on synthetic fixtures. They cover the CIK lookup, User-Agent rules, request spacing, retries, the frozen snapshot, checksum tampering, exact values, double loads and incremental loads.
- **New risk:** L28 (synthetic fixtures may differ from real files).

Left for day 1:
- The owner sets `SEC_USER_AGENT` in `.env` (blocking).
- Look up and record the five CIKs and the date checked.
- Set the freeze date.
- Download and checksum the snapshot, then load `raw_facts`.
- Add a trimmed real fixture.
- Note what the real data shows about segment facts, discrete Q4 values and frames.

### Day 0: plan and decisions

- Wrote `PROMPT.md` (the kickoff prompt verbatim, how it was interpreted, reusable working prompts), `PLAN.md`, `CLAUDE.md`, `README.md` and `docs/decisions.md`.
- **D1 to D32:** the design. Scope, data source, storage, cleaning, comparability table, questions, agents, sandboxed tools, scoring, statistics, sealing, tooling.
- **D33 to D37:** the circularity safeguards.
  - H2 is framed as a knowledge-layer claim, with a fixed reporting order.
  - The table is frozen before the questions are written, and labels come from filings only.
  - One trap category is held out of the table (34 questions and a descriptive H3).
  - A blind second labeler, and threshold sensitivity reruns.
- **D38 to D40:**
  - An open-weight model and a mechanical re-derivation replace the human labeler.
  - Sealed test files stay out of git until the sealed run.
  - Private notes stay out of the repo.
- **D41 to D43:**
  - Fragility counts (how many wrong labels would overturn each conclusion).
  - Label confidence tiers set by rule before sealing.
  - Expert review as the last option, on set triggers only.
- Risk register L1 to L27.
- **Checkpoint 0:** the owner approved the plan.
