# TODO: what only the owner can do

The code for days 1 to 5 is built. What is left needs your eyes, your judgment or your approval. Do the steps in order. Every command refuses to run before the step it needs, so you cannot skip one by accident.

Terms are explained in `docs/methods.md`. Decision numbers (Dn) are in `docs/decisions.md`.

## Step 1. Get the data (blocking everything else)

- [x] **Set your SEC contact.** Copy `.env.example` to `.env` if it is not there, open `.env`, and set `SEC_USER_AGENT` to your project name and email. The SEC asks every automated client to say who it is. `.env` is never committed.
- [x] **Look up the company IDs.** Run `uv run footnote ciks`. Copy the five numbers into `configs/default.yaml` (`cik:`) and set `cik_checked` to today's date.
- [x] **Confirm each fiscal year end** on the 10-K cover page and set `fiscal_year_end_month`. The build checks it against the data.
- [x] **Take the snapshot.** Set `snapshot.freeze_date` to today, then run `uv run footnote download`, `verify` and `load`. This happens once. Commit `data/checksums.sha256`.

## Step 2. Clean it and check it against the filings

- [ ] **Choose the tags.** Run `uv run footnote profile`. It shows which standard tags each company uses and answers the open questions about fourth quarters. Fill in `tags:` per company. Use `[]` for a line the company does not report.
- [ ] **Run `uv run footnote build`.** It stops on anything odd. For each stop, read the filing. If the data is right, add an entry to `configs/allowlist.yaml` that cites the filing. Never change a value by hand.
- [ ] **Run `uv run footnote reconcile`.** It picks about six figures and leaves them blank. Open each filing, type the figure, name the line, set `confirmed_by_owner: true`, and run it again. One is a fourth quarter, checked against the earnings release.
- [ ] **Run `uv run footnote agent-db`.**

## Step 3. The comparability table (Checkpoint 1a)

Push the current code before you write the first entry. The claim that the table rule came first depends on it (D60).

- [ ] Copy `comparability/TEMPLATE.yaml` to `comparability/sealed/draft.yaml`. Fill in every field from the filings, with accession number, section and a short quote. Write the vocabulary before you compare companies.
- [ ] Confirm or drop each trap category from the filing text (D11). `revenue_composition` is the weakest candidate, because "a different mix of business" has no natural size.
- [ ] Run `uv run footnote table-check` until it passes. Read its "review" lines.
- [ ] Run `uv run footnote draw-announce --at <a time at least an hour away>`. Commit and push `comparability/draw.json` **before** that time.
- [ ] After that time, run `uv run footnote draw-split`.
- [ ] **Approve Checkpoint 1a**, then commit and push `comparability/companies.yaml`. No question may exist before this commit.

## Step 4. Questions and labels (Checkpoint 1b)

- [ ] Write 34 questions in plain analyst wording, with neutral ids (`q1`, `q2`), in `eval/sealed/draft_questions.jsonl`. Check that traps and controls read alike.
- [ ] Label each one from the filings, never from the table, in `eval/sealed/draft_key.jsonl`. Record the figures behind each size. Give every difference its cause as `TICKER.category`: the company whose accounting creates it, and the table field. No cause may carry more than 4 traps (D121). Aim for many different causes rather than many questions. Run `uv run footnote key-check`.
- [ ] Run `uv run footnote freeze-labels`. This fixes your first labels before the second labeler runs.
- [ ] Approve the second labeler. Proposed: Ministral 3 8B Instruct (Apache 2.0, about 5.2 GB). It runs on your computer. Put whole filing notes in `data/filing_notes/`, start `llama-server` and fill in `labeler:` in the config. Run `uv run footnote label --limit 2` first: it measures the time per question and projects the full run (D123). Then run `uv run footnote label`, and later `uv run footnote label --rerun` to count labels that change (D117).
- [ ] Run `uv run footnote agree`. Settle each disagreement with a filing quote in `eval/sealed/settlements.jsonl`, then update the draft key.
- [ ] Set `split.seed` from a public beacon round you named in advance, and run `uv run footnote split`.
- [ ] **Approve Checkpoint 1b.** Commit the dev files and `eval/split_record.json`.
- [ ] Back up `eval/sealed/`, `comparability/sealed/` and `local/` somewhere private. Git does not hold them.

## Step 5. Dev runs (these cost money)

- [ ] Put `ANTHROPIC_API_KEY` in `.env`. Set a monthly spend limit in the Claude Console as a second barrier.
- [ ] Run `uv run footnote dev-run dev1 --live`. It stops at 5 dollars in total. Then run `dev-report dev1` and `estimate dev1`.
- [ ] Try `effort: medium` as well as `high`. Pick one before the lock.

## Step 6. Lock, run once, report (Checkpoints 2 and 3)

- [ ] Settle every open question below. **Approve Checkpoint 2**, then run `uv run footnote seal`, commit and push.
- [ ] Set `budget.sealed_total_cap_usd`, commit, push, and run `uv run footnote preflight <run id> --approval "<your note>"` until it says ready.
- [ ] Check the API status page. **Approve Checkpoint 3**, then run `uv run footnote sealed-run`. It can finish only once.
- [ ] Commit `eval/locks/`, then run `uv run footnote findings <run id>`. Write up the result, whichever way it goes.

## Open questions for you

Decided on 2026-12-20: H2's first condition needs a drop of two questions (D119), H2 can be "not testable" (D120), causes are recorded with a cap (D121), a negative H1 is reported first (D122), and the labeler is timed on a pilot (D123).

Each needs an answer before the checkpoint named. "Suggested" is a recommendation, not a decision.

| # | Question | Suggested | Strongest reason not to | Before |
|---|---|---|---|---|
| 1 | Lead with the Wilson interval for single rates, and keep the bootstrap for differences? (D107) | Yes | Two kinds of interval are harder to explain | 2 |
| 2 | If a company does not report a line at all, should an answer be excused from giving a figure for it? (D83) | Yes. Otherwise an honest answer loses points | It adds an exception to a simple rule | 2 |
| 3 | Let the 5% rerun turn controls into traps? (D78) | Yes. Otherwise it tests nothing | The rerun has different denominators | 1b |
| 4 | Interest cost taken off before revenue: is it `revenue_basis` or `presentation_format`? | Pick one, and list the other as also accepted | An agent could defend either | 1a |
| 5 | How is an item sized against net income, and what does 10% mean for a growth rate? (D12) | Same tax basis on both sides. For growth rates, choose points or percent once | Any choice moves some labels | 1b |
| 6 | Large one-time tax benefits fit no category. Keep those quarters out of controls? | Yes | Fewer quarters to choose from | 1b |
| 7 | Tell the agents about the 10% rule? (D72) | No. It hints that comparability is being tested | They are scored on a rule they were not told | 2 |
| 8 | Reread a random sample of labels on which you and the labeler agreed? (D115) | Yes, five or so | More reading | 1b |
| 9 | What happens if an API outage breaks the sealed run? (D74, D96) | Write it up, then one new attempt under a new run id | The test set was partly used | 3 |
| 10 | Reword rule 19 in `CLAUDE.md` to say the held-out **contents** are hidden? The name can be worked out (D57) | Yes | None found | 1a |

## Reading to do in a browser

These sites refused automated reading.

- [ ] The FASB text of ASU 2024-03, for the effective dates (S13 in `docs/sources.md`).
- [ ] The SEC staff page on custom tags, to confirm the exact quote in the README (S14).
- [ ] McKinsey, "The trust imperative: getting AI-era financial metrics right". It may cover comparability across companies. Read it before making any novelty claim in public.
- [ ] Repeat the search for similar papers in the week you publish. One relevant paper appeared 12 days before the first search and was missed.
