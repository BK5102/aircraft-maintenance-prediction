# CLAUDE.md: aircraft-maintenance-prediction

## What this project is

Before an aircraft's next flight, should it be sent for inspection? This project compares a simple baseline (logistic regression) with a complex model (gradient boosting). It scores each model by the total cost of its decisions: missed problems and false alarms. The data is the NGAFID aviation maintenance dataset: real flights of a Cessna 172 fleet, labelled before or after unplanned maintenance.

- `README.md`: one page in plain words, for readers outside the field. Problem, data, method, result, limits, what could be improved. Detailed numbers go in `docs/results.md`.
- `docs/results.md`: every result table and check, with the spread across seeds.
- `docs/decisions.md`: one entry per choice. Options considered and the reason for the choice.
- `docs/data.md`: facts about the dataset, checked against the files.
- `docs/sources.md`: every outside claim, with its source and a quote.
- `results/`: committed output of the full run. Regenerate with `uv run amp run`, never edit by hand.

## Writing rules (all docs, comments, commit messages and chat)

- Concrete, literal wording. No figurative language, metaphors or analogies.
- Use a field term only if practitioners use it (for example "false alarm", "unscheduled maintenance", "mission capable rate"). Define it in one plain sentence the first time.
- Short sentences. No em dashes. No emojis.
- Never invent a number, quote or citation. If something cannot be checked, write `UNVERIFIED` and say so in chat.

## Rules for the analysis

1. Every choice someone could have made differently gets an entry in `docs/decisions.md`: the decision, every option considered with the reason it lost, the reason for the choice, and its limits. Write it in the same commit as the change. Never rewrite a reason after seeing a result; add a new entry that replaces the old one.
2. No leakage. Flights from the same aircraft (or, if there is no aircraft ID, the same maintenance event) never appear in both training and test data. Feature scaling and any fitted step are fit on training data only.
3. The test split is fixed and its file list hashed before any model is tuned. Tuning uses validation data inside the training split only.
4. Report every model, including results where the complex model does not beat the baseline.
5. Report the spread across random seeds, not a single run.
6. The raw data is never committed. Only checksums go in git.
7. Private notes go in `local/` (gitignored), never in a tracked file or commit message.

## Commands

```
uv sync
uv run pytest -q
uv run ruff check . && uv run ruff format --check .
uv run amp features   # build the per-flight feature table from data/raw/ngafid/2days
uv run amp run        # nested cross-validation, writes results/
uv run amp report     # print the main numbers from results/summary.csv
uv run amp run --quick  # smoke run, writes to artifacts/quick/
uv run amp run --oof-predictions PATH  # where to save the inner out-of-fold predictions (default artifacts/oof_predictions.parquet)
uv run amp run --feature-set no_oil --schemes main new_types         # D43; writes results/feature_sets/no_oil
uv run amp run --feature-set steady_no_oil --schemes main new_types  # D43, D44; writes results/feature_sets/steady_no_oil
uv run amp compare    # after the three runs: writes results/feature_set_significance.csv and feature_set_metrics.csv
```

The full run takes about 100 minutes with `--n-jobs 8`. The two feature-set runs take less (two schemes, and fewer columns for steady_no_oil). Do not run the test suite at the same time; it slows both.

Add each new command here in the same commit that adds it.

## Workflow

- Small commits, each with a test where code changed. Style: `type: short summary` with `feat`, `fix`, `test`, `docs`, `chore`.
- Before finishing a task: run tests and lint, then say what changed and what was not verified.
