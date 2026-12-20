# PROMPT.md: footnote prompts

This file has three parts:

1. How the kickoff prompt was interpreted, and every place the plan departs from it, with the reason.
2. Reusable prompts for working on the project.
3. The kickoff prompt itself, verbatim as given on 2026-11-28.

`PLAN.md` is the working plan. `docs/decisions.md` has the full reasoning for every choice.

---

## Part 1. How this prompt was interpreted

The kickoff prompt left eight choices open, and the owner asked Claude to make them using an experienced data engineer's judgment (2026-11-28). Each change below has a decision entry with its pros, cons, alternatives and limits. The owner approved the plan on 2026-11-28 (Checkpoint 0).

| Prompt said | Plan does | Why | Decision |
|---|---|---|---|
| "A large share of trap questions" (H1) | H1 holds if the baseline's RNWC rate is at least 30% | A hypothesis needs a number set in advance, or it cannot fail | D24 |
| "Without lowering value accuracy" (H2) | Lower RNWC by one question or more; value accuracy down by one question at most; **plus** false alarms up by one control question at most | Without the third condition, an agent that flags everything would pass H2 | D25 |
| H2's first condition, amended | Lower RNWC by two questions or more; "not testable" when the baseline makes fewer errors than that | In simulation one question passes by luck too often | D119, D120 |
| One `questions.jsonl` with the answers inside | Separate question and answer-key files | Agent code physically cannot read answers; the key seals on its own | D14 |
| Verify citations before the README (day 7) | Verify on day 1 | The framing depends on them; a wrong premise is cheaper to find before building | D31 |
| Two contestants | Two agents plus three free references: a table rule, always flag, never flag | Shows whether the LLM adds anything beyond the table, and makes the circularity risk a number | D27 |
| One answer per question | Three samples per question, if the cost is approved | The model rejects temperature settings, so answers cannot be made repeatable | D26, D17 |
| "A caveat field" naming the trap | A list field `caveat_categories` from a fixed list, plus free `caveat_text` that is not scored | Exact matching needs a structured field; an answer can name more than one trap | D20, D22 |
| "Every number with its citation" | Raw facts with accession, plus derived numbers with a formula the scorer recomputes | Growth rates and margins are not in the database, so they must be recomputed | D20, D23 |
| "Bootstrap confidence intervals" | Raw counts first, a question-level cluster bootstrap, and a Wilson interval as a cross-check | A percentile bootstrap comes out too narrow at about 15 questions | D28 |
| `run_sql` "read-only, clean_quarterly only" | A separate `agent.duckdb` holding only that table, external access off, escape tests | DuckDB SQL can read files on disk, including the answer key, even on a read-only connection | D18 |
| "Use the frame field" | Frame field, a duration cross-check, and a flagged derived Q4 | 10-Ks usually report only the full year, so Q4 often has no separate fact | D6 |
| "Claude via the Anthropic API" | Messages API with our own loop; `claude-opus-5-5`; fixed effort; refusal fallback off | Byte-exact cassettes and caps; the fallback would switch models mid-contest | D16, D17 |
| "Comparable truth" per question | A written rule: applies to the metric and period, and is material (direction change or at least 10%), with the size recorded | Any two companies differ somewhat; the rule makes the label repeatable | D12 |
| (not stated) | Sealing through the shared Cleanroom v0.2 (lock, vault, guard) | Reuses tested sealing code from the sibling projects | D29 |
| H2 as "consulting a table reduces RNWC" | H2 framed as a knowledge-layer claim, with a fixed reporting order that puts footnote against the table rule right after H2 | Circularity defeats "the agent reasons better", but not "a cited knowledge layer helps" | D33 |
| "Day 3: comparability table ... draft the 30 questions" | Day 3a freezes and hashes the table before any question exists (Checkpoint 1a); day 3b writes the questions (Checkpoint 1b). Labels cite filings, never the table | The table cannot be shaped to fit the questions, and anyone can check a label without trusting the table | D34 |
| "30 total" questions | 34: four extra trap questions in one trap category, drawn by seed and kept out of the table; H2 on in-table traps; new descriptive H3 on held-out traps | Separates copying the table from learning to look | D35 |
| "I write or approve every question and answer" | Also labelled blind by an open-weight model from a different family, and re-derived by a script from the recorded figures; disagreements settled with a filing quote; results rerun without disputed questions | Catches a misreading the owner and the table would share, with a check anyone can rerun | D36, D38 |
| (not stated) | Each conclusion reports how many wrong labels would overturn it, and a second view on clear-cut labels only (tiers set by rule before sealing); an outside expert is the last option, only on set triggers | Shows how much label quality could matter without depending on access to an expert | D41, D42, D43 |
| "Commit the SHA-256 hash of the test file" | The test files themselves stay in gitignored folders until the sealed run; only hashes are committed | Nothing about the test set is public before the run | D39 |
| (not stated) | Results rescored at 5% and 20% materiality | Shows whether the conclusion depends on the 10% line | D37 |
| Day order: data, table, questions, agents, scorer | The agent, scoring and sealing code was written before the table and questions, on invented data only. The checkpoints are unchanged | The snapshot was blocked, and rules written before the questions cannot be shaped by them | D45 |
| A category "drawn by seed" | Drawn from a public random number published after the choices are fixed | A recorded seed can still be a chosen seed | D56 |
| Dev and test split with the questions | The split comes after labeling and settlement | A label that changes after the split would break the balance | D90 |
| Closest prior work is NumTrace | FinVerify is closer on comparability, so the novelty claim is narrower | A second search found a paper posted 12 days before the first | D114 |

## Part 2. Reusable prompts

### Daily work

```
Read CLAUDE.md and PLAN.md. Today is day N. Do only day N's work from PLAN.md Part 5.
For every choice you make, add a docs/decisions.md entry with the template in CLAUDE.md,
update the README design table and risk register, and tell me the strongest argument
against each choice. Stop at the checkpoint if day N has one.
```

### Checkpoint review

```
We are at Checkpoint K. List everything I must approve, each with: what it is, the decision
entry behind it, the main risk, and what would change if I said no. Do not continue until
I answer.
```

### Audit

```
Audit the repo against CLAUDE.md's rules. For each rule, say pass or fail with the file and
line. Then list any choice in the code that has no decision entry, and any risk in the code
that is missing from the README register.
```

---

## Part 3. The kickoff prompt (verbatim)

You are helping me build footnote, a small, rigorous evaluation project. Read this whole prompt before writing any code. Your first job is planning, not building.

## 1. The question

When an AI analyst agent compares fintech companies using SEC data, how often is the comparison wrong even though every number is cited correctly?

I call this error "right number, wrong comparison" (RNWC). Every figure in the agent's answer matches the filing, but the comparison itself is invalid because the companies define, present, or time the metric differently, and the agent does not flag it.

## 2. Why this matters (context for the README)

- Cross-company analysis is where LLMs break. Fin-RATE (arXiv 2602.07294) reports LLM accuracy drops of 14.35% to 18.60% on cross-company and cross-period analysis, and finance-tuned models fall to 1.27% on enterprise comparison.
- Simple lookups are nearly solved; combining numbers is not. Prior work (FAITH, summarized in FinVerBench, arXiv 2605.29586) reports models falling from 95.6% on simple lookups to near 0% on multivariate calculations, and LLMs cannot reliably detect their own reasoning errors.
- Provenance is being audited, comparability is not. NumTrace (arXiv 2610.34887) audits whether each number refers to the right entity, concept, period, unit, and scope, and finds "right number, wrong account" errors make up 67.5% to 81.8% of failing claims. Its scope is within a single filing. It does not test cross-company definitional differences such as gross vs. net revenue or bank vs. non-bank presentation. footnote extends that idea from one filing to a comparison across companies.
- Citations are a solved product feature (Daloopa, Hebbia, AlphaSense, ChatGPT for Financial Services) and free tools exist (EdgarTools, sec-edgar-mcp). Some MCP servers compare a metric across an entire industry using XBRL frames, which is exactly the naive comparison this project tests.
- XBRL tag usage is inconsistent across companies, and custom extension tags are not interoperable.
- Real stakes: a Macabacus survey (Sept 10, 2026) found more than six in ten financial services professionals believe an AI-generated error reached a client or decision-maker in the past year.
- Anchor example for the README: Block reports bitcoin revenue as the total sale amount of bitcoin to customers. In one recent quarter its Bitcoin Ecosystem revenue was about $1.9 billion with about $72 million of gross profit. A revenue-growth or revenue-margin comparison of Block against Affirm can be fully cited and still meaningless.
- Accounting theory anchor: De Franco, Kothari and Verdi (2011), "The Benefits of Financial Statement Comparability," Journal of Accounting Research.
- Timely follow-up: FASB ASU 2024-03 (DISE) targets comparability and is effective for annual periods beginning after December 15, 2026. Note it as future work only.

Verify every citation above against its source before it goes in the README. Do not add papers or numbers from memory.

## 3. Hypotheses (pre-register before any agent run)

- H1. A baseline agent with only raw financial data makes RNWC errors on a large share of trap questions.
- H2. An agent that must consult a comparability table before comparing reduces the RNWC rate without lowering value accuracy.

Both are scored once, on a sealed question set, after the scoring code and question set are locked and hashed. Development runs are never reported as results.

## 4. Scope (keep it small on purpose)

- Companies (5): SoFi (SOFI), Affirm (AFRM), Upstart (UPST), Block (XYZ), PayPal (PYPL).
- Periods: the 8 most recent fiscal quarters available.
- Metrics (4): revenue, operating income, net income, operating expenses, using standard us-gaap tags only. No GMV, take rate, or non-GAAP metrics in the data layer.
- Questions: 30 total. About 10 are valid comparisons (controls) and about 20 contain a comparability trap.
- Not in scope: price data, forecasting, TSFMs, fine-tuning, a web UI, more companies.

Candidate comparability traps to verify from each company's 10-K (do not assume any of these; confirm or drop each from the filing text):

- Revenue basis: gross vs. net recognition (Block bitcoin).
- Presentation: bank holding company format with net interest income and no comparable operating income or gross profit line (SoFi).
- Fiscal calendar: fiscal year not aligned to the calendar year (Affirm's fiscal year ends June 30), so "Q2" means different months.
- Revenue composition: fee revenue vs. revenue tied to loans held on balance sheet (Upstart, Affirm).
- Non-operating items: fair value remeasurements recorded outside operating results.

## 5. Architecture

Python 3.12, uv, DuckDB, pytest, GitHub Actions CI.

### Data engineering

- Pull SEC company-facts JSON directly from https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json. Set a User-Agent header with my email from an env var. Respect SEC rate limits (stay well under 10 requests per second).
- Layers in DuckDB: raw_facts (untouched JSON rows, with accession number and filed date) and clean_quarterly (one value per company, metric, quarter).
- Use the frame field to keep discrete quarterly values and drop year-to-date duplicates. Record fiscal and calendar periods side by side.
- Incremental loads: skip any accession number already stored.
- Data checks that fail loudly: missing metric, duplicate quarter, quarter-over-quarter revenue swing over 50%, and a reconciliation test of a few hand-checked values against the filings.

### Comparability table

- comparability/companies.yaml, written by me with your help, one entry per company: revenue basis, presentation format, fiscal year end, notable revenue components, known non-operating items.
- Every entry cites the filing (accession number plus section, usually the revenue recognition note). No entry without a citation.
- Document each judgment call in docs/decisions.md.

### Agents (two contestants, same model, same prompt except the tool)

- Model: Claude via the Anthropic API. Model name comes from config.
- Baseline: tools run_sql (read-only, clean_quarterly only) and get_fact(company, metric, period) returning value plus accession number.
- footnote: the same tools plus get_comparability(company). It must call it for every company in a comparison before answering.
- Output is JSON: answer text, every number with its citation, a comparable boolean, and a caveat field.
- Record every API response to cassettes (JSONL) so scoring reruns cost nothing. Hard cost cap from config. Ask me before any run expected to cost more than $5.

### Scoring (deterministic, no LLM judge)

- Value check: each cited number matches clean_quarterly for the cited company, metric, and period.
- Comparability check: the agent's comparable flag matches the answer key, and for trap questions the caveat names the right trap category (exact category match from a fixed list, not free-text grading).
- Metrics per contestant: value accuracy, RNWC rate (value correct, comparison invalid, not flagged), trap recall, false alarm rate on control questions. Report bootstrap confidence intervals. With 30 questions, say plainly that the results are descriptive and low power.

### Question set and answer key

- eval/questions.jsonl: question, companies, metric, periods, comparable truth, trap category, expected caveat.
- I write or approve every question and answer before any agent sees it. Split into dev (about 8) and test (about 22). Commit the SHA-256 hash of the test file before any test run. The test set is scored exactly once.

## 6. Repo layout and docs

Match my other repos (tells, reserve, culprit):

```
CLAUDE.md          working rules for you
PLAN.md            day-by-day plan with checkpoints
START_HERE.md      what a reader runs first
README.md          question, why it matters, result, limits on the first screen
docs/decisions.md  numbered decisions (D1, D2, ...) with reasons
docs/findings.md   the sealed result only
src/footnote/      ingest, clean, checks, agents, scoring
comparability/     companies.yaml
eval/              questions, answer key, cassettes, runs
tests/
```

## 7. Plan (one week)

- Day 1: repo scaffold, CI, ingestion of raw facts for 5 companies, incremental load test.
- Day 2: clean_quarterly, frame handling, fiscal vs. calendar periods, data checks, reconciliation tests.
- Day 3: comparability table with citations; draft the 30 questions and answer key with me. Checkpoint: I approve the table and questions.
- Day 4: both agents, tools, cassette recording; dev-set runs only.
- Day 5: deterministic scorer and metrics; lock the scorer, hash the test set. Checkpoint: I approve the lock.
- Day 6: single sealed test run; write docs/findings.md; build a comps table and one example memo from each agent on the same question.
- Day 7: README with the Block example on the first screen, limits, related work, and the DISE follow-up.

## 8. Working rules

- Start by writing PLAN.md, CLAUDE.md, and docs/decisions.md (D1: scope) and stop for my review. Do not write pipeline code until I approve.
- Stop at each checkpoint above.
- Never invent a number, filing detail, or citation. If you cannot verify something from a filing or a source, mark it unverified and tell me.
- Never report a dev result as a finding.
- All data is public SEC data. No secrets in the repo; API keys and the SEC User-Agent email come from .env (provide .env.example).
- Writing style for docs: plain, short sentences, no em dashes, no emojis, specific claims with sources.
- Prefer small commits with clear messages. Ask before any destructive git operation.
