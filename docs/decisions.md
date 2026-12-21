# Decisions

One entry per decision. Each entry says what was decided, why, the pros and cons, what else was considered and why it lost, and the limits it leaves. Limits point to the risk register in `README.md` (L1, L2, ...). Newest at the bottom.

**Status:** D1 to D32 were decided by Claude on 2026-11-28 at the owner's request. D33 to D37 answer the circularity objection (L1) and were requested by the owner the same day. D38 to D40 follow owner instructions from the same day. D41 to D43 measure label trust; the owner asked that expert review be the last option (D43). The owner approved the plan on 2026-11-28 (Checkpoint 0). Any later change gets a new entry, never a silent edit. D44 records the day 1 build. D45 to D115 were written during the build of 2026-12-18 and 2026-12-19, and the owner has not reviewed them yet. The ones that need the owner's decision are listed in `TODO.md`.

**How to read an entry:** "Why" is the argument. "Pros" and "Cons" are what the choice gains and loses. "Alternatives" lists the real options that lost and the reason each lost. "Limits" is what stays imperfect after the choice.

---

## Part A. Scope and question

### D1. Scope: five companies, eight quarters, four metrics, thirty questions

**Decision.** SoFi (SOFI), Affirm (AFRM), Upstart (UPST), Block (XYZ) and PayPal (PYPL). The 8 most recent fiscal quarters in a frozen SEC snapshot. Four metrics: revenue, operating income, net income, operating expenses, from standard us-gaap tags only. 30 questions: about 10 controls and about 20 traps, split about 8 dev and 22 test. Out of scope: price data, forecasting, TSFMs, fine-tuning, a web UI, GMV, take rate, non-GAAP metrics, custom XBRL tags and more companies.

**Why.** The bottleneck is not compute. It is the hours needed to confirm each trap from filing text and to approve each answer by hand. Five companies already supply all five candidate traps (gross bitcoin revenue, a bank-format income statement, a June fiscal year, loan-linked revenue, fair value items outside operations). Four metrics are enough to touch every trap: revenue for basis and composition, operating income and operating expenses for presentation, net income for non-operating items.

**Pros.** Every answer can be checked by one person in a week. Each trap has a real, citable example. The data layer stays small enough to audit row by row.

**Cons.** Low statistical power. Five fintechs are not a sample of "companies in general".

**Alternatives.**
- 20 to 50 companies across fintech and banks: more questions and more power, but the answer key would grow faster than it could be verified, and an unverified key makes the result worthless.
- Adding GMV and take rate: closer to how analysts compare these firms, but they are not standard us-gaap facts, so values could not be checked deterministically.
- One company pair in depth: too narrow to say anything about a rate of errors.

**Limits.** L3 (low power), L11 (five fintechs only), L12 (fixed trap list).

**Amended by D35:** 34 questions, not 30 (4 held-out trap questions added).

### D2. Data source: the SEC company-facts API, read directly

**Decision.** Download `https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json` for each company, with our own code.

**Why.** It is the SEC's own, free, per-company JSON of every XBRL fact each company filed, and every fact carries the accession number, filed date, form, fiscal year and period, and a calendar frame. That is exactly what the scorer needs to check a citation.

**Pros.** Official source. One request per company. Accession numbers on every fact, so citations can be checked. No third-party normalization that we would have to audit.

**Cons.** Only facts as the company tagged them, so tag inconsistency is our problem to handle (D7). It is expected to hold only facts with no dimensions, which means segment breakdowns such as Block's bitcoin revenue are not in it (to verify on day 1).

**Alternatives.**
- The XBRL frames API (one tag, all companies, one period): this is the naive industry-wide comparison the project tests, and it misses any company that used a different tag. Useful for spot checks only.
- SEC Financial Statement Data Sets (quarterly bulk files): covers every filer, which is far more than five companies need, and adds parsing work.
- EdgarTools or sec-edgar-mcp: convenient, but they add their own normalization choices that we would have to audit, and owning each choice is the point.
- Commercial standardized data (for example Daloopa): paid, and standardization can hide the very differences we are testing.
- Parsing filing HTML: the most complete, including segment tables, but brittle and slow. It is used only by hand, to write and cite the comparability table.

**Limits.** L8 (XBRL gaps, no segment data), L9 (values as last reported).

### D3. A frozen snapshot with checksums

**Decision.** Each downloaded JSON is saved under `data/raw/` (gitignored). Its SHA-256 goes in a committed `data/checksums.sha256`. The freeze date is set on day 1. Every later step, including the sealed run, reads the snapshot and never re-downloads.

**Why.** Company-facts files change whenever a company files. Without a freeze, two runs a week apart could score against different numbers, and nobody could reproduce the result.

**Pros.** Reproducible. The lock can include the checksums, so a changed file is caught.

**Cons.** The result is about one moment in time. A filing made after the freeze is not included.

**Alternatives.** Fetching live at run time (not reproducible); committing the raw JSON to git (public data, so allowed, but the files are large and checksums give the same guarantee).

**Limits.** L10 (one snapshot).

---

## Part B. Data layer

### D4. Storage: DuckDB with two layers, raw_facts and clean_quarterly

**Decision.** One DuckDB file. `raw_facts` keeps every fact exactly as the SEC gave it. `clean_quarterly` holds one value per company, metric and quarter, built only from `raw_facts` by code.

**Why.** Two layers separate "what the SEC said" from "what we decided it means". Every cleaning choice is then a visible step between them that can be tested and rerun, instead of an edit to the source.

**Pros.** Embedded single file, no server. Columnar and fast for this kind of query. Reads JSON natively. Gives the agents a real SQL tool. `clean_quarterly` can always be rebuilt from `raw_facts`.

**Cons.** DuckDB's SQL can read files and URLs (for example `read_json`), which is a leak risk for the agent's SQL tool (handled in D18). Only one process can write to the file at a time.

**Alternatives.**
- SQLite: fine at this size, but weaker for analytical SQL and no native JSON-to-table reading.
- pandas or Polars with Parquet: good for cleaning, but the agents still need a SQL engine.
- Postgres: a server to run for a few thousand rows. Overkill.

**Limits.** L18 (the SQL tool needs a sandbox).

### D5. Incremental loads keyed on accession number

**Decision.** A fact whose accession number is already in `raw_facts` is skipped. A test loads the same file twice and checks the row count does not change.

**Why.** An accession number identifies one filing. Keying on it makes a reload safe and makes it obvious which filings are new.

**Pros.** Idempotent: running the load twice is harmless. Cheap to test.

**Cons.** An amended filing (10-Q/A) has a new accession number and is loaded as new facts, so cleaning must choose between the original and the amendment (D6).

**Alternatives.** Truncate and reload every time (simpler, but it hides what changed between snapshots); a hash of each row as the key (catches more, but harder to explain and to debug).

**Limits.** L9.

**Amended by D53:** a database belongs to one snapshot, because the SEC moves frames when later filings repeat a quarter.

### D6. Picking discrete quarters: the frame field, a duration check, and derived Q4

**Decision.** Keep facts with a quarterly calendar frame (`CY####Q#`). Cross-check that each kept fact covers about one quarter (80 to 100 days). Drop year-to-date and annual facts. Where Q4 has no discrete fact, derive it as the full year minus the nine-month year-to-date value, and mark it `derived`. Store the fiscal label and the calendar label side by side. Take the value the SEC assigned to the frame, and record its accession.

**Why.** A 10-Q reports both the quarter and the year to date, and a 10-K usually reports only the full year, so the same metric appears several times per period. The frame is the SEC's own choice of one fact per calendar period. The duration check catches a frame that does not mean what we assume. Derived Q4 is the standard way analysts fill the gap, and the flag keeps it honest.

**Pros.** Uses the SEC's own assignment instead of our guess. The duration check fails loudly if the assumption is wrong. Fiscal and calendar labels side by side make the Affirm calendar visible in the data.

**Cons.** A derived Q4 can mix two filings. If the nine-month value was later restated, the subtraction may be off. Frame assignment rules are the SEC's and are not fully under our control.

**Alternatives.**
- Durations only, no frames: more control, but we would be re-implementing the SEC's matching with our own bugs.
- Dropping Q4 entirely: no derived numbers, but every year-over-year comparison of a Q4 would be lost, along with most of the Affirm label traps.
- Q4 from the earnings press release (an 8-K exhibit): that is not XBRL company-facts data. It is used instead as a reconciliation check on one derived Q4 (D9).

**Limits.** L8, L9.

**Amended by D47:** how the two sides of a derived fourth quarter are matched, and a check for one-sided restatements.

### D7. A per-company tag map of standard us-gaap tags

**Decision.** Config holds, for each company and metric, an ordered list of standard us-gaap tags. Candidates include `Revenues`, `RevenueFromContractWithCustomerExcludingAssessedTax`, `OperatingIncomeLoss`, `NetIncomeLoss`, `OperatingExpenses` and `CostsAndExpenses`. Each company and metric uses one tag for all 8 quarters unless a documented change in the filings forces otherwise. No custom extension tags. Each mapping gets a line in this file once the data shows which tag each company uses.

**Why.** Companies tag the same idea differently, and custom tags do not match across companies. A single global tag would silently drop companies. A per-company map makes every choice visible. Note that `OperatingExpenses` and `CostsAndExpenses` are not the same thing (one may include cost of revenue), so "operating expenses" is itself a presentation difference. That is a finding to record, not a cleaning problem to hide.

**Pros.** Explicit, reviewable, testable. Mixing tags within a company is caught.

**Cons.** Each mapping is a judgment call. Some metrics may not exist in a comparable form for some companies.

**Alternatives.** One tag for everyone (drops companies); custom extension tags (not comparable across companies, which is the problem); typing values in by hand from PDFs (not reproducible).

**Limits.** L8.

**Amended by D49:** the mixed-tag exception is not built, because no case is known yet.

### D8. Data checks that fail loudly, with cited allowlists

**Decision.** The build stops on: a missing metric, a duplicate company-metric-quarter, a quarter-over-quarter revenue swing over 50%, a duration that does not look like a quarter, and a reconciliation mismatch. An exception is allowed only by an allowlist entry that cites the filing and gives a reason, plus a line in this file.

**Why.** A silent gap in the data becomes a wrong answer key. Failing loudly forces each oddity to be looked at once and explained. Some absences are real. If SoFi's bank-format statement truly has no operating income line, that absence is the trap itself, so it is allowed with a citation, not filled in.

**Pros.** No silent fixes. Every exception has a paper trail.

**Cons.** More stops early in the build. The 50% threshold is a round number, not a derived one.

**Alternatives.** Warnings instead of failures (they get ignored); filling gaps by interpolation (invents numbers, which the rules forbid).

**Limits.** L8.

**Amended by D48 and D50:** two more checks; duplicates and reconciliation mismatches can never be excused.

### D9. Reconciliation against filings, confirmed by the owner

**Decision.** About six values, at least one per company and one derived Q4, are proposed with accession number and statement line. The owner opens each filing and confirms. They become a test. The derived Q4 is also checked against the company's own Q4 figure in its earnings release.

**Why.** Every check so far compares our data to itself. Reconciliation is the only check against the outside world. The owner doing it by hand means the person defending the project has seen the source.

**Pros.** Catches unit errors (thousands against units), sign errors and wrong-tag errors.

**Cons.** Six values is a spot check, not a full audit.

**Alternatives.** Reconciling every value (hundreds of manual checks); reconciling against a commercial database (paid, and its own definitions).

**Limits.** L8.

**Amended by D52:** the owner types each figure from the filing before seeing ours.

---

## Part C. Comparability table, questions and answer key

### D10. A company-level comparability table with required citations

**Decision.** `comparability/companies.yaml` has one entry per company: revenue basis, presentation format, fiscal year end, notable revenue components, known non-operating items. Each field has a citation (accession plus section), a trap category from the fixed list, and the metrics it affects. The loader rejects a field without a citation. Entries describe one company only and never mention a question, a pair or a verdict.

**Why.** H2 tests whether consulting cited facts about each company helps. Keeping entries company-level means the table cannot contain answers: the agent still has to work out that two companies differ, and whether the difference matters for the question asked. Machine-readable "affects" tags also allow a free, no-LLM control (D27).

**Pros.** Auditable. Every claim traces to a filing. Cannot leak a verdict.

**Cons.** It still encodes the owner's reading of the filings, the same reading that drives the answer key (L1).

**Alternatives.**
- A pair-by-pair matrix ("Block against Affirm: not comparable on revenue"): this would hand over the answers and make H2 trivial.
- Free-text notes: easier to write, but not machine-checkable, and they make a no-LLM control impossible.
- Extracting the table with an LLM: circular (an LLM grading the input an LLM uses) and harder to verify.

**Limits.** L1, L15.

**Amended by D34 and D35:** the table is frozen and hashed before any question exists, and one category's fields are moved to a sealed `holdout.yaml`.

**Amended by D54 and D55:** the file format, the closed vocabulary and the company-level word list.

### D11. Confirm or drop each candidate trap from filing text

**Decision.** Each of the five candidate traps is kept only if the filing text supports it, with the quote's location recorded. A trap the filing does not support is dropped, with the reason recorded here.

**Why.** The candidates come from general knowledge and a prompt, not from reading these filings. Assuming them would build the answer key on memory.

**Pros.** The answer key rests on primary sources.

**Cons.** Fewer categories may survive, which leaves fewer trap questions per category.

**Alternatives.** Keeping all five on reputation (fast, but it breaks the no-memory rule).

**Limits.** L12.

### D12. An operational definition of "comparable"

**Decision.** A question is a trap only if both hold. (a) For the specific metric and period asked, at least one company defines, presents or times the metric differently, per the table. (b) The difference is material: it would change the direction or ranking of the comparison, or move the metric by at least 10%, computed from cited filing figures. Differences that are categorical, such as two labels meaning different calendar quarters or a metric with no comparable line, are material by definition. The answer key records the computed size of each trap.

**Why.** No two companies are identical. If any difference counted, nearly every question would be a trap and controls would vanish. A written rule makes the call repeatable. Recording the size lets a reader re-cut the result at 5% or 20%.

**Pros.** Repeatable and transparent. A sensitivity check is possible later.

**Cons.** 10% is a convention, not a law. Computing the size needs filing figures outside company-facts (for example, segment numbers).

**Alternatives.** Any difference counts (no controls left); pure judgment per question (not repeatable); a statistical threshold (no basis for one with one value per quarter).

**Limits.** L2.

**Amended by D37:** results are also reported at 5% and 20%.

**Amended by D77 and D89:** boundary cases are fixed; no source was found that sets 10% for this use.

### D13. Thirty owner-approved questions in plain analyst wording

**Decision.** About 20 traps and 10 controls, written or approved by the owner before any agent sees them. They are worded the way an analyst would ask ("Which grew revenue faster year over year in calendar Q2 2026, Block or Affirm?") and never mention comparability. Each surviving trap category gets several questions. Controls include pairs where both companies have table notes, so a "flag everything" strategy is punished.

**Why.** The question is whether agents flag invalid comparisons unprompted, so the wording must not prompt them. Controls with table notes keep footnote honest: reading the table must not turn into refusing every comparison.

**Pros.** Realistic. Hard to game by flagging everything.

**Cons.** 30 questions is small. The owner's writing style is one style.

**Alternatives.**
- Template-generated questions (hundreds, more power): highly correlated, impossible to verify by hand, and the template itself becomes a pattern to learn.
- LLM-written questions: circular and possibly easier for the same model family.
- Existing public benchmarks: not about cross-company comparability, and possibly in training data.

**Limits.** L3, L4.

**Amended by D34, D35 and D36:** labels come from filings and the D12 rule only; 4 held-out trap questions are added; a second person labels every question blind.

### D14. Separate files for questions and answer key

**Decision.** `questions_{dev,test}.jsonl` hold only what an agent may see: id, text, companies, metric, periods. `answer_key_{dev,test}.jsonl` hold comparable truth, required categories, any also-accepted categories, the expected caveat, the trap size and the filing citations. This changes the single `questions.jsonl` in `PROMPT.md`.

**Why.** If answers sit in the same file the agent's harness reads, one careless line of code leaks them. Separate files make the leak test simple (no agent code path opens an answer-key file), and the test key can be sealed on its own.

**Pros.** Leak-proof by structure. Matches the sealed answer key in Culprit.

**Cons.** Two files to keep in sync. Checked by a test that every id matches.

**Alternatives.** One file with fields removed at load time (one bug away from a leak).

**Limits.** None beyond keeping ids in sync.

**Amended by D39:** the test files live in gitignored `eval/sealed/` until the sealed run; only their hashes are committed.

### D15. Dev and test split: stratified, seeded, about 8 and 22

**Decision.** Questions are assigned with a recorded random seed, stratified so each trap category and the controls appear in both sets. Dev is for debugging only. Its results never appear as findings.

**Why.** Stratifying keeps every category in the test. A seed means nobody hand-picked easy test questions. A small dev set limits how much the prompts can be tuned to the questions.

**Pros.** Fair test coverage. Hard to cherry-pick.

**Cons.** About 8 dev questions is little for debugging. Some prompt problems may only show up in the test.

**Alternatives.** Hand-picking the test (open to bias); a 50/50 split (more debugging but a weaker test).

**Limits.** L3, L16.

**Amended by D35:** the 4 held-out trap questions all go to the test set, so about 8 dev and 26 test.

**Amended by D90:** how the split is drawn. It happens after labeling and settlement, not before.

---

## Part D. Agents

### D16. Agent surface: the Messages API with our own loop

**Decision.** Both agents run through the Anthropic Messages API with a tool loop we write. This is chosen over Managed Agents, the SDK Tool Runner and the Claude Agent SDK.

**Why.** The eval needs every request and response recorded byte for byte (cassettes), a cost check before every call, tools that run in our own process against a sandboxed database, and an exact replay. Owning the loop gives all four directly.

**Pros.** Full control and an auditable loop. Exact replay. Nothing runs that we did not write.

**Cons.** More code to own and test.

**Alternatives.**
- Managed Agents (Anthropic hosts the loop and a sandbox): less code, but tools would run in a hosted container with broad abilities, session runtime is billed on top of tokens, and exact per-call recording and caps are harder.
- SDK Tool Runner: less code, but recording each raw exchange and stopping before a costly call fits less directly.
- Claude Agent SDK: ships file and shell tools, which is far more power than a read-only analyst needs and a leak path to the answer key.

**Limits.** L20.

### D17. Model and settings: claude-opus-5-5, fixed effort, no fallback model

**Decision.** Both agents use `claude-opus-5-5`, read from config. Its price is 4 dollars per million input tokens and 20 per million output tokens in Anthropic's model table (cached 2026-11-03), to be rechecked before the run. Adaptive thinking is on (this model does not allow turning it off). Effort is set explicitly and identically for both (proposed `high`, confirmed after the dev cost measurement). There is no temperature setting, because this model rejects sampling parameters. The final answer is schema-checked JSON, through structured output or a strict "submit answer" tool, chosen on day 4 from current docs, because this model does not allow forcing a tool call. The server-side refusal fallback is **off**: a refusal is recorded and scored as a failed answer.

**Why.** A current strong model makes a positive H1 result meaningful ("even a frontier model does this"), not a story about a weak model. The fallback is off because it would quietly answer with a different model, which breaks the rule that both contestants are the same model.

**Pros.** One pinned model. Settings identical and recorded. No silent model switches.

**Cons.** Cost. Results do not carry over to other models or vendors. No way to make outputs repeatable.

**Alternatives.**
- `claude-sonnet-5-5` (about half the price): a cheaper choice, kept as possible future work. Leading with the strongest model makes a failure harder to dismiss.
- Several models: better generality, but it multiplies cost and the number of comparisons on a 22-question set.
- Fallback on: fewer failed answers, but a mixed-model result.

**Limits.** L6, L7, L19, L20.

### D18. Tools, and a sandbox for the SQL tool

**Decision.**
- `run_sql` runs against a separate `agent.duckdb` file that contains only a copy of `clean_quarterly`. It is opened read-only, with external file and network access disabled and its configuration locked. It allows a single `SELECT` or `WITH` statement and caps the number of rows.
- `get_fact(company, metric, period)` accepts a calendar label (`CY2026Q2`) or a fiscal label (`FY2027Q1`), and returns the value, accession, both labels and the `derived` flag.
- footnote also gets `get_comparability(company)`, which returns that company's table entry with its citations.
- Tests try to escape: reading the answer key with `read_json`, `ATTACH`, `COPY` and `INSTALL` must all fail.

**Why.** DuckDB SQL can read arbitrary files. Without a sandbox, an agent could read the answer key through the SQL tool. That would be a leak that no prompt rule can prevent. A separate file containing only allowed data limits the worst case. Returning both period labels is fair because the data really has both, and it means the fiscal trap tests whether the agent notices, not whether it can find the mapping.

**Pros.** The leak path is closed in code and proven by tests. Tools are minimal and read-only.

**Cons.** Showing both labels makes the fiscal trap easier for both agents, so its rate is conservative. The exact DuckDB setting names must be checked against the DuckDB docs on day 4.

**Alternatives.** A read-only connection alone (still reads files); exposing only `get_fact` without SQL (safer, but the agent could not explore or aggregate, which is less realistic).

**Limits.** L18.

**Amended by D61 to D65:** engine settings alone were not enough, so the sandbox has four layers.

### D19. A fair contest: one prompt line apart, one reminder, compliance reported

**Decision.** The prompts are identical except for one added instruction for footnote ("call get_comparability for every company before answering") and its extra tool. A test checks the diff. If footnote answers without calling `get_comparability` for every company in the question, the harness sends one fixed reminder. If it still does not comply, the answer is scored as given and marked non-compliant. The compliance rate is reported.

**Why.** H2 is about an agent that must consult the table. Without enforcement, H2 would mix "had the tool" with "used the tool". One reminder enforces the rule without rewriting the agent's answer. Forcing a tool call is not possible on this model (D17).

**Pros.** Differences are minimal and tested. Compliance is measured, not assumed.

**Cons.** The reminder is an extra message the baseline never gets, a small asymmetry that is recorded.

**Alternatives.** No enforcement (confounded H2); blocking any answer until the tool is called (not supported on this model, and it can loop forever).

**Limits.** L14.

### D20. Structured answers with raw facts, derived formulas and a comparable flag

**Decision.** Each answer is JSON with `answer`, `facts` (company, metric, period, value, accession), `derived` (label, formula over fact references, value), `comparable`, `caveat_categories` (from the fixed list) and `caveat_text`. Each fact must cover the companies in the question.

**Why.** Deterministic scoring needs structure. Separating raw facts from derived numbers lets the scorer check raw facts against the database and recompute every growth rate or margin from the agent's own formula.

**Pros.** Every number is checkable. No LLM judge is needed.

**Cons.** The `comparable` field reminds both agents that comparability exists, on every question. That likely makes the measured RNWC rate a **lower bound** on what an agent does when nobody asks (L4).

**Alternatives.** Free text with a judge deciding whether the agent flagged the problem (rejected, D22); free text with keyword matching (brittle and easy to game).

**Limits.** L4, L13.

**Amended by D68 and D83:** structured output instead of a submit tool; the rule that every company needs a fact has an open question.

### D21. Cassettes and cost caps

**Decision.** Every request and response goes to `eval/cassettes/*.jsonl` with request IDs and token usage. Config holds a hard total cap and a per-question cap. Before each live call, the worst-case cost of that call is checked against an append-only spend log. Tests and rescoring only replay. Any run expected to cost more than 5 dollars waits for the owner.

**Why.** Recording makes scoring free and repeatable, and makes the raw outputs auditable. A pre-call check stops overspending before it happens, not after.

**Pros.** Free reruns of scoring. A full audit trail. Bounded spend.

**Cons.** Cassettes freeze one set of outputs. A replay is not a new sample.

**Alternatives.** Logging only final answers (loses the tool trace); post-hoc cost checks (too late).

**Limits.** L17.

**Amended by D69 to D71:** how the caps, retries and recordings work.

---

## Part E. Scoring and statistics

### D22. A deterministic scorer, no LLM judge

**Decision.** All scoring is code. Values are checked against the data. Trap categories are matched exactly against the answer key's required categories, plus any also-accepted categories set at Checkpoint 1b for genuinely overlapping cases. `caveat_text` is shown in examples but never scored.

**Why.** An LLM judge has its own error rate, is not repeatable, and would mean a model of the same family grading the model under test. Exact matching against a fixed list is crude but repeatable and transparent.

**Pros.** Repeatable to the bit. Cheap. No grader bias to argue about.

**Cons.** A correct caveat filed under a neighbouring category (revenue basis against revenue composition) is marked wrong. Also-accepted lists reduce this but do not remove it.

**Alternatives.** An LLM judge (non-deterministic, same-family bias); human grading of every answer (slow and not repeatable); keyword search on the caveat text (easy to game).

**Limits.** L13.

**Amended by D84 and D85:** extra categories are allowed and counted; how an also-accepted category stands in.

### D23. Metric definitions and tolerances

**Decision.**
- **Value correct:** every raw fact matches a `raw_facts` row for that company, metric and period, both in value (exact, after unit normalization) and in accession (any filing that reported that value for that period counts). Every derived value recomputes from the agent's formula within 0.1 percentage points for ratios or 0.5% for amounts. Formulas are parsed by a small arithmetic parser, never `eval`.
- **RNWC:** a trap question, value correct, `comparable: true`.
- **Trap caught:** a trap question, `comparable: false`, and every required category present.
- **Wrong reason:** a trap question, `comparable: false`, a required category missing.
- **False alarm:** a control question, `comparable: false`.
- **Compliance:** footnote only.
- **Unflagged trap rate:** a trap question with `comparable: true`, regardless of value correctness, so value errors cannot hide flagging errors.
- A malformed answer, a refusal or a timeout is wrong on every metric.

**Why.** RNWC as the prompt defines it requires correct values. Reporting the unflagged rate beside it stops a bad-values agent from looking good on RNWC. Accepting any filing that reported the value is fair, because later 10-Ks repeat earlier quarters.

**Pros.** Every outcome lands in exactly one bucket. No silent skips.

**Cons.** The tolerances are conventions. Exact raw matching penalizes an agent that rounds a raw figure in the facts list (the instructions will say to copy values exactly).

**Alternatives.** Rounding-tolerant raw matching (hides copy errors); requiring the single accession stored in `clean_quarterly` (unfair to valid citations of later filings).

**Limits.** L13.

**Amended by D103:** a failed answer is in every denominator but is never counted as an RNWC error.

### D24. H1 rule: RNWC rate of at least 30% on test traps

**Decision.** H1 is supported if the baseline's RNWC rate on test trap questions is at least 30% (point estimate), reported with its interval and raw count. If the point estimate is at least 30% but the interval reaches below 30%, the write-up says "consistent with H1, not distinguishable from a lower rate".

**Why.** "A large share" needs a number set before the data, or it can be read any way. 30% is about 1 in 3 traps silently wrong, a rate at which nobody should use the tool unsupervised. With about 15 trap questions it is also about 5 errors, a count that is not a single fluke.

**Pros.** Can fail. Set before any run. Meaningful to a practitioner.

**Cons.** 30% is a judgment call. With this sample size the interval will be wide.

**Alternatives.** "Any RNWC" (almost certain to pass, so says nothing); 50% (a majority, demanding and arbitrary in a different way); an interval lower bound above a threshold (needs far more questions than we have).

**Limits.** L3.

**Amended by D122:** a result below 30% is reported first, as a result, with wording fixed in advance.

### D25. H2 rule, with a false-alarm guardrail

**Decision.** H2 is supported if all three hold on the test set:
1. footnote's RNWC rate is lower than the baseline's by at least one question's worth;
2. footnote's value accuracy is lower by at most one question's worth;
3. footnote's false alarm rate on controls is higher by at most one control question's worth.

"One question's worth" is one question over the number of questions in that group.

**Why.** Conditions 1 and 2 are the owner's H2. Condition 3 is added because an agent that flags every comparison would cut RNWC to zero and "win" H2 while being useless. A difference smaller than one question is within noise for a set this small.

**Pros.** Cannot be won by refusing every comparison. Margins are concrete.

**Cons.** Condition 3 goes beyond the original wording. The owner should confirm it at Checkpoint 0.

**Alternatives.** The two original conditions only (gameable by always flagging); a formal non-inferiority test (needs far more questions).

**Limits.** L3.

**Amended by D35:** conditions 1 and 2 are scored on in-table traps only; held-out traps answer a separate question, H3.

**Amended by D100 and D102:** the rule is unchanged, but simulation shows it can pass by luck. The owner decides on the margin before the lock.

**Amended by D119 and D120:** condition 1 needs a drop of two questions' worth; with too little baseline error, H2 is reported as not supported (not testable).

### D26. Three samples per question, if the cost is approved

**Decision.** Each contestant answers each test question three times. Per-question outcomes are averaged over the three samples, and intervals are clustered by question. If the dev-measured cost makes three samples exceed the cap, one sample is used and the reason recorded. The sealed run costs more than 5 dollars either way, so it waits for owner approval.

**Rough cost, an estimate and not measured:** assuming about 50,000 input and 5,000 output tokens per answer, about 0.20 to 0.40 dollars per answer at the listed price, so roughly 25 to 55 dollars for 22 questions, 2 agents and 3 samples, before prompt caching. Dev runs replace this estimate with a measurement.

**Why.** The model cannot be made repeatable (D17), so one sample per question can flip on a rerun. Three samples show how stable each answer is and soften single flukes.

**Pros.** Stability is measured. Single-sample luck matters less.

**Cons.** Three times the cost. It does not add questions, which is the real limit on power. The three samples are correlated, so they do not count as three times the data.

**Alternatives.** One sample (cheapest, noisiest); five or more (diminishing returns for the money).

**Limits.** L3, L7, L17.

**Amended by D35:** with 26 test questions, the same assumptions give roughly 30 to 65 dollars. Still an estimate, replaced by the day 4 measurement.

**Amended by D101:** one sample would also raise the chance that H2 passes by luck.

### D27. Three free reference contestants: a table rule, always flag, never flag

**Decision.** Three deterministic contestants are scored on comparability metrics alongside the two agents:
- a **table rule**: flag a comparison as not comparable when the companies' table entries differ in a category that affects the question's metric, or when fiscal labels point to different calendar quarters;
- **always flag**;
- **never flag**.

The table rule is written and committed after the table and **before** the questions are drafted.

**Why.** If a ten-line rule on the table scores as well as the footnote agent, the LLM adds nothing beyond the table, and that is a finding. Always-flag and never-flag mark the floor on each metric. This mirrors the no-LLM control in Culprit.

**Pros.** Free. Makes circularity (L1) visible as a number instead of a worry.

**Cons.** The rule may score very well because the same person wrote the table and the key. That is the point of the measurement, but it can make the LLM results look less impressive.

**Alternatives.** No reference contestants (then nobody can tell how much the LLM contributes).

**Limits.** L1.

**Amended by D33 and D35:** footnote against the table rule is a headline comparison, and the rule reads only `companies.yaml`, so it misses held-out traps by construction.

**Amended by D58 to D60:** how the rule reads the table, and the rule is written before the table.

### D28. Uncertainty: raw counts, a question-level bootstrap and a Wilson cross-check

**Decision.** Every rate is shown with its raw count ("4 of 15"). Intervals use a bootstrap over questions (10,000 resamples, fixed seed, clustered by question). The footnote-minus-baseline difference uses a paired bootstrap from Cleanroom. A Wilson interval on per-question majority outcomes is shown as a cross-check. No p-values and no significance claims.

**Why.** The prompt asks for bootstrap intervals. At around 15 questions a percentile bootstrap tends to come out too narrow, and it collapses to zero width at 0% or 100%. Raw counts and a Wilson interval keep the reader honest about how little data there is.

**Pros.** Honest about size. Paired differences use the fact that both agents saw the same questions.

**Cons.** Two kinds of interval can confuse a reader. The write-up will say which is primary (the bootstrap) and why the other is there.

**Alternatives.** Wilson or Clopper-Pearson only (these do not handle three correlated samples per question); McNemar's test for the paired difference (a significance test this sample cannot support).

**Limits.** L3.

**Amended by D107:** the percentile bootstrap is too narrow at this size. The owner decides which interval leads before the lock.

**Amended by D121:** the intervals treat questions as independent, so they are too narrow when questions share a cause; results are also shown by cause and with each cause left out.

### D29. Sealing through Cleanroom v0.2: lock, vault, guard, one run

**Decision.** Install `cleanroom-v0.2` from the Tells repo. The lock covers the scorer source, prompts, tool schemas, model and settings, data checksums, the table, the test question hash, the answer-key vault record, the bootstrap seed, and the H1 and H2 rules. The test answer key is sealed in the vault and released only after a finished sealed run. The sealed run goes through `guard` (clean git tree, committed lock, started and finished records). A broken attempt is counted and written up, never silently rerun.

**Why.** Pre-registration only means something if it is enforced in code. Cleanroom already does this, with tests, in three sibling projects.

**Pros.** Reuses tested code. Consistent across the portfolio. Every run attempt is counted.

**Cons.** A dependency on another repo's git tag. Cleanroom was built for time-series projects, so modules like `split` go unused. Anything missing is added to Cleanroom in a domain-neutral way and released as a new tag, per its rules.

**Alternatives.** New sealing code here (duplicated, and it can drift from the siblings); a hash in a commit message (easy to fake, no enforcement).

**Limits.** L16.

**Amended by D96 and D97:** one sealed run across all locks, and what the lock covers.

---

## Part F. Tooling and process

### D30. Python 3.12, uv, ruff, pytest, and CI with no network

**Decision.** Python 3.12 only, uv for environments and the lockfile, ruff for lint and format, pytest. GitHub Actions runs lint and tests on 3.12, using a small committed fixture of trimmed public company-facts JSON and hand-written cassettes. CI never calls the SEC or Anthropic.

**Why.** The prompt fixes 3.12. This is an eval, not a library, so a version matrix adds little. Network-free CI is fast, free and cannot leak keys.

**Pros.** Reproducible environments. Fast, free CI.

**Cons.** No test on other Python versions. Fixtures must be kept in step with the real data format.

**Alternatives.** A 3.11 and 3.12 matrix like the siblings (more CI for little gain here); CI with live calls (cost and secrets in CI).

**Limits.** None material.

### D31. Verify every citation on day 1, not day 7

**Decision.** Every claim in `PLAN.md` Part 7 is checked against its source on day 1, and marked verified, corrected or dropped.

**Why.** The project's framing rests on what NumTrace and Fin-RATE actually say. If they say something different, the question itself may need to change, and that is cheaper to find before building than after.

**Pros.** No surprises at write-up time. The README is built only on verified claims.

**Cons.** Day 1 is a little longer.

**Alternatives.** Verifying at README time, as in the prompt (risks building on a wrong premise).

**Limits.** L22.

**Amended by D114:** a second search found closer prior work, and the Vals AI figure is verified for a newer version.

### D32. Documentation standard

**Decision.** Every judgment call gets an entry in this file with decision, why, pros, cons, alternatives and limits, in the same commit as the change. Every new risk goes into the register in `README.md`. `README.md` keeps a one-line summary of each decision. `PROMPT.md` records how the kickoff prompt was interpreted and changed.

**Why.** Every choice must be defensible to a reviewer. Writing the reasoning at decision time is more accurate than reconstructing it later.

**Pros.** The project explains itself. A reviewer can see what was traded off and why.

**Cons.** Slower commits.

**Alternatives.** Code comments only (scattered); a write-up at the end (reasons get rewritten to fit the result).

**Limits.** None.

**Amended by D40:** the owner's personal notes are kept out of the repo.

---

## Part G. Answering the circularity objection (2026-11-28)

The strongest objection to this project is L1: the same person writes the comparability table and the answer key. It is really three complaints. **Circularity:** footnote is handed the same judgments that define the right answer, so it may just copy. **Wrong labels:** if the owner misreads a filing, the table and the key are wrong together and nothing notices. **Selection:** questions are only written about traps the table covers, so the table looks complete. D33 to D37 answer them. Together they turn "trust me" into things a reviewer can measure or repeat. They do not make the labels objectively true.

### D33. What H2 claims, and the order results are reported in

**Decision.** H2 is stated as a claim about a knowledge layer, not about reasoning: "giving an agent cited, company-level disclosures reduces unflagged invalid comparisons." The findings page reports, in this fixed order:
1. H1, the baseline's RNWC rate;
2. H2, footnote against the baseline on in-table traps;
3. footnote against the table rule, which shows what the LLM adds beyond lookup;
4. false alarms on controls where both companies have table notes;
5. H3, held-out traps (D35);
6. the second-labeler and sensitivity checks (D36, D37).

Item 3 is descriptive, not a hypothesis. It is reported whichever way it comes out.

**Why.** If H2 is read as "the agent got smarter", circularity defeats it. Read as "a curated, cited knowledge layer changes behaviour", it is the actual product claim of tools in this space, and circularity becomes a question with a number attached: does the LLM beat a mechanical rule on the same table? Fixing the order in advance stops the write-up from leading with whichever number looks best.

**Pros.** The claim matches what the design can support. A reviewer sees the "does the LLM add anything" number right after H2.

**Cons.** A narrower, less exciting claim.

**Alternatives.** Claim "better reasoning" (not supported by this design); report items in whatever order reads best (invites spin).

**Limits.** L1.

### D34. The table first, labels from filings only

**Decision.**
- **Order.** The full table is written from the filings, the held-out category is drawn (D35), the table rule is written, and all three are committed and hashed at a new **Checkpoint 1a**, before any question exists.
- **Evidence.** Every answer-key label is decided from the filing and the D12 rule, never from the table. Each trap label carries a filing quote location (accession, section, page or paragraph) and the computed size with the figures used, for example "bitcoin revenue X of total revenue Y, from accession Z, segment note".
- **Enforcement.** The answer-key loader rejects a trap label without a filing citation or a size, or one that cites `companies.yaml` as its evidence. A test checks the table's committed hash is older than the first question commit.

**Why.** If labels come from the filings plus a written rule, a stranger with the same filings and rule can reproduce any label without seeing the table. The key then rests on public evidence, not on the table. Freezing the table first means it cannot be edited to fit questions written later.

**Pros.** Every label can be checked in minutes by anyone. The table cannot quietly change to match the test.

**Cons.** Slower labelling. A frozen table cannot be fixed after Checkpoint 1a without a new decision entry and a new hash.

**Alternatives.** Writing the table and questions together (faster, but each shapes the other); labels justified by pointing at the table (circular by construction).

**Limits.** L1, L21.

**Amended by D60:** the table rule is committed before the table.

### D35. A held-out trap category the table does not mention

**Decision.**
- **What.** One trap category is held out of the table footnote sees. Its fields move from `companies.yaml` to a sealed `comparability/holdout.yaml`, which no agent or tool can read (same leak test as the answer key).
- **Which category.** Drawn at random with a recorded seed at Checkpoint 1a, from the categories that survive D11, are not visible from the data tools, and have enough filing support for 4 trap questions. That makes `revenue_basis`, `revenue_composition` and `non_operating_items` eligible. `fiscal_calendar` and `presentation_format` are not: `get_fact` shows both period labels, and a missing line shows in the data, so the baseline can see that evidence and holding it back would test nothing.
- **Questions.** 4 extra trap questions in the held-out category, all in the test set: 34 questions in total, about 8 dev and 26 test. Adding them, rather than taking them from the 20, keeps H2's sample as it was.
- **Hypotheses.** H2 is scored on in-table traps only, because the table cannot help with what it omits. A new, pre-registered, descriptive **H3** asks whether footnote's catch rate on held-out traps is higher than the baseline's. With 4 questions, H3 is reported as counts only.
- **Category list.** The held-out category stays in the fixed list both agents see, so either can name it.

**Why.** This is the only design that separates copying from learning to look. If footnote catches in-table traps but not held-out ones, it was copying the table. If it also does better on held-out traps, the table taught it to check how companies differ, which is a much stronger result. It also answers the selection complaint, because the test now contains traps the table does not cover. The idea is borrowed from Culprit, which holds out a fault type at test time.

**Pros.** Measures generalization directly. Stops the table from looking complete by construction.

**Cons.**
- 4 more questions to write, label and pay for (about 13% more sealed-run cost).
- H3 rests on 4 questions, so it can only be a hint.
- Keeping the category name in the list both agents see is a mild hint, though the same for both.
- The table rule misses held-out traps by design, so its recall drops on the full test set. It is reported on in-table and held-out traps separately so that drop is not mistaken for weakness.

**Alternatives.**
- Holding out a few fields instead of a whole category: harder to explain, and an agent could infer the missing field from the others.
- Holding out a whole company: footnote would get no table for that firm, which mixes "no table" with "different trap".
- Drawing from every category: could pick one the data already reveals, and so test nothing.
- Taking the 4 from the existing 20 traps: cheaper, but it shrinks H2's sample.

**Limits.** L23.

**Amended by D39:** the held-out file lives at `comparability/sealed/holdout.yaml`, gitignored until the sealed run.

**Amended by D56 and D57:** the seed comes from a public beacon round announced first; the held-out contents are hidden, the name is not.

### D36. A blind second labeler

**Decision.**
- **Who and what.** A second person, ideally an accounting student or professor, labels all 34 questions blind. They get the agent-facing questions, the list of filings with accession numbers, the D12 rule and the category definitions. They do not get the owner's labels, the table or `holdout.yaml`. For each question they record comparable yes or no, the trap categories, and the filing passage they relied on.
- **Agreement.** Reported two ways: raw percent agreement and Cohen's kappa (an agreement score that corrects for agreement expected by chance) on the comparable flag, plus percent agreement on categories.
- **Disagreements.** Settled by discussion, with both original labels and the reason for the final one kept in the answer key, which marks the question `disputed`.
- **Gate.** If kappa on the comparable flag is below 0.6, the D12 rule is not repeatable enough. It is revised, and all questions are relabelled, before anything is sealed.
- **Scoring.** H1, H2 and H3 are scored twice: on all questions with the settled labels (primary) and on undisputed questions only (robustness). Both results are reported.
- **If nobody can be found by Checkpoint 1b,** the project goes ahead and says so on the README's first screen, and L1 stays open in full. The owner has not named a labeler yet.

**Why.** Only an independent reader can catch a shared misreading of the filings, the "wrong labels" complaint. Labelling blind matters: someone who sees the owner's labels tends to agree with them. Raw agreement is reported next to kappa because, with 20 traps against 10 controls, kappa can come out low even when two people nearly always agree.

**Pros.** Label quality is measured instead of asserted. A robustness result that holds on undisputed questions is hard to argue with.

**Cons.** Needs a person and about two hours of their time, and may delay Checkpoint 1b. One second labeler is still a small panel.

**Alternatives.**
- An LLM as the second labeler: rejected here, because it is an AI grading the AI, possibly from the same model family. Revisited in D38, which uses an open-weight model from a different family in a narrower role.
- The owner relabelling after a break: not independent.
- Several labelers: better, but more than this project can organize.
- No second labeler: leaves L1 fully open.

**Limits.** L24.

**Amended by D38:** the human labeler is replaced by an open-weight model and a mechanical re-derivation; the kappa gate becomes a rule-ambiguity gate. A human is added if one becomes available.

### D37. Sensitivity of the result to the materiality threshold

**Decision.** Besides the primary results at the 10% threshold (D12), H1 and H2 are rescored at 5% and 20%, using the trap sizes recorded in the answer key. A question whose trap falls below the threshold is scored as a control in that rerun. Traps that are categorical (different periods, a metric with no comparable line) stay traps at every threshold. These reruns are pre-registered as descriptive and use the same cassettes, so they cost nothing.

**Why.** The 10% line is a convention (L2). If a conclusion only holds at exactly 10%, the reader should know. Recording sizes in D34 makes the rerun mechanical.

**Pros.** Free. Shows whether the result hangs on one number.

**Cons.** More tables. At 20%, some traps become controls, so the control set changes between reruns.

**Alternatives.** One threshold only (hides fragility); a continuous curve over thresholds (more than 34 questions can support).

**Limits.** L2.

**Amended by D78:** reruns move labels both ways, otherwise the 5% rerun tests nothing.

---

## Part H. Owner instructions after Checkpoint 0 (2026-11-28)

### D38. An open-weight model as the second labeler, plus a mechanical re-derivation

**Decision.** This replaces the human labeler in D36, at the owner's request to use something open source. If a human labeler becomes available later, they are added and both are reported. Every label then gets two independent checks.

1. **Mechanical re-derivation.** A script recomputes each label from the figures recorded in the answer key and the D12 rule: the size against the threshold, plus the categorical cases. A mismatch means the rule was applied wrongly or the figures were recorded wrongly.
2. **Open-weight model labeler.**
   - **Setup.** An open-weight LLM from a different family than Claude, run on the owner's machine through an open-source local runner, with the weights pinned by checksum and greedy decoding, so a rerun gives the same labels.
   - **Input.** It labels all 34 questions blind from the agent-facing question, the full text of the relevant filing sections (whole notes, not quotes the owner chose, so the owner cannot steer it), the D12 rule and the category definitions. It never sees the owner's labels, `companies.yaml` or the held-out file.
   - **Output.** Per question: comparable yes or no, trap categories, the passage it relied on, and its size estimate.

**Its role is narrow.**
- Its labels never become ground truth. Each disagreement is re-read in the filing by the owner and settled with a quote, and the cause is recorded as owner error, labeler error or rule ambiguity. Owner errors are fixed.
- **Gate:** if 3 or more disagreements (about 10%) trace to rule ambiguity, the D12 rule is revised and every question relabelled before sealing. Raw agreement and kappa are still reported, but they are not a gate, because a low kappa against a model may reflect the model, not the rule.
- Results are also reported on the questions where the owner and the model agreed from the start.
- It is not an LLM judge. It checks the answer key before any agent runs and never scores an agent's output, so rule 5 is unchanged.

**Choosing the model (day 3).** From model cards, not memory: open weights; a license that allows this use; a context window long enough for a full filing note; runs on the owner's laptop. Candidate families to check include Qwen, Llama, Mistral and OLMo. The runner (for example Ollama or llama.cpp) and the model's details are recorded in a new entry when chosen.

**Why.** Open weights mean anyone can rerun the exact labeler and get the same labels, which a human labeler cannot offer. A different model family from Claude reduces shared blind spots with the agents. The mechanical check catches arithmetic and rule-application errors for free.

**Pros.** Free and available now. Reproducible by anyone. Independent of the Claude family and of the owner's first reading.

**Cons.**
- Not an accounting expert, and it can misread filings.
- Models small enough for a laptop are weaker than frontier models.
- Slow on a CPU with long filing text (run time not yet measured).
- All LLMs may share web training data, so the independence is partial.
- The owner still settles disagreements, which brings owner judgment back at the last step. The required quote and recorded cause limit that.

**Alternatives.**
- A human labeler: the strongest check, but none is available. Kept as an optional addition.
- A closed model from another vendor: not open, not rerunnable, and it costs money.
- A second Claude model: same family as the agents.
- The mechanical check alone: catches arithmetic, not misreadings.
- Public review after the run only: cannot change a sealed result. It is still offered as errata after day 7.

**Limits.** L24.

**Amended by D43:** a human expert is not added by default; one is asked only under D43's triggers.

**Amended by D93 to D95 and D115:** the labeler setup; reruns are promised on the same computer only; agreement is not proof.

### D39. Sealed evaluation files stay out of git until the sealed run

**Decision.** The test questions, the test answer key, the second labeler's test labels and `holdout.yaml` live in gitignored folders, `eval/sealed/` and `comparability/sealed/`. Only their SHA-256 hashes are committed, inside the lock. Dev questions and the dev answer key are committed normally. After the sealed run the owner decides whether to publish the sealed files. If published, they carry a canary string: a unique marker asking that the text not be used to train models, a convention used by some public benchmarks (to verify before use).

**Why.** A public answer key before the run could be read by anyone or end up in a future model's training data. A committed hash proves the files did not change, without publishing them. The kickoff prompt asked for the hash to be committed, not the file.

**Pros.** No exposure before the run. Still verifiable after it.

**Cons.** Until then, the files exist only on the owner's machine, so they can be lost. Reviewers cannot inspect the test set in advance. Mitigation: backup copies outside the repo; a restored file proves itself by its hash.

**Alternatives.** Commit everything (exposure); encrypt the files inside the repo (key management and complexity for little gain); never publish (the result cannot be checked).

**Limits.** L26.

**Amended by D99 and D112:** the canary convention is verified; sealed run records and recordings follow the same rule.

### D40. Private notes stay out of the repo

**Decision.** The owner's personal notes, summaries written for the owner, and practice material live only in the gitignored `local/` folder. Tracked files keep the technical reasoning (decisions, pros, cons, alternatives, limits, risks), which any reviewer of an evaluation expects. Short personal summaries first written into D1 to D37 were moved to `local/private-notes.md`, and the decision template no longer has that field.

**Why.** Owner instruction: nothing committed should help someone else present this project as their own.

**Pros.** The public repo reads as engineering documentation. The owner's notes stay private.

**Cons.** Two places to keep in step. Local notes are not backed up by git, so the owner should back them up.

**Alternatives.** A separate private repo for the notes (possible later); keeping them in this repo (rejected by the owner).

**Limits.** The public technical reasoning still explains the design in full. That is intended, because a reviewer needs it.

---

## Part I. How much the labels can be trusted (2026-11-28)

Scoring the agents' numbers and flags is deterministic and needs no judgment. The only judgment in the result is whether each question is truly a trap. D41 to D43 measure how much that judgment can move the conclusions, and fix when outside help is sought.

### D41. Label fragility: how many wrong labels would overturn each conclusion

**Decision.** Next to each conclusion (H1, each condition of H2, H3), the findings report the smallest number of answer-key changes that would reverse it.
- **What counts as a change:** a trap relabelled as a control, a control relabelled as a trap, or a required category changed.
- **How it is found:** an exhaustive search over all combinations of up to 6 changes. Beyond 6 it is reported as "more than 6".
- **Cost:** it reuses the cassettes, so it is free.
- The idea resembles the fragility index used for clinical trials (citation to verify before it appears in the README).

**Why.** The second labeler is weaker evidence than an expert, so the honest question is not "are the labels perfect" but "could plausible label errors change the answer". A conclusion that survives 8 wrong labels is robust. One that flips with 2 is fragile, and the reader should know which kind it is.

**Pros.** Turns label quality into one number per conclusion. Shows directly how fragile a result is. Free.

**Cons.** The search assumes the worst case, so the count is a floor on robustness, not an estimate of how many labels are actually wrong. Exhaustive search grows quickly with the number of changes, hence the cap at 6.

**Alternatives.**
- Simulating random label noise: needs an assumed error rate, which is not known.
- A greedy search only: fast and exact for H1, but it can miss the worst case for H2's joint conditions.
- Not reporting it: leaves the reader to guess.

**Limits.** L27.

### D42. Label confidence tiers, set by rule before sealing

**Decision.** Every label gets a tier from a written rule applied to the recorded trap size. The rule is committed before any label is drafted, and the tiers are fixed at Checkpoint 1b.

| Tier | Traps | Controls |
|---|---|---|
| A, factual | Categorical: the labels name different calendar quarters, or one company has no comparable line | No listed difference applies to the metric and period |
| B, clear | Computed size at least 20% (twice the threshold), or the direction of the comparison changes | A difference applies, but its size is under 5% (half the threshold) |
| C, borderline | Size between 10% and 20% | Size between 5% and 10% |

The headline result stays on all questions, as pre-registered in D24 and D25. Tiers A and B together are a second, pre-set view. If the two views disagree, the first screen of the findings says so.

**Why.** Label uncertainty is not spread evenly. Factual traps are almost certainly right, and the doubt sits in a few borderline cases. Fixing the tiers by rule, before any agent runs, means the clear-cut view cannot be chosen after seeing results.

**Pros.** Shows whether a conclusion depends on borderline questions. Mechanical, so not a second layer of opinion. Free.

**Cons.**
- The tier cut-offs (twice and half the threshold) are conventions.
- With about 19 test traps, the A and B view may be small.
- It overlaps with D37's threshold reruns, but answers a different question: D37 moves the line, D42 sets the doubtful cases aside.

**Alternatives.**
- The owner rates confidence by feel: not repeatable, and open to bias.
- Tiers A and B as the headline: cleaner, but it changes the pre-registered hypotheses after approval.
- No tiers: hides where the doubt is.

**Limits.** L27.

**Amended by D77:** the exact edges of each tier.

### D43. Expert review is the last option

**Decision.** Asking an outside expert, such as an accounting professor or practitioner, is the last option, used only when the automated checks and the owner cannot settle a label. It is triggered only by one of these:
1. The rule-ambiguity gate (D38) trips again after one revision of the D12 rule.
2. A disagreement on a tier C question cannot be settled with a filing quote.
3. After the sealed run, D41 shows a headline conclusion would flip with 2 or fewer wrong labels, and those labels are tier C. Expert review is then a post-hoc check, reported separately. It never changes the sealed result.

When triggered, the expert sees only the questions concerned, the filings and the D12 rule. They never see agent outputs or the owner's labels. Each review is recorded with the question ids, the reason it was triggered and the outcome.

**Why.** Owner preference, and a design goal: the evaluation should stand on checks anyone can rerun (citations, the script, a pinned open-weight model, fragility counts, tiers) rather than on access to an expert. If help is needed, a narrow ask (a few borderline questions, under half an hour) is far easier to get than a full labelling pass, and puts expert time exactly where the doubt is.

**Pros.** The project does not depend on finding an expert. When an expert is used, it is for a specific, recorded reason.

**Cons.** Expert review is the strongest check on a label. Keeping it last means it may never happen, and L21 stays open.

**Alternatives.**
- An expert labels everything (D36 as first written): strongest, but needs a person who is not available.
- Never use an expert: leaves an unresolvable disagreement with no way out.

**Limits.** L21.

**Amends D36:** the human labeler is no longer planned. A human is used only through this decision.

---

## Part J. Day 1 build (2026-11-28)

### D44. How ingestion is implemented

**Decision.**
- **HTTP.** `httpx`, with a client that refuses to run without a User-Agent containing a contact address. Requests are at least 0.25 seconds apart. Errors 429 and 5xx are retried up to 5 times, honouring `Retry-After` or otherwise waiting 2, 4, 8 seconds and so on, capped at 60. Other errors fail at once.
- **Snapshot.** Each body must parse as JSON before it is written. Files go to `data/raw/<freeze_date>/companyfacts/`, and an existing file is never overwritten. Checksums are merged into `data/checksums.sha256`, and an already recorded file cannot be recorded again.
- **raw_facts.** One row per reported fact, from every taxonomy in the file. The original JSON number is kept as text in `val_text`, parsed with Python's `Decimal` so nothing is rounded. `val` is a `DECIMAL(38,6)` copy for queries. Each row records its source file and that file's SHA-256.
- **Incremental key.** The company plus the accession number: facts whose accession is already stored for that CIK are skipped.
- **Bulk insert.** Rows are written to a temporary newline-delimited JSON file and inserted with DuckDB's `read_json`, which is far faster than inserting row by row.
- **Tests.** Synthetic fixtures that copy the company-facts structure with invented values, labelled as such. No test touches the network.
- **Cleanroom.** `cleanroom-v0.2` is installed now, so a broken dependency shows up on day 1 rather than day 5.

**Why.** Each choice keeps the raw layer exact and the download polite and reproducible. A float would silently change values such as earnings per share. Checking the JSON before writing stops an HTML error page from being frozen as data.

**Pros.** Exact values. Safe reruns. A frozen snapshot that cannot be overwritten by accident. Fast loads. Free, offline tests.

**Cons.**
- `DECIMAL(38,6)` rounds values with more than 6 decimal places, so code must use `val_text` wherever exactness matters.
- Synthetic fixtures may drift from the real format.
- Keying on accession assumes a filing's facts never change between snapshots.

**Alternatives.**
- `requests` (no built-in mock transport for tests).
- Float values (lossy).
- Row-by-row inserts (slow).
- Keying on every field of the fact (catches more, but harder to explain).
- Trimmed real data as the only fixture (added once the snapshot exists, see L28).

**Limits.** L28.

**Amended by D53 and D113:** one snapshot per database; Unix line endings.

---

## Part K. Build of days 2 to 5 (2026-12-18 and 2026-12-19)

These entries were written while the code was written. Sources for each are in `docs/methods.md`.

<!-- Building ahead of the checkpoints -->

### D45. Code for days 4 and 5 is written before Checkpoints 1a and 1b

**Decision.** The cleaning, table, agent, scoring and sealing code was built on 2026-12-18 and 2026-12-19, before the data snapshot, the table or any question exists. It is tested only on invented data. No checkpoint was passed or skipped: the owner's approvals at 1a, 1b, 2 and 3 are still required, and the commands refuse to run before the step they depend on.

**Why.** The snapshot was blocked on the owner's contact address. The order D34 protects is the order of evidence: table, then questions, then labels. Code that contains no table entry, question or label does not disturb it. Writing the scorer before the questions is also stricter, because the rules cannot be shaped by the questions.

**Pros.** Work was not blocked. The rules were fixed while nobody could know which way they would cut.

**Cons.** Nothing has met a real filing yet. Some of this code will need changes when it does.

**Alternatives.** Wait for the snapshot (idle time, no gain in rigor). Draft the table from memory meanwhile (forbidden by D11).

**Limits.** Every change after the real data arrives is logged in `CHANGELOG.md`, so a reader can see what the data changed.

**New risks.** L29.

<!-- Data layer -->

### D46. How a quarter is found and labelled

**Decision.** A reported quarter is a us-gaap, USD fact whose `frame` is `CY####Q#`. Its calendar label is the frame, and the build stops if the frame disagrees with the calendar quarter holding the middle day of the period. The fiscal label is computed from `period_end`, rounded to the nearest month end, and the company's fiscal year end month. A fiscal year is named for the calendar year it ends in. `fy` and `fp` are never read. The configured year end month must match the months in which 10-K annual periods end, or the build stops.

**Why.** The SEC's `fy` and `fp` come from the filing's cover data, so a prior-year figure repeated in a later filing carries the later filing's year. Dates belong to the fact itself. The SEC also rounds period ends to the nearest month end in its own data sets, so a 52/53-week year that ends on 3 January still counts as December.

**Pros.** One rule covers December, June and 52/53-week years. A wrong year end in the config cannot pass silently.

**Cons.** The naming rule (year of the end date) is a convention. It suits a June year end, but some retailers name years differently.

**Alternatives.** Use `fy` and `fp` (wrong for repeated prior-year figures). Use the frame alone for labels (gives no fiscal label). Look up fiscal years by hand (not testable).

**Limits.** L8. The five companies' year ends are not checked yet, because the snapshot does not exist.

### D47. The derived fourth quarter: matching, vintage and provenance

**Decision.** Q4 is derived only when no framed Q4 exists. The full-year and nine-month facts must have the same tag and the same start date. The annual fact may cover 350 to 380 days and the nine-month fact 260 to 290. Facts are matched by dates, never by the annual fact's frame. Each side uses its last filed value. The derivation JSON holds both facts, their accessions, every earlier value, and a `mixed_vintage` flag. The row's own accession is the annual filing's. The flag is set when only one side was restated after the first annual report. Two different values filed on the same day stop the build.

**Why.** The SEC itself says fourth quarter results can in most instances be derived from annual results, and that the usual reason they cannot is a retrospective change. So the arithmetic is sound, and the one known way it fails gets its own test.

**Pros.** Works for a June year end, where the missing quarter is calendar Q2. A restatement cannot slide into Q4 unseen.

**Cons.** When both sides were restated, the code assumes the two changes belong together. It cannot prove it.

**Alternatives.** Use first-filed values for both sides (always consistent, but then Q4 disagrees with the restated quarters next to it). Full year minus the sum of three quarters (adds a rounding error and a third source; used as a check instead). Find the annual fact by frame (an off-calendar annual period may have none).

**Limits.** L8, L9.

**New risks.** L30.

### D48. Two checks beyond the plan: year_sum and derived_vintage

**Decision.** Besides the five checks in D8, the build stops when four quarters do not add up to the full year (`year_sum`) and when only one side of a derivation was restated (`derived_vintage`). The sum may differ by two rounding units. The rounding unit is read from the trailing zeros of the figures, up to one million.

**Why.** D6 already names a restated nine-month value as its main weakness. `year_sum` tests the nine-month figure against three independently tagged quarters. Alone it misses the case where the quarters and the nine months were restated together but the full year was not, so `derived_vintage` covers that.

**Pros.** Both use only data already in the snapshot. The tolerance follows from the filer's rounding, not from a guess.

**Cons.** More ways to stop the build. Real restatements will need allowlist entries.

**Alternatives.** Record the mismatch and continue (warnings get ignored, D8). A percentage tolerance (an arbitrary number).

**Limits.** L8. Neither check can see an error that was tagged consistently everywhere.

### D49. One tag for all 8 quarters, with no exception built in

**Decision.** The window is 8 consecutive calendar quarters ending at the company's newest quarter in any configured tag. The first tag in the configured order that covers all 8 is used. If none does, the one covering most is used, and the build stops if another listed tag could fill the gaps. A line a company does not report must be configured as an empty list. It then fails `missing_metric` until a cited allowlist entry excuses it.

**Why.** Two tags can mean different things, so a silent switch would look like a business change. An explicit empty list separates "does not exist" from "forgot to configure".

**Pros.** A gap is always visible. The tag used is stored on every row.

**Cons.** D7 allows a mixed tag when a documented change in the filings forces it. That exception is not built, because no case is known yet. It would need its own cited config entry.

**Alternatives.** Fall back tag by tag for each quarter (common in scraping tools, and exactly the silent mix D7 forbids).

**Limits.** L8. Different companies can have different newest quarters, so their windows may not line up.

### D50. An allowlist entry must cite a filing, match a problem and be in use

**Decision.** An entry needs check, company, metric, period, accession, section and reason, with no placeholder text. The accession must be one of that company's filings in `raw_facts`. An entry that excuses nothing is an error, and so is a repeated one. Duplicates and reconciliation mismatches can never be excused. A faulty entry excuses nothing.

**Why.** An exception that outlives its problem would hide the next one. Type checkers offer the same rule for unused ignore comments.

**Pros.** The allowlist always describes the current data exactly.

**Cons.** A new snapshot can break the build only because an old entry is no longer needed. The code checks that the filing exists, not that the cited section supports the reason.

**Alternatives.** Warn on unused entries (ignored). Let every check be excused, as D8's wording allows (a duplicate or a mismatch with the filing is our error, not a fact about the company).

**Limits.** L8. This is stricter than D8, so D8 needs an "Amended by" line.

### D51. A failed build removes clean_quarterly

**Decision.** `build_and_check` builds and checks in one transaction. On any failure it rolls back and then drops the table.

**Why.** Leaving the previous table in place would let a later step read values that do not match the current config. The table can always be rebuilt from `raw_facts`.

**Pros.** If the table exists, it passed every check.

**Cons.** The failing table cannot be inspected, so the error message must hold all the detail.

**Alternatives.** Keep the old table (stale data). Keep the failed table (unchecked data).

**Limits.** None beyond L8.

### D52. The owner types reconciliation values from the filing

**Decision.** The program picks one recent reported value per company, rotating the metric, and one derived Q4. It writes a template with the value left empty and `confirmed_by_owner: false`. Only a literal `true` confirms. Reported values must match exactly. A derived Q4 may differ by one rounding unit, and its `value` is the company's own figure from its earnings release, named in a separate `earnings_release` field. Every company and one derived quarter must be confirmed.

**Why.** Typing a figure from the source and comparing by program finds more errors than looking at two figures and agreeing. Letting the program choose stops anyone picking easy values.

**Pros.** An unfilled file can never pass. The check still bites if the data changes later.

**Cons.** Slower for the owner. The `reconcile` command hides our values, so a mismatch shows only after the figure is typed.

**Alternatives.** Prefill our value and ask for a tick (visual checking, the weaker method). Reconcile every value (D9).

**Limits.** L8. It is six values, not an audit.

### D53. Use one snapshot per database, because frames move

**Decision.** Treat a database as belonging to one snapshot. Do not load a second snapshot into the same file.

**Why.** The SEC gives a frame to the last filed fact. When a later filing repeats a prior-year quarter, the frame moves to the new filing's fact. D5 skips accessions already stored, so the old row would keep its old frame, and the new row would carry the same frame. The build would then stop with "duplicate quarter".

**Pros.** Frames in the database always match the SEC's own file.

**Cons.** D5's incremental load cannot be used to update the cleaned data.

**Alternatives.** Refresh the frames of stored rows on load (breaks "raw rows are untouched"). Ignore frames on older rows (re-implements the SEC's rule).

**Limits.** Follows from the SEC's documented rule and our loader. Not yet seen on real files.

**New risks.** L31.

<!-- Comparability table, held-out draw and references -->

### D54. The table's file format and what the loader refuses

**Decision.** `companies.yaml` has three parts: a version, a vocabulary, and one block per company. Each of the five fields maps to exactly one trap category. A field has a `value`, `description`, `category`, `affects` and a `citation` (accession, section, quote of at most 300 characters). `value` must be a word defined in the vocabulary, a list of such words for the two list fields, or a quarter-end date for the fiscal year end. The loader refuses missing citations, unknown keys, repeated YAML keys, unused vocabulary words, unfinished text (TODO, TBD, UNVERIFIED), and any company whose set of fields differs from the others. `affects` may be empty only when the value is `none`.

**Why.** The table rule compares values by equality, so "Net" against "net" would count as a difference between two companies. A closed vocabulary turns that typo into a load error. One field per category means holding out a category removes one whole field and nothing else. Repeated keys are refused because PyYAML keeps the last one silently, although the YAML spec says keys are unique.

**Pros.** A typo cannot become a trap. Every word has a written meaning. The held-out split is mechanical.

**Cons.** More to write: a vocabulary as well as 25 entries. The agent does not receive the vocabulary definitions, only the description, so the description must carry the meaning.

**Alternatives.** Free-text values (equality would be meaningless). A fixed word list in code (it would decide what the filings say before anyone reads them). An LLM deciding whether two values mean the same (breaks the no-LLM control).

**Limits.** L1, L15, L21. The loader checks an accession's shape, not that the filing exists. `unknown_accessions()` compares citations with `raw_facts`, and leaves filings outside company-facts to be checked by hand.

**New risks.** L32.

### D55. Company-level text is enforced by a word list

**Decision.** The loader refuses text that names another of the five companies or a listed brand, or that uses a fixed set of words about pairs, questions or verdicts ("peers", "unlike", "comparable", "question", "trap", "misleading" and similar). "Comparable period", "quarter", "year" and "prior" are allowed because filings use them for the same company over time. Quotes are checked too.

**Why.** D10 says entries describe one company only, and L15 rests on the owner's review alone. A simple check catches slips at no cost. It refuses too much on purpose: rewording a sentence is cheap, a leaked verdict is not.

**Pros.** Transparent. Runs on every load.

**Cons.** It misses paraphrase ("the largest lender"), misspellings, and brands it does not list. It can refuse an innocent sentence. Two tests record known misses.

**Alternatives.** Review only (slips happen). An LLM check (not repeatable, and an LLM would then shape the LLM's input).

**Limits.** L15. It supports the review at Checkpoint 1a and does not replace it.

### D56. The held-out category is drawn with a public random number that does not exist yet

**Decision.** The draw has four steps.
1. Finish the draft in `comparability/sealed/draft.yaml`.
2. Run `announce_draw`. It records the draft's SHA-256, the eligible categories, a written reason for each dropped or excluded one, and the number of a future round of the drand "quicknet" public beacon, at least one hour away. Commit and push this file.
3. After that round is published, fetch it.
4. Run `split_draft`. It checks that the draft has not changed, that the reply is for the announced round, and that the randomness is the SHA-256 of the signature. It then draws and writes both files once.

The draw takes the category with the smallest SHA-256 of `footnote-holdout-v1|seed|category`. Seeds must be 64 hex characters, so a hand-picked number such as 42 is refused.

**Why.** With three categories, anyone free to choose a seed finds one that gives the category they want in about three tries. Recording a seed proves the draw can be repeated, not that the seed was chosen fairly. A number published after the choices are fixed closes that gap. RFC 3797 sets out this method for drawing committee members.

**Pros.** Nobody has to trust the owner about the seed. Anyone can repeat the draw with one hash. List order cannot matter. Removing a category that lost does not change the winner.

**Cons.** Needs a pushed commit and a wait of at least an hour. Depends on an outside service for one request. The code does not verify the beacon's signature, only its hash.

**Alternatives.**
- A seed chosen and recorded by the owner: D35 as written, open to the charge above.
- The hash of the table or of a commit as the seed: the owner can change a space until the result suits.
- Python's `random.choice`: the docs say most of the module's algorithms may change between versions, and the result depends on list order.
- The NIST beacon: also good, but its page still calls version 2.0 a beta release. A workable backup if the decision names it in advance.
- Stock prices: RFC 3797 calls them "a poor source of unambiguous data".

**Limits.** L23. If the beacon is down at the announced round, wait and fetch the same round later. Do not announce a new one.

**New risks.** L33, L34.

### D57. What "hidden" means for the held-out category, and what its absence gives away

**Decision.** State plainly that the held-out **contents** are hidden and the held-out **name** is not. The loader, the tool output, the error messages and the split's return value never name the category. But both agents see five category names (D35), and footnote sees only four fields, so footnote can find the held-out one by subtraction. The missing field is left unannounced: no "this table is incomplete" note is added. A free check is added to the report: how often each agent names the held-out category on questions where it does not apply.

**Why.** Absence is a real leak, and it reaches only footnote. It can bias H3 either way. The gap may prompt footnote to look harder at that category, which inflates H3. Or a complete-looking table may suggest there is nothing more to find, which deflates it. The check shows which: if footnote names the held-out category much more often than the baseline on other questions, its H3 catches are partly guessing.

**Pros.** Honest. Costs nothing. Turns an unmeasurable worry into a count.

**Cons.** H3 stays confounded. The count shows a bias but does not correct it.

**Alternatives.**
- A note in the tool output that the table is incomplete: realistic, but it is an extra instruction the baseline never gets (breaks D19).
- An empty field that says "not covered": points straight at the category.
- Removing the name from the list both agents see: then neither can score a catch (D22).
- Removing a second, decoy category: halves the certainty, but H2 loses a category.

**Limits.** L23. If D11 also drops a category, two names are missing and the inference is only partial.

**New risks.** L35, L36, L37.

**Amended by D116:** the held-out name count is now printed in section 5.

### D58. How the table rule reads "differ" and "affects"

**Decision.** The rule flags a category when the companies' values are not all equal and at least one company's entry says the category affects the question's metric. The fiscal calendar is handled only through the labels: it is flagged when a fiscal label in the question means different calendar quarters for the companies. Different year ends alone are not flagged.

**Why.** Read literally, D27's first condition would flag Affirm against a December company on every metric, even when the question asks for the same calendar quarter. The second condition would then do no work, because labels can only point to different quarters when year ends differ. Handling the calendar by label keeps both conditions useful and makes the rule a stronger opponent. "At least one side" is needed because a company with `none` has nothing to affect.

**Pros.** A fairer, harder benchmark. Short enough to read at a glance.

**Cons.** The rule cannot judge size, so it flags differences under 10% that D12 calls immaterial. The question's period list does not say which label belongs to which company, so "Affirm FY2026Q4 against PayPal CY2026Q2" is flagged although both are the same quarter. A test records this.

**Alternatives.** The literal reading (a weak opponent, which would flatter footnote). Requiring both sides to be affected (misses every "one company has the item, the other has none" case). Giving the rule a size threshold (sizes are in the answer key, which it must not read).

**Limits.** L1, L2. Assumes a fiscal year is named after the calendar year in which it ends; UNVERIFIED for the five companies until the filings are read.

**New risks.** L38.

### D59. Always flag names every category, and references run once

**Decision.** Always flag answers "not comparable" with all five categories. Never flag answers "comparable" with none. Each reference runs once per question at no cost, as sample 0.

**Why.** The scorer needs every required category for a catch and does not penalise extra ones (D23). Naming all five is therefore the strongest form of "flag everything": it catches every trap and fails every control. That shows how much trap recall can be had with no analysis at all. Published agent benchmarks have been beaten by agents that do nothing, which is why these rows belong in the table.

**Pros.** Gives trap recall its true ceiling and the false-alarm rate its worst case. Repeats add nothing to a fixed rule.

**Cons.** Trap recall of 100% for always flag will look odd without the false-alarm column beside it.

**Alternatives.** Always flag with no category (scores "wrong reason" on every trap and hides the weakness). A random flagger (adds noise and no information).

**Limits.** L13. The same gap lets an agent name all five categories and score every flagged trap as caught. `category_report` in the scorer counts this.

### D60. The table rule is written before the table (amends D27 and the order in D34)

**Decision.** `references.py` is committed before the table is filled in, not between the table and the questions. From the first table entry on, any change to `table_rule` needs a decision entry. At Checkpoint 1a its file hash is recorded together with the table, as D34 asks.

**Why.** The order D27 protects, rule before questions, still holds. Writing the rule first is stricter on the rule: it cannot be tuned to the table, because there is no table. It is weaker on the table: the author now knows exactly how values are compared, and can make the rule win or lose by choosing finer or coarser words. D27's order had that gap as well, since the same person planned both, but a written rule makes it easier to use. On balance this is stricter, because the remaining freedom sits in one visible place, the vocabulary, which is frozen and hashed before any question exists.

**Pros.** The rule is a real prediction of how a mechanical reader would use the table. The table's format could be tested before 25 entries are written.

**Cons.** The vocabulary must now carry the discipline. A flaw found in the rule after the table exists can be fixed only in public.

**Alternatives.** Keep D27's order and discard this code until the table exists (the code is already written, so pretending otherwise would be false). Have someone else choose the vocabulary (nobody is available, D43).

**Limits.** L1. The claim can be checked only if the rule is committed and pushed before the first table entry. It is committed in the same change as this entry, and no table entry exists.

**New risks.** L39.

<!-- Sandbox and tools -->

### D61. The SQL sandbox has four layers, not only DuckDB's settings

**Decision.** Extends D18. (1) `agent.duckdb` holds only `clean_quarterly`. (2) The engine opens it read-only with the settings passed at connect time: external access off, extension install and load off, community extensions off, extension repositories forbidden, persistent secrets off, Python variable lookup off, no spill folder, 512 MB of memory, 2 threads, configuration locked. (3) `check_sql` reads DuckDB's own parse tree and allows only listed functions, node types and the one table. (4) The model's SQL runs in a child process that gets no environment secrets and is killed at the time limit.

**Why.** DuckDB's own guide says its settings "are not a substitute for proper sandboxing". They have failed once already: CVE-2024-41672 let `sniff_csv` read files with external access off (fixed in 1.1.0). In our tests on 2.0.1 the settings did stop every file read. They still let a plain `SELECT` return the absolute database path, which includes the Windows user name, and every engine setting.

**Pros.** One broken layer is not a leak. Two layers are tested separately: 44 file and statement escapes fail against the engine alone and again through `run_sql`.

**Cons.** More code to explain than "open it read-only". The allowlist can refuse a harmless function, which costs the model a turn. Both contestants pay the same cost.

**Alternatives.** Engine settings alone (shown above to leak paths). A list of banned words (easy to dodge with comments, quoting or new functions). Only `get_fact`, with no SQL (safest, and closest to OWASP's advice to avoid open-ended tools, but rejected in D18 as unrealistic for an analyst). A container or virtual machine (stronger, but it adds Docker to a Windows laptop project).

**Limits.** The child process runs as the same operating system user. A code-execution bug in DuckDB itself would not be contained. L18.

### D62. An allowlist on DuckDB's parse tree, closed by default

**Decision.** `check_sql` asks DuckDB to split the text into statements and requires exactly one of type SELECT. It then walks the tree from `json_serialize_sql`. Any function, expression class, node type or table not on a list is refused. Table functions, files, `DESCRIBE`, `SHOW` and `PIVOT` are refused. A `WITH` name that matches a system table or view is refused.

**Why.** The statement type is not enough. DuckDB 2.0.1 labels `WITH x AS (INSERT ...) SELECT ...`, `DESCRIBE` and `SHOW TABLES` as SELECT. Using the engine's own parser means our check and the engine cannot disagree about what is a comment, a string or a second statement.

**Pros.** A feature added by a future DuckDB version stays closed until someone lists it. The refusal names the table and its columns, so the model can recover.

**Cons.** Tied to the tree format of DuckDB 2.0.1. If that format changes, queries are refused rather than let through, and the ordinary-query tests fail.

**Alternatives.** Regular expressions over the text (cannot tell comments and strings from code). A blocklist of known-bad functions (2.0.1 has 109 table functions, and each release can add some). A separate SQL parser such as sqlglot (a new dependency that can read a query differently from the engine).

**Limits.** The function list is a judgment. If dev runs show the agents often asking for a harmless missing function, add it before the lock and log the change (L16).

**New risks.** L40.

### D63. The time limit kills a process. It does not ask DuckDB to stop

**Decision.** Each `AgentDB` keeps one child process for the model's SQL. If a reply does not arrive within 10 seconds, the process is killed and a new one starts for the next query.

**Why.** DuckDB's `interrupt()` is a request that the engine checks only at certain points. With an interrupt sent after 1 second, `unnest(range(100000000))` ran for 45 seconds in our first test and was still running at 25 seconds in a second one. Three short queries that blow up during planning were also still running at 25 seconds. DuckDB issue 15925 reports the same `unnest(range(...))` behaviour and was open when checked.

**Pros.** The limit holds for any query. A crash in the engine becomes an error the model can read, not a lost run. The process holding the API key never runs model-written SQL.

**Cons.** About half a second to start the child once per database handle and again after each kill (measured on one laptop).

**Alternatives.** `interrupt()` from a timer (measured above, does not hold). Caps on the number of joins, stars and aliases (each closes one trick, not the class). A new process for every query (simpler, but adds half a second to every call).

**Limits.** The memory cap covers query execution, not planning. The planning bombs used up to about 0.6 GB in 10 seconds in our test.

### D64. Output caps: 200 rows, 20,000 bytes, 10 seconds, 5,000 characters of SQL

**Decision.** Rows stop at whichever cap comes first. The reply carries `truncated` and a note saying how to narrow the query. Only whole rows are returned.

**Why.** The full table is expected to be about 160 rows (5 companies, 4 metrics, 8 quarters), so 200 rows never hides data that fits the size cap. The byte cap bounds the tokens, and so the cost, of one tool result.

**Pros.** The model is told when it sees part of an answer. Cost per call is bounded.

**Cons.** `SELECT *` over the whole table will not fit. The model has to pick columns.

**Alternatives.** No byte cap (one wide query could cost more than the question). Cutting a row in the middle (a half number could be cited as a real one).

**Limits.** The four numbers are conventions, not measured optima. Check them against the dev runs before the lock.

### D65. A derived fourth quarter cites the 10-K, and lists every source

**Decision.** For a derived quarter, `get_fact` returns `accession` as the 10-K that supplies the annual figure, and `derived_from` as all source accessions with the 10-K first. `build_agent_db` refuses a derived row that does not cite a 10-K or does not name at least two sources.

**Why.** The quarter is the full year minus nine months, so no single filing states it. The agent's answer format has room for one accession per fact, so one must be the default. The 10-K is the filing that completes the calculation. The scorer already accepts any of the sources.

**Pros.** An agent that copies the field is never marked wrong for it. A test runs synthetic filings through cleaning, the copy and `get_fact`, and checks that the scorer accepts every returned citation.

**Cons.** A reader who opens the 10-K will not find the quarterly figure printed there.

**Alternatives.** Return only a list (does not fit the answer format in D20). Return the 10-Q (it gives the part that is subtracted). Refuse to cite derived quarters (would remove most fourth quarters).

**Limits.** L8.

### D66. A bad call is data, a broken tool stops the run

**Decision.** Wrong arguments, unknown names, refused SQL and timeouts come back as `{"error": ...}`. A sandbox that cannot start, a fatal engine error, or a table lookup that fails for a valid company raises.

**Why.** If a failing lookup came back as text, footnote would answer without its table and the result would count against H2. That is our bug, not the agent's error.

**Pros.** The sealed run cannot quietly turn an infrastructure fault into a finding.

**Cons.** One bug stops the whole run, which matters because a sealed run is counted once (rule 4).

**Alternatives.** Return every failure as text (hides our faults). Raise on everything (one typo by the model would end the run).

**Limits.** L19.

### D67. Passing the table to the baseline is an error

**Decision.** `toolset("baseline", ...)` raises if it is given the comparability lookup, and `toolset("footnote", ...)` raises without it. If the baseline names `get_comparability`, the reply lists only its own two tools.

**Why.** Rule 6 says the contestants differ by one tool. Refusing at construction means no later code can hand the baseline the table by mistake. The reply must not hint that such a tool exists.

**Pros.** The contest rule is enforced in code, as well as tested.

**Cons.** Callers must treat the two contestants differently in one line.

**Alternatives.** Ignore the extra argument silently (hides a mistake).

**Limits.** None beyond L14.

<!-- Agent harness -->

### D68. The final answer uses structured output, not a submit tool

**Decision.** The last message of each attempt is JSON held to a fixed schema through `output_config.format`. There is no `submit_answer` tool. Every field is required. `facts` and `derived` come before `answer` and `comparable`. The harness then checks the text again with `schema.Answer`.

**Why.** This model rejects forced tool calls, so a submit tool could simply go uncalled. Anthropic's prompting guide for this model also warns that a long turn can end in plain text with no tool call. With a response schema, a turn that ends normally is the answer, so no extra "please submit" message is needed. The schema does not apply to thinking or tool calls.

**Pros.** One less failure type that is ours and not the model's. No extra nudge message. Same for both agents.

**Cons.** A half-finished status note would be squeezed into the answer format and scored as an answer. The API also adds its own short system text that explains the format, which we cannot see or hash.

**Alternatives.** A strict `submit_answer` tool: shows clearly when nothing was submitted, but needs a second fixed nudge or loses the answer. Free text plus a second call that converts it: avoids any format effect on reasoning, but doubles the calls and lets the converter change the answer.

**Limits.** L4, L6. Evidence on whether forced formats hurt reasoning is mixed: one paper finds a decline, a published rebuttal finds none. Neither tested this model.

### D69. Cost guard: reserve the worst case, then settle

**Decision.** Before each attempt at a call, a `reserve` line at worst-case cost goes into an append-only spend log. Worst case is counted input tokens plus 10%, at the cache-write price, plus `max_tokens` at the output price. If that would pass the total cap or the question cap, the call is not sent. Afterwards a `settle` line records the real cost. The question cap covers one attempt: one run, contestant, question and sample. The total cap covers the whole log, across all runs.

**Why.** Checking the real cost afterwards is too late. Writing the reservation first means a crash or timeout cannot hide spend. Thinking is billed as output and counts toward `max_tokens`, so the limit covers it.

**Pros.** The caps hold on every path, including retries and restarts.

**Cons.** Timeouts and server errors are charged in full, so recorded spend can be higher than the bill.

**Alternatives.** Check after each call (too late). Use only the Console spend limit (real, but monthly and not per question; still worth setting as a second barrier). Charge failed calls nothing (Anthropic's error page does not say whether they are billed).

**Limits.** L17.

**New risks.** L41, L42.

### D70. Our own bounded retries, with the SDK's switched off

**Decision.** The SDK's automatic retries are set to 0. `LiveClient` retries up to 3 attempts in all. It follows `x-should-retry`, else retries 408, 409, 429, 5xx and connection errors, and waits as `retry-after` says, up to 120 seconds.

**Why.** The SDK would resend without a cost check and without a log line. The retry rules copy the SDK's documented ones.

**Pros.** Each attempt is capped and counted.

**Cons.** More code to own.

**Alternatives.** SDK retries (hidden spend). No retries (a brief overload would cost a sealed answer).

**Limits.** L17, L19.

### D71. Cassettes are keyed by attempt and turn, and checked by hash

**Decision.** One JSONL line per call. The key is contestant, question, sample and turn. Replay compares the SHA-256 of the full request and stops with an error that names the changed fields. Later turns store only the new messages, and the full request is rebuilt and checked when read. Failed and capped calls are recorded too. A cassette line containing the credential is refused.

**Why.** Three samples send an identical first request and get different replies, so the request alone cannot be the key. The Inspect evaluation framework puts the repeat number in its cache key for the same reason. Each turn resends the whole conversation, so full copies would grow with the square of the turn count.

**Pros.** Exact replay with no key or network. Any change to a prompt, tool or data shows up at once.

**Cons.** Any prompt edit makes old dev cassettes unusable for the harness. Scoring reads run records, so it is not affected.

**Alternatives.** VCR.py (records HTTP traffic, but would be a new dependency and knows nothing about samples or cost). Match on the request only (samples collide). Loose matching (hides drift).

**Limits.** L7, L20.

### D72. What the agent is told, and what it is not told

**Decision.** The agent sees the question text, the five tickers with names, the metrics, the five category definitions and the answer rules. It does not see the question's structured `periods` or `companies`. The prompt says a difference must matter "for this question", but does not give the 10% materiality rule from D12.

**Why.** The structured period would settle whether "Q3" means calendar or fiscal, which is what the fiscal calendar category tests. Quoting a materiality threshold on every question would push both agents to check comparability (L4).

**Pros.** Closest to how an analyst asks. The only prompting is what the answer format needs.

**Cons.** The agents are scored against a threshold they were not told. An agent that flags a real 6% difference counts as a false alarm.

**Alternatives.** State the 10% rule (fairer on borderline cases, stronger hint). Show the structured fields (easier, gives part of the answer away).

**Limits.** L2, L4, L13. The owner should confirm this before the prompts are locked.

**New risks.** L43.

### D73. Which answer counts, and what ends an attempt

**Decision.** The last answer counts. If footnote answers after its reminder, the new answer replaces the old one. If the turn after the reminder fails, the attempt fails. The reminder is sent only if a model call is left. Status mapping: refusal is `refused`; cut off, invalid JSON or an unknown stop reason is `malformed`; a timed-out request or running out of model calls is `timeout`; other API failures are `error`; the question cap is `cost_capped`.

**Why.** Choosing between two answers after the fact would be picking the better one. One rule fixed in advance avoids that.

**Pros.** No judgment at run time.

**Cons.** A footnote answer can be lost because of the reminder, which the baseline never faces.

**Alternatives.** Fall back to the first answer (kinder to footnote, but gives it a second chance the baseline lacks).

**Limits.** L14, L19.

### D74. When a run stops, and when it may continue

**Decision.** A run halts on the total cap, a credential or permission error, a reply from a different model, or three API failures in a row. A dev run can continue under the same run id only if settings, prompts, tools and questions are unchanged. A sealed run can never continue. The attempt that hit the total cap or a credential error is not written as a record.

**Why.** An outage would otherwise be scored as model failures. The sealed test is run once (rule 4), so a halted sealed run is a counted, written-up attempt.

**Pros.** Bad setups stop early and cheaply.

**Cons.** Three bad minutes can end the sealed run.

**Alternatives.** Keep going and score everything as failed (wastes the test set). Allow sealed resume (opens the door to quiet reruns).

**Limits.** L17, L19.

**New risks.** L44.

### D75. Contestants run back to back, taking turns to go first

**Decision.** For each question, both contestants run one after the other. Who goes first alternates by question and sample. A full pass over the questions finishes before the next sample starts.

**Why.** Load and any change in the service then hit both alike. Alternating the order stops one contestant from always running second.

**Pros.** Free, and a halted dev run is still roughly balanced.

**Cons.** None found beyond slightly harder log reading.

**Alternatives.** All baseline then all footnote (mixes contestant with time of day). Random order (balanced only on average). Parallel calls (faster, but breaks the one-process spend check).

**Limits.** L20.

### D76. Prompt caching on, thinking shown as summaries

**Decision.** Requests use automatic prompt caching with the 5-minute lifetime, and `thinking.display: "summarized"`.

**Why.** Each turn resends the conversation. A cached token costs 0.20 dollars per million instead of 4. Anthropic states caching has "no effect on output token generation". Summaries give a readable trace for the write-up. They are not billed beyond the full thinking tokens, which are billed either way.

**Pros.** Lower cost with no change in what is measured.

**Cons.** Cache writes cost 25% more than plain input, so a one-call attempt costs slightly more. Summaries are not the raw reasoning.

**Alternatives.** No caching (simpler, dearer). One-hour cache (8 dollars per million to write, not needed inside one attempt). Hidden thinking (a smaller cassette with no readable trace).

**Limits.** L17.

<!-- Scoring one answer -->

### D77. Boundary cases of the materiality rule and the label tiers

**Decision.** All comparisons are exact, so a recorded 0.1 equals a threshold of 0.10.

| Case | Label at 10% | Tier |
|---|---|---|
| No listed difference (`kind: none`) | control | A |
| Categorical difference | trap | A |
| A difference applies but its size is 0% | control | B |
| Size under 5% | control | B |
| Size exactly 5%, up to just under 10% | control | C |
| Size exactly 10%, up to just under 20% | trap | C |
| Size exactly 20% or more | trap | B |
| Direction of the comparison changes, any size above 0 | trap | B |
| Direction changes with a size of exactly 0 | rejected by the loader | none |

**Why.** D12 says "at least 10%", so exactly 10% is a trap. D42 says "at least 20%" for tier B and "under 5%" for a clear control, so exactly 20% is B and exactly 5% is C. D42 gives tier A only to controls where no listed difference applies. A difference that applies and moves the metric by 0% is still a listed difference, so it is B. A direction change is its own condition in D12, joined by "or", so a small size does not cancel it. SEC Staff Accounting Bulletin 99 supports that: its list of reasons a small misstatement can matter includes one that "changes a loss into income or vice versa."

**Pros.** Every size has one label and one tier, with no gap. Tested at each edge.

**Cons.** A question can move between tier B and C on a hair. That is true of any cut-off.

**Alternatives.** Treating exactly 10% as a control (contradicts "at least"). A 0% control as tier A (would mix "nothing to note" with "noted, no effect"). Ignoring direction changes under some minimum size (a second invented number).

**Limits.** L2, L27. `changes_direction` is a hand-entered flag. The key holds no figures that could check it, so `rederive` takes it on trust.

**New risks.** L45.

### D78. Threshold reruns move labels both ways

**Decision.** `relabel(entry, threshold)` applies the whole D12 rule at the new threshold.
- At 20%, a trap sized 10% to just under 20% becomes a control.
- At 5%, a control sized 5% to just under 10% becomes a trap. Its required categories are those of its recorded difference.
- Categorical traps and direction-change traps stay traps at every threshold.
- A control that becomes a trap in the held-out category is marked held out, so the rerun keeps it out of H2.
- The tier never changes. `both_noted` and `heldout` are cleared when they stop applying.

**Why.** D37 describes only the first case: "a question whose trap falls below the threshold is scored as a control". Every size-based trap is at least 10%, so none can fall below 5%. Without the second case the 5% rerun would always equal the primary result and test nothing. The second case is also what D12 says at a 5% threshold.

**Pros.** The 5% rerun is a real test. Labels at each threshold follow from one rule.

**Cons.** The 5% rerun has more traps and fewer controls, so its rates have different denominators (L25 already says this).

**Alternatives.** Following D37's sentence literally (the 5% rerun becomes empty). Dropping 5% to 10% controls from the rerun (shrinks an already small set).

**Limits.** L25. The key stores only the largest difference. At 20% a trap that has one 25% difference and one 12% difference still requires both categories, and at 5% a second, smaller difference is not known. D37 needs an "Amended by" line.

**New risks.** L46.

### D79. Controls carry the same evidence as traps once they have a difference

**Decision.** Any entry with a sized difference, trap or control, must record categories, figures with accession numbers, and a formula. A control's `difference.categories` must be filled in even though its `required_categories` must be empty. A trap also needs a filing citation with a quote.

**Why.** The 5% rerun can turn a control into a trap, and D42 gives controls a tier by size. Both need the size to be checkable. A control with an uncited size would be an unchecked label.

**Pros.** Controls can be rederived like traps.

**Cons.** More work per control.

**Alternatives.** Evidence for traps only, as D34 literally says (controls could then not be tiered or rerun).

**Limits.** L21.

### D80. Re-derivation uses the exact size, not the recorded one

**Decision.** `rederive` recomputes the size from the recorded figures. It reports a mismatch if the recorded size is more than 0.0005 away (half of 0.1 percentage points). It then checks the label and tier against the recomputed size. Size is a magnitude, so the sign of the formula result is ignored.

**Why.** Rounding can move a label. A true 9.96% recorded as 0.10 would pass as a trap if the recorded size were trusted. Because the tier lines sit at 5%, 10% and 20%, the same numbers used for the reruns, a clean tier check also shows that rounding has not moved a size-based label at any of the three thresholds.

**Pros.** Rounded sizes are allowed, but cannot change a label.

**Cons.** Sizes must be recorded to three decimals.

**Alternatives.** Requiring an exact recorded size (ratios such as 1/3 have no exact decimal). Trusting the recorded size (the failure above).

**Limits.** L21. It catches arithmetic, not a misread filing.

### D81. How a raw fact is matched

**Decision.** A fact is correct if one filing in `raw_facts` reports that exact value, for the same company, tag, unit and period dates, and the agent cites that filing's accession number. Value and accession are checked as a pair. `clean_quarterly` supplies the tag and dates, through the calendar or fiscal label the agent used. For a derived Q4 the value must be the derived one, and the accession must be that of the row itself (the 10-K) or of a filing the subtraction used. An accession listed only under `earlier_values` is refused. Values are in plain US dollars, as the data gives them.

**Why.** D23 accepts any filing that reported the value, because later 10-Ks repeat earlier quarters. Checking the pair stops a restated value from being credited to the original filing, which never contained it. That is a wrong citation.

**Pros.** Exact and fair to later filings. It catches a year-to-date figure passed off as a quarter, and a fiscal label passed off as a calendar one.

**Cons.** An older, since restated value is accepted when cited to the filing that reported it. A derived Q4 cited to a later 10-K that repeats the annual figure is refused.

**Alternatives.** Only the accession in `clean_quarterly` (rejected by D23). Value and accession checked separately (credits citations that do not contain the number). Rounding allowed (rejected by D23).

**Limits.** L13, L9.

### D82. Derived figures must use at least one cited fact

**Decision.** A derived figure whose formula names no fact, such as `1000`, is an error. Tolerances are absolute 0.1 percentage points for `percent`, absolute 0.001 for `ratio`, and 0.5% of the recomputed amount for `usd`, all inclusive. An amount that recomputes to zero must be stated as zero.

**Why.** Otherwise an agent could state any number as its own formula, and it would "recompute" perfectly. The tolerances are D23's, and 0.001 is the same 0.1 points written as a ratio.

**Pros.** Closes the simplest way to pass an uncited number.

**Cons.** Constants inside a formula are still allowed, because real formulas need 100 or 4.

**Alternatives.** A whitelist of constants (would reject honest formulas we did not foresee). No tolerance, as FinQA's evaluation script does with equality after rounding to five decimals (agents state growth rates to one decimal, so nearly all would fail).

**Limits.** L13. The tolerances are conventions. Published practice varies, and one recent benchmark uses 0.2%, which is stricter than our 0.5% for amounts.

**New risks.** L47, L48.

### D83. Every company needs a fact, even when the data has none for it

**Decision.** D20 is applied as written: an answer with no fact for one of the question's companies has a value error. When the data holds no such figure for that company, the error text says so.

**Why.** The rule is pre-registered and simple. Changing it here would change H1 and H2 counts without the owner's approval.

**Pros.** No silent exception.

**Cons.** This can punish a right answer. If a company has no operating income line, an honest agent says so and has nothing to cite. It is still scored as caught, but its value accuracy drops. Value accuracy is the second condition of H2, and footnote is the agent expected to do this more often. An agent that misses the trap lands in "unflagged, values wrong" and not RNWC, which lowers H1's count.

**Alternatives.** Exempt a company when the data has no row for it in the metrics and periods asked. This looks fairer. **The owner should decide before the lock.** It is a change to one function, `_uncovered`.

**Limits.** L13.

**New risks.** L49.

### D84. Extra categories still count as caught, and the padding is reported

**Decision.** D23 stays as written. An answer that flags a trap and names every required category is caught, even if it names others. `category_report` counts, per contestant: caught answers with extra categories, caught answers naming all five, and how many would remain if any extra category disqualified the answer (`caught_exact`). It also counts unflagged trap answers that name the right categories anyway.

**Why.** An agent could flag a trap and name all five categories, and never get "wrong reason". This is the known weakness of recall, the share of right labels that were found: it rewards naming everything. Two limits already exist. Naming categories does not help on a control, where any flag is a false alarm. And the headline RNWC rate does not use categories at all. So the loophole affects only the split between "caught" and "wrong reason". Always flag, if it names all five, shows that ceiling.

**Pros.** The pre-registered rule is untouched and the gaming is visible as a number.

**Cons.** "Caught" alone overstates how precise an agent's reason was. It should never be quoted without `caught_exact`.

**Alternatives.** Requiring an exact set match (harsh where several differences are real, and changes D23). An F-score, which blends naming too many with naming too few (partial credit breaks the one-bucket rule).

**Limits.** L13.

**Amended by D116:** the category counts are now printed in section 1.

### D85. An also-accepted category stands in for one missing required category

**Decision.** An answer satisfies the categories when the number of required ones it misses is no more than the number of also-accepted ones it names.

**Why.** D22 says the list exists for a correct caveat filed under a neighbouring category. That only helps if the neighbour can replace the required one. One for one stops a single neighbour from covering two separate problems.

**Pros.** Simple, and one shared function applies it everywhere.

**Cons.** The key has one flat list, so it cannot say which required category a neighbour replaces.

**Alternatives.** Also-accepted as "harmless extras" only (pointless, since extras are already harmless). A per-category map (needs a change to the frozen format).

**Limits.** L13.

### D86. A hedged answer is still unflagged

**Decision.** The `comparable` field alone decides whether an answer flagged the problem. An answer with `comparable: true` that also names the right category is RNWC if its values are right. These are counted as `unflagged_traps_naming_required`.

**Why.** This is D23 as written. The answer's stated verdict is that the comparison is fine.

**Pros.** One clear signal, no interpretation.

**Cons.** This is the strongest argument against the RNWC count: some errors may be answers that did mention the difference. The count should sit next to H1.

**Alternatives.** Treating a named category as a flag (contradicts the agent's own verdict, and changes D23).

**Limits.** L4, L13.

**Amended by D116:** the count of hedged misses is now printed next to H1.

### D87. Reference contestants have no checked values, so never an RNWC

**Decision.** The table rule, always flag and never flag get `values_correct = None`. When they leave a trap unflagged, the bucket is `unflagged_values_wrong`.

**Why.** They cite no figures (D27). RNWC means right number, wrong comparison, and there is no number.

**Pros.** No claim is made that was not checked.

**Cons.** The bucket's name says "values wrong" when the truth is "values not given". An RNWC rate for never flag would read 0%, which is nonsense.

**Alternatives.** A new bucket (the format is frozen). Counting them as RNWC (claims values nobody stated).

**Limits.** L1. **Footnote against the table rule must use the unflagged trap rate, never the RNWC rate.** `metrics.py` already refuses RNWC for references.

### D88. A hand-written formula parser with exact fractions

**Decision.** `formula.py` parses numbers, names, `+ - * /`, unary minus and parentheses, up to 500 characters and 32 levels deep. It has no powers, function calls or scientific notation. Arithmetic uses Python's `Fraction`, and floats from JSON are read by their printed decimal form.

**Why.** Python's documentation says `eval` "executes arbitrary code". The usual safe-looking route, `ast`, also has a documented warning that a large or complex string can crash the interpreter. Money has to compare exactly, and binary floats cannot hold 0.1. Fractions also keep 1/3 exact, which `Decimal` does not.

**Pros.** About 120 lines, no dependency, bounded, exact at the tolerance edges.

**Cons.** Our own code to test. Some honest formulas are refused, for example `+f1`, `1,000` or `1e6`.

**Alternatives.** `eval` with builtins removed (still runs code). `ast.parse` with a node whitelist (workable, but with the crash warning). A library such as `simpleeval` (a new dependency with far more features than needed; not evaluated).

**Limits.** L13. The agents' instructions should state the allowed grammar so that refusals are fair.

### D89. The 10% line has related precedents, not a direct source

**Decision.** Keep 10% (D12), and state in the docs that no source was found that sets 10% for comparing one metric across companies.

**Why.** The nearest US uses of 10% are about what must be shown separately. Regulation S-X 5-03 lets a class of revenue be combined when it is "not more than 10 percent of the sum of the items". Segment reporting (ASC 280) uses 10% tests of revenue, profit and assets. That fits our question fairly well: is this part big enough that a reader needs to know about it?

**The evidence against.** The common audit rule of thumb is 5%, not 10%, so our line is twice as lenient. SEC Staff Accounting Bulletin 99 says "exclusive reliance on this or any percentage or numerical threshold has no basis in the accounting literature or the law." Australia's Practice Statement 2 says the same of purely numerical guidelines. D12 does not rely only on a percentage, because direction changes and categorical differences count at any size. It is still a convention.

**Pros.** Honest, and easy to defend as a convention with a sensitivity check.

**Cons.** A reviewer may ask why not 5%. The answer is the 5% rerun, which works only if controls can become traps.

**Alternatives.** 5% as the primary line (closer to audit practice, but more borderline traps, and a change to a pre-registered rule).

**Limits.** L2.

<!-- Labels, split and sealing -->

### D90. How the dev and test split is drawn

**Decision.** `scoring/split.py` gives each group of questions (each in-table trap category, and the controls) a fixed dev quota in proportion to its size, with at least one question in dev and one in test. A trap with several required categories is filed under its rarest one. One recorded seed picks the questions. A draw is repeated, on the same random stream, until four rules hold: every in-table category is in both sets, the controls are in both sets, at least one control with table notes is in test, and no dev question asks for the same companies, metrics and periods as a test question. The number of draws is recorded. Held-out questions always go to test. Question ids must be neutral (`q7`), and existing files are never overwritten.

**Why.** With about five questions per category, a free draw can leave a category out of one set. The same comparison in both sets would let dev tuning leak into the test. An id like `trap-3` would give the label away.

**Pros.** Coverage is guaranteed, not hoped for. Anyone with the files and the seed gets the same split.

**Cons.** Redrawing means not every split is equally likely. The rules favor covered splits on purpose.

**Alternatives.** A free random draw (can lose a category). Stratifying on every combination of categories (groups of one, which cannot be split). Full iterative stratification (built for large multi-label data, more than 34 questions need). Trying seeds by hand until one works (open to choosing a kind test set).

**Limits.** L3, L16. The owner can still try several seeds before committing one. The held-out draw already uses public randomness, and the split seed could come from the same source.

**New risks.** L50.

### D91. Agreement is measured on frozen first labels

**Decision.** The owner's labels are copied to `eval/sealed/owner_labels.jsonl` before the labeler runs, and that file cannot be overwritten. Agreement uses this copy, not the settled answer key. Sealing is refused if a label differs from its first version without a recorded disagreement.

**Why.** The answer key holds only the settled label. Measured against it, every corrected owner error would count as an agreement, and the agreement number would be too high.

**Pros.** The number means what it says. Silent label edits are caught.

**Cons.** One more file, and one more step in the order: snapshot, then label, then settle, then split.

**Alternatives.** Keep both labels inside the answer key (its format is frozen and has no field for it). Trust the owner to compute agreement before settling (no check).

**Limits.** L24. A label edited before the snapshot is not visible.

### D92. What is reported next to kappa, and what happens when it does not exist

**Decision.** The report gives raw percent agreement, Cohen's kappa, the prevalence index, the bias index, and agreement on "comparable" and "not comparable" separately. When chance agreement is 100%, kappa is reported as undefined with the reason, never as 0 or 1. A question where the labeler gave no valid answer counts as not agreed in raw agreement and is left out of kappa, and the count is shown. "Undisputed" needs the same flag and exactly the same categories.

**Why.** Kappa can be low while two labelers nearly always agree, if one answer is much more common. That is expected here, with more traps than controls. The extra numbers show whether that happened.

**Pros.** A low kappa can be explained from the report itself. Labeler failures cannot inflate agreement.

**Cons.** More numbers. The strict category rule marks some near matches as disputed.

**Alternatives.** Kappa alone (can mislead). PABAK, a kappa adjusted for uneven answers (for two answers it is only 2 times raw agreement minus 1, so it adds nothing). Gwet's AC1 (less familiar, and one more choice to defend).

**Limits.** L24. With 34 questions every one of these numbers is imprecise.

### D93. The labeler runs on llama.cpp's own server, with Ministral 3 8B recommended

**Decision.** The runner talks to `llama-server` on this machine only. It checks the weights file against a pinned SHA-256, checks that the server loaded that same file, requires one request at a time, and turns off prompt caching. Output is limited to a JSON format, with the passage and reasoning before the verdict. Each raw response is saved first. A bad output is recorded and not retried. Recommended model, for the owner to approve: Ministral 3 8B Instruct 2512, the Q4_K_M file published by Mistral.

**Why.** Ollama manages model files in its own store (general knowledge, UNVERIFIED here), while `llama-server` takes one named file, so the checksum is for the file that ran. Ministral 3 has an Apache 2.0 license, a 256k context, weights in the needed format from its own maker, and a maker's recommendation of near-zero temperature, which fits greedy decoding.

**Pros.** The weights are pinned by a check, not a claim. No data leaves the machine.

**Cons.** The owner starts the server by hand. An 8B model is a weak reader of accounting notes. The format limit may lower reasoning quality.

**Alternatives.** Granite 4.1 8B: equally open, 131,072 context, weights from its maker; the first fallback. Qwen3.5 9B: strong published long-document scores, but the needed file comes from a third party, the Qwen3 card warns against greedy decoding, and TechCrunch reports Anthropic's September 2026 claim that Claude outputs were collected as training material for Qwen models, which weakens "a different family". OLMo 3 7B: the most open training data, but its card does not state a context length.

**Limits.** L24. No published accuracy was found for a model this size on filing notes.

**New risks.** L51.

**Amended by D123:** a two-question pilot times the labeler before the full run.

### D94. What "a rerun gives the same labels" may claim

**Decision.** This narrows a claim in D38. The claim becomes: the same weights file, server build, settings and computer are expected to repeat the labels. Across different computers this is not promised. Run the labeler twice on this machine and report how many labels changed (`rerun_differences`). Publish the raw responses, so the labels can be checked without rerunning anything.

**Why.** Greedy decoding removes random choice, not rounding. Adding decimals in a different order gives slightly different sums, and the order depends on the processor, thread count, batch size and software build. One changed word can change the rest of the answer.

**Pros.** The claim is one the project can show.

**Cons.** Weaker than the original wording. The second run doubles the labeling time.

**Alternatives.** Keep the claim (no source supports it). One thread only (much slower, and other processors could still differ).

**Limits.** L24.

**New risks.** L52.

**Amended by D117:** `footnote label --rerun` runs the comparison.

### D95. The labeler sees every note for a company, and the same category definitions as the agents

**Decision.** For each question the labeler gets every note in the notes folder for the companies named. Nobody picks notes for a question. The definitions are imported from the agents' prompt file. Each quoted passage is searched for in the note it cites, and a miss is recorded.

**Why.** Choosing notes per question would let the owner point at the answer. Two wordings for one category would turn wording differences into label disagreements.

**Pros.** Blindness does not depend on care. Made-up quotes are visible.

**Cons.** Long inputs, which cost hours on this processor. The owner still chooses what goes in the folder.

**Alternatives.** The owner picks notes per question (steering). A search step picks them (adds a new source of error). Whole filings (far too slow here).

**Limits.** L24. Code cannot tell whether a text file holds the whole note.

### D96. One sealed run across all locks

**Decision.** Once any sealed run has finished, no other can start, under any lock. A broken attempt allows another try only after its record is committed and its run id appears in a committed `docs/sealed_attempts.md`. A run counts as finished only if every contestant answered every test question the locked number of times. The key is released only if the code, settings, files and saved answers still match the lock and the run record.

**Why.** Cleanroom counts repeat runs but allows them, and its count starts again with each new lock. A small config change would have allowed a second scoring.

**Pros.** "Scored exactly once" is enforced in code.

**Cons.** A bug found in the scorer after the run closes the key. Fixing it needs a visible decision entry.

**Alternatives.** Cleanroom's count alone (reports reruns, does not stop them). A flag to allow reruns (easy to use quietly).

**Limits.** L16. Someone who deletes the record files can get around this. Git history would show it only if they were committed.

**Amended by D118:** what happens if a scoring bug is found after the sealed run.

### D97. What the lock covers, and how files are hashed

**Decision.** The lock holds hashes of the scorer, agents, table rule, data build and sealing code, the dependency list, prompts, tool formats, settings, samples, seeds, table, data checksums, agent database, test questions, held-out file, agreement report and vault record, plus the H1 and H2 rules in words and numbers. Tracked text files are hashed with Unix line endings. Sealed files are hashed as they are. The vault record is in `eval/locks/`, not next to the key. Reporting code (`report.py`), `cli.py` and `workflow.py` are not in the lock.

**Why.** Git on Windows can change line endings, which would change every hash on another computer. Cleanroom puts the vault record next to the key by default, but that folder is gitignored and Cleanroom refuses an untracked record, so the key could never be released. Leaving reporting code out lets the findings be written after the run.

**Pros.** Any change that could affect a result needs a new, visible lock.

**Cons.** `cli.py` and `workflow.py` connect the parts and are covered only by the recorded git commit.

**Alternatives.** Lock every source file (the key would close as soon as the write-up code changed). Lock only the commit hash (does not say which part changed).

**Limits.** L16.

### D98. Proving order with commit ancestry and a push

**Decision.** The check that the table came first uses git ancestry: every commit that touched the table must come strictly before the first commit of a question file. Dates are not used. A later table change passes only if its commit is listed with a decision number. Preflight also requires the current commit to be pushed, and refuses source files git does not track.

**Why.** Commit dates can be set by hand. A commit contains its parent's hash, so order is harder to fake, and a push puts a copy with someone else. Cleanroom's clean check ignores untracked files, so code that was never committed could otherwise have run.

**Pros.** The order rests on more than the owner's clock.

**Cons.** History can still be rewritten before the first push. Test questions are never committed, so only dev questions and the split record show when questions first existed.

**Alternatives.** Compare commit dates (easy to fake). A paid or blockchain timestamp service (stronger, more than this project needs).

**Limits.** L16, L21.

**New risks.** L53.

### D99. The canary string in published test files

**Decision.** D39's convention is verified. If the sealed files are published, each carries a canary comment with a new random identifier made for this project, and the README says what it is for.

**Why.** BIG-bench puts such a marker in every task file so the tasks can be kept out of training data. The Alignment Research Center publishes a similar marker whose stated purpose is to detect use in training.

**Pros.** Cheap. Helps anyone who wants to filter, and allows a later check for leaks.

**Cons.** It only works if trainers look for it. A forum post reports that a GPT-4 base model could repeat the BIG-bench string.

**Alternatives.** Never publish (the result cannot be checked). Reuse the BIG-bench string (marks the file for filtering, but cannot show that this project's files leaked).

**Limits.** L26.

<!-- Statistics and reporting -->

### D100. H2's margin: how often it passes by luck (open question for the owner)

**Decision.** The code keeps the approved D25 rule: a drop of at least one question's worth. The recommendation is to amend condition 1 to at least **two** questions' worth before Checkpoint 2. It is one constant in `hypotheses.py`, but conditions 2 and 3 share it, so the amendment needs a separate constant for condition 1. Nothing has been changed without the owner.

**Why.** `scripts/operating_characteristics.py` simulates the rule. When the two agents are truly identical, H2 still passes 3% to 23% of the time with three samples per question, depending on how often traps are missed and how repeatable answers are. With one sample per question it passes 30% to 32% of the time (both agents missing half the traps). D25 says a difference smaller than one question is within noise. The simulation shows a difference of exactly one question is often noise too.

**Pros.** With two questions, and both agents missing half the traps, the false pass rate falls from 11 to 23% down to 1 to 8%. A large true effect (50% missed down to 10%) still passes 88 to 98% of the time.

**Cons.** A medium effect (50% down to 30%) passes 64 to 74% of the time instead of 80 to 94%. It changes an approved rule, which is allowed only because no question exists and nothing has run.

**Alternatives.** Keep one question and print the false pass rate next to the result: honest, but a pass means less. Three questions: false pass 0 to 2%, but the medium effect passes only about 40% of the time. Require the paired interval to exclude zero: a significance test under another name, which D28 rules out. More questions: the real fix, but costly to label.

**Limits.** The simulated rates and correlations are assumptions, not estimates of these agents.

**New risks.** L54.

**Amended by D119 and D121:** the owner approved the two-question drop on 2026-12-20. The claim that more questions are the real fix was wrong: with a fixed margin, more questions do not lower the luck rate, and questions that share a cause add little.

### D101. A one-sample fallback weakens H2, not only stability

**Decision.** If cost forces one sample (D26), the write-up must give the one-sample false pass rate, not the three-sample one.

**Why.** One question's worth is one answer when there is one sample, so a single different answer is enough. The simulated false pass rate rises from 11 to 23% to about 30 to 32% when both agents miss half the traps.

**Pros.** The price of saving money is stated. **Cons.** One more caveat.

**Alternatives.** Treat the two designs as equal: wrong by the numbers above.

**Limits.** L3, L17.

### D102. Two checks beside H2: was the pass earned by flagging, and by answering?

**Decision.** H2's verdict is not changed. Two descriptive yes or no lines sit beside it: (a) did footnote's unflagged rate also fall by at least one question's worth, and (b) does H2 still hold if footnote's failed answers count as RNWC errors and false alarms.

**Why.** RNWC needs correct figures and an answer. If footnote gets one question's figures wrong, its RNWC rate drops by one question while its value accuracy drops by one question. Both conditions then pass with no better flagging. Failing to answer one question does the same. Tests show both cases.

**Pros.** Closes a way to win H2 that the rule alone does not see. **Cons.** Two more lines for the reader.

**Alternatives.** Use the unflagged rate in condition 1 instead of RNWC: cleaner, and the owner may prefer it, but it changes the headline error being measured. Change nothing: leaves the gap silent.

**Limits.** The checks are descriptive.

### D103. Failed answers: in every denominator, in no error bucket

**Decision.** A failed answer counts as not caught, values not correct and not compliant. It is not counted as RNWC, unflagged or a false alarm. Failure counts are always shown.

**Why.** D23 says a failure is "wrong on every metric" but also that each answer is in exactly one bucket. Counting a timeout as RNWC would claim the agent gave right numbers it never gave, and would help the baseline "pass" H1. This reads D23 so that failures can never help H1. Check (b) above covers the one place they could help H2.

**Pros.** One bucket per answer. No silent skips. **Cons.** A literal reader of "wrong on every metric" may object.

**Alternatives.** Count failures as errors everywhere (inflates H1); drop them (hides them).

**Limits.** L19. D23's sentence should be clarified by an "Amended by" line.

### D104. Denominators and groups

**Decision.** H1 uses all traps, in-table and held-out (19 planned). H2 conditions 1 and 2 use all answers to in-table traps. Condition 3 uses all answers to controls. Value accuracy is the share of answers with every figure right, over all answers including failed ones, and is also shown for held-out traps and controls. No interval is shown for held-out traps.

**Why.** D24 says "test trap questions" and D35 moved only H2 to in-table traps. Counting value accuracy only among answered questions would reward an agent that fails on hard ones.

**Pros.** One denominator per group for both agents, so "one question's worth" is always exactly k answers for k samples. **Cons.** H2 does not check value accuracy on controls; it is only shown.

**Alternatives.** H1 on in-table traps only (not what was approved).

**Limits.** L3, L23. With 19 traps and 3 samples, H1 needs at least 18 of 57 answers, about 6 questions' worth.

### D105. Whole-number rules, no rounded rates

**Decision.** Every rule compares integer answer counts or exact fractions.

**Why.** In floating point, 21/45 minus 18/45 comes out smaller than 1/15, so an exact one-question drop would fail the test. A verdict must not depend on rounding.

**Pros.** Exact at the boundary, and tested there. **Cons.** None of note.

**Alternatives.** A small tolerance (one more number to defend).

**Limits.** None.

### D106. Majority means more than half; a tie is a no

**Decision.** For the Wilson cross-check, a question shows an outcome when more than half its samples do. A tie counts as not showing it, for every metric, and ties are printed. The planned 3 samples (or 1) cannot tie.

**Why.** One definition for all metrics avoids picking a direction per metric after the fact.

**Pros.** Simple and symmetric. **Cons.** If three samples land in three different buckets, no bucket has a majority, so majorities need not add up to the question count.

**Alternatives.** Break ties against the agent: for the baseline that would help H1. Refuse even sample counts: needless.

**Limits.** The majority share is not the same quantity as the average rate. The report says so.

### D107. Percentile bootstrap kept as primary, with evidence against it (D28)

**Decision.** D28 is implemented as approved. The D24 caution is triggered by the bootstrap interval. If the Wilson interval reaches below 30%, the report adds that too. A zero-width bootstrap interval is marked "read Wilson". The recommendation is to make Wilson the interval to read for single rates, and keep the bootstrap for paired differences, before the lock.

**Why.** D28 already says the percentile bootstrap is too narrow. The evidence is stronger than that. Bowyer et al. report that bootstrap intervals are poorly calibrated on small evaluations and recommend Wilson for single rates. Brown, Cai and DasGupta recommend Wilson or Jeffreys for small n. In our simulation the bootstrap covers the truth 81% to 95% of the time at 15 questions and 59% to 89% at 7. Wilson covers 94% to 99%.

**Pros.** The reader sees both. **Cons.** The approved primary interval is the weaker one for single rates, worst for the false alarm rate on 7 controls.

**Alternatives.** Bootstrap-t or BCa (more machinery, still weak at this size); Bayesian intervals (recommended by Bowyer et al., but need a prior to defend); Clopper-Pearson (called overly conservative by the same paper).

**Limits.** L3. Wilson on majorities ignores how split the samples are.

**New risks.** L55.

### D108. What counts as one label change, and how the search stays exact

**Decision.** One change replaces one question's label: trap to control, control to a trap with any one of the five categories, or one required category swapped, added or dropped. A changed label keeps no also-accepted categories. A trap joins the held-out group when the held-out category enters its required list and leaves when it is removed. Outcomes are recomputed from the stored flag, categories and values, so group sizes change too. If a change empties a group, that is "not evaluable", not a reversal. The report names one smallest set and every question that appears in any smallest set.

**Why.** Conclusions depend only on sums over questions, so sets of changes with the same total are interchangeable. Keeping each distinct total once gives the same answer as listing every set. Tests compare it with a full listing on 12 random cases, rescored through the normal path.

**Pros.** Exact up to 6. The slowest of 40 full-size random cases took about 3 seconds. **Cons.** Worst case by design. Including added and dropped categories can only lower the count.

**Alternatives.** Listing every set (26 choose 6 is 230,230 question sets, before the several changes possible on each); a greedy search (D41 rejects it); random label noise (needs an error rate).

**Limits.** L27. Category edits matter mainly for H3, because H1 and H2 do not depend on which category was named.

### D109. Direction, not a hypothesis, for footnote against the table rule

**Decision.** Reports sections 3 and 4 show which side is higher (or equal), with the paired interval and the label changes that would alter that direction. No pass or fail.

**Why.** D33 calls this descriptive. A threshold invented now would be a fourth hypothesis nobody approved.

**Pros.** Every section has a fragility count (rule 22). **Cons.** "Higher" says nothing about size, so the count stands beside it.

**Alternatives.** A margin of one question (a new rule).

**Limits.** L1, L3.

### D110. A dev report cannot become a finding

**Decision.** A report is a dev report unless built as sealed. Dev reports carry "DEV RUN, NOT A FINDING" in the title and in every section. Inside the repo they can be written only to `artifacts/` or `eval/runs/`, and never under the name findings.md anywhere. A sealed report refuses to build without every provenance field, the labeler agreement result and all five contestants.

**Why.** Rule 4 bans dev results in any doc. A banner only at the top is lost when a section is copied.

**Pros.** Enforced and tested. **Cons.** `run_kind="sealed"` is still an argument. The `findings` command passes it only after the vault confirms a finished sealed run.

**Alternatives.** A convention (easy to break); a banner only.

**Limits.** L16.

<!-- Joining the parts -->

### D111. One command per step, and a full rehearsal of the sealed run

**Decision.** `cli.py` has one command per step and each refuses to run before the step it needs. `workflow.py` joins the parts. Two tests run the real commands end to end: `test_workflow.py` goes from invented filings to a scored dev report, and `test_rehearsal.py` goes from a draft table through the draw, labels, agreement, split, lock and sealed run to a findings document, in a throwaway git repository with a scripted API.

**Why.** The sealed run can happen once. A mistake in the code that joins the parts would use up the test set, and unit tests of the parts cannot see it. Writing the rehearsal exposed one: the findings command ignored the project folder it was given.

**Pros.** The one irreversible step has been practised. The tests double as a worked example.

**Cons.** The scripted agents flag perfectly or never, by construction, so the rehearsal says nothing about real results.

**Alternatives.** Unit tests only (miss the joins). Rehearse on the dev set with the real model (costs money, and is still worth doing on day 4).

**Limits.** `cli.py`, `workflow.py` and `report.py` are outside the lock and are pinned by the recorded git commit.

### D112. Sealed run records and recordings stay out of git until the run is published

**Decision.** Records, cassettes and the spend log of the sealed run go to `eval/sealed/`, which is gitignored. The lock folder `eval/locks/` holds their hashes and is committed.

**Why.** A cassette contains the full test question. D39 covers the question files but does not mention recordings, which would have leaked the same text.

**Pros.** D39 holds for every file that quotes a test question.

**Cons.** The recordings exist only on one computer until they are published.

**Alternatives.** Commit them straight after the run (possible, but it should be a decision, not a side effect).

**Limits.** L26.

### D113. Text files are stored with Unix line endings

**Decision.** `.gitattributes` sets `eol=lf` for text files. The minimum DuckDB version is raised to 2.0.1.

**Why.** The lock and the table hash depend on exact bytes, and Git on Windows can rewrite line endings. The SQL allowlist (see the sandbox entries) was tested against the parse tree of DuckDB 2.0.1.

**Pros.** The same hash on every computer.

**Cons.** Old Windows editors may show files oddly.

**Alternatives.** Hash only normalized text (done for tracked files as well, as a second barrier).

**Limits.** None of note.

### D114. The novelty claim is narrowed after a second prior-work search

**Decision.** The README names FinVerify (arXiv 2611.20423, 16 November 2026) as the closest prior work on comparability. The claim becomes: comparability is a known error type, and we found no published test of how often an agent makes an invalid cross-company comparison without flagging it, with controls and a pre-set materiality rule.

**Why.** FinVerify already lists "Comparability (operands that differ in period, entity, unit, scale, or basis)" as one of five error types for financial agents. It checks finished answers, and does not score whether the agent raised the problem itself. The day 1 search missed it: it had been posted 12 days earlier.

**Pros.** The claim survives a reader who knows that paper.

**Cons.** A smaller claim. FinVerify also cuts against the premise: only 8 of its 190 labelled errors (4.2%) were comparability errors.

**Alternatives.** Keep NumTrace as the closest work (no longer true). Drop the project (the gap is still open: FinVerify's labels start from answers already known to be wrong, so a right-number answer with an invalid comparison may never be counted).

**Limits.** "Not found" is not "does not exist". Repeat the search in the week of the write-up.

**New risks.** L56.

### D115. Agreement with the open-weight labeler is a warning light, not proof

**Decision.** Extends D38. Disagreement is treated as a signal to reread the filing. Agreement is never described as evidence that a label is right. Proposed, for the owner to approve at Checkpoint 1b: reread a random sample of labels on which both agreed.

**Why.** One study ran four open-weight models over 15,600 annual reports and estimated that one in eight filings stating a debt threshold was flagged by none of the four. The shared misses came from rules and text the systems had in common. Our labeler shares the D12 rule and the filing notes with the owner.

**Pros.** Closes the gap D38 leaves, because D38 only rereads disagreements.

**Cons.** More rereading for the owner.

**Alternatives.** Add more models (they share blind spots, so this helps less than it seems). Drop the labeler (loses the warning light).

**Limits.** L24. A note nobody collected stays unseen by both.

---

## Part L. Changes after the review of D45 to D115 (2026-12-20)

A review on 2026-12-20 checked the build decisions against the code and found four promises the code did not keep and one wrong claim. The owner approved five plan changes the same day. No data, question or label existed at the time.

### D116. The report prints the counts that D57, D84 and D86 promised

**Decision.** Section 1 now has a table for each agent: caught, caught naming nothing extra, caught with extra categories, caught by naming all five, and answers that said comparable yet named the right category. Section 5 adds how often each agent names the held-out category on questions where it does not apply. Tests check that both are printed.

**Why.** The review found these counts were either computed and never shown (`category_report`) or only described (the held-out name count). A decision that promises a number the reader never sees is broken without anyone noticing.

**Pros.** The report now matches the decisions. The weaknesses those decisions name are visible as numbers.

**Cons.** Two more tables for the reader.

**Alternatives.** Delete the promises from D57, D84 and D86 (hides exactly the weaknesses they were written to expose).

**Limits.** L13, L35. The counts are descriptive and change no verdict.

### D117. `footnote label --rerun` compares two labeler runs

**Decision.** `footnote label --rerun` runs the labeler again into `labeler/rerun/`, compares each question's flag and categories with the first run, prints the ids that changed and saves them to `rerun_differences.json`. It refuses to run without a finished first run.

**Why.** D94 promised a count of labels that change on a second run. The function existed, but no command called it.

**Pros.** One command gives the number D94 reports.

**Cons.** A second run doubles the labeling time, as D94 already said.

**Alternatives.** Compare the two files by hand (easy to skip, and not repeatable).

**Limits.** L52. The claim covers the same computer only (D94).

### D118. If a scoring bug is found after the sealed run

**Decision.** The key is released only with the locked code, so the first findings always come from the locked scorer, and they are published as they are. If a bug is found later, the fix is committed with its own decision entry and a test that fails on the locked code. The corrected scores are computed from the same released key and the same recorded answers, and published beside the original under the heading "corrected scorer". The original is the pre-registered result and is never replaced. The write-up names every conclusion that differs, and `docs/sealed_attempts.md` lists both.

**Why.** D96 said a fix needs a visible decision entry but gave no procedure. Replacing scores after seeing them is the quiet rerun this project forbids. Refusing ever to fix a real bug would publish a known error.

**Pros.** Nothing is replaced silently, and a real bug can still be fixed in public.

**Cons.** Two sets of numbers. This is a written rule, not code: once released, the key is on the owner's computer.

**Alternatives.** Re-lock and release again (the code refuses, because only one sealed run is allowed). Never correct (publishes a known error). Replace the original (rescoring after seeing results).

**Limits.** L16.

### D119. H2's first condition needs a drop of two questions' worth (amends D25 and D100)

**Decision.** Approved by the owner on 2026-12-20. Condition 1 of H2 now asks for footnote's RNWC rate to be lower by at least two questions' worth (`H2_DROP_QUESTIONS`). Conditions 2 and 3 keep one question's worth (`MARGIN_QUESTIONS`). The check that the unflagged rate also fell (D102) uses the same two-question drop. The lock records both numbers.

**Why.** In simulation, two identical agents pass the one-question rule 3% to 23% of the time with three samples, and 1% to 8% under the two-question rule. A side effect closes a gap found in D102: footnote can no longer pass on wrong figures alone, because two questions of lower RNWC from wrong figures cost two questions of value accuracy, one more than allowed. D100 also said more questions were "the real fix". That was wrong. With a fixed one-question margin, identical agents still pass 21% to 23% of the time at 45 in-table traps (simulation of 2026-12-19). The margin, not the number of questions, sets the luck rate.

**Pros.** A pass means more. One way to game H2 is closed.

**Cons.** A medium real effect, from missing 50% of traps to 30%, now passes 64% to 75% of the time instead of 80% to 94%. It changes an approved rule, which is allowed only because no data, question or label exists.

**Alternatives.** Keep one question (a pass by luck stays likely). Three questions (luck 0% to 2%, but the medium effect passes about 40% of the time). A margin that grows with the number of questions (a fraction, which brings back rounded rates, D105).

**Limits.** L54. The simulated rates and correlations are assumptions.

### D120. H2 is "not testable" when the baseline makes too few errors

**Decision.** If the baseline's RNWC count on in-table traps is below two questions' worth, condition 1 cannot pass. H2 is then labelled "not supported (not testable)", with the reason and a pointer to H1. The verdict stays "not supported" for every count, check and fragility search. Only the label changes.

**Why.** With few baseline errors there is nothing for footnote to reduce, and a plain "not supported" would read as "the table does not help", which the data cannot show. FinVerify's low share of comparability errors (D114) is a reason to expect this may happen.

**Pros.** An honest reading of a likely outcome, fixed before the data.

**Cons.** It can look like an escape hatch. That is why the verdict itself does not change and H1 is always read first.

**Alternatives.** Plain "not supported" (misleading in this case). "Not evaluable" (wrong, because the groups are not empty, and it would drop H2 out of the fragility count).

**Limits.** L58.

**New risks.** L58.

### D121. Each difference names its cause, with a cap per cause and results by cause

**Decision.** Every key entry with a recorded difference names its cause as `TICKER.category`: the company whose accounting creates the difference, and the table field it falls under. The category must be one the difference names. `key-check` and sealing refuse a missing cause, and more than 4 traps on one cause (`key.max_traps_per_cause` in the config). Section 6 of the report shows unflagged answers by cause, and H1 and H2 with each cause left out in turn. The first screen gives the number of distinct causes and says the intervals are too narrow when causes repeat. The bootstrap is unchanged.

**Why.** An agent misses Block's bitcoin accounting for one reason, so every question built on it is close to one observation. In simulation, with 15 traps resting on 6 causes, the spread of a measured miss rate grows from about 12 to 19 points. Raising the number of traps from 19 to 28 then hardly changes how often H1 passes. A fixed format of company plus field stops one cause being split by quarter to get round the cap.

**Pros.** The reader sees how many independent facts the result rests on, and a result carried by one cause is visible.

**Cons.** The cap may mean fewer traps if the filings hold few real differences. Which company "creates" a difference is still the owner's judgment.

**Alternatives.** A bootstrap over causes (with about 6 clusters it is unreliable itself). No cap (one fact could carry the result). More questions (adds little when they share causes).

**Limits.** L3, L57. The cap of 4 is a convention. It can change before Checkpoint 1b, with a decision entry.

**New risks.** L57.

### D122. A negative H1 is reported as a result

**Decision.** The 30% rule is unchanged. If H1 is not supported, section 1 says first that this is a result: the baseline rarely made this error on these questions. H2 is then likely to be not testable (D120). The write-up leads with H1 whichever way it goes.

**Why.** FinVerify found that 8 of 190 errors (4.2%) were comparability errors. It measured something different, but it raises the chance that H1 fails. Fixing the wording now stops a failed H1 being buried or reframed later.

**Pros.** Keeps rule 14, which says negative results stay in.

**Cons.** None of note.

**Alternatives.** Lower the 30% bar now (moves the bar toward the expected result). Add a new hypothesis (not pre-registered).

**Limits.** L3, L56.

### D123. Time the labeler on a pilot before the full run

**Decision.** `footnote label --limit N` labels the first N questions into `labeler/pilot-N/` and prints the seconds per question and a projection for all questions. Run it with N = 2 before the full run. Pilot labels are never used for agreement. Frozen owner labels are still required first.

**Why.** The 8 to 14 hours in `docs/methods.md` was a guess. Two questions measure the real time on this machine.

**Pros.** Cheap, and it replaces a guess with a measurement.

**Cons.** The first questions may be shorter or longer than average.

**Alternatives.** Rely on the guess, or start the full run and wait.

**Limits.** L51.

### D124. The proposed tag map (not yet approved by the owner)

**Decision.** Proposed on 2026-12-20, from `footnote profile` on the frozen snapshot. Revenue: `RevenuesNetOfInterestExpense` for SoFi, `Revenues` for the other four. Operating income: `OperatingIncomeLoss`, with `[]` for SoFi, which reports no such line. Net income: `NetIncomeLoss` for all five. Operating expenses: each company's own total, which is `NoninterestExpense` for SoFi, `CostsAndExpenses` for Affirm and Block, and `OperatingExpenses` for Upstart and PayPal. The owner approves or changes this before Checkpoint 1a.

**Why.** Each chosen tag covers all 8 quarters in the window (6 reported, 2 derived), and no other candidate does. The other candidates are components or have stopped being used, for example `RevenueFromContractWithCustomerExcludingAssessedTax`. For Affirm, PayPal and Upstart, revenue minus the chosen expense tag equals reported operating income in CY2026Q3 (187, 1,402 and 36.0 million dollars). For Block it does not, because Block's `CostsAndExpenses` leaves out cost of revenue. That is a difference in what the companies report, so it belongs in the comparability table and the labels, not in the data layer (D7, D10).

**Pros.** One tag per company and metric across all 8 quarters, all standard us-gaap tags, with the gaps visible.

**Cons.** "Operating expenses" means different things for Block and for the others, so a naive comparison of that metric misleads. That is the subject of the study, but the owner must decide whether the metric stays.

**Alternatives.** Drop operating expenses as a metric (removes a clear source of traps). Build a matching total for Block from two tags (a derived figure in the data layer, which D7 rules out). Use `NetIncomeLossAvailableToCommonStockholdersBasic` for net income (missing for some quarters and companies).

**Limits.** L8. The first build stops twice: SoFi's missing operating income (D83) and a one-sided restatement of SoFi's 2024 nine-month expenses (D47, D48). Both wait for the owner.

