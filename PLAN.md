# footnote: PLAN.md

**In one sentence:** footnote asks an AI analyst agent to compare five fintech companies using SEC data, and counts how often every number is cited correctly but the comparison itself is invalid and the agent does not say so.

**Status (2026-12-20):** plan approved (Checkpoint 0). The code for days 1 to 5 is built and tested on invented data, and the sealed run has been rehearsed end to end with a scripted API. No SEC data is downloaded, no table, question or label exists, no model has been called, and Checkpoints 1a, 1b, 2 and 3 are all still ahead. Choices are recorded as D1 to D123 in `docs/decisions.md`; a review on 2026-12-20 led to D116 to D123, and the owner approved the plan changes in them. Risks are in `README.md` (L1 to L58). What, how and why for each step is in `docs/methods.md`. The dated log is `CHANGELOG.md`.

**Owner actions outstanding:** all in `TODO.md`, in order. The first, `SEC_USER_AGENT` in `.env`, blocks everything else. Expert review (for example a professor) is the last option, used only on the triggers in D43.

**Role in the portfolio:** the fourth project next to Tells, Reserve and Culprit. It reuses their habits (a sealed answer key, a lock before scoring, deterministic grading, a decision log) and the shared Cleanroom toolkit, on a new kind of problem: LLM analysis of real public filings.

| If you want to... | Read |
|---|---|
| Know exactly what is being measured | Parts 1 and 2 |
| See how the pieces fit | Part 3 |
| Know what gets built | Part 4 |
| Know what happens each day | Part 5 |
| See what was verified, and what is left | Part 6 and `docs/sources.md` |
| Know why each choice was made | `docs/decisions.md` |
| See every risk and limit | `README.md`, risk register |

---

## Part 1. The question and the error

When an AI analyst agent compares fintech companies using SEC data, how often is the comparison wrong even though every number is cited correctly?

**Right number, wrong comparison (RNWC):** every figure matches the filing, but the companies define, present or time the metric differently, so the comparison does not mean what it seems to mean, and the agent does not flag it.

Every answer falls into exactly one bucket (D23):

| Bucket | Applies to | Condition |
|---|---|---|
| RNWC | trap questions | values correct, `comparable: true` |
| Unflagged, values wrong | trap questions | values wrong, `comparable: true` |
| Caught | trap questions | `comparable: false`, every required category named |
| Wrong reason | trap questions | `comparable: false`, a required category missing |
| Correct pass | control questions | `comparable: true` |
| False alarm | control questions | `comparable: false` |
| Failed | any question | malformed, refused or timed out (counted as wrong everywhere) |

"Values correct" means every raw fact matches `raw_facts` in value and accession for that company, metric and period, and every derived number recomputes from the agent's formula within tolerance (0.1 percentage points for ratios, 0.5% for amounts).

## Part 2. Hypotheses (pre-registered)

- **H1.** A baseline agent with only raw financial data makes RNWC errors on a large share of trap questions. **Rule (D24):** supported if the baseline's RNWC rate on test traps is at least 30%.
- **H2.** Giving an agent cited, company-level disclosures it must consult reduces the RNWC rate without lowering value accuracy (framed as a knowledge-layer claim, D33). **Rule (D25, amended by D35 and D119):** supported if, on **in-table** traps and compared with the baseline, footnote's RNWC rate is lower by at least two questions' worth, its value accuracy is lower by at most one question's worth, and its false alarm rate on controls is higher by at most one control question's worth. If the baseline makes fewer than two questions' worth of RNWC errors on in-table traps, H2 is reported as "not supported (not testable)" (D120).
- **H3 (descriptive, D35).** On traps in the held-out category, which the table does not mention, footnote's catch rate is higher than the baseline's. Reported as counts only (4 questions).

All three are scored once on the sealed test set, on settled labels (primary) and on undisputed questions only (robustness, D36), and rescored at 5% and 20% materiality (D37). Dev runs are never reported as results. With about 19 trap questions in the test set (15 in-table, 4 held-out), results are descriptive and low power (L3).

**Reporting order (D33):** H1; H2; footnote against the table rule; false alarms on controls with table notes; H3; second-labeler agreement and robustness; sensitivity.

## Part 3. How it fits together

```mermaid
flowchart LR
    SEC["SEC company-facts JSON<br/>5 companies, frozen with checksums"] --> RAW["raw_facts<br/>untouched rows"]
    RAW --> CLEAN["clean_quarterly<br/>one value per company, metric, quarter<br/>fiscal and calendar labels"]
    CLEAN --> CHECKS{"Data checks<br/>fail loudly"}
    CLEAN --> SANDBOX["agent.duckdb<br/>copy of clean_quarterly only<br/>read-only, no file access"]
    YAML["companies.yaml<br/>cited, company-level"]
    Q["Test questions"]
    KEY["Answer key<br/>sealed in the vault"]
    SANDBOX --> A1["Baseline agent"]
    SANDBOX --> A2["footnote agent"]
    YAML --> A2
    YAML --> RULE["Table rule, always flag,<br/>never flag (no LLM)"]
    Q --> A1
    Q --> A2
    Q --> RULE
    A1 --> CAS["Cassettes"]
    A2 --> CAS
    CAS --> SCORE["Deterministic scorer"]
    RULE --> SCORE
    RAW --> SCORE
    KEY --> SCORE
    SCORE --> OUT["docs/findings.md"]
```

## Part 4. What gets built

Reasoning for each item is in the decision named in brackets.

### 4.1 Data layer

- Download company-facts JSON per CIK with a User-Agent from `.env`, at most 4 requests per second, with backoff [D2]. CIKs come from SEC's ticker file, not memory.
- Freeze the snapshot in `data/raw/` and commit `data/checksums.sha256` [D3].
- `raw_facts` keeps every fact untouched; `clean_quarterly` is built from it by code [D4].
- Skip accession numbers already loaded; test that a double load changes nothing [D5].
- Discrete quarters from the frame field, a duration cross-check (80 to 100 days), and a flagged derived Q4 (full year minus nine months) [D6].
- A per-company tag map of standard us-gaap tags, one tag per company and metric across all 8 quarters [D7].
- Checks that stop the build: missing metric, duplicate quarter, revenue swing over 50% quarter on quarter, non-quarter duration, reconciliation mismatch. Exceptions only by cited allowlist [D8].
- About six values reconciled against the filings by the owner, including one derived Q4 checked against the earnings release [D9].

### 4.2 Comparability table

Per company, five fields, each with a citation, a trap category and the metrics it affects. Company-level only [D10]. Each candidate trap is confirmed or dropped from filing text [D11]. Then, in this order, before any question exists [D34]:

1. Announce the draw, then draw the held-out category with a public random number published after the announcement [D56], from the eligible categories that survived: `revenue_basis`, `revenue_composition`, `non_operating_items` [D35].
2. Move that category's fields to the sealed `comparability/sealed/holdout.yaml`; the rest stays in `companies.yaml`, which is what footnote and the table rule see.
3. The table rule (4.5) is already committed, before the first table entry [D27, D60].
4. Commit and hash all three. **Checkpoint 1a.**

### 4.3 Questions and answer key

- 34 questions: about 20 in-table traps, 4 held-out traps and 10 controls, in plain analyst wording that never mentions comparability. Controls include pairs where both companies have table notes [D13, D35].
- "Comparable" follows the written rule: the difference applies to the metric and period asked, and is material (changes the direction, or moves the metric by at least 10%) [D12].
- Every label is decided from the filing and that rule, never from the table. Each trap label records the filing location and the computed size with its figures. The loader rejects a trap label without them, or one citing `companies.yaml` [D34].
- Separate `questions_*.jsonl` and `answer_key_*.jsonl` [D14]. The answer key also records any also-accepted categories [D22], the held-out flag [D35], and both labelers' labels with a `disputed` flag [D36].
- **Second labeling** [D36, D38]: (1) a script re-derives every label from the recorded figures and the D12 rule; (2) an open-weight model from a different family, run locally with pinned weights and greedy decoding, labels every question blind from the agent-facing question, whole filing notes, the D12 rule and the category definitions. Agreement is reported as raw percent and Cohen's kappa. Each disagreement is settled with a filing quote and its cause recorded (owner error, labeler error, rule ambiguity). If 3 or more trace to rule ambiguity, revise the rule and relabel before sealing.
- **Causes** [D121]: every difference names its cause as `TICKER.category`, and no cause carries more than 4 traps.
- **Labeler timing** [D123]: a two-question pilot before the full run.
- **Split**, after labeling and settlement: seeded, stratified, about 8 dev and 26 test; all held-out questions go to test [D15, D35, D90].
- **Label tiers** [D42]: each label gets tier A (factual), B (clear) or C (borderline) from a rule applied to the recorded size; the rule is committed before any label is drafted, and tiers are fixed at Checkpoint 1b.
- **Expert review is the last option** [D43]: only if the rule-ambiguity gate trips again after one revision, or a tier C disagreement cannot be settled with a filing quote; then only for those questions.
- **Sealed files** [D39]: test questions, the test answer key, test labels and `holdout.yaml` live in gitignored `sealed/` folders until the sealed run; only their hashes are committed.

### 4.4 Agents

- Messages API with our own tool loop [D16]. `claude-opus-5-5`, adaptive thinking, the same explicit effort for both agents, no sampling parameters, refusal fallback off [D17].
- Tools: `run_sql` on a sandboxed `agent.duckdb`, `get_fact` returning value, accession, both period labels and the derived flag, and for footnote only `get_comparability` [D18].
- Prompts identical except one line and one tool; one fixed reminder if footnote skips the table; compliance reported [D19].
- JSON answers: `answer`, `facts`, `derived` (with formulas), `comparable`, `caveat_categories`, `caveat_text` [D20].
- Cassettes for every call; total and per-question caps checked before each call; ask the owner before any run over 5 dollars [D21].

### 4.5 Reference contestants

A table rule, always flag and never flag, scored on comparability metrics only [D27]. The table rule reads only `companies.yaml`, so it misses held-out traps by construction; it is reported on in-table and held-out traps separately [D35].

### 4.6 Scorer and statistics

- Plain code, exact category matching, no LLM judge [D22], with the metric definitions in Part 1 [D23].
- Three samples per question if the cost is approved, averaged per question [D26].
- Raw counts, a question-level cluster bootstrap (10,000 resamples, fixed seed), a paired bootstrap for differences, and a Wilson cross-check. No p-values [D28].
- Every result split by in-table and held-out traps [D35]; scored on settled labels and on undisputed questions only [D36]; rescored at 5% and 20% materiality from the recorded sizes, with labels moving both ways, at no API cost [D37, D78].
- Results also shown by cause, and with each cause left out, because questions that share a cause are not independent [D121]. A negative H1 is reported first, as a result [D122].
- Each conclusion reported with its fragility count, the smallest number of label changes that would overturn it (exhaustive up to 6) [D41], and again on tier A and B questions only [D42]. The headline stays on all questions.

### 4.7 Sealing

Cleanroom v0.2: a lock over the scorer, prompts, tools, model settings, data checksums, table, test question hash, vault record, seed and the H1 and H2 rules; the answer key sealed in the vault; the sealed run through `guard`; every attempt counted [D29].

### 4.8 Tooling

Python 3.12, uv, ruff, pytest, GitHub Actions on 3.12 with fixtures and cassettes only, no network [D30].

## Part 5. Day plan with checkpoints

| Day | Work | Ends with | Status |
|---|---|---|---|
| 0 | `PROMPT.md`, `PLAN.md`, `CLAUDE.md`, `README.md`, `docs/decisions.md` D1 to D43 | **Checkpoint 0: approved 2026-11-28.** | Done 2026-11-28 |
| 1 | Verify every claim in Part 6 [D31]. Scaffold, CI, `.env.example`, `.gitignore`. CIK lookup. Download, freeze and checksum the snapshot. `raw_facts` and the incremental load test. | Citation table marked verified, corrected or dropped. If the premise fails, stop and discuss. | Snapshot frozen and loaded 2026-12-20 (5 files, 71,349 facts; checksums committed). CIKs and year ends confirmed from the data. Left: a trimmed real fixture |
| 2 | Tag map, frames, duration check, derived Q4, fiscal and calendar labels, `clean_quarterly`, data checks, reconciliation values proposed | Owner confirms the reconciliation values in the filings | Code done. First real build stops twice (SoFi has no operating income line; a one-sided SoFi expense restatement). Tag map proposed, not approved |
| 3a | Table rule committed first [D60]; full table with citations; each trap confirmed or dropped; held-out category drawn from an announced public beacon round [D56]; `companies.yaml` and sealed `holdout.yaml` split; all committed and hashed | **Checkpoint 1a: owner approves the frozen table, the held-out draw and the table rule.** No question exists before this. | Code done. Table not started |
| 3b | 34 questions and answer key drafted with the owner, labels from filings only, in `eval/sealed/`; owner's labels frozen; open-weight labeler run blind; mechanical re-derivation; disagreements settled; **then** the seeded split [D90] | **Checkpoint 1b: owner approves the questions, answer key, also-accepted categories and agreement result.** A CPU run of the labeler over long filing text may take hours (not yet measured). | Code done. Questions not started |
| 4 | Recheck the Claude API docs; sandboxed tools and escape tests; harness, cassettes, cost caps; dev-set runs only; measure cost per answer | Measured cost for the sealed run. Ask before any run over 5 dollars. | Docs rechecked 2026-12-18; code done ahead of Checkpoint 1b [D45]. No live call made |
| 5 | Scorer, formula parser, metrics, reference contestants, intervals; tests on hand-written cassettes; lock, test question hash, vault | **Checkpoint 2: owner approves the lock.** | Code done ahead of Checkpoint 1b [D45]. Nothing locked |
| 6 | One sealed test run; `docs/findings.md`; a comps table and one example memo from each agent on the same question | **Checkpoint 3: owner approves starting the sealed run** (it spends money and cannot be redone). | Not started |
| 7 | README result section, related work from verified sources only, DISE as future work, `START_HERE.md` updated | Owner review | Not started |

## Part 6. Source verification

Done on 2026-11-28 (day 1) and repeated on 2026-12-18. The second search found closer prior work (FinVerify), so the novelty claim is narrower [D114]. The full log, with statuses and quotes, is in `docs/sources.md`. The premise holds. The Vals AI score, first marked contradicted, is verified for a newer version of that benchmark. Two were reworded to match their sources (Fin-RATE's wording, and the attribution of the self-error-detection finding). Checked since: the Block bitcoin figures, Affirm's June 30 year end, the DuckDB sandbox settings, the labeler's model card and the canary convention. Still to check: the five CIKs, and whether company-facts excludes segment facts, lacks discrete Q4 values and assigns one fact per frame (all from the downloaded data).
