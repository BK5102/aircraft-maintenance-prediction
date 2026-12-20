# Methods: what was built, how, and why

One section per step. Each says **what** the step does, **how** the code does it, **why** this way, **what else** was possible and why it lost, the **sources** checked, and **what it does not prove**. Decisions (Dn) are in `docs/decisions.md`. Risks (Ln) are in the `README.md` register.

**How sources are marked.** Each source says how far it was read: the full page, the abstract, a fetch tool's summary, or a search result only. Open anything marked abstract or search result before quoting it. Checks were made on 2026-12-18.

**What has been tested.** Everything here runs on invented data. No SEC data has been loaded, no model has been called, and there are no results.

## The pipeline on one page

| Step | Command | Code | Question it answers |
|---|---|---|---|
| Freeze the data | `download`, `verify`, `load` | `sec.py`, `ingest.py` | Is everyone looking at the same numbers? |
| Choose tags | `profile` | `clean.py`, `checks.py` | Which tag holds each metric for each company? |
| Clean and check | `build`, `reconcile` | `clean.py`, `checks.py` | Is there exactly one right value per company, metric and quarter? |
| Give the agents a copy | `agent-db` | `agents/sandbox.py` | Can an agent see anything it should not? |
| Write the table, hide one part | `table-check`, `draw-announce`, `draw-split` | `comparability.py`, `holdout.py` | What does each filing say, and what is left out? |
| Label the questions | `key-check`, `freeze-labels`, `label`, `agree` | `scoring/key.py`, `labeler/`, `scoring/agreement.py` | Are the answers right, and who else thinks so? |
| Split | `split` | `scoring/split.py` | Which questions may be used for tuning? |
| Try it out | `dev-run`, `dev-report`, `estimate`, `spend` | `agents/harness.py`, `agents/llm.py` | Does it work, and what will it cost? |
| Lock | `seal`, `preflight` | `sealing.py` | Can anything still change after we see results? |
| Run once and report | `sealed-run`, `findings` | `scoring/` | What happened? |

## Contents

- Part 1. Data layer
- Part 2. Comparability table, held-out draw and references
- Part 3. Sandbox and tools
- Part 4. Agents
- Part 5. Scoring one answer
- Part 6. Labels, split and sealing
- Part 7. Statistics and reporting
- Part 8. Evidence for and against each design decision

## Part 1. Data layer

All sources were checked on 2026-12-18. "Page read" means the text was opened. "Page read (fetch summary)" means a fetch tool read the page and returned a summary with short quotes. "Search result only" means the page itself was not opened.

Everything here was tested on invented data. No real SEC data has been loaded.

### Keep raw facts and cleaned facts apart

**What.** `raw_facts` holds what the SEC sent. `clean_quarterly` holds one chosen value per company, metric and quarter. It is like keeping the receipts in a box and the budget in a notebook: the notebook can be rewritten from the box, never the other way round.

**How.** `clean.build_clean_quarterly` reads `raw_facts` and rebuilds the whole table each time.

**Why this way.** Every cleaning choice sits in code between two tables, so it can be read, tested and rerun. dbt's guide gives the related warning that changing the grain early loses "access to source data that we'll likely need at some point".

**What else was possible, and why not.** Clean while loading (the original is lost). Update cleaned rows in place (the result depends on the order of past runs).

**Sources.** dbt, "Staging: Preparing our atomic building blocks", https://docs.getdbt.com/best-practices/how-we-structure/2-staging, page read (fetch summary).

**What it does not prove.** That the choices in the code are right, only that they are visible.

### Idempotent builds

**What.** Idempotent means that doing something twice gives the same result as doing it once, like pressing a lift button again.

**How.** The table is replaced, not appended to. `test_rebuild_gives_the_same_table` builds twice and compares every row.

**Why this way.** Airflow's guide says "tasks should produce the same outcome on every re-run" and that a plain INSERT on a re-run "might lead to duplicate rows in your database".

**What else was possible, and why not.** Insert or update by key (leaves old rows behind when a tag is removed from the config).

**Sources.** Apache Airflow, "Best Practices", https://airflow.apache.org/docs/apache-airflow/stable/best-practices.html, page read (fetch summary).

**What it does not prove.** Nothing about a second snapshot. See "Frames move" below.

### Finding the quarter with the SEC's frame

**What.** A frame is the SEC's label for a calendar period, such as CY2026Q2. The SEC puts it on one fact per company, tag and period. It is like a librarian choosing one official copy of a book that was donated several times.

**How.** `clean.tag_history` keeps facts whose frame looks like `CY####Q#`. It then checks that only one fact has that frame, that the dates fall in that quarter, and that no later filing gives a different value.

**Why this way.** The SEC says a frame holds "one fact for each reporting entity that is last filed that most closely fits the calendrical period requested". A quarter is "duration 91 days +/- 30 days". That allows 61 to 121 days, so D6's own 80 to 100 day check is still needed. The SEC also warns: "Data users should be mindful different reporting start and end dates for facts contained in a frame."

**What else was possible, and why not.** Choose by duration only (we would rebuild the SEC's choice and its edge cases ourselves).

**Sources.** SEC, "EDGAR Application Programming Interfaces", https://www.sec.gov/search-filings/edgar-application-programming-interfaces, page read (fetch summary). Kestra's CompanyFacts plugin page says the frame is blank "for values also reported elsewhere", https://kestra.io/plugins/plugin-edgar/xbrl/io.kestra.plugin.edgar.xbrl.companyfacts, page read (fetch summary, secondary source).

**What it does not prove.** The SEC page describes the frames API. It does not say that the `frame` field inside company-facts follows the same rule. `checks.data_questions` tests that on the real file, and the build stops if a framed value is not the last filed one. UNVERIFIED until the snapshot is loaded.

### Why fy and fp are not the fact's period

**What.** In company-facts, `fy` and `fp` say which fiscal year and period the filing is about. A 2026 report that repeats a 2025 figure marks both as 2026. It is like dating every photo in an album by the year the album was printed.

**How.** The code never reads them. The synthetic data fills them with nonsense, and `test_fy_and_fp_are_never_used` changes them and expects the same table.

**Why this way.** The SEC taxonomy defines the fiscal year field as the "focus fiscal year of the document report". It adds that a 2006 annual report "may also provide financial information from prior periods" and should still give 2006. The fiscal period definition lists only FY, Q1, Q2 and Q3, so `fp` would never say Q4 for a fourth quarter figure.

**What else was possible, and why not.** Trust `fy` and `fp` (a common shortcut that mislabels every repeated prior-year figure).

**Sources.** SEC, dei 2025 taxonomy documentation, https://xbrl.sec.gov/dei/2025/dei-2025_doc.xsd, page read. SEC, "EDGAR XBRL Guide", section 3.1.8, https://www.sec.gov/files/edgar/filer-information/specifications/xbrl-guide.pdf, page read ("Fiscal period of the report"). SEC, "Financial Statement Data Sets", https://www.sec.gov/files/financial-statement-data-sets.pdf, page read ("Fiscal Year Focus"). edgarjure API docs say these fields "describe the filing, not the observation", https://cljdoc.org/d/com.github.clojure-finance/edgarjure/0.4.0/api/edgar, page read (fetch summary, secondary source).

**What it does not prove.** The SEC's API page does not define `fy` and `fp` for company-facts. The link to the cover fields is an inference backed by two secondary sources.

### Fiscal and calendar labels from dates

**What.** A company's fiscal year can start in any month, as a school year starts in August. Each row gets both labels: the calendar quarter and the company's own.

**How.** `clean.fiscal_label` rounds the period end to the nearest month end, then counts months from the year end. `clean.calendar_label` takes the quarter holding the middle day. For a June year end, calendar Q2 2026 becomes FY2026Q4.

**Why this way.** Some companies use 52 or 53 whole weeks, so a December year can end on 3 January. The SEC handles this the same way: its data sets give period ends "rounded to the nearest month end".

**What else was possible, and why not.** Exact month ends only (fails on 52/53-week years). Copy the filing's label (see the previous step).

**Sources.** SEC, "Financial Statement Data Sets", URL above, page read.

**What it does not prove.** That any of the five companies uses a June or a 52/53-week year. The profile reports check this later.

### Deriving the fourth quarter

**What.** A 10-K (the annual report) usually gives only the full year. Q4 is the full year minus the first nine months, like finding the last leg of a trip from the total distance and the distance so far.

**How.** `clean._derive_q4`. Both facts must use the same tag and start on the same day. The row is marked `derived`, and the JSON names both facts, both accessions and any earlier values.

**Why this way.** In its 2020 rule change the SEC wrote: "We continue to believe that, in most instances, fourth quarter information can be readily derived from annual results". It also described a study of 2010 to 2019 net income, sent in by an advisory committee. From those figures the SEC worked out that in the worst year there was no difference between reported and derived Q4 for 90% of companies. That is why a company no longer has to print Q4.

**What else was possible, and why not.** Skip Q4 (loses a quarter of the data). Take it from the press release (not XBRL data; used as the outside check in D9). Subtract three quarters from the year (more rounding; used as a check).

**Sources.** SEC, Release 33-10890, 86 FR 2080, 11 January 2021, https://docs.regulations.justia.com/entries/2021-01-11/2020-26090.pdf, page read. 17 CFR 229.302, https://www.law.cornell.edu/cfr/text/17/229.302, page read (fetch summary). Accounting standard ASC 270 is reported to note that users infer Q4 by subtraction and to require disclosure of material year-end adjustments: Deloitte DART pages, search result only, paragraph number UNVERIFIED.

**What it does not prove.** Q4 also absorbs year-end corrections of earlier estimates, so a derived Q4 can be exact and still not reflect only that quarter's business. The SEC also warned that "investors could make mistakes in deriving the fourth quarter".

### Restatements inside a derived quarter

**What.** A restatement is a company correcting or regrouping a figure it already published. If only the full year changes, the whole change falls into Q4.

**How.** `mixed_vintage` in the derivation, the `derived_vintage` check, and the `year_sum` check in `checks.py`. Tests cover an amended 10-K, nine months restated later, nine months corrected before the 10-K, and both sides restated.

**Why this way.** The SEC names this exact case: differences "would be due to a retrospective change or changes".

**What else was possible, and why not.** Use only original filings (consistent, but mixes old and restated quarters in one series).

**Sources.** Release 33-10890, as above, footnote 78, page read.

**What it does not prove.** When both sides were restated, that the two changes match.

### Frames move between snapshots

**What.** When a new filing repeats last year's quarter, the SEC's label moves to the new copy.

**How.** Nothing is patched. If two rows claim one frame, the build stops with "duplicate quarter".

**Why this way.** D5 skips filings already stored, so an old row would keep a label the SEC has since moved. One frozen snapshot per database (D3) avoids this.

**What else was possible, and why not.** Rewrite labels on stored rows (then the raw layer is no longer untouched).

**Sources.** The "last filed" rule on the SEC page above, plus our own loader code.

**What it does not prove.** This is reasoning from the rule. It has not been seen on real files.

### Checks that stop the build

**What.** Seven tests of the data. If one fails, there is no table. It works like a smoke alarm that also locks the kitchen.

**How.** `checks.run_checks` lists every problem at once: missing metric, duplicate quarter, revenue change over 50%, duration outside 80 to 100 days, quarters that do not add up to the year, one-sided restatement, and reconciliation when entries are passed.

**Why this way.** dbt's tests also fail by default: "`severity`: `error` or `warn` (default: `error`)". Google's paper on data validation treats data errors as something to catch before they reach the model.

**What else was possible, and why not.** Warnings (easy to ignore). Stop at the first problem (the owner fixes one, reruns, finds the next).

**Sources.** dbt, "severity", https://docs.getdbt.com/reference/resource-configs/severity, page read (fetch summary). Google Research, "Data Validation for Machine Learning" (2019), https://research.google/pubs/data-validation-for-machine-learning/, abstract read (fetch summary), paper not read.

**What it does not prove.** The 50% limit is a round number with no source. A wrong figure that looks ordinary passes every check except reconciliation.

### Allowlist entries that must be used

**What.** An allowlist is a short list of oddities that were looked at and accepted, each with its filing.

**How.** `checks.apply_allowlist`. An entry that is incomplete, cites a filing we do not hold, or excuses nothing is an error.

**Why this way.** The mypy type checker has the same option. It will "report an error whenever your code uses a # type: ignore comment on a line that is not actually generating an error message". Stale exceptions hide new problems.

**What else was possible, and why not.** Looser limits for awkward companies (hides the reason).

**Sources.** mypy, "The mypy command line", https://mypy.readthedocs.io/en/stable/command_line.html, page read (fetch summary).

**What it does not prove.** That the cited section really supports the reason. A person must read it.

### Choosing tags, and why two expense tags are not the same

**What.** A tag is the machine-readable name a company gives a line in its accounts. Two similar names can cover different costs.

**How.** `clean.profile_tags` shows, per company and candidate tag, how many of the last 8 quarters are reported, derived or missing. The owner then picks the map (D7).

**Why this way.** The taxonomy's own words differ. `OperatingExpenses`: "Generally recurring costs associated with normal operations except for the portion of these expenses which can be clearly related to production and included in cost of sales or services." `CostsAndExpenses`: "Total costs of sales and operating expenses for the period." The second includes cost of sales and the first leaves it out. It is the difference between a restaurant's rent and wages, and its rent, wages and food. Revenue has the same trap: `Revenues` includes interest income before interest expense, and `RevenuesNetOfInterestExpense` takes the expense off.

**What else was possible, and why not.** One tag for all companies (drops some). Fill gaps from a second tag (looks like a business change).

**Candidate tags for the config.** All ten exist in the 2025 taxonomy. Which companies use them is UNVERIFIED.

```yaml
candidate_tags:
  revenue: [Revenues, RevenuesNetOfInterestExpense, RevenueFromContractWithCustomerExcludingAssessedTax]
  operating_income: [OperatingIncomeLoss]
  net_income: [NetIncomeLoss, ProfitLoss, NetIncomeLossAvailableToCommonStockholdersBasic]
  operating_expenses: [OperatingExpenses, CostsAndExpenses, NoninterestExpense]
```

**Sources.** FASB, 2025 us-gaap taxonomy documentation, https://xbrl.fasb.org/us-gaap/2025/elts/us-gaap-doc-2025.xml, page read. The two expense definitions and `Revenues` are word for word the same in the 2026 file.

**What it does not prove.** That a company used the tag as defined.

### Reconciliation by hand

**What.** The owner opens six filings, types the figure, and the program compares. It is like two people counting the till separately.

**How.** `checks.propose_reconciliation`, `reconciliation_template`, `load_reconciliation` and `check_reconciliation`.

**Why this way.** Every other check compares our data with itself. A study of 195 students compared typing data twice, checking by eye, and typing once. Its authors advise replacing checking by eye with methods such as double entry. So the template leaves the value empty.

**What else was possible, and why not.** Show our figure and ask for a tick (checking by eye).

**Sources.** Barchard and Pace (2011), "Preventing human error", Computers in Human Behavior 27, 1834 to 1839, search result only.

**What it does not prove.** Six values are a spot check. The study was about data entry by students, not about reading filings.

### Questions the snapshot must answer

**What.** PLAN.md Part 6 leaves three facts about company-facts open.

**How.** `checks.data_questions` reports: one fact per frame or not, two values for one figure in one filing (the only sign a segment fact leaked in, because the file has no segment field), framed fact last filed or not, fiscal year end per company, and any discrete Q4.

**Why this way.** The SEC says these APIs hold facts that "Apply to the entire filing entity", which means no segment figures. A report on the real file is better evidence than the sentence.

**What else was possible, and why not.** Accept the documentation as it stands (PLAN.md asks for a check).

**Sources.** SEC API page, as above.

**What it does not prove.** Finding no conflict does not fully rule out a leaked segment fact.

## Part 2. Comparability table, held-out draw and references

All sources were checked on 2026-12-18. "Page read" means the page was downloaded and the quoted words were found in it. No SEC filing was read and no real table content exists yet.

### Loading and checking the comparability table

**What.** A loader for `companies.yaml`, the list of cited facts about how each company defines, presents and times its numbers. Think of nutrition labels: each label describes one product and never says which product is better.

**How.** `src/footnote/comparability.py`. `load_table(path)` reads the file, `parse_table(raw)` checks it, `entry_for_agent(table, company)` returns what the footnote agent sees, and `unknown_accessions(table, known)` lists citations that are not among the loaded filings. An accession number is the SEC's unique ID for one filing, like a parcel's tracking number. Tests are in `tests/test_comparability.py`. The blank form is `comparability/TEMPLATE.yaml`, which deliberately fails to load.

**Why this way.** The table is the treatment being tested, so its errors become the result's errors. Each check answers a specific way it could go wrong: a missing citation, a typo that looks like a difference, a repeated key, an unfinished note, or a hint at the answer. Curated context is worth testing because it has helped in a related setting: one study found GPT-4 went from 16% to 54% accuracy on business database questions when it used a knowledge graph, a map of what the data means.

**What else was possible, and why not.** A schema library such as pydantic would shorten the shape checks, but it is a new dependency and would not cover the text rules. Free-text entries would be easier to write, but a rule could not compare them. A table written by an LLM would be circular.

**Sources.**
- Sequeda, Allemang and Jacob, "A Benchmark to Understand the Role of Knowledge Graphs on Large Language Model's Accuracy for Question Answering on Enterprise SQL Databases", https://arxiv.org/abs/2311.07509. Page read (abstract only). "achieves an accuracy of 16%. Notably, this accuracy increases to 54% when questions are posed over a Knowledge Graph representation".
- YAML 1.2.2 specification, https://yaml.org/spec/1.2.2/. Page read. Mapping nodes are tricky "because their keys are unordered and must be unique".
- PyYAML keeps the last repeated key: PyYAML issue 165, via a web search. Search result only. Our own test confirms that the strict loader refuses one.
- SEC, "Accessing EDGAR Data", https://www.sec.gov/os/accessing-edgar-data. Search result only. The first ten digits identify whoever submitted the filing, which may be a filing agent. That is why the loader does not match the prefix to the company.

**What it does not prove.** A table that loads can still be wrong. The loader cannot tell whether a quote is in the filing, whether the filing exists, or whether the word chosen is fair. The text check is a word list and misses paraphrase. The cited study covers insurance data and an older model. No peer-reviewed study of curated accounting definitions for peer comparison was found, so H2 stays an open question.

### Drawing the held-out category

**What.** One of up to three trap categories is removed from the table at random, to see whether footnote only copies the table or has learned to look for differences. It is like teaching with four kinds of puzzle and putting a fifth kind in the exam.

**How.** `src/footnote/holdout.py`. `announce_draw(...)` fixes the draft, the eligible list and a future beacon round. `split_draft(...)` runs the draw and writes `companies.yaml` and `sealed/holdout.yaml` once. `draw_category(eligible, seed)` is the draw itself. A seed is the starting number that makes a random choice repeatable. A beacon is a public service that publishes a new random number on a schedule, like a lottery draw on live television. A SHA-256 hash is a fingerprint of some text: change one letter and the whole fingerprint changes.

**Why this way.** A recorded seed shows that the draw can be repeated, not that the seed was chosen fairly. With three outcomes, trying a few seeds is enough to get any of them. Using a number that did not exist when the choices were fixed removes that doubt. RFC 3797, the internet standards body's method for drawing committee members, uses the same three parts: publish the pool, name a future public source, and apply a fixed hash rule. The smallest-hash rule was chosen over a numbered list because it does not depend on order at all.

**What else was possible, and why not.** A seed typed by the owner cannot rule out earlier tries. The table's own hash can be steered by editing a space. `random.choice` may change between Python versions. Holding out a whole company would mix "no table" with "a different trap" (D35).

**Sources.**
- RFC 3797, "Publicly Verifiable Nominations Committee (NomCom) Random Selection", https://www.rfc-editor.org/rfc/rfc3797.txt. Page read. "The exact algorithm to be used, including the public future sources of randomness, is made public." On steering the last input: "they might do an exhaustive analysis and exert such influence so as to bias the selection". On stock prices: "a poor source of unambiguous data".
- drand, "quicknet is live", https://docs.drand.love/blog/2023/10/16/quicknet-is-live. Page read. "a random beacon cannot be predicted unless a threshold number of LoE nodes collude (current threshold is 12 out of 22 nodes". LoE is the League of Entropy, the group that runs it. The node count may have changed since 2023.
- drand source, round timing, https://raw.githubusercontent.com/drand/drand/master/common/time.go. Page read. "round at time genesis = round 1".
- Filecoin specification, drand section, https://spec.filecoin.io/libraries/drand/. Page read. "the Randomness field is SHA256(Signature)". Checked directly: round 1000000 was fetched and its randomness equals the hash of its signature. A request for a future round returned status 425 and "Requested future beacon".
- Python 3.12 documentation, `random`, https://docs.python.org/3.12/library/random.html. Page read. "Most of the random module's algorithms and seeding functions are subject to change across Python versions".
- NIST Randomness Beacon 2.0, https://csrc.nist.gov/projects/interoperable-randomness-beacons/beacon-20. Page read. "This is a beta release of the 2.0 Version of the Beacon Service."
- git-commit-tree documentation, https://git-scm.com/docs/git-commit-tree. Page read. It documents `GIT_COMMITTER_DATE`, an environment variable that sets a commit's date, so a commit date alone does not prove when something was written.

**What it does not prove.** The draw is fair only if the announcement was pushed before the round. The code refuses a round less than an hour away, but it trusts the computer's clock. It does not verify the beacon's signature. Four questions are still four questions (L23).

### Testing on a category the table does not cover

**What.** H3 compares the two agents on traps from the held-out category.

**How.** The scorer uses the held-out flag on each answer-key entry. This module supplies the split only.

**Why this way.** A test that shares its source with the training material can reward recognising the source. One study of prompt-attack detectors makes this point about datasets and argues for leaving a whole group out. Another runs leave-one-category-out, the same shape as H3.

**What else was possible, and why not.** See D35.

**Sources.**
- "When Benchmarks Lie: Evaluating Malicious Prompt Classifiers Under True Distribution Shift", https://arxiv.org/html/2602.14161. Page read in part. "When training and test folds contain samples from the same datasets, classifiers can exploit dataset-identity signals". It mainly holds out datasets; holding out categories is its secondary comparison.
- "StepShield: When, Not Whether to Intervene on Rogue Agents", https://arxiv.org/html/2601.22136, Appendix D.10. Page read in part. "We evaluate cross-category generalization by performing leave-one-category-out evaluation."

**What it does not prove.** Both papers are from security, not finance, and are preprints. In footnote the held-out category is not fully hidden: its name is in the list both agents see, and footnote can notice which field is missing. H3 is a hint, not evidence.

### Keeping the held-out file away from agents

**What.** Proof that no agent, tool, prompt or the table rule can load `holdout.yaml`.

**How.** In `tests/test_holdout.py`, a test follows every import from the agent package, the table loader and the rule, directly and through other modules, and fails if it reaches `footnote.holdout` or `footnote.scoring`. A second test imports the table loader and the rule in a fresh process and lists what was loaded. `load_table` also refuses any path inside a `sealed` folder.

**Why this way.** A rule in a document can be broken by one careless line. A test fails on that line.

**What else was possible, and why not.** A separate package or machine for sealed files is stronger and too heavy for this project. File permissions are easy to get wrong on Windows.

**Sources.** None needed; this is our own code, shown by test.

**What it does not prove.** The import check reads `import` statements. Code that loads a module by a name built at run time would get past it. The SQL sandbox is tested separately.

### Three contestants with no LLM

**What.** A table rule, always flag and never flag (D27). They answer the same questions with no model, like checking whether a weather forecaster beats "same as yesterday".

**How.** `src/footnote/references.py`. `table_rule(question, table)` is the rule. `calendar_quarter(label, end_month)` turns a fiscal label into a calendar quarter. `run_references(questions, table, run_id)` returns run records with empty facts and derived figures.

**Why this way.** A score means little until you know what no skill would earn. One review of agent benchmarks found that an agent returning nothing passed 38% of one benchmark's tasks and beat a GPT-4o agent. It scores benchmarks on whether they report non-AI baselines and trivial agents. In language inference, a model that saw only half of each question still beat the majority-class baseline on several datasets, which exposed clues in the questions themselves. The table rule plays that part here: if it matches footnote, the table did the work and the LLM added nothing.

**What else was possible, and why not.** A random flagger adds noise and little meaning. A trained classifier needs far more than 34 questions. Human analysts would be the best comparison, but none are available (D43).

**Sources.**
- Zhu and others, "Establishing Best Practices for Building Rigorous Agentic Benchmarks", https://arxiv.org/html/2507.02825v5 (NeurIPS 2025 Datasets and Benchmarks, per the search result). Page read in part. "This trivial agent achieves a 38% success rate and outperforms a GPT-4o-based agent". Its assessments include "The benchmark does not report results of non-AI baselines" (R.12) and "The benchmark does not report results of trivial agents" (R.13).
- Poliak and others, "Hypothesis Only Baselines in Natural Language Inference", *SEM 2018, https://aclanthology.org/S18-2023/. Page read (abstract only). The model "is able to significantly outperform a majority-class baseline across a number of NLI datasets".
- Naming a fiscal year after the year it ends in: TechTarget glossary, https://whatis.techtarget.com/definition/fiscal-year. Search result only. UNVERIFIED for the five companies.

**What it does not prove.** If footnote beats the table rule, the cause may be judging size or judging whether a difference applies. The comparison does not say which. The rule reads the question's structured fields, while the agents must read the wording, so the rule has a small head start.

### Fixing the order: rule, table, questions

**What.** The rule is written first, then the table, then the questions. Each is frozen and hashed before the next begins.

**How.** `announce_draw` records the draft's hash, and `split_draft` refuses a changed draft. The hashes it returns go into the lock at Checkpoint 1a.

**Why this way.** Pre-registration means writing down the plan before seeing results, like calling the pocket before a pool shot. Writing the rule before the table stops it from being fitted to the table. It does not stop the table from being fitted to the rule, so the vocabulary has to be written from the filings first.

**What else was possible, and why not.** D27's original order (table, then rule) leaves the rule open to fitting. Writing all three together makes every fit invisible.

**Sources.**
- Nosek and others, "The preregistration revolution", PNAS 2018, https://pmc.ncbi.nlm.nih.gov/articles/PMC5856500/. Page read in part. "Preregistration of an analysis plan is committing to analytic steps without advance knowledge of the research outcomes." On changes, a researcher can "transparently report changes that were made and why".
- gitattributes documentation, https://git-scm.com/docs/gitattributes. Page read. If `text` is set with no other setting, "the default is eol=crlf on Windows". This repo has no `.gitattributes` and `core.autocrlf` is true on this machine, so a fresh checkout can change a file's line endings and break its recorded hash.

**What it does not prove.** Order in git shows what was committed when, not what the author had in mind. The same person still writes the table, the questions and the labels (L1).

## Part 3. Sandbox and tools

All pages were read with a fetch tool on 2026-12-18 unless marked "search result only". Quotes are as that tool returned them. Measurements were made on the owner's Windows laptop with DuckDB 2.0.1 and Python 3.12.

### Making the agents' database
**What.** A second database file that holds one table. DuckDB is a database that lives in a single file, like a spreadsheet file that understands SQL. SQL is the language for asking a database questions.
**How.** `build_agent_db(source_db, agent_db)` in `src/footnote/agents/sandbox.py`. It attaches the main database read-only, checks that `clean_quarterly` has the 17 agreed columns, copies it into a temporary file, checks that every row can be cited, and renames the file into place.
**Why this way.** Least privilege: give a tool only what its job needs, like giving a house sitter the front door key and not the safe code. The raw facts are not in the file, so no query can reach them. OWASP, a security standards group, gives the same advice for AI agents.
**What else was possible, and why not.** Permissions inside one shared file: not used, because leaving the other tables out of the file is easier to prove. Views that hide tables: the hidden tables would still be in the file.
**Sources.** OWASP, "LLM06:2025 Excessive Agency", https://genai.owasp.org/llmrisk/llm062025-excessive-agency/, page read. "Limit the permissions that LLM extensions are granted to other systems to the minimum necessary".
**What it does not prove.** That the copied values are right. That is the job of the data checks.

### Locking the engine
**What.** Settings that stop SQL from reading files, opening other databases, using the network or changing the settings back.
**How.** `ENGINE_CONFIG` and `connect_locked` in `sandbox.py`. The settings go in with `connect()`, so there is no moment when the file is open and unlocked.
**Why this way.** In DuckDB an ordinary SELECT can read a file from disk. The guide names `enable_external_access`, `autoload_known_extensions`, `autoinstall_known_extensions`, `allow_community_extensions`, `lock_configuration`, `threads` and `memory_limit`. One setting comes from our own testing and is not on that page: `python_enable_replacements`. Without it, SQL can read a Python variable in the calling program by using its name as a table. A test shows that this works on an ordinary connection and fails on the locked one.
**What else was possible, and why not.** `allowed_directories` would permit chosen folders. We need none, and the guide warns that "allow-listed paths and directories can be written to as well as read from". DuckDB adds the open database's own files to its allowed paths by itself. We checked that `COPY` onto them fails.
**Sources.** DuckDB, "Securing DuckDB" (2.0), https://duckdb.org/docs/2.0/operations_manual/securing_duckdb/overview.html, page read. "Do not execute SQL from untrusted sources without proper sandboxing"; the settings "are not a substitute for proper sandboxing". GHSA-w2gf-jxc9-pf2q (CVE-2024-41672), https://osv.dev/vulnerability/GHSA-w2gf-jxc9-pf2q, page read. "Content in filesystem is accessible for reading using `sniff_csv`, even with `enable_external_access=false`." Fixed in 1.1.0.
**What it does not prove.** That no unknown hole exists. We did not search for every later DuckDB advisory.

### Checking the query's parse tree
**What.** A parse tree is the structure a database sees in a query after reading it, like a sentence diagram. We check the diagram, not the words.
**How.** `check_sql` in `sandbox.py`. `extract_statements` must give one SELECT. `json_serialize_sql` gives the tree. Every function, node and table in it must be on a list (`FUNCTIONS`, `_CLASSES`, `_NODES`, `TABLE`).
**Why this way.** The engine's settings alone let these run in our probe: `SELECT path FROM duckdb_databases()` (absolute path with the user name), `duckdb_settings()`, `current_setting('secret_directory')` and `PRAGMA database_list`. They also let `SELECT sleep_ms(...)` waste time. DuckDB labels `WITH x AS (INSERT ...) SELECT`, `DESCRIBE` and `SHOW TABLES` as SELECT, so "only SELECT" does not mean what it sounds like. The read-only file still stops the insert.
**What else was possible, and why not.** Searching the text for words such as COPY: a comment or a quoted string fools it both ways. A different parser library: it could read a query one way while DuckDB runs it another way.
**Sources.** Our own probes, kept as tests in `tests/test_sandbox.py`. OWASP page above: "Implement authorization in downstream systems rather than relying on an LLM to decide if an action is allowed or not."
**What it does not prove.** That the function list is complete for analysts. Dev runs will show that.

### A time limit that holds
**What.** Model-written SQL runs in a second program. If it takes more than 10 seconds, that program is ended. It is the difference between asking a guest to leave and turning off the lights.
**How.** `AgentDB.query` and `_worker_main` in `sandbox.py`. One JSON line goes in, one comes out. A timer kills the process, which closes the pipe, so the wait always ends. The child gets one environment variable (`SYSTEMROOT`, which we pass so that Python can start on Windows).
**Why this way.** We first tried DuckDB's `interrupt()`. Sent after 1 second, it took 45 seconds to stop `unnest(range(100000000))` once, and had not stopped it at 25 seconds the second time. Three queries of 5,000 characters or less that explode during planning were also still running at 25 seconds. With the kill, the same three stopped at 4.0 seconds under a 4 second limit.
**What else was possible, and why not.** Banning each trick: the next one is not on the list. Threads: Python cannot kill a thread.
**Sources.** DuckDB issue 15925, "cannot interrupt a long running query from python", https://github.com/duckdb/duckdb/issues/15925, page read; open when checked, with the same query.
**What it does not prove.** That the child is contained at the operating system level. It has the same file rights as the user.

### The tools and their schemas
**What.** A schema is a form with fixed boxes that the model must fill in. `strict: true` makes the API hold the model to the form.
**How.** `RUN_SQL`, `GET_FACT`, `GET_COMPARABILITY` and `toolset` in `src/footnote/agents/tools.py`. `toolset` returns the harness's `ToolSet`.
**Why this way.** Strict mode supports `enum` and requires `additionalProperties: false`. It rejects length limits, so the SQL length cap is in our code. The docs also warn that the API does not promise the capital letters of an enum value, so company and metric names are matched without regard to case.
**What else was possible, and why not.** A regex on the period label in the schema: supported, but our own error message teaches the model more. One tool with a mode argument: the two contestants would then differ inside a tool, which is harder to check.
**Sources.** Claude docs, "Structured outputs schema rules", https://platform.claude.com/docs/en/build-with-claude/structured-outputs/schema-rules, page read. "Troubleshooting structured outputs", https://platform.claude.com/docs/en/build-with-claude/structured-outputs/troubleshooting, page read. "Compare enum values case-insensitively".
**What it does not prove.** That the live API accepts these schemas. No live call was made.

### Proving the answer key is out of reach
**What.** Tests that read the agent code, and tests that run it beside planted secrets.
**How.** `tests/test_leaks.py`. The static part follows every import from `footnote.agents` and fails if it reaches `footnote.scoring`, `footnote.holdout` or `footnote.labeler`. It also fails on text that names a sealed path, and on dynamic imports. The scanner is tested on 14 planted leaks. The runtime part plants a canary (a unique marker, like dye in a pipe) in key-shaped files and checks that it never comes back through either contestant's tools. The same files are first read on an ordinary connection, to show that the attack is real.
**Why this way.** Published evaluations have been undone this way. A Berkeley group found that in WebArena "the model can read any file on the local system", including the task configuration that held the answers, and that for one model on SWE-bench "24.4% of its trajectories simply ran `git log` to copy the answer from commit history". Their advice: expected answers "must live on a separate, inaccessible path". The Reward Hacking Benchmark paper reports, in its abstract, exploit rates from 0% to 13.9% across 13 models, and an 87.7% relative drop from simple hardening of the environment.
**What else was possible, and why not.** A line in the prompt saying "do not look": a request, not a control. Reading transcripts afterwards: useful as a second check, but it finds a leak only after the one sealed run is spent.
**Sources.** Berkeley RDI, https://rdi.berkeley.edu/blog/trustworthy-benchmarks-cont/, page read. K. Thaman, "Reward Hacking Benchmark", https://arxiv.org/abs/2605.02964, abstract page read, paper not read.
**What it does not prove.** That no leak exists through text a person writes into a prompt, a question or the table. Those have their own checks. The static scan can also be dodged on purpose. It is there to catch mistakes.

## Part 4. Agents

All dates checked: 2026-12-18. "Page read" for platform.claude.com means the page or the sections named were read directly. "Page read by fetch" means a fetch tool returned the quotes.

### Recheck of the Claude API facts in CLAUDE.md
| Claim | Result | Source |
|---|---|---|
| Model id `claude-opus-5-5` | Holds. Fixed id, no date suffix | Model overview; migration guide |
| 4 dollars input, 20 dollars output per million tokens | Holds | Model overview; pricing page |
| Cache prices (not in CLAUDE.md) | 5-minute write 5.00, one-hour write 8.00, read 0.20 | Model overview; pricing page |
| Thinking cannot be disabled | Holds. `disabled` and fixed budgets return a 400 error | Migration guide |
| Effort is the only control | Holds for thinking depth. The field is `output_config.effort`: low, medium, high, xhigh, max | Effort page; migration guide |
| Effort defaults to `medium` | Holds | Effort page |
| `temperature`, `top_p`, `top_k` rejected | Holds, with one nuance: on API versions before 2026-10-21, sending the exact default value is accepted. Non-default values return a 400 | Thinking page; migration guide |
| Outputs cannot be made repeatable | Holds. The guide adds that temperature 0 "never guaranteed identical outputs on prior models" | Migration guide |
| Forced `tool_choice` rejected | Holds for `any` and `tool`. `auto` and `none` work | Migration guide |
| Strict tools or structured output for the final answer | Holds. Both are supported, alone or together | Structured outputs pages |
| Refusal stop reason | Holds. HTTP 200 with `stop_reason: "refusal"` and a category | Refusals page |
| Server-side fallback answers with a different model | Holds. Opt-in beta through `fallbacks`; off unless sent | Refusals page |

New facts worth adding to CLAUDE.md:
- A refusal before any output is billed for the categories `bio`, `frontier_llm` and `reasoning_extraction`.
- Asking the model to write out its reasoning can trigger a `reasoning_extraction` refusal. The answer schema has no reasoning field for this reason.
- Assistant turns must be sent back unchanged, thinking blocks included, and earlier messages must not be edited.
- The docs say to start this model at `medium` effort and test several levels. D17 proposes `high`. That is allowed, but the dev run should measure both.

**Sources.**
- Claude Opus 5.5 overview, https://platform.claude.com/docs/en/models/opus-5-5/overview, page read.
- Migration guide, https://platform.claude.com/docs/en/models/opus-5-5/migration-guide, sections read.
- Effort, https://platform.claude.com/docs/en/build-with-claude/effort, page read. "Start with `medium`, the default."
- Thinking, https://platform.claude.com/docs/en/build-with-claude/thinking, sections read.
- Refusals and fallback, https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback, page read.
- Pricing, https://platform.claude.com/docs/en/about-claude/pricing, sections read.

**What it does not prove.** These are documentation checks. No live call was made.

### The tool loop
**What.** A tool loop is the back and forth where the model asks for data, our code fetches it, and the model continues. It is like an analyst calling out requests to a records clerk until they can write the memo.
**How.** `run_question` in `src/footnote/agents/harness.py`. It sends a request, runs the tools asked for, appends the results and repeats, for at most `max_turns` calls. `build_request` is the only place a request is assembled.
**Why this way.** We need a cost check before every call, the raw response kept, and an exact replay. Anthropic's Tool Runner page says to use the manual loop "when you need human-in-the-loop approval, custom logging, or conditional execution". The last two are our case. Anthropic lists the Messages API as best for "Custom agent loops and fine-grained control".
**What else was possible, and why not.**
- Tool Runner: a beta helper that runs the loop for you. A fair choice for a product, but our cap check and recording would have to be fitted around it.
- Managed Agents: Anthropic runs the loop. It is in beta, aimed at "Long-running tasks and asynchronous work", and stores sessions on the server.
- Claude Agent SDK: Claude Code as a library, with tools that read and write files and run commands. That is more power than a read-only analyst needs, and a path to the answer key.
**Sources.**
- Tool runner, https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-runner, section read.
- Managed Agents overview, https://platform.claude.com/docs/en/managed-agents/overview, sections read.
- Agent SDK overview, https://code.claude.com/docs/en/agent-sdk/overview, sections read.
- Prefix checks on thinking blocks, https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks, page read. "Make your integration append-only."
**What it does not prove.** Results from this loop need not carry over to another agent framework.

### The answer format
**What.** Structured output means the API holds the final text to a JSON schema, like a form with fixed boxes.
**How.** `ANSWER_SCHEMA` in `prompts.py`, sent as `output_config.format`. `parse_answer` checks the result again with `schema.Answer`. It also undoes changed capitals in fixed-list values, which the docs say can happen.
**Why this way.** The schema "applies only to Claude's direct output, not to tool calls, tool results, or thinking", so the model can still reason freely first.
**What else was possible, and why not.** A strict submit tool could go uncalled, because it cannot be forced. See the decision entry.
**Sources.**
- Structured outputs, https://platform.claude.com/docs/en/build-with-claude/structured-outputs, sections read; schema rules and troubleshooting subpages, pages read.
- Tam et al. 2024, "Let Me Speak Freely?", https://arxiv.org/abs/2408.02442, abstract read by fetch. "we observe a significant decline in LLMs reasoning abilities under format restrictions."
- The .txt team's rebuttal, https://blog.dottxt.ai/say-what-you-mean.html, page read by fetch. The authors sell structured generation tools, so they have an interest in the answer.
**What it does not prove.** The evidence on format effects is mixed and neither source tested this model. Both contestants use the same format, so it should not favour one, but it could shift both rates.

### Prompts
**What.** One shared system prompt. footnote gets one extra line.
**How.** `system_prompt`, `REMINDER` and `prompt_hashes` in `prompts.py`. `tests/test_prompts.py` checks that the difference is exactly one line, that all five categories are defined in both, and that no warning words appear.
**Why this way.** Small wording changes can move results, so the comparison must hold wording fixed. Sclar et al. found format changes alone moved accuracy by up to 76 points for one model.
**What else was possible, and why not.** They recommend testing several formats and reporting the range. That is better evidence than one prompt, but it multiplies the cost of the sealed run. It stays a stated limit (L6).
**Sources.**
- Sclar et al., ICLR 2024, https://arxiv.org/abs/2310.11324, abstract read by fetch; the 76-point figure is search result only.
**What it does not prove.** Results hold for this prompt only. The paper tested older models.

### Repeat sampling
**What.** Each question is asked several times, because the same request can give different answers. It is like weighing something three times on a jumpy scale.
**How.** `schedule` and `run_set` in `harness.py`. The sample number is part of each attempt's key.
**Why this way.** This supports D26. In Miller's worked example, total variance falls by 1/3 at 2 samples and by 1/2 at 4. The same formula gives 4/9 at 3 (our arithmetic, not a figure from the paper). The limit is 2/3 however many samples are taken, because the rest comes from which questions were chosen. He also warns against pooling repeated answers as if independent, which supports clustering by question in D28.
**What else was possible, and why not.** More samples cost more and cannot replace more questions. Temperature 0 is not available.
**Sources.**
- Miller 2024, "Adding Error Bars to Evals", https://arxiv.org/abs/2411.00640, HTML version read by fetch.
**What it does not prove.** The fractions depend on the example's assumption of evenly spread question difficulty. Ours may differ.

### Recording and replay
**What.** A cassette is a saved recording of every request and reply. Tests and reruns play it back and never call the API.
**How.** `LiveClient` writes it, `ReplayClient` reads it, and `read_cassette` rebuilds and checks every request, all in `llm.py`. One test records a small run through the real SDK with a fake transport, replays it, and checks the two record files are identical byte for byte.
**Why this way.** This is the pattern VCR.py made common. Its strictest mode will "Cause an error to be raised for any new requests", and replay here works the same way. The raw JSON body is kept rather than the SDK's object, so fields the SDK does not know survive.
**What else was possible, and why not.** VCR.py itself would be a new dependency and does not know about samples or cost.
**Sources.**
- VCR.py usage, https://vcrpy.readthedocs.io/en/latest/usage.html, page read by fetch.
- Inspect caching, https://inspect.aisi.org.uk/caching.html, page read by fetch. The key includes "Epoch number (for ensuring distinct generations per epoch)".
**What it does not prove.** A replay shows the code is repeatable. It says nothing about what the model would answer today.

### The cost guard
**What.** A hard limit checked before each call, like a prepaid card that puts a hold on the full amount before the real charge arrives.
**How.** `Prices` and `SpendGuard` in `llm.py`. Input tokens come from the free token counting endpoint. If that fails, the request's size in bytes plus 2,000 is used instead.
**Why this way.** The docs call the token count an "estimate" that may differ "by a small amount", so 10% is added. The 10% is our choice. `max_tokens` is a hard limit on output, thinking included.
**What else was possible, and why not.** Checking after each call is too late.
**Sources.**
- Token counting, https://platform.claude.com/docs/en/build-with-claude/token-counting, page read.
- Prompt caching, https://platform.claude.com/docs/en/build-with-claude/prompt-caching, sections read.
- Errors, https://platform.claude.com/docs/en/api/errors, sections read. It does not say whether failed requests are billed. UNVERIFIED either way.
**What it does not prove.** The log is our own count, not Anthropic's bill. Compare it with the Console after the first dev run. That the byte fallback is always an upper bound is UNVERIFIED, because thinking travels in encrypted form.

### The cost projection
**What.** `estimate_cost` in `harness.py` projects the sealed run from dev records.
**How.** For each contestant it multiplies the mean cost per answer by questions times samples. The high figure uses the dearest answer seen. Approval is needed if the high figure is above 5 dollars.
**Why this way.** A small dev set can miss expensive questions, so the approval check uses the high figure.
**What else was possible, and why not.** The plan's assumed token counts, which D26 says a measurement should replace.
**Sources.** None beyond the prices above.
**What it does not prove.** A test question could cost more than any dev question. The caps are the real protection.

## Part 5. Scoring one answer

Quotes marked "page read" were taken through a fetch tool that extracts text from the page. Recheck the wording before publishing. All dates checked: 2026-12-18.

### Grading with code instead of an LLM judge

**What.** Every answer is graded by plain code. An LLM judge is a second AI model asked to mark the first one's work.

**How.** `score_answer(record, question, entry, con)` in `scoring/comparability.py`. A failed or malformed attempt goes to `failed`. Otherwise `check_values` checks the numbers and `bucket` picks one of six remaining buckets from three facts: is it a trap, did the agent flag it, and are the values right (for unflagged traps) or the categories named (for flagged ones).

**Why this way.** Judges have measured biases. In the MT-Bench study, padding an answer with a repeated list fooled Claude-v1 and GPT-3.5 91.3% of the time and GPT-4 8.7%. GPT-4 failed on 14 of 20 math gradings with the default prompt. A later paper found that models score their own text higher than others do. Here the judge would probably be from the same family as the agents. It is like asking a student to mark their sibling's exam.

**What else was possible, and why not.** A judge with a reference answer does better (15% failures in the same math test) but is still not repeatable. Human grading of every answer is slow. Keyword search on the caveat text is easy to game.

**Sources.**
- Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena, https://arxiv.org/html/2306.05685v4, page read. "Only GPT-4 outputs consistent results in more than 60% of cases." "GPT-4 favors itself with a 10% higher win rate; Claude-v1 favors itself with a 25% higher win rate."
- LLM Evaluators Recognize and Favor Their Own Generations, https://arxiv.org/html/2404.13076v1, page read. "One such bias is self-preference, where an LLM evaluator scores its own outputs higher than others'".

**What it does not prove.** The evidence is mixed, and that should be said. The MT-Bench authors say their data is too limited to establish self-enhancement bias, and they report that GPT-4 agrees with humans over 80% of the time (that figure: search result only). Both papers test 2023 models. Code has its own weakness: a right caveat under the wrong category name is marked wrong.

### Recomputing formulas safely

**What.** Agents show their arithmetic, for example `(f1 - f2) / f2 * 100`, and the scorer recomputes it.

**How.** `evaluate(formula, values)` in `scoring/formula.py`. It splits the text into tokens, then applies a recursive descent parser: one small function per level of arithmetic precedence, each calling the next. Length and depth are capped. Division by zero and unknown names give a clear error.

**Why this way.** `eval` runs whatever text it is given, like letting a stranger type on your keyboard because you asked for a sum. This parser can only do arithmetic.

**What else was possible, and why not.** Python's `ast` module avoids running code, but its documentation warns of crashes on large or complex input.

**Sources.**
- Python built-in functions, https://docs.python.org/3/library/functions.html, page read. "This function executes arbitrary code. Calling it with untrusted user-supplied input will lead to security vulnerabilities."
- Python `ast`, https://docs.python.org/3/library/ast.html, page read. "It is possible to crash the Python interpreter with a sufficiently large/complex string due to stack depth limitations in Python's AST compiler."

**What it does not prove.** That the agent chose the right formula. It shows only that the stated number follows from the stated formula.

### Exact arithmetic for money

**What.** Values are compared as exact fractions, not floating point numbers. Floating point is how computers store decimals approximately, like writing 1/3 as 0.333.

**How.** `exact(value)` in `scoring/formula.py` turns 0.1 into 1/10. Filing values are read from `val_text`, the original text.

**Why this way.** Matching raw figures is an equality test, and tolerance edges must not depend on rounding noise. Three times 0.1 minus 0.3 is exactly zero here, and not with floats.

**What else was possible, and why not.** `Decimal` is the usual choice for money, but division still rounds. `Fraction` does not.

**Sources.**
- Python `decimal`, https://docs.python.org/3/library/decimal.html, page read. "For this reason, decimal is preferred in accounting applications which have strict equality invariants."
- Python `fractions`, https://docs.python.org/3/library/fractions.html, page read. "`Fraction(1.1)` does not return `Fraction(11, 10)` as one might expect." This is why floats are converted through their printed form.

**What it does not prove.** JSON numbers arrive as floats, so a figure with more than about 15 significant digits could lose digits before we see it. No figure here should be that long.

### Checking figures against the filings

**What.** Each cited figure must be a number that the cited filing really reported for that quarter.

**How.** `check_fact` in `scoring/value.py` finds the quarter in `clean_quarterly`, by calendar label (CY) or the company's own fiscal label (FY), then looks for the value and accession number together in `raw_facts`. An accession number is the SEC's ID for one filing, like a receipt number. `check_derived` applies the tolerances. `check_values` returns every error as text.

**Why this way.** Copied figures have no reason to differ, so they must match exactly. Computed figures get a small tolerance, because agents round them.

**What else was possible, and why not.** Finance benchmarks differ. FinQA's script rounds its computed result to five decimals and tests plain equality. Another 2026 paper accepts answers equal after rounding to the stated precision. FinMMDocR uses a 0.2% tolerance. None of these matches ours exactly. Ours were fixed in D23, and are looser than FinMMDocR for amounts (0.5%).

**Sources.**
- FinQA evaluation script, https://raw.githubusercontent.com/czyssrs/FinQA/main/code/evaluate/evaluate.py, page read. `this_res = round(this_res, 5)`, then `if exe_res == gold_res`.
- FinMMDocR, https://arxiv.org/html/2512.24903v1, page read. "assess accuracy under a tolerance of 0.2%."
- arXiv 2604.21495 (equality after rounding to the stated precision), search result only.

**What it does not prove.** That the agent picked the right figures for the question, or that its written conclusion follows. Only figures and arithmetic are checked. The database has not been built from real data yet, so this ran on invented figures only.

### The materiality rule, tiers and reruns

**What.** Materiality means big enough to matter to a reader. One dollar missing from a till does not matter, and a tenth of the day's takings does. The rule decides which differences make a comparison a trap.

**How.** `scoring/materiality.py`: `label` (the rule), `tier` (how clear-cut the label is), `relabel` (the rule at 5% or 20%) and `rederive` (recomputes size, label and tier from the figures in the key).

**Why this way.** A written rule can be repeated by someone else. Size is not the only test: a change of direction counts at any size, in line with SAB 99.

**What else was possible, and why not.** A 5% line is closer to audit practice. It is run as a sensitivity check.

**Sources.**
- SEC Staff Accounting Bulletin 99, https://www.sec.gov/interps/account/sab99.htm, page read. "exclusive reliance on this or any percentage or numerical threshold has no basis in the accounting literature or the law." Its qualitative list includes a misstatement that "changes a loss into income or vice versa."
- 17 CFR 210.5-03 (Regulation S-X), https://www.law.cornell.edu/cfr/text/17/210.5-03, page read. "each class which is not more than 10 percent of the sum of the items may be combined with another class."
- ASC 280 segment reporting 10% tests, Deloitte roadmap, https://dart.deloitte.com/USDART/home/codification/presentation/asc280-10/roadmap-segment-reporting/chapter-3-reportable-segments/3-3-step-2-perform-quantitative, search result only (the page did not load its text).
- AASB Practice Statement 2, paragraph 41, https://standards.aasb.gov.au/node/259, page read. "It would not be appropriate for the entity to rely on purely numerical guidelines".

**What it does not prove.** No source was found that sets 10% for comparing a metric across companies. The 10% precedents are about separate disclosure. SAB 99 is about errors in one company's statements, not differences between two. UNVERIFIED: the withdrawn Australian standard AASB 1031 (2004) may have presumed 10% material and 5% not material, which would match D12 and D42 closely. Four searches did not confirm it and the text would not load. Do not cite it unless someone opens the document.

### Loading the answer key

**What.** The key is refused unless every label rests on filing evidence.

**How.** `load_answer_key(source, questions=None)` in `scoring/key.py` takes a path or the bytes released from the vault. It rejects missing evidence, any mention of `companies.yaml` or `holdout.yaml` as evidence, unknown categories, and a tier that disagrees with the rule. With `questions` it also requires ids to match exactly. `rederive` is separate, so the owner gets a full list of arithmetic and label mismatches and not just the first failure.

**Why this way.** It enforces D34: a stranger with the filings and the rule should reach the same label.

**What else was possible, and why not.** A review by eye, which would miss things in 34 entries.

**Sources.** Internal decisions D34, D38 and D42.

**What it does not prove.** That a quote is real or read correctly. The loader checks that a quote exists, not that it appears in the filing.

### Testing that every answer gets exactly one bucket

**What.** All combinations are tried: 7 synthetic key entries, flagged or not, values right or wrong, and all 32 sets of categories. That is 896 answers.

**How.** `tests/test_score_answer.py` writes the bucket definitions out a second time, as separate conditions, checks that exactly one holds, and checks that the scorer agrees.

**Why this way.** The space is small enough to try everything, which is stronger than random sampling.

**What else was possible, and why not.** A property-testing library such as Hypothesis would add a dependency for no gain here.

**Sources.** None needed. On padding categories, "Comparing published multi-label classifier performance measures to the ones obtained by a simple multi-label baseline classifier", https://arxiv.org/pdf/1503.06952, says, in paraphrase, that judging by recall rewards predicting as many labels as possible (search result only; the PDF text could not be extracted).

**What it does not prove.** That the definitions are the right ones. It shows only that they do not overlap or leave gaps.

## Part 6. Labels, split and sealing

All sources were checked on 2026-12-18. "Page read" means the page was fetched and read through a tool that summarizes it, so quotes are short excerpts returned by that tool.

### Splitting questions into dev and test

**What.** 34 questions become about 8 dev questions (for debugging) and 26 test questions (scored once).
**How.** `footnote/scoring/split.py`: `check_pair` matches ids, `strata` groups questions, `make_split` draws, `split_files` writes the files and `eval/split_record.json`.
**Why this way.** A stratified split draws separately from each group, so every group is in both sets. It is like dealing each suit of a deck separately, so both hands get hearts. scikit-learn's guide says that without it a set can miss a rare class. Each trap is filed under its rarest category, an idea taken from iterative stratification, which handles the rarest label first. The same comparison cannot be in both sets, because the leakage literature lists shared rows as a form of leakage.
**What else was possible, and why not.** A plain random draw can lose a category. Hand-picking is open to bias.
**Sources.**
- scikit-learn, Cross-validation guide, https://scikit-learn.org/stable/modules/cross_validation.html, page read: "relative class frequencies are approximately preserved in each fold". The same page warns that stratification "hides some of the variability".
- Sechidis, Tsoumakas and Vlahavas (2011), On the Stratification of Multi-Label Data, https://link.springer.com/doi/10.1007/978-3-642-23808-6_10, search result only.
- Kapoor and Narayanan (2023), Leakage and the reproducibility crisis, https://pmc.ncbi.nlm.nih.gov/articles/PMC10499856, page read in part: "the same data could exist in the training set and the test set".
**What it does not prove.** That 26 questions are enough (L3), or that dev and test are equally hard.

### Measuring agreement between the two labelers

**What.** How often the owner and the blind labeler gave the same label.
**How.** `footnote/scoring/agreement.py`: `snapshot_owner_labels`, `flag_agreement`, `compare_labels`, `write_report`.
**Why this way.** Cohen's kappa is agreement beyond what guessing would give. Two people who both say "sunny" every day in a desert agree a lot without showing any skill. In the kappa paradox, two labelers agree almost always and still get a low kappa because one answer is very common. One test shows it: 30 of 34 agreements gives a kappa above 0.75 when answers are balanced, and below 0 when they are lopsided. So kappa is reported with the prevalence index (how lopsided the answers are), the bias index (how differently the two labelers lean) and agreement on each answer.
**What else was possible, and why not.** Kappa alone misleads. If both labelers give one same answer throughout, kappa is 0 divided by 0, so it is reported as undefined. scikit-learn also treats that case as undefined.
**Sources.**
- PMC4236536, on Feinstein and Cicchetti (1990) and Byrt et al., https://pmc.ncbi.nlm.nih.gov/articles/PMC4236536, page read: "one gets lower kappa values despite high observed agreement"; "when reporting kappa, one should also report bias and prevalence indices". The 1990 papers were not read.
- PMC7222679, https://pmc.ncbi.nlm.nih.gov/articles/PMC7222679, page read: prevalence "has the effect of lowering the kappa".
- scikit-learn, cohen_kappa_score, https://scikit-learn.org/stable/modules/generated/sklearn.metrics.cohen_kappa_score.html, page read: the default undefined value is `np.nan`.
**What it does not prove.** That the labels are right. Two labelers can share a mistake.

### Using an open-weight model as second labeler

**What.** A model that anyone can download labels every question without seeing the owner's labels.
**How.** `footnote/labeler/prompt.py` builds the input. `footnote/labeler/runner.py` runs it. Tests check that the package cannot import the scorer or table, that files from `comparability/` and `eval/` are refused as notes, and that a run opens no sealed file except its own output.
**Why this way.** The evidence is against trusting an LLM labeler on its own. One large study found wrong conclusions in about 31% of hypotheses when strong models did the labeling. So the model never sets a label. It only points at labels to read again (D38).
**What else was possible, and why not.** The alternative annotator test can justify replacing people with a model, but it needs at least three human labelers on a sample. This project has one, so it cannot claim the model replaces a person.
**Sources.**
- Large Language Model Hacking, https://arxiv.org/abs/2509.08825, page read: "We find incorrect conclusions in approximately 31% of hypotheses for state-of-the-art LLMs"; "human annotations provide crucial protection against false positives".
- Calderon, Reichart and Dror (ACL 2025), https://aclanthology.org/2025.acl-long.782, abstract read: there is "no standard or rigorous procedure to determine whether LLMs can replace human annotators". The three-person minimum is search result only.
**What it does not prove.** The study covers social science tasks, not filings. This evidence supports keeping D38's role narrow, and supports D43's view that an expert is the strongest check.

### Choosing the labeler model

**What.** A shortlist for this computer. Nothing was downloaded.
**How.** Model cards and file lists were read. The computer has an Intel i7-8650U (4 cores, 8 threads) and 32 GB of memory, with about 16 GB free when checked. The graphics card is too small for these models.

| Model | License | Context | Q4_K_M file | Published by | Note |
|---|---|---|---|---|---|
| **Ministral 3 8B Instruct 2512** (recommended) | Apache 2.0 | 256k | 5.2 GB | Mistral | Card advises "a temperature below 0.1" |
| Granite 4.1 8B (fallback) | Apache 2.0 | 131,072 | 5.35 GB | IBM | Released 2026-04-29; no long-document scores on the card |
| Qwen3.5 9B | Apache 2.0 | 262,144 | 5.68 GB | Unsloth, a third party | LongBench v2 55.2, AA-LCR 63.0 on its card |

Quantized means the weights are stored with fewer digits, like rounding prices to the nearest dollar. The file is smaller and some accuracy is lost.
**Speed (a guess, not measured).** A laptop with a close relative of this processor (i7-8550U) read 13 to 16 tokens per second and wrote about 6, with an older 7B model. At a guessed 10 to 14 read and 4 to 5 written, a question with 12,000 tokens of notes takes about 15 to 25 minutes, so 34 questions take roughly 8 to 14 hours. At 40,000 tokens it is about an hour or more each, so well over a day. Time one question first.
**Why this way.** Ministral 3 matches greedy decoding and its weights come from its maker. Its report names Mistral models as teachers, though it does not say whether outputs from other companies' models were in the data.
**What else was possible, and why not.** Qwen3.5 9B is the only one of the three with long-document scores on its card. Against it: the Qwen3 card says "DO NOT use greedy decoding" (an older model; the Qwen3.5 35B card does not address it). TechCrunch reports Anthropic's September 2026 claim that 151 million Claude exchanges from May to July 2026 were used "to produce training material for Alibaba's Qwen family of models". Qwen3.5 came out in February 2026, before that campaign, so this is not evidence about Qwen3.5 itself. It still weakens "a different family". Qwen3.5 35B A3B should be faster for its size, but at Q4 it is probably over 20 GB (a guess), too much for the free memory.
**Sources.** All page read:
- https://huggingface.co/mistralai/Ministral-3-8B-Instruct-2512-GGUF and its file list; report https://arxiv.org/html/2601.08584v1
- https://huggingface.co/ibm-granite/granite-4.1-8b and https://huggingface.co/ibm-granite/granite-4.1-8b-GGUF/tree/main
- https://huggingface.co/Qwen/Qwen3.5-9B ; https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/tree/main ; https://huggingface.co/Qwen/Qwen3-8B ; https://huggingface.co/Qwen/Qwen3.5-35B-A3B
- https://huggingface.co/allenai/Olmo-3-7B-Instruct
- https://techcrunch.com/2026/09/10/anthropic-details-distillation-campaigns-from-alibaba-moonshot-ai-and-deepseek/ (Anthropic's own report was not read)
- Laptop speeds: https://www.mgroeber.de/benchmarking-llamacpp-on-legacy-hardware-2.html
**What it does not prove.** That any of them can read an accounting note well. No such figures were found.

### Whether greedy decoding repeats exactly

**What.** D38 says greedy decoding means "a rerun gives the same labels".
**How.** `runner.py` sends temperature 0 and top_k 1, turns off prompt caching, requires a single slot, and records the build, weights checksum and processor. `rerun_differences` compares two runs.
**Why this way.** Greedy decoding always takes the most likely next word. But computer decimals are rounded, so adding the same numbers in another order can change the last digit. If two words are nearly tied, that can swap them, and the rest of the text follows. **On one computer, with the same build and settings, repetition is likely. Across computers it is not guaranteed.**
**What else was possible, and why not.** Turning caching back on would save hours on shared notes, but the server's own documentation warns about it.
**Sources.**
- llama.cpp server README, https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/README.md, page read: "the logits are **not** guaranteed to be bit-for-bit identical for different batch sizes"; caching "can cause nondeterministic results".
- Yuan et al. (2025), https://arxiv.org/abs/2506.09501, abstract read: "minor rounding differences in early tokens can cascade into divergent chains of thought". Mostly about GPUs.
- Thinking Machines, https://www.thinkingmachines.ai/blog/defeating-nondeterminism-in-llm-inference/, page read: models "served from CPUs or TPUs will also have this source of nondeterminism".
- llama.cpp issue 22956, https://github.com/ggml-org/llama.cpp/issues/22956, page read: text prompts repeated with one thread; image prompts did not. No maintainer replied.
**What it does not prove.** No source was found that compares llama.cpp output across processor types. That is UNVERIFIED either way. It is also unverified that the server writes JSON fields in the order given; check this on the first real response.

### Fixing the plan before the run

**What.** The lock, the vault and the single guarded run.
**How.** `footnote/sealing.py`: `seal`, `preflight`, `run_sealed`, `release_key`. `preflight` returns every reason at once.
**Why this way.** Pre-registration means writing down the analysis before seeing results, like calling your shot in pool. A SHA-256 hash is a fingerprint of a file: publishing it shows later that the file did not change, without showing the file. A bare hash hides content only if the content is hard to guess, because anyone can hash every guess. The sealed files hold long free text, so guessing them is not practical. A file holding only a category name would be easy to guess.
**What else was possible, and why not.** Adding a secret random value before hashing would hide even short content, but the value must then be kept safe, and these files do not need it.
**Sources.**
- Nosek et al. (2018), The preregistration revolution, https://pmc.ncbi.nlm.nih.gov/articles/PMC5856500, page read: "Preregistration of an analysis plan is committing to analytic steps without advance knowledge of the research outcomes."
- MIT 6.5610 recitation 6 (2023), https://65610.csail.mit.edu/2023/rec/rec6.pdf, read: "a commitment scheme must be randomized", otherwise an adversary "could just iterate over every possible message".
- git-commit documentation, https://git-scm.com/docs/git-commit, page read: `--date` will "Override the author date used in the commit."
- Cleanroom 0.2.0 source (lock, vault, guard, provenance), read in full.
**What it does not prove.** That nobody looked at the answers. The vault keeps a record; it does not lock the disk. **The held-out category can also be worked out in public:** `companies.yaml` is committed without it, and the dev key never uses it. The sealed file hides its contents, not its name. That does not break H3, but the docs should not say the category is secret.

### Keeping sealed files out of git and training data

**What.** A check that no sealed file is in git, and the canary convention for later publishing.
**How.** `sealed_files_in_git` looks in the current files, in all history, for missing ignore rules, and for copies under other names.
**Why this way.** Deleting a file from git leaves it in the history, so a check of current files is not enough. A canary string is a unique marker, like dye in a water pipe: if it turns up somewhere, you know where the water went.
**What else was possible, and why not.** Never publishing would stop others from checking the result.
**Sources.**
- BIG-bench README, https://raw.githubusercontent.com/google/BIG-bench/main/README.md, page read: canary comments "are to prevent BIG-bench tasks from leaking into web-scraped training data."
- Alignment Research Center, https://alignment.org/canary, page read: "allows us to detect whether such documents have been included in training corpora."
- BIG-Bench Canary Contamination in GPT-4, https://lesswrong.com/posts/kSmHMoaLKGcGgyWzs/big-bench-canary-contamination-in-gpt-4, search result only: reports that the GPT-4 base model could repeat the string.
**What it does not prove.** A canary is a request. It does not stop training, and not finding it in a model's output does not show the files were left out.

## Part 7. Statistics and reporting

All checks dated 2026-12-18. Nothing here uses a real result.

### Rates and raw counts
**What.** For each contestant and group of questions: RNWC, unflagged, caught, wrong reason, false alarm, values correct, compliance and failed, each with its count.
**How.** `scoring/metrics.py`: `Board.build` checks that every contestant answered every question the same number of times and that each stored bucket matches its own fields. `rate` and `difference` do the counting in whole numbers.
**Why this way.** A missing answer must stop the report, not shrink a denominator. Samples of one question are averaged first because they are not independent: asking one person the same question three times is not asking three people.
**What else was possible, and why not.** Pooling all 57 answers as if independent: makes the data look three times larger than it is.
**Sources.** Miller, "Adding Error Bars to Evals", https://arxiv.org/html/2411.00640v1 (page read): "compute the standard error across question-level mean scores".
**What it does not prove.** A rate on 15 questions describes those questions first.

### Cluster bootstrap interval
**What.** A bootstrap redraws the questions at random, with repeats, 10,000 times and looks at how much the rate moves. Like reshuffling a deck to see how lucky one hand was. A cluster bootstrap redraws whole questions with all their samples together.
**How.** `resample_rows` gets the draws from `cleanroom.bootstrap.cluster_bootstrap_indices`. Every metric and both agents use the same draws, so a difference is paired: each agent is compared with the other on the same redrawn questions. A test shows the interval equals Cleanroom's `paired_bootstrap`. Its p-value is never read.
**Why this way.** Whole questions are the independent unit. Pairing removes question difficulty from the comparison. Hesterberg calls 10,000 resamples "good for routine use".
**What else was possible, and why not.** Resampling answers (treats correlated samples as separate). Bootstrap-t (better in theory, unstable with all-or-nothing outcomes at this size; this is our judgment, not a sourced claim).
**Sources.** Hesterberg, "What Teachers Should Know About the Bootstrap", https://pmc.ncbi.nlm.nih.gov/articles/PMC4784504 (page read): percentile intervals "tend to be too narrow and under-cover in small samples". arXiv version, https://ar5iv.labs.arxiv.org/html/1411.5279 (first part read): "Bootstrapping does not overcome the weakness of small samples as a basis for inference." Bowyer, Aitchison and Ivanova, "Don't Use the CLT in LLM Evals With Fewer Than a Few Hundred Datapoints", https://arxiv.org/html/2503.01747v3 (first part read): "both CLT-based and bootstrap CIs show poor calibration". Field and Welsh 2007, "Bootstrapping clustered data", JRSS B 69, 369 to 390 (search result only). Cameron, Gelbach and Miller 2008, https://www.nber.org/papers/t0344 (search result only, page refused): tests can over-reject with few (five to thirty) clusters.
**What it does not prove.** It cannot add information the questions do not hold. This evidence goes against D28's choice of the bootstrap as primary for single rates.

### Wilson cross-check
**What.** A standard interval for a share, such as 7 of 15, that stays sensible near 0% and 100%.
**How.** `rate` counts the questions where more than half the samples show the outcome and passes that to `cleanroom.stats.wilson_interval`.
**Why this way.** Brown, Cai and DasGupta recommend it for small samples. It does not collapse to a point when every answer is the same.
**What else was possible, and why not.** The plain "share plus or minus" interval (Wald): its coverage is erratic. Clopper-Pearson: wider than needed.
**Sources.** Brown, Cai and DasGupta 2001, "Interval Estimation for a Binomial Proportion", Statistical Science 16(2), 101 to 133. The PDF did not open; the abstract was read at https://asaip.psu.edu/?p=677: "we recommend the Wilson interval or the equal-tailed Jeffreys prior interval for small n". The figure of n of 40 or less is from a search result only. Bowyer et al. (as above): "We would, therefore, recommend using WS or Bayesian intervals in practice" and Clopper-Pearson is "overly conservative (too wide) in practice".
**What it does not prove.** It measures how often the majority answer goes wrong, not the average rate.

### H1, H2 and H3 rules
**What.** The pre-set pass rules. Pre-registration means writing the rule down before seeing the data, like calling the pocket before taking the shot.
**How.** `scoring/hypotheses.py`: pure functions on whole-number counts; `judge_h1`, `judge_h2`, `judge_h3` read a `Board`. `h2_checks` adds the two descriptive checks.
**Why this way.** The rules sit in locked source code, so they cannot move after the run.
**What else was possible, and why not.** Deciding after seeing the numbers what counts as "a large share".
**Sources.** Nosek et al. 2018, "The preregistration revolution", PNAS 115(11), 2600 to 2606, https://pmc.ncbi.nlm.nih.gov/articles/PMC5856500 (page read): "Mistaking generation of postdictions with testing of predictions reduces the credibility of research findings."
**What it does not prove.** A pre-registered rule can still be a weak rule. See the simulation below.

### No p-values and no McNemar test
**What.** A p-value says how surprising the data would be if nothing were going on. McNemar's test gives one for paired yes or no outcomes, using only the questions where the two agents differ.
**How.** No p-value is computed for the report, and the result types have no field for one.
**Why this way.** The claim is about size, and the American Statistical Association states that a p-value "does not measure the size of an effect or the importance of a result". McNemar also treats pairs as independent, while we have three linked samples per question, and only a handful of 15 questions would differ.
**What else was possible, and why not.** McNemar on majority outcomes: possible, but it has few differing pairs to work with and invites a "significant or not" reading. McNemar versions adjusted for clusters exist; they need more questions than this.
**Sources.** Wasserstein and Lazar 2016, The American Statistician 70(2), 129 to 133, https://www.stat.berkeley.edu/%7Ealdous/Real_World/ASA_statement.pdf (relevant principles read). Fagerland, Lydersen and Laake 2013, https://pmc.ncbi.nlm.nih.gov/articles/PMC3716987/ (page read): the exact test's "conservatism leads to poor power". Cluster-adjusted versions: https://cran.r-project.org/web/packages/clust.bin.pair/readme/README.html (search result only).
**What it does not prove.** Avoiding p-values does not avoid luck. A pass or fail rule has its own false pass rate, which is why it is simulated.

### Label fragility
**What.** The smallest number of wrong labels that would overturn a conclusion. Like asking how many table legs can go before it falls.
**How.** `scoring/fragility.py`: `alternative_labels` lists every one-step change, `conclusions` gives each question's share of the totals, `fragility` keeps every distinct total reachable with 1, 2, up to 6 changes. `expert_review_due` runs it on tier C labels only (D43).
**Why this way.** Two sets of changes with the same totals give the same verdict, so one is enough. This is exact, not a shortcut that guesses.
**What else was possible, and why not.** See the decision entry.
**Sources.** The citation D41 and PLAN mark as unverified is now verified. Walsh et al. 2014, "The statistical significance of randomized controlled trial results is frequently fragile: a case for a Fragility Index", Journal of Clinical Epidemiology 67, 622 to 628, https://doi.org/10.1016/j.jclinepi.2013.10.019 (full text read from the Queen's University Belfast copy): "The median Fragility Index was 8 (range: 0-109); 25% had a Fragility Index of 3 or less."
**What it does not prove.** Ours is inspired by that index, not the same thing. Walsh changes patients' outcomes in one group, in one direction, until a p-value passes 0.05. We change labels, in any direction, until a pre-set rule flips. Their median of 8 is not a benchmark for ours.

### The report
**What.** `scoring/report.py` renders Markdown in the D33 order.
**How.** `build_report` then `write_report`. Each section has counts, the in-table and held-out split where it applies, the label changes to flip, and the tier A and B view. The first screen names any conclusion where the two views disagree (D42).
**Why this way.** A fixed order in code means nobody can lead with the best number.
**What else was possible, and why not.** Writing the findings by hand from tables: easy to reorder or drop.
**Sources.** D33, D41, D42 and rules 4, 14, 15 and 22. No outside source.
**What it does not prove.** A fixed order makes the report honest about sequence. It does not make a small sample large.

### Simulation: how good are the rules themselves?
**What.** An operating characteristic is how often a rule says yes when the truth is set to a known value. Like testing a smoke alarm with and without smoke.
**How.** `scripts/operating_characteristics.py`, a few minutes to run, fixed seed. It calls the same rule functions as the report. `rho` is how alike two samples of the same question are: 0.8 means an agent nearly always repeats itself.
**Why this way.** The rules use point estimates with small margins, so their error rates cannot be read off a formula.
**What else was possible, and why not.** Trusting the margins as they are. The numbers below show why not.
**Reading it.**
- H1: if the true rate is 30%, H1 passes 45% of the time. At a true 20% it passes 5 to 11%, at 25% it passes 20 to 26%, at 40% it passes 82 to 89%. A pass rules out very low rates, but not 25%.
- H2, identical agents: passes 3 to 23% of the time with three samples, 30 to 32% with one.
- H2, real effects: 50% missed down to 10% passes 88 to 99%; down to 30% passes 80 to 94%; down to 40% passes 55 to 69%.
- Condition 3 works: an agent whose false alarms rise from 15% to 60% passes 1 to 5% of the time.
- Condition 3 is also noisy: a rise from 15% to 30%, about one control, makes H2 fail 40 to 48% of the time even when the real gain is large.
- If only figures get worse (90% to 80% right), H2 passes 9 to 12% of the time with no better flagging.
- H3: with identical agents, footnote catches more 23 to 41% of the time. It is a hint only.
- Widths: with 15 questions a 95% interval spans about 19 to 44 points (bootstrap) or 27 to 43 (Wilson).
**Sources.** Own simulation.
**What it does not prove.** Every input is an assumption. Dev runs can show how repeatable answers are, but must not be used to tune the margin.

Full output:

Simulated, not real results. 20000 simulations per cell (at most 0.7 points of simulation error), 2000 for intervals (2.2 points). Seed 20261218. H1 threshold 30%. Unless stated, figures are right 90% of the time and controls are flagged 15% of the time.

##### H1: chance the rule passes (19 traps, 3 samples)

| True RNWC rate | rho 0.2 | rho 0.5 | rho 0.8 |
|---|---|---|---|
| 10% | 0% | 0% | 0% |
| 20% | 5% | 9% | 11% |
| 25% | 20% | 23% | 26% |
| 30% | 45% | 45% | 45% |
| 35% | 71% | 68% | 65% |
| 40% | 89% | 84% | 82% |
| 50% | 99% | 98% | 96% |
| 60% | 100% | 100% | 100% |

##### H2 when the two agents are truly identical

| Scenario (baseline to footnote) | rho | Cond. 1 | Cond. 2 | Cond. 3 | H2 passes | H2 passes and unflagged also fell |
|---|---|---|---|---|---|---|
| both miss 10% of traps | 0.2 | 15% | 92% | 96% | 13% | 11% |
| both miss 10% of traps | 0.5 | 9% | 96% | 98% | 8% | 7% |
| both miss 10% of traps | 0.8 | 3% | 99% | 100% | 3% | 2% |
| both miss 30% of traps | 0.2 | 26% | 92% | 95% | 21% | 18% |
| both miss 30% of traps | 0.5 | 20% | 96% | 98% | 19% | 15% |
| both miss 30% of traps | 0.8 | 9% | 99% | 100% | 9% | 7% |
| both miss 50% of traps | 0.2 | 28% | 92% | 96% | 23% | 18% |
| both miss 50% of traps | 0.5 | 23% | 96% | 98% | 21% | 16% |
| both miss 50% of traps | 0.8 | 12% | 99% | 100% | 11% | 8% |
| both miss 70% of traps | 0.2 | 27% | 92% | 96% | 21% | 17% |
| both miss 70% of traps | 0.5 | 22% | 96% | 98% | 19% | 14% |
| both miss 70% of traps | 0.8 | 11% | 99% | 100% | 10% | 6% |

##### The same null with both agents missing 50%, under other assumptions

| Scenario (baseline to footnote) | rho | Cond. 1 | Cond. 2 | Cond. 3 | H2 passes | H2 passes and unflagged also fell |
|---|---|---|---|---|---|---|
| one sample per question | 0.2 | 42% | 86% | 91% | 30% | 27% |
| one sample per question | 0.5 | 39% | 91% | 95% | 32% | 29% |
| one sample per question | 0.8 | 33% | 98% | 99% | 31% | 26% |
| same rates, unrelated hard questions | 0.2 | 33% | 86% | 90% | 23% | 20% |
| same rates, unrelated hard questions | 0.5 | 36% | 82% | 86% | 22% | 20% |
| same rates, unrelated hard questions | 0.8 | 37% | 78% | 84% | 22% | 20% |

##### H2 when the agents differ

| Scenario (baseline to footnote) | rho | Cond. 1 | Cond. 2 | Cond. 3 | H2 passes | H2 passes and unflagged also fell |
|---|---|---|---|---|---|---|
| misses 50% to 40% | 0.2 | 64% | 92% | 95% | 55% | 52% |
| misses 50% to 40% | 0.5 | 67% | 96% | 98% | 62% | 59% |
| misses 50% to 40% | 0.8 | 70% | 99% | 100% | 69% | 67% |
| misses 50% to 30% | 0.2 | 92% | 92% | 96% | 80% | 79% |
| misses 50% to 30% | 0.5 | 95% | 96% | 98% | 89% | 89% |
| misses 50% to 30% | 0.8 | 95% | 99% | 100% | 94% | 94% |
| misses 50% to 10% | 0.2 | 100% | 92% | 96% | 88% | 88% |
| misses 50% to 10% | 0.5 | 100% | 96% | 98% | 94% | 94% |
| misses 50% to 10% | 0.8 | 100% | 99% | 100% | 99% | 99% |
| misses 50% to 10%, false alarms 15% to 30% | 0.2 | 100% | 92% | 56% | 52% | 52% |
| misses 50% to 10%, false alarms 15% to 30% | 0.5 | 100% | 96% | 59% | 57% | 57% |
| misses 50% to 10%, false alarms 15% to 30% | 0.8 | 100% | 99% | 61% | 60% | 60% |
| misses 50% to 10%, false alarms 15% to 60% | 0.2 | 100% | 92% | 1% | 1% | 1% |
| misses 50% to 10%, false alarms 15% to 60% | 0.5 | 100% | 96% | 2% | 2% | 2% |
| misses 50% to 10%, false alarms 15% to 60% | 0.8 | 100% | 99% | 5% | 5% | 5% |
| only values get worse, 90% to 80% | 0.2 | 48% | 38% | 95% | 12% | 9% |
| only values get worse, 90% to 80% | 0.5 | 47% | 38% | 98% | 12% | 8% |
| only values get worse, 90% to 80% | 0.8 | 44% | 41% | 100% | 9% | 4% |
| only values get worse, 90% to 60% | 0.2 | 84% | 0% | 95% | 0% | 0% |
| only values get worse, 90% to 60% | 0.5 | 86% | 0% | 98% | 0% | 0% |
| only values get worse, 90% to 60% | 0.8 | 86% | 1% | 100% | 0% | 0% |
| misses 50% to 60% (footnote is worse) | 0.2 | 6% | 92% | 96% | 4% | 3% |
| misses 50% to 60% (footnote is worse) | 0.5 | 3% | 96% | 98% | 2% | 1% |
| misses 50% to 60% (footnote is worse) | 0.8 | 0% | 99% | 100% | 0% | 0% |

##### H2 pass rate if condition 1 asked for a larger drop, in questions

| Scenario | rho | 1 (current rule) | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| identical, both miss 50% | 0.2 | 23% | 8% | 2% | 0% | 0% |
| identical, both miss 50% | 0.5 | 20% | 4% | 1% | 0% | 0% |
| identical, both miss 50% | 0.8 | 11% | 1% | 0% | 0% | 0% |
| misses 50% to 30% | 0.2 | 80% | 64% | 39% | 17% | 5% |
| misses 50% to 30% | 0.5 | 89% | 72% | 41% | 16% | 3% |
| misses 50% to 30% | 0.8 | 94% | 74% | 42% | 17% | 5% |
| misses 50% to 10% | 0.2 | 88% | 88% | 86% | 78% | 58% |
| misses 50% to 10% | 0.5 | 94% | 94% | 91% | 82% | 61% |
| misses 50% to 10% | 0.8 | 99% | 98% | 93% | 81% | 61% |

##### H3: chance footnote catches more (4 questions)

| Scenario (baseline to footnote) | rho 0.2 | rho 0.5 | rho 0.8 |
|---|---|---|---|
| identical, both catch 30% | 40% | 36% | 23% |
| identical, both catch 50% | 41% | 37% | 24% |
| catches 30% to 50% | 82% | 86% | 80% |
| catches 30% to 80% | 100% | 100% | 98% |

##### Intervals: average width, and how often a 95% interval contains the true rate

| Questions | True rate | rho | Bootstrap width | Bootstrap covers | Bootstrap has zero width | Wilson width | Wilson covers |
|---|---|---|---|---|---|---|---|
| 4 | 10% | 0.2 | 24 points | 64% | 35% | 53 points | 98% |
| 4 | 10% | 0.8 | 26 points | 42% | 58% | 55 points | 95% |
| 4 | 40% | 0.2 | 52 points | 77% | 2% | 64 points | 98% |
| 4 | 40% | 0.8 | 69 points | 84% | 8% | 65 points | 98% |
| 7 | 10% | 0.2 | 21 points | 82% | 17% | 40 points | 99% |
| 7 | 10% | 0.8 | 24 points | 59% | 40% | 43 points | 98% |
| 7 | 40% | 0.2 | 44 points | 89% | 0% | 55 points | 96% |
| 7 | 40% | 0.8 | 58 points | 89% | 1% | 56 points | 95% |
| 15 | 10% | 0.2 | 19 points | 90% | 2% | 27 points | 99% |
| 15 | 10% | 0.8 | 23 points | 81% | 12% | 30 points | 95% |
| 15 | 40% | 0.2 | 32 points | 94% | 0% | 43 points | 94% |
| 15 | 40% | 0.8 | 44 points | 95% | 0% | 43 points | 94% |
| 19 | 10% | 0.2 | 17 points | 88% | 1% | 24 points | 100% |
| 19 | 10% | 0.8 | 21 points | 85% | 8% | 27 points | 97% |
| 19 | 40% | 0.2 | 29 points | 94% | 0% | 39 points | 95% |
| 19 | 40% | 0.8 | 39 points | 93% | 0% | 39 points | 94% |

## Part 8. Evidence for and against each design decision

How each source was read: **[full]** the paper was opened and the passages read. **[abs]** abstract only. **[page]** the web page was opened. **[search]** search result only.

### Has someone already done this?

No paper was found that asks an LLM agent to compare two companies and scores whether it notices the comparison is invalid. This rests on more than 10 web searches, 15 arXiv abstract searches and a read of the closest papers. It is "not found", not "does not exist". Some arXiv searches were noisy, and the closest paper below uses the word "comparability" in its abstract but did not appear in them.

Three papers come closer than NumTrace does. The README now names FinVerify and FinInteract.

| Work | What it already does | What it leaves open |
|---|---|---|
| **FinVerify**, Guan et al., arXiv 2611.20423, 16 Nov 2026 [full] | Makes "Comparability" one of five error categories for financial agents: "operands that differ in period, entity, unit, scale, or basis". Its check compares "each operand's reporting period, unit, scale, entity or segment, and accounting basis". Its opening example is an agent comparing "Walmart's fiscal-2025 figure with Tesla's fiscal-2024 figure". | It checks answers after the fact. It does not test whether an agent flags the problem unprompted. It has no controls, no materiality rule and no cited company table. It says the contribution of each protocol "remains unclear". |
| **FinInteract**, arXiv 2609.24002, Sep 2026 [full] | Tests whether agents ask when a question has several readings. One category, "recognition policy", includes "gross vs. net revenue". Models named that category 0% of the time. | The ambiguity is inside one company, not between two. The category has 9 questions, mostly about revenue timing rather than gross against net. The authors call it exploratory. |
| **Finance Agent v2.1**, Vals AI, updated 17 Dec 2026 [page] | Has a "Comparables" category: "normalizing enterprise value across peers by adjusting for off-balance-sheet items buried in footnotes". | Graded for correctness by an LLM jury. The page describes no measure of unflagged invalid comparisons. |

Also close: RealFin (arXiv 2602.07096) [abs] removes a needed premise from finance questions and finds that general models "tend to over-commit and guess". A McKinsey article reportedly lists comparability across companies as a checklist item [search; the page did not load twice].

**What to say now.** The safe claim: "Comparability is a known error type. We found no published test of how often an agent makes an invalid cross-company comparison without flagging it, with controls and a pre-set materiality rule." Do not claim to be first to raise comparability for financial agents.

**A number that cuts against the premise.** FinVerify labelled 190 wrong agent answers with one main cause each. Comparability was 8 of 190 (4.2%). Source errors were 145 (76.3%). So comparability may be a small share of *known* errors. Two things limit that reading: the dataset was not built to contain comparability traps, and an answer marked correct would never be counted. Neither limit proves the true rate is high.

### Verdict per decision

| Decision | Verdict | Strongest support | Strongest opposition | What to say about it |
|---|---|---|---|---|
| Premise: "Why it matters" | Partly supported | FinInteract: models never named recognition policy [full]. PCBench, arXiv 2505.23715: "Most models rely heavily on explicit prompts to detect errors" [abs] | FinVerify: comparability is 4.2% of labelled errors [full] | The gap is real and the size is unknown. That is the reason to measure it |
| D1 scope | Partly supported | FinInteract is a published test with 173 items, so small hand-checked sets exist [full] | Card et al. 2020, arXiv 2010.06595: underpowered tests "increase the chances of exaggerated findings" [abs] | 34 questions is a case study, not a benchmark |
| D2 SEC company-facts | Supported | SEC API page: only non-custom tags and facts for the whole filing entity [search]. VeriFin, arXiv 2608.10213, also grounds checks in XBRL facts [abs] | "Reclassified to Conform", arXiv 2609.38754: "neither a line's label nor its XBRL tag is fixed" [abs] | The SEC page answers D2's open question: segment data is out by design |
| D3 frozen snapshot | Supported by practice | NumTrace also uses "one frozen snapshot" [full] | Later filings restate recent years (2609.38754) [abs], so a snapshot fixes one version, not the original one | Already covered by L9 |
| D10 cited company table | Partly supported | FinSkillBench, arXiv 2610.03564: expert documents alone raised scores 5.6 points over 8 models [abs] | Same paper: tools alone raised them 19.5 points, and effects depend on the harness [abs] | See note A |
| D11 confirm from filings | Convention | Northcutt et al. 2021, arXiv 2103.14749: at least 3.3% label errors on average in 10 common test sets [abs] | None found | Sound practice, no direct source |
| D12 "comparable" rule | Partly supported | FASB Concepts Statement 8 wording, "Comparability is not uniformity" [search] | GAUGE, arXiv 2607.24889: analysts modelling the same company scored a median 0.33 against each other [full] | A written rule is needed because experts disagree. It is still our rule |
| D13 hand-written questions | Partly supported | PCBench shows wording matters, so unprompted wording is right [abs] | Gururangan et al. 2018, arXiv 1803.02324: the way questions are written can give away the label [abs] | See note B |
| D14 separate answer key | Convention | No direct source found | None found | Justify by design, not by citation |
| D15 stratified split | Convention | No direct source found for a split this small | arXiv 2610.20658: 99.5% on a random split, 77 to 80% on unseen types [abs] | A random split flatters. D35 is the answer |
| D17 one strong model | Partly supported | Opus 5.5 was third at 67.85% on Finance Agent v2.1 [page] | FinSkillBench: results belong to the model, resources and harness together [abs] | The claim is about one system, not "AI agents" |
| D22 no LLM judge | Supported, with a cost | Panickssery et al. 2024, arXiv 2404.13076: models score their own output higher [abs] | Zheng et al. 2023, arXiv 2306.05685: judges agree with people over 80% of the time [abs]. NumTrace's code scorer wrongly failed about 20% on binding [full] | See note C |
| D24 H1 at 30% | Convention | No source for 30%. Fixing it early is supported (Nosek et al. 2018) [search] | Our calculation, note D | Report it as a pre-set line, not a finding about the true rate |
| D25 H2 margins | **Contradicted in part** | Non-inferiority guidance wants margins set in advance [search] | The same guidance wants them justified and powered [search]. Our calculation, note D | See note D |
| D26 three samples | Supported | Miller 2024, arXiv 2411.00640: resampling cuts variance, 2 samples by 1/3 and 4 by 1/2 in his example [full] | Same example: the limit is 2/3 however many samples are taken [full] | Three is a fair buy. More questions would buy more |
| D27 simple references | Supported | Poliak et al. 2018, arXiv 1805.01042: a baseline that ignores the context beat the majority baseline on several datasets [abs] | None found | One of the strongest choices in the design |
| D28 bootstrap as primary | **Contradicted in part** | Miller recommends paired and clustered analysis [full] | Hesterberg 2014, arXiv 1411.5279: "the common bootstrap percentile interval badly under-covers in small samples" [full] | See note E |
| D31 check sources on day 1 | Supported by this project | This audit corrected S10 and found prior work | The day 1 check missed FinVerify, posted 12 days earlier | Repeat the search just before the write-up |
| D33 claim and fixed order | Supported | Nosek et al. 2018 on separating prediction from hindsight [search] | Ledgerwood 2018: a prediction and an analysis plan are different things [search] | The project fixes both, which answers her point |
| D34 table first, labels from filings | Partly supported | Same pre-registration argument [search] | No source tests this ordering. One person still does both | Order stops tailoring. It does not stop a repeated misreading |
| D35 held-out category | Supported as a design, weak as evidence | arXiv 2610.20658, as above [abs] | 4 questions | Right test, too small to conclude from |
| D36 blind labeler | Supported | NumTrace warns that seeing earlier labels "may have anchored some judgments" [full] | Amended by D38 | Blindness is the part worth keeping |
| D37 rerun at 5% and 20% | Supported | Steegen et al. 2016: show how conclusions move with arbitrary choices [search] | Del Giudice and Gangestad 2021 treat such reruns as exploratory [search] | Matches "descriptive only" |
| D38 open-weight second labeler | **Contradicted in part** | Open weights can be rerun by anyone (a design argument) | arXiv 2611.37296 and arXiv 2506.07962, note F | Use disagreement as a signal. Never use agreement as proof |
| D41 label fragility | Supported | Northcutt et al.: small label error rates can reorder models [abs] | None found beyond the worst-case point in L27 | Good response to unavoidable label error |
| D42 tiers | Supported in idea, convention in cut-offs | GAUGE: disagreement "is concentrated precisely where professional judgment matters most" [full] | No source for 2x and 0.5x | Say the cut-offs are ours |
| D43 expert last | Partly supported | Experts also disagree: 17 of 100 in work cited by 2611.37296 [full]. FinInteract's two annotators never raised recognition policy [full] | Same source: on 6 of 86 items where two LLMs agreed, both experts chose differently [full] | See note F |

### Notes on the contested ones

**A. D10, D33 and H2: the result may be predictable.** FinSkillBench already shows that giving finance agents expert documents helps. If footnote beats the baseline, a reader may say "of course". The more informative numbers are footnote against the table rule (D27) and the held-out category (D35). D33 already puts the first of these right after H2. Keep it there.

**B. D13: one writer leaves a style.** If trap questions and control questions read differently, an agent could guess the label from the wording. A cheap check before sealing: confirm that traps and controls are balanced on company, metric, period type and question form. A simple rule that sees only the question text should do no better than always guessing the larger class. This is a suggestion, not an existing decision.

**C. D22: code can be wrong too.** NumTrace scored with code, and its expert review put the wrong-fail rate "at about 20% for binding" and the wrong-pass rate at about 5%. footnote's task is narrower, because the answer is structured JSON. The risk sits in category matching (L13). A fair protection is to read every "wrong reason" answer after the run and report how many look like category mismatches, without changing the score.

**D. D24 and D25: how often the rules pass by luck.** These are our calculations, not published results. They assume 15 trap questions, independent questions and one sample each, unless stated.

| Rule | If the truth is | Chance the rule passes |
|---|---|---|
| H1, at least 30% | baseline rate 15% | 6% |
| H1 | baseline rate 20% | 16% |
| H1 | baseline rate 30% | 49% |
| H1 | baseline rate 40% | 78% |
| H2 condition 1, footnote lower by one question | **no difference at all** | **about 42%** |
| H2 condition 1, three samples averaged, questions differing in difficulty | **no difference at all** | **about 20%** (depends on the difficulty spread assumed) |
| H2 condition 3, false alarms up by at most one of 7 | footnote 30% against baseline 5% | still passes 44% of the time |

So D25 is wrong where it implies that a gap of one question is beyond noise. It is well inside noise. The same holds for the guardrail: with 7 controls it often misses a large rise in false alarms. Miller's worked example with 198 questions can only detect a gap of 13.2 points with one sample each, or 7.5 points with ten. Scaled by the square root of the sample size, 15 questions would need a gap of very roughly 48 or 27 points.

Options for the owner, before anything is sealed: (1) keep the rule and print these pass-by-luck rates beside it; (2) require a larger gap; (3) write "H2 met its pre-set rule" instead of "H2 is supported". Option 3 with option 1 costs nothing.

**Which traps H1 uses.** D104 fixes this: all 19 test traps, in-table and held-out. The 15-trap figures above are the audit's own check. `scripts/operating_characteristics.py` simulates the actual rules, and its tables are in Part 7.

**E. D28: the weaker interval is named as primary.** Cleanroom's `paired_bootstrap` describes itself as a "Percentile interval". Hesterberg shows that this kind is too narrow when the sample is small. D28 says so itself and still makes it primary. (Miller calls bootstrapping unnecessary in simple cases, but his argument needs "a large number of questions", so it does not help either side here.) Either make the Wilson interval primary for single rates and keep the bootstrap for the paired difference, or keep the order and say the bootstrap understates uncertainty each time it appears. The separate statistics report should settle which.

**F. D38 and D43: agreement between models is weak evidence.** This is the most important finding for label trust.

- "When Multi-LLM Agreement Misses Shared Errors" (arXiv 2611.37296) ran four open-weight models over 15,600 10-K filings. An estimated one in eight filings that state a debt threshold was flagged by none of the four. Its explanation fits this project exactly: models that read the same passages under the same rules share the same blind spots.
- Kim et al. 2025 (arXiv 2506.07962) compared over 350 models. On one leaderboard, models agreed 60% of the time when both were wrong. Larger, more accurate models had highly correlated errors "even with distinct architectures and providers".

In footnote the labeler gets the D12 rule and the filing notes the owner selected. Whatever those leave out, both miss. D38 gives whole notes rather than quotes, which helps. It does not cover a note nobody picked. Two cheap fixes: let the labeler see the full list of notes in the filing and ask which others it would need, and have the owner re-read a random sample of labels where both *agreed*. As written, D38 only re-reads disagreements.

D43 is still a fair choice, because experts are noisy as well. But the README should not suggest that the open-weight model stands in for one.

**G. The "lower bound" claim (L4).** PCBench and ISEval (arXiv 2508.04017) [both abs] find that models catch far more flaws when told to look. That supports saying the `comparable` field makes the measured rate an underestimate. It is support by analogy. A direct test would be a few dev questions with and without the field.

**H. Memory (L5).** Lopez-Lira et al. (arXiv 2504.14765) [abs] show that LLMs recall financial data exactly and can work out hidden company names. Anonymizing the five companies would therefore not remove the problem. L5 is correct to call it unfixable.

### Not checked

- sec.gov and fasb.org refused automated access, so neither was read. The owner can open both in a browser.
- The McKinsey article did not load. Read it before claiming novelty in public.
- Papers marked [abs] or [search] must be opened before they are quoted in the README.
- No search covered paywalled accounting journals or non-English work.

## Part 9. Changes after the review (2026-12-20)

### Counts the report had promised
**What.** Section 1 shows how precisely each agent named categories, including answers that said "comparable" while naming the right category. Section 5 shows how often each agent names the held-out category where it does not apply.
**How.** `report._categories_named` calls `scoring.comparability.category_report`. `report._heldout_named` uses `fragility.heldout_category`.
**Why this way.** D57, D84 and D86 promised these numbers. Printing them costs nothing and shows the weaknesses those decisions name (D116).

### The two-question drop and "not testable"
**What.** H2's first condition asks for a drop of two questions' worth. If the baseline made fewer errors than that, H2 is labelled "not supported (not testable)".
**How.** `hypotheses.H2_DROP_QUESTIONS = 2` and `h2_testable`. The verdict stays `False`, so fragility counts and the simulation are unchanged. Only `Verdict.label` differs.
**Why this way.** Like raising the pass mark when a coin toss could otherwise pass the test. In simulation, the luck rate falls from 3% to 23% to 1% to 8% (D119, D120).
**What else was possible, and why not.** A margin that grows with the number of questions: it is a fraction, so rates would be compared after rounding again (D105).

### Causes
**What.** Every recorded difference names the company-level fact behind it, written `TICKER.category`. No cause may carry more than 4 traps.
**How.** `scoring.key._cause` checks the format. `cause_problems` runs in `key-check` and in `sealing.check_key`. `report._by_cause` prints results by cause and reruns H1 and H2 with each cause left out.
**Why this way.** A 20-question quiz that covers only 6 topics has really tested 6 things. In simulation, with 15 traps resting on 6 causes, the spread of a measured rate grows from about 12 to 19 points (D121).
**What else was possible, and why not.** A bootstrap over causes: with about 6 clusters it is unreliable too.

### Labeler pilot and rerun
**What.** `footnote label --limit 2` times the labeler on two questions. `footnote label --rerun` runs it again and counts changed labels.
**How.** Both call `labeler.runner.run_labeler` with a separate output folder. The rerun compares with `rerun_differences`.
**Why this way.** The runtime was a guess (D123), and D94 promised the rerun count (D117).

### A scoring bug after the sealed run
**What.** The original findings stand. A corrected version is published beside them, never in their place (D118).
**How.** A written rule in `docs/decisions.md`. The code allows the key to be released only with the locked scorer.
**Why this way.** Neither hide a bug nor rescore quietly after seeing the results.

