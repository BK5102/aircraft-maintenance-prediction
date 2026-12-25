# Decisions

One entry per choice. Each entry lists every option considered, why each one lost, the reason for the choice, and its limits. Entries are never rewritten after a result is seen; a later entry replaces an earlier one and says so.

## D1. Reuse the footnote repository

**Decision.** Replace the contents of the earlier `footnote` repository with this project. The old code is kept in the git tag `footnote-archive`.

**Options considered.**
- Keep footnote and continue it. Lost: its question (whether an AI agent flags non-comparable financial figures) needed long explanations, and published evidence suggested the error is rare.
- Start a new repository. Lost: the owner chose to keep the repository and its history.

**Reason.** The owner's decision. The tag keeps the old work recoverable.

**Limits.** The repository history contains both projects.

## D2. Dataset: NGAFID aviation maintenance dataset

**Decision.** Use the NGAFID aviation maintenance dataset (Yang et al., NeurIPS 2022 datasets track; Zenodo record 6624956, CC BY 4.0).

**Options considered.**
- NASA C-MAPSS turbofan data. Lost: simulated engines, not a real fleet.
- NASA N-CMAPSS. Lost: simulated degradation, although under recorded flight conditions.
- PHM North America 2025 engine data. Lost: generated with NASA's AGTF30 engine simulation.
- MetroPT (Porto metro compressor). Lost: real, but only 3 failures in the recording period.
- Backblaze hard drive data. Lost: real and large, but not aircraft or vehicles.
- Airbus helicopter accelerometer data. Lost: real, but labels exist only for a small validation set.
- Scania Component X (33,641 trucks). Lost as the main dataset: real, and it comes with Scania's own cost table, but its sensors are anonymized, so the model's inputs cannot be explained. Its cost table is used as a reference point (D5).
- NGAFID. Chosen.

**Reason.** It is the largest public, non-simulated set of fleet flight recordings linked to maintenance logs. The authors describe it as "the largest publicly available, non-simulated, fleet-wide aircraft flight recording and maintenance log data". Its sensors are named (for example engine RPM, oil temperature, oil pressure, exhaust gas temperature), so model inputs can be explained. It has published deep learning results to compare against.

**Limits.** The aircraft are Cessna 172 training aircraft at a flight school, not military jets. Labels say whether a flight came before or after a maintenance event, not how long until a failure.

## D3. Baseline: logistic regression on per-flight summaries

**Decision.** The baseline is logistic regression on summary statistics of each sensor over each flight (for example mean, maximum, standard deviation).

**Options considered.**
- A fixed threshold rule on one sensor. Lost: no published thresholds exist for these labels, and choosing one by hand would be tuning on the data.
- A decision tree. Lost: less stable than logistic regression on small changes in data.
- Logistic regression. Chosen.

**Reason.** It is the simplest model whose every coefficient can be read and checked by an engineer, and it is the standard baseline in risk scoring.

**Limits.** Summaries lose the order of events within a flight.

## D4. Complex models: gradient boosting and the published deep model

**Decision.** Compare the baseline with (a) gradient boosting on the same per-flight summaries and (b) the deep learning model published with the dataset, trained on the raw per-second recordings.

**Options considered.**
- Only gradient boosting. Lost: it would not test the type of model the field reports for this data.
- Only the deep model. Lost: it would mix two changes (raw sequences and a complex model) in one comparison.
- A new deep architecture. Lost: building a new model would add a variable; the published model is the fair reference.
- Both (a) and (b). Chosen.

**Reason.** Gradient boosting on the same inputs isolates the effect of model complexity. The published deep model shows what the field's current approach achieves.

**Limits.** The deep model may need more computing power than a laptop provides; if so, this is recorded and its training is shortened.

## D5. Score decisions by cost, over a range of cost ratios

**Decision.** Each model decides "inspect" or "fly" for each flight. Total cost = (missed problems × X) + (false alarms × 1). Results are shown for X from 5 to 100. X = 50, from Scania's published cost table for its Component X data (missed failure 500, false alarm 10), is marked as a real-world reference point. Accuracy is also reported.

**Options considered.**
- Accuracy or AUC only. Lost: they treat a missed problem and a false alarm as equally bad, which maintenance practice does not.
- One fixed cost ratio. Lost: no public cost figure exists for these aircraft, so a single choice would decide the result.
- A range of ratios with a real reference point. Chosen.

**Reason.** A missed problem and a false alarm have different costs, and the ratio is uncertain. Showing the full range shows where, if anywhere, the ranking of models changes.

**Limits.** The Scania ratio comes from trucks, not aircraft.

## D6. Split by aircraft, and show the effect of a random split

**Decision.** All flights from one aircraft stay in the same split. If the data has no aircraft ID, all flights linked to one maintenance event stay together. The results of a random flight-level split are also reported, to show how much leakage inflates scores.

**Options considered.**
- Random split by flight. Lost: flights before and after the same maintenance event, or from the same aircraft, would appear on both sides. Published audits of other maintenance datasets show this inflates scores (see `docs/sources.md`).
- Split by date. Considered as an extra check if dates are available.
- Group split by aircraft or event. Chosen.

**Reason.** In use, a model is applied to new flights, often of aircraft it has not seen. A group split measures that.

**Limits.** To be filled in once the data is inspected.

## D7. How the test split is drawn and locked

**Decision.** The test split is the first fold of a `StratifiedGroupKFold` with 5 folds (about 20% of flights). No group (aircraft, or maintenance event if there is no aircraft ID) is on both sides, and the share of "before maintenance" flights is kept close on both sides. The sorted flight IDs of both sides are hashed with SHA-256, and the hash is saved with the split. Loading the split checks the hash.

**Options considered.**
- `GroupShuffleSplit`. Lost: it keeps groups apart but ignores the label balance, so the test set could have a very different share of problem flights.
- A random flight-level split. Lost as the main split (see D6). It is kept only to measure leakage, and it is stratified by label so that grouping is the only difference.
- `StratifiedGroupKFold`, first fold. Chosen.

**Reason.** It keeps groups apart and the label balance close at the same time. The hash makes it possible to show that the test set did not change after tuning started.

**Limits.** The test share is close to 20%, not exact. The real share is reported.

## D8. The decision threshold is chosen for each cost ratio on validation data

**Decision.** A model outputs a probability. A flight is sent for inspection when the probability is at or above a threshold. For each cost ratio, the threshold with the lowest total cost on out-of-fold validation predictions inside the training split is chosen, and then applied unchanged to the test set. Candidate thresholds are the midpoints between distinct validation scores, plus "inspect all" and "inspect none". When several thresholds tie, the lowest is kept.

**Options considered.**
- A fixed threshold of 0.5. Lost: it is right only when a missed problem and a false alarm cost the same.
- Choosing the threshold on the test set. Lost: that uses test labels and overstates performance.
- Using raw validation scores as candidates. Lost: a new flight with exactly that score would be decided by one validation point. Midpoints avoid this.
- Per-ratio threshold on validation data. Chosen.

**Reason.** The threshold is part of the decision rule. Tuning it to the cost ratio is what an operator would do, and doing it on validation data keeps the test set untouched. Ties go to the lower threshold because it inspects more and misses fewer problems, and missed problems cost more. This also means the chosen threshold never rises as the cost ratio rises.

**Limits.** With few validation problems at a high cost ratio, the chosen threshold can be noisy. The spread across seeds shows this.

## D9. Partly missing aircraft IDs stop the run

**Decision.** If the aircraft ID column exists but some flights have no ID, the split code raises an error instead of guessing.

**Options considered.**
- Fall back to the maintenance event ID. Lost: it would mix two grouping rules in one split without saying so.
- Treat the missing IDs as one group. Lost: unrelated flights would be forced together.
- Raise an error. Chosen.

**Reason.** A data problem should be found and documented, not hidden.

**Limits.** The run stops until the gap is understood and a documented rule is added.

## D10. The published deep model is re-implemented in PyTorch, with its leaks removed

**Decision.** `deep.py` re-implements the published ConvMHSA model (five convolution layers, then four self-attention encoder layers; 10,153,857 parameters, the same count as the published Keras model). It keeps the published input format: the last 4,096 seconds of each flight, 23 sensors. It changes three things: sensor scaling is fit on training flights only; early stopping uses a validation split taken from the training flights; and it has only the binary (before or after maintenance) output. Details are in `docs/published_benchmark.md`.

**Options considered.**
- Run the authors' TensorFlow notebook unchanged. Lost: it selects the best epoch by loss on the test fold and then reports that fold, and its scaling uses test flights. Both inflate the reported accuracy.
- Design a new deep model. Lost: it would add a second change (a new architecture) to the comparison.
- A faithful PyTorch port with the leaks removed. Chosen.

**Reason.** The comparison needs the model the field already reports, evaluated without test data influencing training. PyTorch runs on the same machine and in the same test suite as the other models.

**Limits.** The published best binary result (76.1%) came from a version with two outputs (binary and maintenance type). Only the binary output is ported, so a small difference from the published number is expected for that reason as well.

## D11. torch is installed from the PyTorch CPU wheel index

**Decision.** `pyproject.toml` takes torch from `https://download.pytorch.org/whl/cpu` on every platform.

**Options considered.**
- The default PyPI wheel. Lost: on Linux it pulls several GB of CUDA libraries that CI does not use.
- The CPU index. Chosen.

**Reason.** Smaller installs on CI and on the laptop. GPU training, if used, runs elsewhere with its own install.

**Limits.** A GPU machine needs a different torch install command.

## D12. Split by the authors' folds, because the data has no aircraft or event ID (replaces D6 and D7)

**Decision.** The public files have no aircraft ID, no maintenance event ID and no dates (the authors removed them; paper Section 3.5). Models are evaluated with 5-fold cross-validation over the authors' own `fold` column. Each fold is tested once. Thresholds and any tuning are chosen on folds inside the training data only (nested cross-validation). The fold assignment is fingerprinted before any model is run. Two extra checks are reported: a random flight-level split, to measure how much leakage inflates scores, and leaving out whole maintenance types, to test problems the model has never seen.

**Options considered.**
- Group by aircraft (D6). Lost: no aircraft ID exists.
- Group by maintenance event (D6 fallback). Lost: no event ID exists. Rebuilding events from the flight order gave 2,863 events, more than the 2,111 in the whole full dataset, so the rebuild is wrong.
- One locked 20% test split (D7). Lost: without groups, the authors' folds are the best available grouping, and using all 5 gives every flight one test prediction instead of 20%.
- Random flight-level split. Lost as the main split: flights from the same aircraft and event can fall on both sides. Kept only to measure leakage.
- Leave whole maintenance types out. Lost as the main split: it answers a different question (new problem types). Kept as an extra check.
- The authors' folds. Chosen.

**Reason.** Within each maintenance type, the authors' folds are contiguous blocks of the flight index. The data was extracted event by event, so nearby index values are likely to belong to the same event, and contiguous blocks keep most of them together. It is also the protocol the published results used, so the comparison with them is direct.

**Limits.** Whether the blocks keep each event's flights together is UNVERIFIED. Flights at the edge of a block may share an event with flights in the next block. The random-split check shows how much this kind of leakage can matter.

## D13. Compare two models only: logistic regression and gradient boosting (replaces D4 part b, D10 and D11)

**Decision.** The comparison uses two models on the same per-flight summaries: logistic regression (the simple baseline) and gradient boosting (the complex model). The published deep learning model (ConvMHSA) is not trained. Its published result is reported as context only, with the leak found in its protocol (`docs/published_benchmark.md`). The PyTorch port and the torch dependency are removed; they remain in git history (commit 594e8c6).

**Options considered.**
- Train the deep model on the laptop CPU. Lost: one pass over the training flights took about 85 minutes on the laptop, and the published schedule would take about 770 hours per fold. A model cut short to fit would be undertrained, which makes the comparison unfair to it.
- Train it on a free cloud GPU (Kaggle or Colab). Lost: it adds an outside account and a second environment for a model the question does not need.
- Keep both models plus the deep model. Lost: the deep model changes two things at once (raw per-second input and a complex architecture), so a difference could not be assigned to either.
- Two models on the same inputs. Chosen.

**Reason.** The question is whether a more complex model makes better inspect-or-fly decisions than a simple one. Gradient boosting is the standard complex model for tabular data. Giving both models the same inputs means any difference comes from model complexity alone. This also keeps every result reproducible on a laptop in minutes.

**Limits.** Per-second recordings may contain patterns that flight summaries lose, such as a short temperature spike. Without a sequence model, this project cannot say whether those patterns matter. Training the published model on a GPU, without its leak, is listed as future work.

## D14. Repeat every run with 5 random seeds

**Decision.** Each split scheme runs with seeds 0 to 4. The seed controls gradient boosting's random steps, the inner fold shuffles and the random-split check. Results show the mean, standard deviation, minimum and maximum across seeds.

**Options considered.**
- One run. Lost: a single run cannot show whether a difference between models is larger than run-to-run variation.
- 10 or more seeds. Lost: more run time for little extra information at this data size; the spread across 5 seeds already shows whether the ranking is stable.
- 5 seeds. Chosen.

**Reason.** A difference between two models matters only if it is larger than the variation from random choices in training. Five seeds show that variation at low cost.

**Limits.** Five values give a rough spread, not a confidence interval. The authors' folds are fixed, so seeds do not vary the main split itself.

## D15. Report the break-even cost ratio

**Decision.** R is the cost ratio: the cost of one missed problem divided by the cost of one false alarm. For each seed, and for the mean curve across seeds, the analysis finds the value of R at which gradient boosting's decisions first cost less than logistic regression's. Between two tested ratios, the point is found by straight-line interpolation of the cost difference. If gradient boosting is never cheaper, or always cheaper, in the range 5 to 100, that is reported instead. Every change of the cheaper model is listed, not only the first.

**Options considered.**
- Report cost at a few fixed ratios only. Lost: the reader must compare many numbers to see where, if anywhere, the ranking changes.
- Pick the single ratio 50 (Scania) as the answer. Lost: the ratio for these aircraft is unknown (D5).
- Report the break-even ratio, with the cost table kept beside it. Chosen.

**Reason.** It turns the comparison into one number an operator can act on: if one missed problem costs more than the break-even number of false alarms, the complex model's decisions are cheaper; below it, the simple model is enough. A tie counts as "not cheaper", because a complex model that only matches the simple one does not pay for its extra cost.

**Limits.** Costs change in steps as thresholds move, so the cheaper model can change more than once; all changes are listed. Straight-line interpolation between grid points is an approximation. A break-even point inside the seed spread is not a reliable difference, so the spread across seeds is reported beside it.

## D17. Check whether the models detect a fault or only recent servicing

**Decision.** After the run, compute ROC AUC twice for each scheme, model and seed: flights 1 day before maintenance against all "after" flights, and flights 2 days before against the same "after" flights (`analysis.auc_by_days_before`). Report both and their difference.

**Options considered.**
- No check. Lost: the label is "before or after maintenance", so a model can score well by detecting changes that servicing makes (new parts, new oil, recalibrated sensors), not a fault. Without a check the README could not say which.
- Compare "after" flights 1 day and 2 days after maintenance. Lost: it tests how fast the servicing change fades, not whether a fault is present before it.
- Compare 1 day before with 2 days before, against the same "after" flights. Chosen.

**Reason.** A developing fault should be easier to see closer to the maintenance, so the 1-day AUC should be higher. If the two AUCs are the same, the models detect a state that does not change over those two days. That state could be a fault that is already fully present, or the difference between before and after servicing. In that case the README must limit its claim to "the models separate flights before maintenance from flights after it".

**Limits.** Two days is a short window, so a real fault may not change much between them. The groups differ in size (3,451 flights 1 day before, 2,151 flights 2 days before), which changes the AUC's noise but not its expected value. This check cannot prove a fault is present. It can only show that the evidence for one is weak.
