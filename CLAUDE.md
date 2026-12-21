# CLAUDE.md: footnote

Read this first in every session. It says what the project is, how it is laid out, how to document your reasoning, and the rules you must not break.

## What this project is

footnote tests whether an AI analyst agent notices when two fintech numbers are not comparable. Two agents (a baseline with raw SEC data, and one that must consult a cited comparability table) answer peer-comparison questions about SoFi, Affirm, Upstart, Block and PayPal. Three free rule-based references (a table rule, always flag, never flag) are scored alongside them. A deterministic scorer counts "right number, wrong comparison" (RNWC) errors: every figure matches the filing, but the comparison is invalid and the agent does not flag it.

- `PLAN.md`: what gets built and when.
- `docs/decisions.md`: why each choice was made (D1 to D124 so far; D33 to D38 deal with circularity, D41 to D43 with label trust, D45 to D115 with the build, D116 to D123 with the 2026-12-20 review).
- `README.md`: the summary, the design table, the circularity safeguards, and the risk register (L1 to L58).
- `PROMPT.md`: the kickoff prompt and how it was changed.
- `TODO.md`: what only the owner can do, in order, and the open questions.
- `docs/methods.md`: what, how and why for each step, with sources.

**Where things stand:** read the Status line and Part 5 status column in `PLAN.md`, and the latest entry in `CHANGELOG.md`, at the start of every session. Update both, and the README status line, at the end of any session that changes the project.

Plain-English summary: two stopwatches can both be right while one runner ran a 5K and the other a 10K. footnote checks whether the AI notices the race was different.

## Who you are working with

The owner is a data science and economics student. They must be able to defend every choice. Explain each new accounting, SEC or statistics term in one plain sentence with an everyday analogy the first time it appears. Keep chat messages short and direct.

Writing style for all docs, comments, commit messages and chat:

- Plain, short sentences. Specific claims with sources.
- No em dashes. No emojis.
- Prose over bullets when prose reads fine.
- Edit precisely. Do not rewrite content you were not asked about.

## Documenting reasoning (required for every step)

Act like a careful data engineer and evaluator. For every choice that someone could reasonably have made differently (a method, a threshold, a default, a tag mapping, a data exception, a question label), do all of the following **in the same commit** as the change:

1. Add an entry to `docs/decisions.md` using this template:

   ```
   ### Dn. Short title
   **Decision.** What was chosen, concretely.
   **Why.** The argument, in two to four sentences.
   **Pros.** What it gains.
   **Cons.** What it costs.
   **Alternatives.** Each real option that lost, and why it lost.
   **Limits.** What stays imperfect, with risk IDs (Ln).
   ```

   Personal notes about the decision, if any, go in `local/private-notes.md` (gitignored, see below), never in a tracked file.

2. If the choice creates or changes a risk, add or update its row in the register in `README.md` (ID, risk, effect, mitigation, remaining).
3. Add or update the decision's one-line row in the "Design choices and why" table in `README.md`.
4. If the choice changes what `PROMPT.md` asked for, add a row to "How this prompt was interpreted" in `PROMPT.md`.
5. In chat, tell the owner what was decided and the strongest argument against it.

Never change an old decision silently. Add a new entry that names the one it replaces and why, and an "Amended by Dn" line on the old one. Never rewrite a reason after seeing a result.

## Private material stays local (D40)

The owner's personal notes, summaries written for the owner, and practice material go **only** in `local/` (gitignored). Never put them in a tracked file, a commit message, a PR, an issue or a code comment. Tracked docs hold technical reasoning only: decisions, pros, cons, alternatives, limits and risks. Before every commit, check the staged diff for this kind of material. The owner's full instruction is in Claude's memory for this project.

## Repo layout

```
footnote/
  CLAUDE.md  PROMPT.md  PLAN.md  START_HERE.md  README.md  CHANGELOG.md  TODO.md
  pyproject.toml  uv.lock  .env.example
  src/footnote/
    config.py  cli.py  workflow.py (joins the parts)  schema.py (shared formats)  sec.py (polite SEC client)
    ingest.py         SEC company-facts download, snapshot checksums, raw_facts, incremental load
    clean.py          tag map, frames, duration check, derived Q4, clean_quarterly
    checks.py         data checks that fail loudly, cited allowlists
    comparability.py  loads and validates companies.yaml (citation required on every field)
    holdout.py        the announced draw that hides one category
    sealing.py        the lock, preflight, and the one sealed run
    agents/           tools.py  sandbox.py (agent.duckdb)  prompts.py  harness.py  llm.py (cassettes, cost cap)
    references.py     table rule, always flag, never flag
    labeler/          prompt.py  runner.py  (blind open-weight labeler)
    scoring/          types.py  key.py  formula.py  value.py  comparability.py  materiality.py  agreement.py
                      split.py  metrics.py  hypotheses.py  fragility.py  report.py  (with sealing.py, cli.py and workflow.py, the only code that reads the answer key)
  comparability/      TEMPLATE.yaml  draw.json  companies.yaml (agent-facing)  sealed/ (draft.yaml, holdout.yaml)
  eval/               questions_dev.jsonl  answer_key_dev.jsonl  split_record.json  cassettes/  runs/  locks/
                      sealed/ (gitignored until the run: drafts, test questions and key, labels, sealed runs and cassettes)
  local/              gitignored: private notes (D40)
  scripts/            operating_characteristics.py (how often the rules pass by luck)
  configs/            default.yaml  allowlist.yaml  reconciliation.yaml
  docs/               decisions.md  methods.md  sources.md  findings.md  sealed_attempts.md
  data/               gitignored except checksums.sha256
  tests/              fixtures/ (trimmed public company-facts JSON, hand-written cassettes)
```

Sealing, bootstrap and provenance come from the shared Cleanroom package, installed from the `cleanroom-v0.2` tag of the Tells repo (D29). Import it. Do not copy it. If something is missing, add it to Cleanroom in the Tells repo in a domain-neutral way and release a new tag.

## Commands

```
uv sync
uv run pytest -q
uv run ruff check . && uv run ruff format --check .
uv run footnote ciks        # look up CIKs from SEC's ticker file (needs SEC_USER_AGENT in .env)
uv run footnote download    # download the frozen snapshot and record checksums (refuses to overwrite)
uv run footnote verify      # check the snapshot against data/checksums.sha256
uv run footnote load        # verify, then load into raw_facts (skips known accessions)
uv run footnote profile     # which standard tags each company uses, and open data questions
uv run footnote build       # build clean_quarterly and run every data check
uv run footnote reconcile   # write the hand-check template, or check the filled one
uv run footnote agent-db    # copy clean_quarterly into the agents' sandbox database
uv run footnote table-check # validate the comparability table or its draft
uv run footnote draw-announce --at TIME   # fix the draft and name a future beacon round
uv run footnote draw-split  # run the announced draw, write companies.yaml and holdout.yaml
uv run footnote key-check   # validate the draft key and rederive every label
uv run footnote freeze-labels             # freeze the owner's labels before the blind labeler
uv run footnote label       # run the blind open-weight labeler on this machine (hours)
uv run footnote label --limit 2           # time a pilot on the first two questions first
uv run footnote label --rerun             # run again and count changed labels
uv run footnote agree       # compare the two sets of labels
uv run footnote split       # draw the dev and test sets, after settlement
uv run footnote dev-run ID --live|--replay   # dev questions; --live costs money
uv run footnote dev-report ID             # score a dev run into artifacts/, never a finding
uv run footnote estimate ID               # project the sealed run's cost
uv run footnote spend       # dev spending against its cap
uv run footnote seal        # seal the key and write the lock (Checkpoint 2)
uv run footnote preflight ID --approval NOTE    # every reason the sealed run may not start
uv run footnote sealed-run ID --approval NOTE   # once only; costs money (Checkpoint 3)
uv run footnote findings ID # open the key and write docs/findings.md
uv run python scripts/operating_characteristics.py   # simulate the pass rules (minutes)
```

Add each new command here in the same commit that adds it.

## Rules you must not break

1. **Never invent a number, filing detail or citation.** If something cannot be verified from a filing or a source, mark it `UNVERIFIED` in the doc and tell the owner in chat.
2. **Stop at every checkpoint in `PLAN.md` Part 5.** The plan was approved on 2026-11-28 (Checkpoint 0).
3. **The answer key is sealed.** Agents, their tools and prompts have no code path to `eval/answer_key_*`. A test proves it. Only `scoring/` reads the answer key, and the test key only after a finished sealed run (Cleanroom `vault`).
4. **The test set is scored exactly once.** The SHA-256 of `questions_test.jsonl` is committed before any test run. Dev results are never reported as findings, in any doc. A broken sealed attempt is counted and written up, never silently rerun.
5. **No LLM judge.** All scoring is deterministic code. Trap categories are matched exactly from a fixed list plus the answer key's also-accepted list.
6. **Fair contest.** Both agents use the same model, settings and prompt. The only differences are the `get_comparability` tool and its one instruction line. A test checks the prompt diff.
7. **Sandboxed, read-only tools.** `run_sql` runs on `agent.duckdb`, which holds only a copy of `clean_quarterly`, opened read-only with external access disabled and configuration locked. Single `SELECT` or `WITH` only, with a row cap. Tests must show that `read_json`, `ATTACH`, `COPY` and `INSTALL` fail. No write tools, no shell, no network from tools.
8. **Money.** Live API calls need a hard total cap and a per-question cap in config, checked against an append-only spend log before each call. Ask the owner before any run expected to cost more than 5 dollars. Tests never make live calls; they replay cassettes.
9. **Every comparability field cites a filing** (accession number plus section), names its trap category and lists the metrics it affects. The loader rejects a field without these. Entries describe one company only, never a question or a pair.
10. **Data checks fail loudly.** An exception needs a cited allowlist entry and a decision entry. Never patch or interpolate a value by hand.
11. **Standard us-gaap tags only.** No custom extension tags, GMV, take rate or non-GAAP metrics in the data layer.
12. **SEC access is polite.** User-Agent from `SEC_USER_AGENT` in `.env`, at most 4 requests per second, backoff on 429 and 503. The sealed run uses the frozen snapshot, never a fresh download.
13. **No secrets in the repo.** API keys and the SEC email live in `.env`, which is gitignored. Keep `.env.example` current. CI never calls the SEC or Anthropic.
14. **Negative results stay in,** including a result where footnote does no better than the baseline or the table rule.
15. **Record provenance on every result:** git commit, config hash, model name and settings, prompt hashes, data snapshot checksums, run date, API request IDs.
16. **Formulas are parsed, never executed.** Agent-supplied derived formulas go through the arithmetic parser in `scoring/formula.py`, never `eval`.
17. **Table before questions** (D34). The table, the held-out draw and the table rule are committed and hashed at Checkpoint 1a before any question file exists. After that, changing the table needs a new decision entry and a new hash.
18. **Labels come from filings, not the table** (D34). Every trap label cites a filing location and a computed size with its figures. Never use `companies.yaml` as evidence for a label, and never draft a label by reading the table.
19. **The held-out category stays hidden** (D35). `comparability/sealed/holdout.yaml` is sealed like the answer key: no agent, tool, prompt or the table rule may read it, and a test proves it. Its category name stays in the fixed category list both agents see.
20. **The second labeler is blind** (D36, D38). The open-weight labeler gets only the agent-facing questions, whole filing notes, the D12 rule and the category definitions, never the owner's labels, `companies.yaml` or `holdout.yaml`. Pin its weights by checksum and use greedy decoding. Run the mechanical re-derivation on every label. Settle each disagreement with a filing quote and record its cause. Do not seal if 3 or more disagreements trace to rule ambiguity. The labeler never scores an agent's answer.
21. **Sealed files never enter git before the sealed run** (D39). Test questions, the test answer key, test labels and `holdout.yaml` live in gitignored `sealed/` folders. Commit only their hashes. Check `git status` before every commit.
22. **Report in the fixed order** (D33): H1, H2, footnote against the table rule, false alarms on noted controls, H3, agreement and robustness, sensitivity. Every result is split by in-table and held-out traps, and carries its fragility count (D41) and its tier A and B view (D42).
23. **Expert review is the last option** (D43). Never propose asking a professor or other expert unless one of D43's triggers has fired, and then only for the questions concerned.

## Claude API facts this project depends on

Checked against the Claude API reference on 2026-11-28 and again on 2026-12-18, when the agent code was written. Recheck before the sealed run, because the API changes.

- The model is `claude-opus-5-5` (from config). Thinking cannot be disabled on it; effort is the only control and must be set explicitly (its default is `medium`).
- It rejects `temperature`, `top_p` and `top_k`. Outputs cannot be made repeatable, which is why D26 uses three samples.
- It rejects forced `tool_choice` (`any` or a named tool). Use `auto` with `strict: true` tools, or structured output, for the final answer.
- Do **not** enable the server-side refusal fallback. It answers with a different model, which breaks rule 6. A refusal is recorded and scored as a failed answer.
- Some refusals are billed (categories `bio`, `frontier_llm` and `reasoning_extraction`).
- Assistant turns, including thinking blocks, must go back to the API unchanged.
- Prices per million tokens: input 4, output 20, cache write 5, cache read 0.20 dollars. Thinking is billed as output.
- Use the official `anthropic` Python SDK and our own tool loop (D16), not Managed Agents or the Agent SDK.

## Workflow

- Small commits, each with a test where code changed. Style: `type: short summary` with `feat`, `fix`, `test`, `docs`, `chore`.
- Do not commit or push unless the owner has asked for commits in this session. Never run a destructive git command without asking.
- Before finishing a task: run tests and lint, then say what changed, what was not verified, and which decisions were added.
- When something is ambiguous and it is the owner's call, ask one specific question. When it is an engineering call, make it, document it with the template above, and tell the owner.

## Definition of done

Tests and lint pass. A leak or reconciliation test exists if the change touches data, tools, the answer key or scoring. Every judgment call has a decision entry, the README tables are updated, and any new risk is in the register.
