# footnote

Does an AI analyst notice when two fintech numbers are not comparable? footnote tests LLM agents on peer comparisons built from SEC XBRL data, where every figure can be cited correctly and the comparison can still be wrong.

**Status (2026-12-20): the code for days 1 to 5 is built and tested, and the real SEC snapshot is frozen and loaded. No table, questions, agent runs or results yet.** The first build on real data stops twice, as designed, and waits for the owner: SoFi reports no operating income line, and SoFi restated part of its 2024 expenses on one side of a derived quarter. The tag map is proposed, not approved (D124). Checkpoints 1a, 1b, 2 and 3 are all still ahead. What the owner does next: `TODO.md`. Progress log: `CHANGELOG.md`. To run it yourself: `START_HERE.md`.

## The question

When an AI analyst agent compares fintech companies using SEC data, how often is the comparison wrong even though every number is cited correctly?

We call this **right number, wrong comparison (RNWC)**: every figure matches the filing, but the companies define, present or time the metric differently, and the agent does not say so. It is like comparing two runners' times when one ran a 5K and the other a 10K. Both stopwatches are right. The race was not the same.

**Example.** Block counts the full sale amount of bitcoin as revenue, "on a gross basis", because it is "the principal in the bitcoin sale transaction" (FY2025 10-K, Note 1, p. 101). In the second quarter of 2026 its "bitcoin ecosystem" line had 1,893.7 million dollars of revenue and 72.4 million dollars of gross profit (shareholder letter, p. 19). That one line was 29% of Block's revenue and 2% of its gross profit. A revenue comparison of Block against a company that reports only its fees can cite every number correctly and still mislead.

## Hypotheses (pre-registered)

- **H1.** A baseline agent with only the financial data makes RNWC errors on a large share of trap questions. Supported if its RNWC rate on all test traps (about 19, in-table and held-out) is at least 30% (D24, D104).
- **H2.** Giving an agent a cited, company-level comparability table that it must consult lowers the RNWC rate without costing accuracy. On in-table traps and against the baseline, supported if all three hold: footnote's RNWC rate is lower by at least two questions' worth; its value accuracy is lower by at most one question's worth; and its false alarm rate on controls is higher by at most one control's worth (D25, D35, D119). If the baseline makes fewer than two questions' worth of RNWC errors, there is nothing to reduce, and H2 is reported as "not supported (not testable)" (D120).
- **H3 (descriptive).** On traps in the one category left out of the table, footnote catches more than the baseline. Counts only, because it rests on 4 questions (D35).

All three are scored once, on the sealed test set, and reported in a fixed order: H1, H2, footnote against the table rule, false alarms on controls with table notes, H3, labeler agreement and robustness, then sensitivity to the materiality threshold (D33). A result below 30% for H1 is reported first, as a result (D122).

## Why it matters

Claims below were checked against their sources on 2026-11-28 and again on 2026-12-18. The log, with quotes and statuses, is in `docs/sources.md`.

- **Cross-entity analysis is a weak spot for LLMs.** Fin-RATE reports "accuracy dropping by 18.60% and 14.35% as tasks shift from single-document reasoning to longitudinal and cross-entity analysis". For finance-tuned open-source models, correct rates drop "from 23.91% in DR-QA to just 1.27% in EC-QA" (enterprise comparison). Fin-RATE scores those answers for correctness against reference answers. Its own validity check asks whether both companies have the information, not whether their accounting definitions match. ([arXiv 2602.07294](https://arxiv.org/abs/2602.07294))
- **Comparability is a known error type. We found no measure of the unflagged cases.** FinVerify names "Comparability (operands that differ in period, entity, unit, scale, or basis)" as one of five error types for financial agents. It checks finished answers. It does not test whether an agent raises the problem unprompted. We found no published test of how often an agent makes an invalid cross-company comparison without flagging it, with controls and a pre-set materiality rule. ([arXiv 2611.20423](https://arxiv.org/abs/2611.20423))
- **Evidence against the premise.** In FinVerify only 8 of 190 labelled errors (4.2%) were comparability errors. Its labels start from answers already known to be wrong, so a right number in an invalid comparison may never be counted, but the true rate could also simply be low. That is the question H1 asks.
- **Number provenance is audited within a filing, not across companies.** NumTrace checks whether each cited number has the right entity, concept, period, unit and scope. It finds that "RNWA errors make up 67.5-81.8% of each agent's failing claims", where RNWA means right number, wrong account. By its own statement it "covers 30 large U.S. issuers, 30 selected 13F managers, English filings and one frozen snapshot", and it does not test whether two correctly sourced numbers from different companies can be compared. footnote extends "right number, wrong account" to "right number, wrong comparison". ([arXiv 2610.34887](https://arxiv.org/abs/2610.34887))
- **Free tools assume comparability.** EdgarTools, an MIT-licensed library for SEC data, says its rows are "standardized across filers, so 'Total Revenue' means the same thing for a bank and a chipmaker". That is the assumption this project tests. ([github.com/dgunning/edgartools](https://github.com/dgunning/edgartools))
- **The tags themselves differ.** SEC staff found that "comparability among filings is unnecessarily impaired when filers extend the taxonomy inappropriately" with custom XBRL tags. ([SEC staff assessment, 2016](https://www.sec.gov/structureddata/reportspubs/osd_assessment_custom-axis-tags.html))
- **Errors reach people.** In a Macabacus survey of its users released 10 September 2026, 62% believed an AI-generated error had reached a client or internal decision-maker in the past 12 months. The sample is self-selected, and the primary report was not read.
- **Comparability has measurable value.** De Franco, Kothari and Verdi (2011) build a comparability measure that is positively related to analyst following and forecast accuracy. ("The Benefits of Financial Statement Comparability", *Journal of Accounting Research* 49(4): 895 to 931)

## Result

None yet. The test set will be scored exactly once, after the scorer and the questions are locked. Development runs are never reported as results.

## Limits on the first screen

- **Small and descriptive.** About 26 test questions: about 15 traps the table covers, 4 it deliberately leaves out, and 7 controls. Results describe this set; they are not significance tests.
- **One person's judgment.** The same person writes the comparability table and the answer key. Several safeguards measure how much that matters instead of hiding it (see "Threat to validity: circularity" below). The second labeler is an open-weight model, not a human expert. Asking a professor or other outside expert is the last option, used only for specific labels the automated checks cannot settle (D43).
- **Luck and shared causes.** In simulation, H2 passes 1% to 8% of the time when the two agents are identical, under the two-question drop (D119). Questions that share a cause are not independent, so intervals are too narrow. Results are also shown by cause (D121).
- **Likely an underestimate.** The answer format has a "comparable" field, which nudges both agents to think about comparability, so real unprompted error rates are probably higher.
- **One model, five companies, eight quarters, one frozen snapshot** (taken 2026-12-20).

The full register of risks and limits is below.

---

## How it works

1. **Data.** Download SEC company-facts JSON for SoFi, Affirm, Upstart, Block and PayPal. Freeze it with checksums. Load it untouched into `raw_facts`, then build `clean_quarterly` in DuckDB: one value per company, quarter and metric (revenue, operating income, net income, operating expenses), with fiscal and calendar labels side by side. Data checks stop the build on anything odd.
2. **Comparability table.** One entry per company, every field citing the filing: revenue basis, presentation, fiscal year end, revenue components, non-operating items. It is frozen before any question is written. One trap category is kept out of the version the agent sees. It is drawn with a public random number that does not exist yet when the choices are fixed, so nobody can pick it.
3. **Questions.** 34 owner-approved questions in plain analyst wording: about 20 traps the table covers, 4 in the held-out category, and 10 controls. Every label cites the filing, not the table. Each difference names its cause, the company-level fact behind it, and no cause may carry more than 4 traps, because questions built on one fact are not independent evidence (D121). An open-weight model from a different family labels them blind, and a script re-derives every label from the recorded figures. Test questions and answers stay out of the public repo until the sealed run; only their hashes are committed.
4. **Contestants.** A baseline agent with SQL and fact lookup. A footnote agent with the same tools plus the table, which it must consult. Three free rule-based references: a table rule, always flag, never flag.
5. **Scoring.** Plain code, no LLM judge: values against the data, the comparable flag and trap categories against the answer key. Each conclusion is reported with how many wrong labels it would take to overturn it, and again on the clear-cut questions alone.
6. **Sealing.** Lock and hash everything, run the test once, then open the answer key. The whole path is rehearsed in the test suite with invented data and a scripted API.

## The data

The SEC snapshot was frozen on 2026-12-20: five company-facts files (10.9 MB, 71,349 facts), with their SHA-256 checksums committed in `data/checksums.sha256`. The data itself is not in the repo. Anyone can download the same files and check them against the checksums.

| Company | Ticker | CIK | Fiscal year ends | Revenue tag (proposed) | Operating expenses tag (proposed) |
|---|---|---|---|---|---|
| SoFi Technologies | SOFI | 1818874 | December | `RevenuesNetOfInterestExpense` | `NoninterestExpense` |
| Affirm Holdings | AFRM | 1820953 | June | `Revenues` | `CostsAndExpenses` |
| Upstart Holdings | UPST | 1647639 | December | `Revenues` | `OperatingExpenses` |
| Block | XYZ | 1512673 | December | `Revenues` | `CostsAndExpenses` |
| PayPal Holdings | PYPL | 1633917 | December | `Revenues` | `OperatingExpenses` |

CIKs come from the SEC's ticker file. Year ends come from the annual periods in the data, and the build checks them again. Net income uses `NetIncomeLoss` for all five. Operating income uses `OperatingIncomeLoss`, except for SoFi, which reports no such line.

The window is the 8 calendar quarters from CY2024Q4 to CY2026Q3. No company reports a separate fourth quarter in it, so each company has two derived quarters (full year minus nine months). For the December companies these are CY2024Q4 and CY2025Q4. For Affirm, whose fiscal fourth quarter is April to June, they are CY2025Q2 and CY2026Q2. The profile of the snapshot also found one fact per company, tag, unit and frame, no segment facts, and that the framed fact is always the last one filed.

The data already shows a difference of the kind this project tests. For Affirm, PayPal and Upstart, revenue minus the expenses tag equals reported operating income. For Block it does not, because Block's `CostsAndExpenses` leaves out cost of revenue (D124). Any trap label built on that still has to cite Block's filing (D34).

## Design choices and why

Each row is one decision. The full reasoning, with pros, cons, alternatives and limits, is in `docs/decisions.md`.

| # | Step | Chosen | Over | Main reason | Main cost |
|---|---|---|---|---|---|
| D1 | Scope | 5 companies, 8 quarters, 4 metrics, 34 questions (after D35) | Many companies | Every answer must be hand-verifiable | Low power |
| D2 | Source | SEC company-facts API, own code | Frames API, bulk files, EdgarTools, paid data | Primary source with an accession on every fact | No segment data |
| D3 | Reproducibility | Frozen snapshot with checksums | Live fetch | Same numbers on every run | One moment in time |
| D4 | Storage | DuckDB, raw and clean layers | SQLite, Parquet, Postgres | Embedded SQL, every cleaning step visible | SQL can read files (D18) |
| D5 | Loads | Skip known accession numbers | Full reload | Safe reruns | Amendments need rules |
| D6 | Quarters | Frame field, duration check, flagged derived Q4 | Durations only, no Q4 | SEC's own choice, checked | Derived Q4 can mix filings |
| D7 | Tags | Per-company map of standard tags | One global tag, custom tags | Tagging differs by company | Each mapping is a judgment |
| D8 | Checks | Fail loudly, cited allowlists | Warnings, fill-ins | No silent gaps | More early stops |
| D9 | Reconciliation | About 6 values checked by the owner in filings | None, or paid data | The only check against the outside world | Spot check only |
| D10 | Table | Company-level, cited, machine-readable | Pair matrix, free text, LLM extraction | Cannot contain answers | Still one person's reading |
| D11 | Traps | Confirm or drop each from filing text | Assume them | No answer key built on memory | Fewer may survive |
| D12 | "Comparable" | Applies to metric and period, and is material (direction or 10%) | Any difference, pure judgment | Repeatable; size recorded | 10% is a convention |
| D13 | Questions | 34, plain analyst wording, controls with table notes | Templates, LLM-written, public sets | Tests unprompted flagging | Small set |
| D14 | Answer key | Separate files from questions | One file | Leak-proof by structure | Ids kept in sync |
| D15 | Split | Seeded, stratified, about 8 dev and 26 test (held-out questions all in test) | Hand-picked | No cherry-picking | Small dev set |
| D16 | Agent loop | Messages API, own loop | Managed Agents, Tool Runner, Agent SDK | Byte-exact recording and caps | More code |
| D17 | Model | `claude-opus-5-5`, fixed effort, fallback off | Cheaper or several models | Result about a strong model; no model mixing | Cost; no repeatability |
| D18 | Tools | Sandboxed SQL on a separate file, fact lookup, table lookup | Plain read-only connection | DuckDB SQL can read the answer key | Fiscal trap made easier |
| D19 | Fairness | One prompt line apart, one reminder | No enforcement | H2 needs the table actually used | Small asymmetry |
| D20 | Output | JSON with facts, formulas, flag, categories | Free text | Deterministic scoring | Flag nudges agents |
| D21 | Recording | Cassettes, pre-call cost checks | Final answers only | Free rescoring, audit trail | Replays are not new samples |
| D22 | Grading | Code with a fixed category list | LLM judge, humans, keywords | Repeatable, no grader bias | Neighbouring categories |
| D23 | Metrics | One bucket per answer; failures count as wrong | Skipping failures | No hidden failures | Tolerances are conventions |
| D24 | H1 | Baseline RNWC at least 30% | "Any", 50% | Can fail; practical meaning | Judgment call |
| D25 | H2 | Lower RNWC, value accuracy and false alarms held | Original two conditions | Cannot win by flagging everything | Adds a condition |
| D26 | Samples | 3 per question, if the cost is approved | 1 or 5 | The model cannot be made repeatable | Triples cost |
| D27 | References | Table rule, always flag, never flag | None | Shows what the LLM adds | May make the LLM look small |
| D28 | Intervals | Counts, cluster bootstrap, Wilson check | p-values | Honest at small n | Two interval types |
| D29 | Sealing | Cleanroom v0.2 lock, vault, guard | New code | Tested, enforced in code | Cross-repo dependency |
| D30 | Tooling | 3.12, uv, ruff, pytest, network-free CI | Version matrix, live CI | Fast, free, no keys | One Python version |
| D31 | Citations | Verify on day 1 | Day 7 | Check the premise first | Longer day 1 |
| D32 | Docs | Every decision with pros, cons, alternatives | End-of-project write-up | Reasons written when made | Slower commits |
| D33 | H2 claim | "A cited knowledge layer helps"; fixed reporting order with footnote against the table rule | "The agent reasons better" | Matches what the design can support | Narrower claim |
| D34 | Label evidence | Table frozen first; labels from filings and the rule, with quote and size | Table and questions written together | Anyone can check a label without the table | Slower labelling |
| D35 | Hold-out | One seeded trap category kept out of the table; 4 extra test questions; H3 | No hold-out | Separates copying from learning to look | H3 rests on 4 questions |
| D36 | Second labeler | Blind second labeler; agreement and kappa; scored with disputed questions dropped | None | Catches a shared misreading | See D38 |
| D37 | Sensitivity | Rescore at 5% and 20% materiality | One threshold | Shows if the result hangs on 10% | More tables |
| D38 | Labeler type | Open-weight model from a different family, run locally and pinned, plus a script that re-derives labels | A human, a closed model, a second Claude | Free, available, rerunnable by anyone | Not an accounting expert |
| D39 | Sealed files | Test questions and answers gitignored until the run; hashes committed | Commit everything | Nothing about the test set is public early | Files live on one machine |
| D40 | Local notes | Personal notes kept out of the repo | Keep in repo | Owner instruction | Two places to keep in step |
| D41 | Fragility | Smallest number of wrong labels that would overturn each conclusion | Random-noise simulation, nothing | One number for how much label quality matters | A worst-case floor, not an estimate |
| D42 | Label tiers | A factual, B clear, C borderline, set by rule before sealing; A and B as a second view | Confidence by feel, no tiers | Shows if a result rests on borderline labels | Cut-offs are conventions |
| D43 | Expert review | Last option, only on set triggers and only for the questions concerned | Expert labels everything | No dependence on access to an expert | May never happen |
| D44 | Ingestion | Polite `httpx` client, frozen snapshot that cannot be overwritten, exact decimal text, accession-keyed loads | Floats, row-by-row inserts | Exact raw layer, safe reruns | Synthetic test fixtures |

Rows show each decision as it was made. Later changes have their own rows: for example D56 replaced the recorded seed in D35 with a public random number, and D119 and D120 amended the H2 rule in D25.

### Choices made while building (2026-12-18 to 2026-12-20)

These are narrower. Each row is one decision the code had to make. D45 to D115 came with the code. A review on 2026-12-20 led to D116 to D123, and the owner approved the plan changes in them (D119 to D123). D124, the tag map, is proposed and not yet approved. The remaining open questions are in `TODO.md`. What, how and why for each step, with sources, is in `docs/methods.md`.

| # | Step | Chosen | Main reason | Main cost |
|---|---|---|---|---|
| D45 | Building ahead | Days 4 and 5 code before Checkpoints 1a and 1b, on invented data | Rules fixed while nobody knows which way they cut | Nothing has met a real filing |
| D46 | Quarter labels | From the frame and the dates, never `fy` and `fp` | A repeated prior-year figure carries the later filing's year | Fiscal year naming is a convention |
| D47 | Derived Q4 | Match on tag and start date; last filed values; flag one-sided restatements | The SEC names restatement as the way this fails | Two-sided restatements are assumed to match |
| D48 | Extra checks | Quarters must add up to the year; both sides of a derivation same vintage | Tests the weak point of D6 with data already held | More ways to stop the build |
| D49 | One tag | One tag for all 8 quarters, no exception built | A silent switch looks like a business change | A real case would need new code |
| D50 | Allowlist | Must cite a filing, match a problem and be in use | An outlived exception hides the next problem | A new snapshot can break the build |
| D51 | Failed build | Drops `clean_quarterly` | If the table exists, it passed | The failing table cannot be inspected |
| D52 | Reconciliation | Owner types figures without seeing ours | Typing finds more errors than ticking | Slower |
| D53 | One snapshot | One snapshot per database | The SEC moves frames to later filings | Incremental loads cannot update cleaned data |
| D54 | Table format | Closed vocabulary, one field per category | "Net" and "net" must not count as a difference | More to write |
| D55 | Table text | Word list refuses pair or verdict language | A leaked verdict would hand over the answer | Misses paraphrase |
| D56 | Held-out draw | Public beacon round announced first | A recorded seed can still be a chosen seed | One outside service, one hour of waiting |
| D57 | What is hidden | The held-out contents, not the name | footnote can infer the name from the missing field | H3 stays confounded |
| D58 | Table rule reading | Calendar differences count only when labels point to different quarters | A weak opponent would flatter footnote | The rule cannot judge size |
| D59 | Always flag | Names all five categories | Shows the ceiling of flagging everything | 100% recall looks odd alone |
| D60 | Rule first | Table rule committed before the table | It cannot be tuned to a table that does not exist | The table's author knows the rule |
| D61 | Sandbox | Four layers: separate database, locked engine, checked query, killable process | DuckDB's settings alone leaked file paths | More code |
| D62 | Query check | Allowlist on DuckDB's own parse tree | A new feature stays closed until listed | Tied to one DuckDB format |
| D63 | Time limit | Kill the process | DuckDB's interrupt let one query run 45 seconds | Half a second to restart |
| D64 | Output caps | 200 rows, 20,000 bytes, 10 seconds | Bounds the cost of one call | Numbers are conventions |
| D65 | Derived Q4 citation | Cite the 10-K, list every source | No single filing states the figure | The 10-K does not print it |
| D66 | Tool errors | A bad call is data, a broken tool stops the run | Our faults must not score as the agent's | One bug stops everything |
| D67 | Baseline tools | Giving the baseline the table raises an error | The contest rule is enforced in code | None of note |
| D68 | Final answer | Structured output, not a submit tool | The model cannot be forced to call a tool | A half-finished note is scored as an answer |
| D69 | Cost guard | Reserve the worst case before each call | Checking afterwards is too late | Recorded spend can exceed the bill |
| D70 | Retries | Our own, at most 3 attempts | SDK retries spend money unseen | More code |
| D71 | Recordings | Keyed by attempt and turn, checked by hash | Three samples send the same first request | A prompt edit voids old recordings |
| D72 | What agents are told | Not told the 10% rule or the structured period | Either would hint at the answer | Flagging a real 6% gap is a false alarm |
| D73 | Which answer counts | The last one | Choosing between two would be picking the better | A reminder can cost footnote an answer |
| D74 | Stopping | Halt after 3 API failures in a row; a sealed run never resumes | An outage is not a model failure | Three bad minutes can end the sealed run |
| D75 | Order of calls | Agents back to back, taking turns to go first | Service changes hit both alike | None of note |
| D76 | Caching | On, with summarised thinking | Lower cost, same output | Summaries are not the raw reasoning |
| D77 | Boundary cases | Exactly 10% is a trap; a direction change counts at any size | Every size has one label | The direction flag is entered by hand |
| D78 | Threshold reruns | Labels move both ways | Otherwise the 5% rerun tests nothing | Different denominators |
| D79 | Evidence for controls | Same as for traps | A control can become a trap at 5% | More work per control |
| D80 | Re-derivation | Uses the exact size, not the recorded one | 9.96% must not round into a trap | Sizes need three decimals |
| D81 | Matching a fact | Value and accession checked as a pair | A restated value is not in the original filing | A restated value is accepted if cited to its own filing |
| D82 | Derived figures | Must use at least one cited fact | Otherwise any number recomputes | Constants are still allowed |
| D83 | Missing lines | A fact is required for every company | The rule as approved | May punish an honest answer; open question |
| D84 | Extra categories | Still caught, and counted separately | Pre-set rule kept, padding visible | "Caught" alone overstates precision |
| D85 | Also-accepted | Stands in for one missing category | A neighbour must not cover two problems | One flat list |
| D86 | Hedged answers | `comparable: true` is unflagged, whatever the text says | The agent's own verdict decides | Some errors did mention the issue |
| D87 | References | Never counted as RNWC | They give no numbers | Must be compared on the unflagged rate |
| D88 | Formula parser | Hand-written, exact fractions | `eval` runs code | Some honest formulas are refused |
| D89 | 10% line | Kept, with no direct source claimed | Found only related uses; the audit rule of thumb is 5% | A convention |
| D90 | Split | Fixed quotas, recorded seed, redraw until covered | A free draw can lose a category | Not every split equally likely |
| D91 | Agreement | Measured on frozen first labels | The settled key would inflate it | One more file |
| D92 | Kappa | Shown with prevalence, bias and raw agreement | Kappa misleads when one answer dominates | More numbers |
| D93 | Labeler | llama.cpp server, Ministral 3 8B proposed | The checksum is for the file that ran | A small model is a weak reader |
| D94 | Repeatability | Promised on the same computer only | Rounding order differs between machines | A weaker claim |
| D95 | Labeler input | Every note for a company | Choosing notes per question is steering | Hours on a laptop |
| D96 | One sealed run | Enforced across all locks | Cleanroom's count restarts with each lock | A scorer bug after the run closes the key |
| D97 | Lock contents | Everything that can affect a result | Says which part changed | Joining code is pinned only by commit |
| D98 | Proof of order | Commit ancestry and a push | Dates can be set by hand | Cannot show uncommitted drafts |
| D99 | Canary | A new marker in published test files | Helps keep them out of training data | Works only if trainers look |
| D100 | H2 margin | Simulated how often H2 passes by luck | One question is often luck: 3% to 23% | Settled by D119: two questions |
| D101 | One sample | Its higher luck rate must be reported | About 30% instead of up to 23% | One more caveat |
| D102 | H2 checks | Two extra lines beside the verdict | H2 can pass without better flagging | More to read |
| D103 | Failures | In every denominator, never RNWC | A timeout gave no right number | Softer than "wrong on every metric" |
| D104 | Denominators | H1 on all 19 traps; H2 on in-table traps | As approved, now written down | H2 ignores values on controls |
| D105 | Arithmetic | Whole numbers and fractions | A verdict must not depend on rounding | None of note |
| D106 | Majority | More than half; a tie is a no | One rule for every metric | Three-way splits have no majority |
| D107 | Intervals | Bootstrap stays primary; Wilson proposed for single rates | Bootstrap covers 59% to 89% at 7 questions | Open question |
| D108 | Label changes | Exact search over every one-step change | A greedy search can miss the smallest set | Worst case by design |
| D109 | Against the table rule | Direction only, no pass or fail | A new threshold would be a fourth hypothesis | Says nothing about size |
| D110 | Dev reports | Cannot be written into the docs | Dev numbers are never findings | None of note |
| D111 | Commands | One per step, with a full rehearsal | The sealed run happens once | Scripted agents prove nothing about results |
| D112 | Sealed recordings | Out of git until published | A recording quotes the test question | One copy until then |
| D113 | Line endings | Unix, in `.gitattributes` | Hashes depend on exact bytes | None of note |
| D114 | Novelty claim | Narrowed; FinVerify named | The day 1 search missed it | A smaller claim |
| D115 | Labeler agreement | A warning light, not proof | Four models shared the same blind spots in one study | More rereading |
| D116 | Report counts | Print the counts D57, D84 and D86 promised | They were computed or described, never shown | Two more tables |
| D117 | Labeler rerun | `label --rerun` counts changed labels | D94 promised that count | Doubles labeling time |
| D118 | Scorer bug after the sealed run | Original kept; a corrected version beside it | Neither hide a bug nor rescore quietly | Two sets of numbers; a written rule |
| D119 | H2 drop | Two questions' worth for condition 1 | Luck passes fall from 3% to 23% to 1% to 8% | A medium real effect is caught less often |
| D120 | Little baseline error | H2 "not supported (not testable)" | Nothing to reduce | Can look like an excuse |
| D121 | Causes | Each difference names `TICKER.category`; at most 4 traps per cause; results by cause | Shared causes are not independent evidence | May mean fewer traps |
| D122 | Negative H1 | Reported first, as a result | Wording fixed before the data | None of note |
| D123 | Labeler pilot | `label --limit 2` before the full run | The runtime was a guess | A pilot may not be typical |
| D124 | Tag map | One standard tag per company and metric, from the profile; proposed, not approved | Covers all 8 quarters | Block's operating expenses leave out cost of revenue |

## Threat to validity: circularity

The same person writes the comparability table and the answer key, so the agent that reads the table could agree with the key for the wrong reason. The concern has several parts, each with its own safeguard:

| Concern | Safeguard | Decision |
|---|---|---|
| The agent copies the table | H2 is framed as "a cited knowledge layer helps", and a ten-line rule on the same table is scored next to the agent, which shows what the LLM adds beyond lookup | D33, D27 |
| The table was shaped to fit the questions | The table is frozen and hashed before any question exists. Every label cites the filing and a computed size, never the table | D34 |
| The test only covers traps the table lists | One trap category, drawn at random, is left out of the table; held-out questions show whether the agent copies or has learned to look | D35 |
| The labels reflect a misreading of a filing | An open-weight model labels every question blind and a script re-derives every label; disagreements are settled with a filing quote; results are rerun without disputed questions | D36, D38 |
| A few label errors decide the result | Each conclusion reports how many wrong labels would overturn it, and is shown again on clear-cut (tier A and B) questions only | D41, D42 |
| No expert has checked the labels | An outside expert (for example a professor) is the **last option**: asked only if the automated checks and a filing quote cannot settle a label, or if the result turns out to hang on 2 or fewer borderline labels, and then only for those questions | D43 |
| "Material" was drawn to suit the result | Results are rerun at 5% and 20% | D37 |

These safeguards do not make the labels objectively true. They make them cited, reproducible, independently checked and stress-tested, and they show how much any remaining label error could matter.

## Risk and limitations register

Each risk has an ID used in `docs/decisions.md`. "Remaining" is what stays true after the mitigation.

| ID | Risk or limit | Effect | Mitigation | Remaining |
|---|---|---|---|---|
| L1 | The same person writes the comparability table and the answer key | H2 may partly measure whether the agent can copy the table | Company-level table; table frozen first; labels from filings only (D34); held-out category (D35); blind open-weight labeler and mechanical re-derivation (D36, D38); table-rule contestant (D27); fixed reporting order (D33) | Measured, not removed. No human expert checks the labels |
| L2 | "Comparable" is a judgment, with a 10% materiality threshold | Another analyst could label some questions differently | Written rule (D12); trap size recorded so others can re-cut at 5% or 20% | The threshold is a convention |
| L3 | Low power: about 15 in-table traps, 4 held-out traps and 7 controls in the test set | Wide intervals; small differences mean nothing | Counts always shown; no significance claims; pre-set margins (D24, D25) | Results are descriptive |
| L4 | The `comparable` field prompts both agents to think about comparability | Measured RNWC is likely below the real unprompted rate | Stated on the first screen; equal for both agents | Lower bound only |
| L5 | The model may already know these companies' accounting from training | Scores partly reflect memorized knowledge | Both agents share it; H1 asks whether the agent flags unprompted, which memory does not guarantee | Cannot separate memory from reasoning |
| L6 | One model, one prompt, one effort setting | Results may not hold for other models or prompts | Everything pinned and hashed | No generality claim |
| L7 | The model cannot be made repeatable (no temperature control) | A rerun can give different answers | 3 samples per question (D26); cassettes keep the actual outputs | Sampling noise remains |
| L8 | XBRL gaps: missing discrete Q4, inconsistent tags, absent metrics, no segment data | Some metric-company-quarter cells are derived or missing; agents cannot see segment splits from the data | Flagged derived values; per-company tag map; cited allowlists; reconciliation | Data layer is narrower than the filings |
| L9 | Values are as last reported in the snapshot, not as first reported | A restated quarter shows the restated value | Accession recorded on every value; any filing that reported a value counts as a citation | Not a point-in-time dataset |
| L10 | One frozen snapshot | Results are about those 8 quarters | Freeze date and checksums recorded | Not a trend over time |
| L11 | Five fintechs only | Not representative of all cross-company comparisons | Stated scope | No claim beyond these firms |
| L12 | Fixed trap list (at most five categories) | Other real traps (non-GAAP, segments, M&A, currency) are untested | Stated scope | Real error rates may be higher |
| L13 | Exact category matching | A sound caveat under a neighbouring category scores as wrong | Category definitions in both prompts; also-accepted categories set at Checkpoint 1b | Some misclassification |
| L14 | footnote can get one reminder message the baseline never gets | Slight asymmetry | Recorded; compliance rate reported | Small |
| L15 | The table could carry hints toward answers | H2 inflated | Company-level only; no pair or question text; frozen and reviewed at Checkpoint 1a | Depends on review quality |
| L16 | Prompts tuned on dev questions | Overfit to the dev set | Small dev set; every prompt change logged; prompts locked before the test | Some tuning effect possible |
| L17 | Cost may exceed the cap | Forced to 1 sample | Dev cost measured first; owner approves the sealed run | Less stability information |
| L18 | DuckDB SQL can read files, including the answer key | A leak would void the result | Separate database; external access off and configuration locked; allowlist on the parse tree; child process with no secrets, killed at the limit; escape tests against the engine alone and against run_sql; positive controls show the planted files are readable without the sandbox | Not an operating-system sandbox. An unknown DuckDB code-execution bug would not be contained |
| L19 | Refusals and API errors mid-run | Lost answers | Counted as wrong; no fallback model; no reruns | A few answers may be lost |
| L20 | Model behaviour can change under the same ID over time | Hard to reproduce later | Dates and request IDs recorded; cassettes kept | Live reruns may differ |
| L21 | No independent accounting expert reviews the table or key by default | Errors of interpretation can go unnoticed | Citations on every field; quotes kept; fragility counts and tiers show how much errors could matter (D41, D42); expert review as the last option on set triggers (D43) | Expert review may never happen |
| L22 | Some cited sources were confirmed only through secondary coverage or abstracts (Macabacus, DISE, SEC staff and several methods papers) | A figure could be quoted slightly wrong | Verification log with how far each source was read (`docs/sources.md`); primary documents read before quoting their numbers. The Vals AI figure once marked contradicted is verified for a newer version of that benchmark | Secondary-only items flagged |
| L23 | The held-out test rests on 4 questions, and the held-out category's name is still in the list both agents see | H3 is a hint, not evidence; the name is a mild nudge | Reported as counts only; the nudge is the same for both agents; only categories invisible in the data are eligible | Weak signal |
| L24 | The second labeler is an open-weight LLM, not an accounting expert; it can misread filings, may share web training data with other LLMs, and the owner still settles disagreements | Label errors can survive; agreement is weaker evidence than agreement with a human expert | Blind input of whole filing notes; pinned weights and greedy decoding so anyone can rerun it; a script re-derives every label; each disagreement settled with a quote and its cause recorded; a rule-ambiguity gate (D38) | Not expert review. A human labeler is added if one becomes available |
| L25 | Rescoring at 5% and 20% changes which questions count as controls | Hard to compare reruns directly | Each rerun reports its own counts; reruns are descriptive only | Sensitivity, not proof |
| L26 | Sealed test files exist only on the owner's machine until the run | Loss before the run; no outside review of the test set in advance | Backups outside the repo; committed hashes prove a restored file is unchanged (D39) | Reviewers see the test set only afterwards |
| L27 | Fragility counts assume the worst case, and tier cut-offs are conventions | A count can understate robustness; the tier A and B view may be small | Both pre-set before sealing; reported next to, not instead of, the headline | Descriptive aids only |
| L28 | Test fixtures are synthetic copies of the company-facts format | Tests could pass while real files differ | Fixture structure copied from the SEC format; the real snapshot loads with the same code; a trimmed real fixture is still to be added | Small; the real load worked on 2026-12-20 |
| L29 | Most code was tested on invented data only | Real filings may break the cleaning rules or the tag map | Checks stop the build loudly; synthetic fixtures copy the real file structure; a trimmed real fixture is added after the download | The snapshot loaded cleanly on 2026-12-20. The first build stops twice, on SoFi's missing operating income and a one-sided SoFi restatement, and the cleaning rules are untested past those stops |
| L30 | One-sided restatement inside a derived Q4 | The whole restatement lands in Q4 and the quarter is wrong | `derived_vintage` check stops the build, and all earlier values are stored | Two-sided restatements are assumed to match |
| L31 | Incremental load leaves stale frames | Two facts claim one quarter after a second snapshot is loaded | Build stops with "duplicate quarter"; one snapshot per database | None while D3's single frozen snapshot holds |
| L32 | The owner chooses how finely to split the vocabulary | Very fine words make the table rule flag every pair; very coarse ones make it miss real differences | Words written from filings before companies are compared; vocabulary frozen and hashed at Checkpoint 1a; always-flag reported beside the table rule | The choice still moves the table rule's score |
| L33 | The owner could announce, dislike the result and announce again with a new draft | The draw would be chosen after all | The code refuses to overwrite; the announcement is pushed before the round, so a CI run on GitHub dates it (a git commit date alone can be set by its author); any second announcement needs a decision entry | A never-pushed first attempt would leave no trace |
| L34 | The draw needs one outside service | The draw is delayed | Any drand relay serves the same round; nothing else depends on it | Small |
| L35 | Footnote can infer the held-out category from the missing field | H3 can be pushed up or down | Name-rate check on other questions; H3 stays descriptive and is reported as counts | Confounded, not fixed |
| L36 | The public repo shows the held-out category from Checkpoint 1a on, by absence and because the published seed lets anyone repeat the draw | A reader or a future model could learn the name before the run | Agents have no web or repo access; the contents stay sealed (D39) | Only the name is exposed. Rule 19 should say "contents" rather than imply the name is secret |
| L37 | A kept field can describe the held-out one, for example by citing the same note | The held-out trap would be partly in the table | `shared_evidence()` lists fields that share a section or quote, or use each other's value words; run it before announcing, because the draft cannot change afterwards | Catches obvious overlap only |
| L38 | The table rule reads the question's structured metric and periods, while the agents get only the wording | The rule gets a perfect parse for free, so the comparison slightly favours it | Stated with the result | Small, and it works against footnote |
| L39 | The table's author knows how the rule compares values | The vocabulary could be shaped to make the rule look weak or strong | Vocabulary written from filings first; frozen before questions; rule reported whichever way it comes out (D33) | Depends on the author's discipline |
| L40 | The function list may refuse something an analyst would use | Wasted turns, or a worse answer for reasons unrelated to comparability | Refusals are the same for both contestants and say what is available; dev runs show which functions are asked for; the list is in the locked agent code | A rare refusal in the sealed run stays in the result |
| L41 | The spend log assumes one process at a time | Two runs at once could pass a cap together | Run one at a time; set a Console spend limit too | A small overshoot is possible if this is ignored |
| L42 | Server errors and timeouts are counted at worst-case cost | An outage could use up a cap with money never billed | Three API failures in a row halt the run; a later `settle` line can record the checked bill | Needs a manual Console check |
| L43 | Agents are not told the 10% materiality rule | Sound flags on small differences score as false alarms | Same for both agents; the 5% and 20% rescoring shows the effect; tier C marks borderline questions | Some false alarms may be reasonable answers |
| L44 | A short API outage halts the sealed run and it cannot resume | The test set is partly used with no full result | Three bounded attempts per call with backoff; check the API status page before starting | Needs an owner decision on how a broken sealed attempt is handled |
| L45 | The direction-change flag cannot be rederived | A trap can rest on an unchecked yes or no | The loader rejects it when the size is 0; the quote and the second labeler cover it | Any trap under 10% that rests only on this flag should be listed at Checkpoint 1b. Adding the two headline figures to the key format would close the gap |
| L46 | Only the largest difference per question is recorded | At other thresholds the required categories can be slightly wrong | The trap or control label itself is right, because it depends only on the largest difference | Category matching in reruns is approximate |
| L47 | A formula can hold an uncited figure as a constant, as in `(f1 - 1200) / 1200` | An unsourced number could pass as value correct | At least one cited fact is required; formulas are kept in the run records | Not detected automatically |
| L48 | The free-text `answer` is not scored | An agent can cite right figures and still name the wrong winner, and be "values correct" | Stated plainly in the findings; examples shown | Value accuracy means figures and arithmetic, not the conclusion |
| L49 | Missing-line traps penalize honest answers on value accuracy | H2's value condition can fail, and H1's count can fall, for the wrong reason | The error text marks each case so they can be counted | Open until the owner decides |
| L50 | The split seed is chosen after trying several | The test set could be made easier on purpose | The seed and draw count are recorded; take the seed from a public beacon round announced first | The announcement is a manual step |
| L51 | The labeler is too weak to be a useful check | High disagreement that says little about the labels | Cause is recorded for each disagreement; low kappa is not a gate (D38) | A weak labeler that agrees by luck looks like support |
| L52 | Labels do not repeat on another computer | Someone rerunning the labeler gets different labels and doubts the result | Raw responses, build, weights checksum and processor are recorded; a same-machine rerun is reported | Not measured on a second computer |
| L53 | Questions were drafted privately before the table was frozen | The table could have been shaped by the questions | Order rule at Checkpoint 1a; push at each checkpoint | Git cannot show files that were never committed |
| L54 | H2 can be "supported" when the agents are identical | A lucky pass is reported as an effect | Simulated false pass rate published beside the rule; unflagged-rate check; paired interval always shown; two-question drop adopted (D119) | 1% to 8% under the two-question drop with 3 samples (D119); higher with 1 sample |
| L55 | The primary interval is too narrow for small groups | A reader trusts it too much | Wilson beside it; raw counts; zero width flagged; no interval on 4 held-out traps | Under-coverage remains at 7 controls |
| L56 | Someone has already run this test | The novelty claim is wrong | Two searches, on 2026-11-28 and 2026-12-18; claim worded as "we found no"; search repeated before the write-up | New papers appear weekly |
| L57 | Questions that share a cause are not independent evidence | Intervals too narrow; a result can rest on one company's accounting | Each difference names its cause; at most 4 traps per cause; results by cause and with each cause left out (D121) | The intervals still treat questions as independent |
| L58 | "Not testable" can read as an excuse for a failed H2 | A reader thinks H2 was dodged | Label only; the verdict stays "not supported"; H1 always reported first (D120, D122) | A judgment about wording |

## Related work

Verified on 2026-11-28 and 2026-12-18; details and quotes in `docs/sources.md`.

- **FinVerify** (Guan et al., arXiv 2611.20423, November 2026): names comparability as one of five error types for financial agents and checks finished answers for it. The closest prior work on comparability. It says that because results are not reported per protocol, "the contribution of each protocol remains unclear".
- **FinInteract** (arXiv 2609.24002, September 2026): models never raised recognition policy, which includes gross against net revenue, as a reason a question was ambiguous. That rests on nine questions about single companies.
- **NumTrace** (Zhu, White, Liu and Liu, arXiv 2610.34887, October 2026): number provenance within a single filing. The source of "right number, wrong account".
- **Fin-RATE** (Jiang et al., arXiv 2602.07294, KDD 2026): cross-entity questions on SEC filings, scored for correctness by LLM judges against reference answers. It limits cross-entity questions to the same GICS sector and fiscal year, and its validity check asks whether both companies have the information, not whether their definitions match.
- **FinVerBench** (Panda, arXiv 2605.29586, May 2026): summarizes FAITH as showing that "top models collapse from 95.6% accuracy on simple lookups to near 0% on multivariate calculations". FAITH itself was not read.
- **De Franco, Kothari and Verdi (2011)**, "The Benefits of Financial Statement Comparability", *Journal of Accounting Research* 49(4): 895 to 931. The accounting basis for why comparability matters.
- **Future work only:** FASB ASU 2024-03 (DISE) requires public companies to disaggregate certain income statement expenses for annual periods beginning after 15 December 2026, and interim periods beginning after 15 December 2027 (dates from secondary sources; the FASB text was not read). It targets comparability at the source and could be retested once those disclosures appear.

## Run it

```
uv sync
uv run pytest -q          # offline, no keys needed
uv run footnote --help    # one command per step, in the order they are used
```

Downloading the data needs `SEC_USER_AGENT` in `.env` (see `.env.example`). Agent runs need `ANTHROPIC_API_KEY`, and they cost money.

## Repo map

| File | What it is |
|---|---|
| `START_HERE.md` | Setup and the commands to run, in order |
| `CHANGELOG.md` | What was done, by date |
| `PLAN.md` | What gets built, the day plan with status, checkpoints |
| `TODO.md` | What only the owner can do, in order, with open questions |
| `docs/methods.md` | What was built, how, and why, step by step, with sources |
| `docs/sources.md` | Every cited claim with its verification status and quote |
| `docs/decisions.md` | Every decision with pros, cons, alternatives and limits |
| `CLAUDE.md` | Working rules for Claude Code in this repo |
| `PROMPT.md` | The kickoff prompt, how it was interpreted, and reusable prompts |
| `docs/findings.md` | The sealed result only (not written yet) |
| `configs/default.yaml` | Every setting: companies, CIKs, tags, caps, seeds, paths |
| `data/checksums.sha256` | Fingerprints of the frozen SEC snapshot |
| `src/footnote/` | The code: data, table, agents, scorer, sealing, commands |
| `scripts/operating_characteristics.py` | Simulates how often the pass rules pass by luck |
| `tests/` | Offline tests on invented data and recorded API replies |

Sibling projects using the same sealed-evaluation toolkit: [Tells](https://github.com/BK5102/tells), [Reserve](https://github.com/BK5102/reserve), [Culprit](https://github.com/BK5102/culprit).
