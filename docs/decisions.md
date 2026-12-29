# Decisions

One entry per choice. Each entry lists every option considered, why each one lost, the reason for the choice, and its limits. The reasons in an entry are never changed after a result is seen; a later entry replaces an earlier one and says so. Status notes and links to later entries are kept up to date, so that every entry says whether it still applies.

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

## D4. Complex models: gradient boosting and the published deep model (part b replaced by D13)

**Decision.** Compare the baseline with (a) gradient boosting on the same per-flight summaries and (b) the deep learning model published with the dataset, trained on the raw per-second recordings.

**Options considered.**
- Only gradient boosting. Lost: it would not test the type of model the field reports for this data.
- Only the deep model. Lost: it would mix two changes (raw sequences and a complex model) in one comparison.
- A new deep architecture. Lost: building a new model would add a variable; the published model is the fair reference.
- Both (a) and (b). Chosen.

**Reason.** Gradient boosting on the same inputs isolates the effect of model complexity. The published deep model shows what the field's current approach achieves.

**Limits.** The deep model may need more computing power than a laptop provides; if so, this is recorded and its training is shortened.

## D5. Score decisions by cost, over a range of cost ratios

**Decision.** Each model decides "inspect" or "fly" for each flight. R is the cost ratio: the cost of one missed problem divided by the cost of one false alarm. Total cost = (missed problems × R) + (false alarms × 1). Results are shown for R from 5 to 100. R = 50, from Scania's published cost table for its Component X data (missed failure 500, false alarm 10), is marked as a real-world reference point. Accuracy is also reported.

**Options considered.**
- Accuracy or AUC only. Lost: they treat a missed problem and a false alarm as equally bad, which maintenance practice does not.
- One fixed cost ratio. Lost: no public cost figure exists for these aircraft, so a single choice would decide the result.
- A range of ratios with a real reference point. Chosen.

**Reason.** A missed problem and a false alarm have different costs, and the ratio is uncertain. Showing the full range shows where, if anywhere, the ranking of models changes.

**Limits.** The Scania ratio comes from trucks, not aircraft.

## D6. Split by aircraft, and show the effect of a random split (replaced by D12)

**Decision.** All flights from one aircraft stay in the same split. If the data has no aircraft ID, all flights linked to one maintenance event stay together. The results of a random flight-level split are also reported, to show how much leakage inflates scores.

**Options considered.**
- Random split by flight. Lost: flights before and after the same maintenance event, or from the same aircraft, would appear on both sides. Published audits of other maintenance datasets show this inflates scores (see `docs/sources.md`).
- Split by date. Considered as an extra check if dates are available.
- Group split by aircraft or event. Chosen.

**Reason.** In use, a model is applied to new flights, often of aircraft it has not seen. A group split measures that.

**Limits.** Not filled in. The data turned out to have no aircraft or event ID, and D12 replaced this entry.

## D7. How the test split is drawn and locked (replaced by D12)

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

## D10. The published deep model is re-implemented in PyTorch, with its leaks removed (replaced by D13; the port was removed)

**Decision.** `deep.py` re-implements the published ConvMHSA model (five convolution layers, then four self-attention encoder layers; 10,153,857 parameters, the same count as the published Keras model). It keeps the published input format: the last 4,096 seconds of each flight, 23 sensors. It changes three things: sensor scaling is fit on training flights only; early stopping uses a validation split taken from the training flights; and it has only the binary (before or after maintenance) output. Details are in `docs/published_benchmark.md`.

**Options considered.**
- Run the authors' TensorFlow notebook unchanged. Lost: it selects the best epoch by loss on the test fold and then reports that fold, and its scaling uses test flights. Both inflate the reported accuracy.
- Design a new deep model. Lost: it would add a second change (a new architecture) to the comparison.
- A faithful PyTorch port with the leaks removed. Chosen.

**Reason.** The comparison needs the model the field already reports, evaluated without test data influencing training. PyTorch runs on the same machine and in the same test suite as the other models.

**Limits.** The published best binary result (76.1%) came from a version with two outputs (binary and maintenance type). Only the binary output is ported, so a small difference from the published number is expected for that reason as well.

## D11. torch is installed from the PyTorch CPU wheel index (replaced by D13; torch was removed)

**Decision.** `pyproject.toml` takes torch from `https://download.pytorch.org/whl/cpu` on every platform.

**Options considered.**
- The default PyPI wheel. Lost: on Linux it pulls several GB of CUDA libraries that CI does not use.
- The CPU index. Chosen.

**Reason.** Smaller installs on CI and on the laptop. GPU training, if used, runs elsewhere with its own install.

**Limits.** A GPU machine needs a different torch install command.

## D12. Split by the authors' folds, because the data has no aircraft or event ID (replaces D6 and D7; its reason was tested and found false in D33, and the main question moved to the leave-types-out split in D34)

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

## D16. Report costs at realistic shares of problem flights (computation set out in D22; share list replaced by D26; assumption checked in D36)

**Decision.** Besides the data's own share of problem flights (5,602 of 11,446, 49%), report cost and the break-even ratio at assumed real shares of 1%, 5% and 10%. The data is reweighted, not changed: a cost ratio R at real share pi behaves like an effective ratio R x w on the data, with w = pi (1 - 0.49) / (0.49 (1 - pi)) (`scoring.prevalence_weight`, `scoring.cost_per_flight_at_rate`). Status: done. D22 sets out how the costs are computed, and the results are in `results/real_share_*.csv`.

**Options considered.**
- Report the data's 49% only. Lost: in a real fleet, flights in the two days before unscheduled maintenance are a small share of all flights, so costs at 49% do not describe a real decision.
- Subsample "before" flights down to a real share. Lost: it throws away most problem flights and makes the estimates noisy.
- Reweight through the cost ratio. Chosen: it uses every flight and is exact for expected cost.

**Reason.** At 49%, inspecting every flight is close to the cheapest choice for any R of 5 or more, so the comparison says little about a real fleet. Reweighting gives the comparison at the shares an operator would face.

**Limits.** The real share for this fleet is not published; 1%, 5% and 10% are assumptions, UNVERIFIED. They were picked by hand as round values, from rare to very rare, and are not taken from any source. The real share cannot be worked out from public data either: the paper gives neither the number of aircraft nor the fleet's total flights, and the full dataset keeps only the flights near each maintenance period (S12). The effective ratios run from about 0.05 to 12, but the first full run chose thresholds only for R from 5 to 100 and did not save the inner out-of-fold predictions. Choosing the new thresholds on test predictions would leak, so the cost ratio grid must be extended down to 0.05 and the experiment run again. (D22 replaced this plan.) This entry was written after the first run's results were seen; the reweighting itself was decided before the run.

## D17. Check whether the models detect a fault or only recent servicing

**Decision.** After the run, compute ROC AUC twice for each scheme, model and seed: flights 1 day before maintenance against all "after" flights, and flights 2 days before against the same "after" flights (`analysis.auc_by_days_before`). Report both and their difference.

**Options considered.**
- No check. Lost: the label is "before or after maintenance", so a model can score well by detecting changes that servicing makes (new parts, new oil, recalibrated sensors), not a fault. Without a check the README could not say which.
- Compare "after" flights 1 day and 2 days after maintenance. Lost: it tests how fast the servicing change fades, not whether a fault is present before it.
- Compare 1 day before with 2 days before, against the same "after" flights. Chosen.

**Reason.** A developing fault should be easier to see closer to the maintenance, so the 1-day AUC should be higher. If the two AUCs are the same, the models detect a state that does not change over those two days. That state could be a fault that is already fully present, or the difference between before and after servicing. In that case the README must limit its claim to "the models separate flights before maintenance from flights after it".

**Limits.** Two days is a short window, so a real fault may not change much between them. The groups differ in size (3,451 flights 1 day before, 2,151 flights 2 days before), which changes the AUC's noise but not its expected value. This check cannot prove a fault is present. It can only show that the evidence for one is weak.

## D18. Gradient boosting implementation and tuning

**Decision.** Gradient boosting is scikit-learn's HistGradientBoostingClassifier. Its grid is learning rate 0.05 or 0.1, 15 or 31 leaves, and L2 penalty 0 or 1 (8 settings). Rounds are chosen by early stopping: a stratified random 10% of the training rows, patience 20 rounds, at most 1,000 (the most kept in the run was 616). Logistic regression searches C = 0.01, 0.1, 1 and 10. Each model keeps the setting with the lowest out-of-fold log loss inside the training folds; ties go to the first grid entry.

**Options considered.**
- LightGBM or XGBoost. Lost: a new dependency for the same model family; scikit-learn's version is close in speed at this size and handles missing values directly.
- Larger grids or random search. Lost: run time grows with the grid, and the run already takes about 100 minutes on a laptop.
- Tune by cost instead of log loss. Lost: cost depends on R, so it would mean a different model per ratio. Log loss measures the probabilities themselves, and the threshold then handles R (D8).

**Reason.** Standard, documented choices with no extra dependency. A small grid keeps the run on a laptop.

**Limits.** The early stopping rows are drawn at random, not by fold, so flights close to training flights can end training a little late. A larger grid might raise gradient boosting's scores. Written after the run; the choices were made before it.

## D19. Thresholds reuse the tuning predictions

**Decision.** The out-of-fold predictions that choose the model setting (D18) also choose the threshold for each cost ratio (D8).

**Options considered.**
- A third level of nesting, so that threshold choice uses predictions not used for tuning. Lost: about 4 times the run time.
- Choose thresholds on test predictions. Lost: leaks test labels into the decision.
- Reuse the tuning predictions. Chosen.

**Reason.** It keeps test data out of every choice at a quarter of the run time of the strictest option.

**Limits.** The setting and threshold are both chosen to look good on the same predictions, which gives a small optimistic bias in the training estimate. The test folds are not affected, and they are what the README reports. Written after the run; the choice was made before it.

## D20. Inner folds and the leave-out-types folds

**Decision.** Every scheme uses 4 inner folds inside each training part. In the main scheme they are the 4 remaining authors' folds. In the leave-out-types scheme the outer folds come from GroupKFold over maintenance type with shuffling, so the held-out types change with the seed and fold sizes are unequal. The threshold printed for a pooled result is the mean of the 5 fold thresholds; costs use each fold's own threshold.

**Options considered.**
- New random inner folds in the main scheme. Lost: it would break the authors' grouping inside the training data.
- A fixed assignment of maintenance types to folds. Lost: the result would depend on one arbitrary grouping of 19 types; changing it with the seed shows the spread.

**Reason.** Inner folds follow the same rule as outer folds, so tuning sees the same kind of split as testing.

**Limits.** With 19 types in 5 folds, some folds hold many more flights than others. Written after the run; the choices were made before it.

## D21. How the top features are found

**Decision.** Logistic regression: C is chosen by cross-validated log loss over the authors' 5 folds (it came out at 1), then the model is refit on all flights and its coefficients on standardized features are reported. Gradient boosting: permutation importance, the drop in ROC AUC when one feature's values are shuffled, on each test fold of the main scheme for seed 0, averaged over the 5 folds.

**Options considered.**
- Gradient boosting's built-in split counts. Lost: they favour features with many distinct values and do not measure effect on the predictions.
- SHAP values. Lost: a new dependency and more run time for a summary that only describes the models.

**Reason.** Both methods are standard and easy to explain. They are used only to describe what the models rely on, not to choose anything.

**Limits.** Correlated features split importance between them: oil pressure's mean and 95th percentile have opposite-sign coefficients for this reason. One seed only for permutation importance. Written after the run; the choices were made before it.

## D22. How the real-share costs are computed (implements D16, replaces its grid plan)

**Decision.** For each outer fold and model, the threshold for real share pi and cost ratio R is the lowest-cost threshold on the kept setting's out-of-fold predictions (the same predictions as D19), at an effective ratio R x w. Here w = `prevalence_weight(pi_train, pi)`, and pi_train is the share of "before" flights in that fold's training part. The threshold is applied unchanged to the test fold. Missed problems, false alarms and flight counts are summed over the 5 folds. Cost per flight = R x pi x miss rate + (1 - pi) x false alarm rate, in units of one false alarm. "Always inspect" costs 1 - pi and "never inspect" costs R x pi. The break-even rule of D15 is applied to these costs over R from 5 to 100. The out-of-fold predictions of the kept setting are saved to `artifacts/oof_predictions.parquet`. Outputs: `results/real_share_costs.csv`, `real_share_fold_costs.csv`, `real_share_summary.csv`, `real_share_break_even.csv` and one cost curve plot per share for the main scheme. (Status: since D26, plots are made for 1%, 5% and 10% only.)

**Options considered.**
- One weight from the whole dataset's share (5,602 of 11,446). Lost: that share counts the test fold's labels, and the training share differs a little from fold to fold.
- Extend the cost ratio grid down to 0.05 and reuse the main thresholds (the plan written in D16). Lost: the grid would only approximate each R x w, and it would change the range of the main break-even search.
- Average the fold costs instead of pooling the counts. Lost: folds differ in size, and pooled counts match how the main costs are computed.
- Do not save the out-of-fold predictions. Lost: every later change to threshold choice would need a full run of about 100 minutes.
- Thresholds at the effective ratio of each fold's training share, pooled counts, predictions saved. Chosen.

**Reason.** The weight is exact for expected cost given the training class counts, and no test label is used in any choice. The main results at the data's own share keep their exact grid and code path, so the rerun can be compared with the first run number for number.

**Limits.** The shares 1%, 5% and 10% are assumptions (UNVERIFIED, D16). The miss rate and false alarm rate are measured on data with a 49% share, so the method assumes the scores of problem flights and of healthy flights do not depend on how common problems are. At a 1% share the effective ratios run from about 0.05 to 1, where the chosen threshold can rest on few out-of-fold flights. Written before the rerun's results were seen.

## D23. Check whether detection differs by maintenance type (result read in D25)

**Decision.** After the run, compute ROC AUC within each of the 19 maintenance types and within each of the five groups (baffle, cylinder, engine, oil, other). Each AUC compares the before flights of one type or group with its own after flights, on the pooled test predictions, for each scheme, model and seed (`analysis.auc_by_maintenance_type`, summarised by `analysis.summarise_auc_by_type`). Report the mean and range across seeds and the flight counts.

**Options considered.**
- Pooled AUC only. Lost: it cannot show whether detection comes from a few maintenance types or from all of them.
- Train one model per type. Lost: the smallest types have about 110 flights, and it changes the models being compared.
- AUC within each type and group, from the existing test predictions. Chosen.

**Reason.** It extends the D17 check. How the result will be read, fixed before it is seen: a group counts as "clearly higher" only if its range across seeds lies entirely above the range of every other group, for the main scheme. If the engine, oil or cylinder group is clearly higher, that supports a signal specific to those faults. If the group ranges overlap, the result gives no evidence of a fault-specific signal, which fits "the models detect a change common to servicing" but does not prove it.

**Limits.** Small types and groups give noisy AUCs (oil has 139 flights, other has 7,336), so the counts are reported beside each value. The range across seeds does not include the noise from which flights happen to be in a type, so overlapping ranges are a weak test. Within-type AUC removes differences between types, so it can be lower than the pooled AUC. Written before any result was seen.

## D24. When the run records its git commit

**Decision.** `run_experiment` reads the git commit and whether the working tree has uncommitted changes once, at the start of the run, before any output file is written. `results/run_info.json` stores that reading.

**Options considered.**
- Read git at the end of the run (the earlier code). Lost: by then the run has written its own files into `results/`, so `git status` reports changes even when the code was committed, and a commit made while the run is going would be recorded as the code that ran.
- Read at the end but ignore changes under `results/`. Lost: it still records a commit made during the run, and changes under `results/` made by hand before the run would be missed.
- Read at the start. Chosen.

**Reason.** The code that runs is the code present when the run starts, because Python loads the modules then.

**Limits.** A file edited during the run is not noticed, but it also does not change the running code. The first two full runs used the earlier code, so the `uncommitted_changes` value in their `run_info.json` counts the run's own output files and cannot show whether the code was committed.

## D25. How the per-type result is read (written after the result was seen)

**Decision.** The README states this reading of the D23 result. Both models separate flights before maintenance from flights after it best for baffle repairs (baffles are the metal plates that guide cooling air over the engine) and for loose or leaking seals, gaskets and covers. They separate them least well for the engine group, and close to chance for rough running, overspeed and problems noticed by the pilot. Together with the 1-day against 2-day check (D17), this fits the models mostly detecting a change that the maintenance work makes, more than a fault building up before it. The data cannot confirm this.

**Options considered.**
- State no reading, because the D23 rule did not cover a clearly higher baffle group (the README text of commit 56045a2). Lost: it leaves out what the check shows, and a reader cannot judge the models without it.
- Read the high baffle score as evidence that the models detect baffle faults. Lost: a change made by the repair itself would give the same score, and D17 found no rise in detection closer to maintenance.
- The reading above, marked as made after the result. Chosen.

**Reason.** D23 fixed in advance what an engine, oil or cylinder group clearly above the others would mean. None was: the engine group scored lowest (ROC AUC about 0.59, against 0.72 to 0.81 for the other groups). The models' inputs are engine sensor readings. If the models detected a developing fault, the engine faults would be expected among the easiest to detect, not the hardest. This expectation is an assumption, not a measured fact.

**Limits.** Written after the result was seen, so it is an interpretation, not a test fixed in advance. Some groups are small (oil has 139 flights). The data has no flights far from maintenance, so the reading cannot be tested with it.

## D26. Test a grid of shares from 1% to 40% instead of three picked values (replaces the share list of D16)

**Decision.** Compute the real-share costs (D22) at 1%, 2%, 3%, 5%, 7.5%, 10%, 15%, 20%, 30% and 40%, besides the data's own 49%. Report the range of shares over which each answer holds, so that a reader can place their own fleet on it (D27). Cost curve plots are kept for 1%, 5% and 10% only; every share is in the CSV files.

**Options considered.**
- Estimate one real share from public data. Lost: the share needs the number of unscheduled repairs per aircraft per year or per flight hour for a training fleet. No public figure was found (searched on 2026-12-26: the dataset's paper, the FAA General Aviation Activity Survey, AOPA and university flight program material). Filling the gap with a guess would present an assumption as data, and one share would hide how much the answer depends on it.
- Keep the three picked shares of D16 (1%, 5%, 10%). Lost: they were picked by hand, and they cannot show where between them the answer changes.
- An evenly spaced grid, for example every 1% up to 40%. Lost: 40 values with little change between neighbours at high shares, and too coarse at low shares, where 1% to 2% is already a doubling.
- A grid evenly spaced on a log scale, from 1% to 40%. Chosen.

**Reason.** The share enters the cost through the weight w = odds(share) / odds(training share) (D16, D22), and for small shares w is almost proportional to the share. Going from 1% to 2% doubles the weight of a missed problem, as going from 10% to about 20% does. Steps of a similar ratio change the decision by a similar amount, so 10 values spaced this way find the points where the cheapest option changes. The grid stops at 1% because there the cutoffs already rest on few training flights (effective ratios of about 0.05 to 1, D22), and it stops at 40% because the data's own 49% is the main result. The share is a fact about a fleet, not a setting to tune, so no value in the grid is "best": the aim is to show the answer at every plausible share.

**Limits.** The grid points are still a choice; between two points the answer is read from its neighbours. Written before the rerun. The costs at 1%, 5% and 10% had already been seen (D22).

## D27. Translate each share into flight hours between unscheduled repairs

**Decision.** For each share, report the flights and flight hours between two unscheduled repairs of one aircraft: flights = b / share and hours = b x L / share (`reporting.repair_interval_table`, `results/repair_intervals.csv`). b is the average number of flights in the 2 days before a repair and L the mean flight length, both counted in this dataset: b = 5,602 before flights / 1,386 repairs = 4.04, and L = 1.53 hours. At 5% this gives about 124 flight hours between repairs.

The number of repairs comes from the header column `number_flights_before`, which the authors do not define. It was checked against the data before use. (a) Its mean is 1.46 on flights 1 day before maintenance and 2.28 on flights 2 days before, so it grows with distance from the repair. (b) The counts fall from value 0 to value 4 (1,386, 1,221, 1,126, 1,009, 859), which must happen if each value counts one more flight back from the repair. (c) The 1,386 repairs are fewer than the 2,111 repairs of all 36 types in the full dataset (S12). So value 0 marks the last flight before a repair, and the number of flights with value 0 is the number of repairs seen. One before flight has the value -1; it is counted as a before flight but not as a repair.

**Options considered.**
- Flying days between repairs (2 / share). Lost: it assumes each aircraft flies the same amount every day it flies, and maintenance records count flight hours, not flying days.
- Unscheduled repairs per aircraft per year, from the FAA survey's yearly hours for instructional piston single-engine aircraft. Added as a second, descriptive unit in D30, not as a replacement: it brings in a national average from outside this fleet.
- A generic flights-per-day figure from maintenance practice. Lost: no source was found, and the dataset gives its own count.
- Flight hours from the dataset's own counts. Chosen.

**Reason.** Aircraft used for flight instruction for hire are inspected every 100 hours of time in service (14 CFR 91.409(b), S17), so flight hours are the unit in which maintenance is planned. Every input comes from this dataset.

**Limits.** The data stores at most 5 flights before each repair, so b, and with it the hours, are lower bounds. A repair with no flight in the 2 days before it leaves no trace; counting such repairs would lower b and the hours. The two errors go in opposite directions and their sizes are unknown. Only the 19 repair types in the subset count as repairs. Written before the rerun.

## D28. Report the decisions per 1,000 flights, not only the cost

**Decision.** For every rule (both models, always inspect, never inspect), every share and R = 5, 10, 20, 50 and 100, report per 1,000 flights: problem flights, flights inspected, problems caught, problems missed, false alarms and cost, as the mean and range across seeds (`reporting.decisions_per_1000`, `results/decisions_per_1000.csv`).

**Options considered.**
- Cost only. Lost: a cost in units of one false alarm does not say what happens to the fleet. A manager acts on how many aircraft go to the hangar and how many problems get through.
- Counts on the 11,446 flights only. Lost: at an assumed share these flights do not exist; expected counts per 1,000 flights at that share do.
- Counts per 1,000 flights. Chosen.

**Reason.** The counts are the decisions themselves, and 1,000 flights is a scale a reader can picture. Cost = R x missed + false alarms on the same row, so the link between decisions and cost is visible.

**Limits.** At an assumed share the counts are expected values: the share times the miss rate and false alarm rate measured on this data, with the same assumption as D22. Written before the rerun.

## D29. Test whether the cost differences are larger than chance (blocks, splits and reading rule replaced by D34)

**Decision.** A paired block bootstrap of the cost difference between two rules, on the main split (`significance.bootstrap_cost_differences`, `results/significance.csv`). Each model's test-fold decisions are kept fixed and averaged over the 5 seeds. The test flights are resampled in blocks, one block being one maintenance type within one of the authors' folds (95 blocks), 4,000 times. Both rules are scored on the same resampled flights. The output is the difference on all flights, its 95% percentile interval and a two-sided p-value, for three comparisons: gradient boosting against logistic regression, gradient boosting against the cheaper of "always inspect" and "never inspect", and logistic regression against that cheaper rule.

**How the result will be read, fixed before any interval is seen.** The main question is answered at R = 50 (the Scania reference, D5) at each of the 11 shares (the data's own and the 10 of D26). A rule is called significantly cheaper than another at a share when the Holm-adjusted p-value over the 11 shares is below 0.05. When it is not, the README says the difference cannot be told apart from chance with this data. Intervals at other cost ratios are shown as description and are not called significant.

**Options considered.**
- Count the seeds in which one model is cheaper (used until now). Lost: it shows stability over the random steps of training only, not over which flights happen to be in the data.
- Resample single flights. Lost: flights close to the same repair are not independent, so the interval would be too narrow.
- A paired t-test over the 5 test folds. Lost: 5 values of unequal size give almost no power.
- Resample whole maintenance types (19 blocks). Lost: few blocks make the interval unstable, and the types differ in size by about 40 times.
- McNemar's test on the decisions. Lost: it counts disagreements, not cost, and a missed problem and a false alarm have different costs.
- Block bootstrap over maintenance type x fold, 4,000 resamples. Chosen.

**Reason.** It measures uncertainty in the quantity the question is about, the cost difference, and it respects the grouping the data allows (D12). 4,000 resamples give p-values down to 0.00025, finer than the 0.0045 the smallest of 11 Holm-adjusted tests needs.

**Limits.** The models and cutoffs are not refit, so variation from training enters only through the 5 seeds, which are averaged. The cheaper rule is chosen inside each resample, which makes that rule slightly cheaper on average than any fixed rule, so the comparisons against it lean against the models. Blocks may not keep every repair's flights together (UNVERIFIED, D12), and one aircraft's flights fall in many blocks, so the interval may still be too narrow. The test covers the main split only. Written after the point estimates at 1%, 5%, 10% and 49% were seen, before any interval was computed.

## D30. Unscheduled repairs per aircraft per year, from FAA survey data (a descriptive unit only)

**Decision.** Beside flight hours between repairs (D27), describe each share as unscheduled repairs per aircraft per year: repairs per year = H / (flight hours between repairs), with H = 348 flight hours per year. H is 4,445,582 hours flown in instructional use by one-engine piston aircraft, divided by 12,763 active one-engine piston aircraft whose primary use is instructional, both for 2018, from the FAA General Aviation and Part 135 Activity Survey as reprinted in GAMA's 2019 Databook, tables 2.2 and 2.3 (S18). At a 5% share this gives about 124 flight hours, or about 2.8 unscheduled repairs per aircraft per year. The conversion is done in `docs/results.md` and the README from `results/repair_intervals.csv`, not inside the run.

**Why it is descriptive only.** No result uses it. Costs, cutoffs, break-even ratios and the significance test depend only on the share, and this conversion changes only the words used to describe a share. It cannot be used to pick the real share either: that would need the number of unscheduled repairs per aircraft, which no public source gives (D26). Its value is that "repairs per aircraft per year" is a unit every maintenance manager knows.

**Options considered.**
- Make it a required input. Lost: no part of the analysis needs it, and making it required would put an outside national average inside the results.
- Leave it out. Lost: it is public data, and it gives the most familiar unit.
- Read H from the FAA site directly. Lost for now: the FAA site refused automated downloads (HTTP 403 on 2026-12-26). GAMA's databook reprints the same survey tables with "Source: FAA Survey".
- A descriptive conversion with its source and its mismatches stated. Chosen.

**Reason.** It answers "what does this share mean for my fleet" in the unit a manager uses, while keeping every result independent of outside figures.

**Limits.** H is an approximation, not a published average, for two reasons. The hours in table 2.3 are grouped by actual use, while the aircraft in table 2.2 are grouped by primary use, so the numerator includes instruction flown by aircraft used mainly for something else, and leaves out other flying by instructional aircraft. And it is a national average over all instructional one-engine piston aircraft, not this flight school's fleet, which may fly more or less. The survey year (2018) need not match the years of the dataset, which the paper does not give. The survey's standard errors are 2.9% on the hours and 1.6% on the aircraft count. Written before the rerun's results were seen.

## D31. Each flight is scored on its own (checked in D35)

**Decision.** Every problem flight that is not inspected counts as one missed problem, and every healthy flight that is inspected counts as one false alarm, even when several flights come before the same repair.

**Options considered.**
- Score each repair once: a repair counts as caught if any of the flights before it is inspected. Lost: the data has no repair ID (D12), so flights cannot be linked to their repair. `number_flights_before` gives a flight's position before a repair, not which repair it belongs to.
- Score each flight. Chosen.

**Reason.** The decision is made before each flight: inspect or fly. The dataset's own benchmark also classifies single flights (docs/published_benchmark.md).

**Limits.** In practice, an inspection that finds the fault stops the later flights from flying with it. Scoring flights one by one ignores this: catching an early flight still leaves the later flights counted as missed, and each caught flight counts as a separate saving. How this changes the comparison between the two models is not known. Written before the rerun's results were seen.

## D32. Future information (look-ahead bias) (checked in D33; restated with the leakage distinction in D37)

**Decision.** Record how look-ahead bias, using information from after the moment of a decision, is and is not controlled. Controlled: each flight's features come only from that flight's own recording, and every fitted step (filling missing values, scaling, model fitting, setting and cutoff choice) uses training folds only (D8, D18, D19). Not controlled: the order in time. The public files have no dates (D12), so a model can be trained on flights flown after the flights it is tested on.

**Options considered.**
- Train on earlier flights and test on later ones. Lost: there are no dates, and nothing in the files shows that the flight index follows time.
- The authors' folds, with the controls above. Chosen (D12).

**Reason.** It removes every source of future information the data allows. The rest cannot be checked with this data.

**Limits.** If the fleet, its sensors or its maintenance practice changed over the years, scores on truly later flights could be lower than reported here. UNVERIFIED. Written before the rerun's results were seen.

## D33. Check whether the flight index follows time or keeps each repair's flights together (its claim about the leave-types-out split is narrowed in D38)

**Decision.** Test the order of the flight index (`Master Index`) directly, and write the result to `results/index_order.csv` on every run (`method_checks.index_order_checks`). Two statistics, each computed within every maintenance type in index order and again after shuffling the flights within each type:
- Outside air temperature (`OAT__mean`, the flight's average). Flights flown on the same days have similar temperatures, and the temperature has a wide spread (1st to 99th percentile: -21.7 to 27.7, units not given by the paper). If neighbouring index values were flights of the same repair or the same season, the correlation of each flight's temperature with the next flight's would be clearly above the shuffled value.
- Countdown. Within one repair, `number_flights_before` counts down to 0. If a repair's flights sat next to each other in index order, consecutive before-repair flights would drop by exactly 1 much more often than after shuffling.

**What it found (computed from the data while writing this entry, before any model rerun).** All types pooled: temperature correlation with the next flight 0.011 in index order against 0.017 shuffled; share of consecutive before-repair flights that drop by 1: 0.164 in index order against 0.158 shuffled. The index carries no sign of time order or of repair order.

**Consequences.**
- Look-ahead bias (D32): a train-on-earlier, test-on-later split is not possible with these files. This is now tested, not only assumed.
- D12's reason is false. D12 chose the authors' folds because "nearby index values are likely to belong to the same event". They are not. The authors' folds are contiguous index blocks within each type, so the flights of one repair are spread over several folds, as in a random split. The scores agree: on the main split and the random split, ROC AUC is 0.7746 and 0.7747 for gradient boosting and 0.7490 and 0.7485 for logistic regression (`results/summary.csv` as committed in f73ebb6). The main split therefore does not meet project rule 2.
- A repair has one maintenance type, so the leave-types-out split (`new_types`) is the only split here that keeps every repair's flights on one side. Its inner folds also hold out whole types (splits.py), so tuning and cutoff choice never see a test repair either. See D34.

**Options considered.**
- Assume the index is in order, as D12 did. Lost: it can be tested, and the test says no.
- Rebuild repairs from the index. Lost: tried in docs/data.md (2,863 rebuilt events, more than the 2,111 in the whole dataset), and this check explains why it fails.
- Test the order with temperature and the countdown. Chosen: both would show order if there were any, and both can be computed from the public files.

**Limits.** Temperature also varies within a day and between airports, so a weak time order could hide under that variation. The countdown check does not depend on weather and gives the same answer. Aircraft are still not known, so even the leave-types-out split can have the same aircraft on both sides.

## D34. The significance test: which split, which blocks and how it is read (replaces D29's blocks and reading rule; its choice of split and reading rule replaced by D38)

**Decision.**
- Run the paired block bootstrap (D29) on two splits: the leave-types-out split and the main split.
- Blocks are whole maintenance types (19 blocks). Blocks of one type within one authors' fold (95 blocks, D29's choice) are also computed and reported, as a less cautious version.
- Holm adjustment at R = 50 across the 11 shares (the data's own and the 10 assumed), within each split, block definition and comparison.
- Reading rule, fixed before any interval was read (no run has written `significance.csv` yet; the earlier check of the bootstrap compared its point estimates with the committed costs): gradient boosting is called cheaper than logistic regression at a share only if, on the leave-types-out split with whole-type blocks, the difference is below zero with a Holm-adjusted p below 0.05 at R = 50. The same rule decides "cheaper than the no-model rule". The main split's result is shown beside it, because it is the published protocol and because the gap between the two shows how much the leakage changes the answer.

**Why the bootstrap needs whole types as blocks.** A bootstrap gives a correct interval only if the resampled blocks are close to independent. Flights of the same repair share an aircraft, an engine state and the same days, so they are not independent. D29 assumed a type within one authors' fold holds a repair's flights. D33 shows it does not: a repair's flights spread over the folds of its type. Only the whole type is sure to contain every flight of a repair. Smaller blocks would split repairs and make the intervals too narrow, which would call differences real when they are not.

**Options considered.**
- Keep the main split as the answer. Lost: D33 shows it behaves like a random split, so the test contains flights from repairs seen in training (project rule 2).
- Use the main split but whole-type blocks. Lost as the answer: blocks fix the interval width, not the leakage inside the scores.
- Claim only when both splits agree. Lost: the main split adds a condition from a split known to leak, which adds no protection.
- The leave-types-out split with whole-type blocks. Chosen.

**Reason.** It is the only option that meets rule 2 and gives intervals that respect how the flights depend on each other.

**Limits.**
- It answers a harder question. Every test flight comes from a maintenance type the model never trained on, while a real fleet mostly sees known types again, so it may understate what a model can do. On the earlier run, gradient boosting's ROC AUC was 0.737 here against 0.775 on the main split.
- 19 blocks give wide intervals. A real difference can fail to reach p < 0.05; that result means "not shown", not "no difference".
- In this split the seed also changes which types are held out together, so the seed-averaged decisions mix model and split variation.
- The models and cutoffs are not refit inside the bootstrap (D29).

## D35. Check per-flight scoring with the catch rate at each position before the repair (the limit on missed repairs is withdrawn in D39)

**Decision.** Report, for each model, share and cost ratio, the share of before-repair flights that are inspected at each position before the repair: 0 is the last flight before the repair, 4 the earliest kept (`results/recall_by_position.csv`, `method_checks.recall_by_position`).

**Why.** D31 scores each flight on its own, while one inspection that finds the fault stops the later flights. Two things follow from the positions without linking flights to repairs:
- How early a model catches problems. If a model catches the earliest flights less often than the last ones, per-flight scoring overstates its value, because the early catch is the one that matters. Equal catch rates at every position mean the per-flight score is not driven by the flights next to the repair.
- A limit on missed repairs. A repair is missed only if all its flights are missed, so the share of repairs missed is at most the miss rate at position 0, as long as every repair kept its last flight (1,386 flights have position 0, one per repair seen, D27).

**Options considered.**
- Score per repair. Lost: no repair ID (D12, D33).
- Leave D31's limit as a statement only. Lost: part of it can be measured.
- Catch rate by position. Chosen.

**Limits.** It shows how scores vary with position, not the per-repair cost itself. Position 4 is the earliest flight kept in the data, not necessarily the first flight with the fault. Written before the rerun.

## D36. Check the real-share reweighting with flights 2 days after a repair

**Decision.** The costs at assumed shares (D16, D22) use the false alarm rate measured on all healthy flights, which are flights 1 or 2 days after a repair. A real fleet's healthy flights are mostly many days from any repair. Check this assumption two ways, on every run:
- `results/healthy_score_drift.csv`: ROC AUC of the scores of flights 2 days after a repair against flights 1 day after, per split, model and seed. 0.5 means no difference.
- `results/real_share_sensitivity.csv`: the cost at each assumed share computed twice, with the false alarm rate from all healthy flights (this repeats `real_share_costs.csv`) and from the flights 2 days after only. Cutoffs stay as chosen in training.

**Reading rule, fixed before the rerun.** If the sign of the gradient boosting minus logistic regression difference is the same with both false alarm rates at a share, the conclusion at that share does not depend on this assumption over the range the data can show. If the sign changes, the README reports that share as depending on the assumption.

**How it relates to the main question.** At assumed real shares, healthy flights make up 60% to 99% of all flights, so the false alarm rate decides most of the cost. If healthy flights far from a repair score differently, the answer to "which model is cheaper" at real shares could change. This check is not a separate study of the 1-day and 2-day groups; it tests the one assumption the real-share answer rests on.

**Options considered.**
- Assume no drift, as D22 did. Lost: it can be partly checked.
- Measure on flights far from a repair. Lost: the data has only flights within 2 days of a repair.
- The 2-day against 1-day comparison. Chosen.

**Seen before writing.** On the saved predictions of the earlier run, the main-split ROC AUC of 2-day against 1-day flights was 0.472 (gradient boosting) and 0.476 (logistic regression): flights 2 days after scored slightly lower, which means slightly fewer false alarms. The cost comparison under the rule above has not been computed.

**Limits.** 2 days is still close to a repair. A trend from day 1 to day 2 says nothing certain about day 30. 1,562 flights are 2 days after a repair, so the 2-day false alarm rate is less precise than the full one.

## D37. Look-ahead bias and leakage are two separate problems

**Decision.** Keep the two apart in every document, and check each on its own terms.
- Look-ahead bias: a decision uses information that would not exist yet when the decision is made.
- Leakage: the test data shares information with the training data, here flights of the same repair or the same aircraft on both sides.

Look-ahead bias does not cause the leakage problem found in D33. The leakage comes from how the authors' folds were drawn. The look-ahead checks below come from what each model input is.

**Look-ahead checks, one by one.**
1. Model inputs. Each flight's 162 features are computed from that flight's own recording only (D3, docs/data.md). The recording is complete when the decision about the next flight is made.
2. Columns that come from the future repair. The label, `days_from_maintenance`, `number_flights_before`, the maintenance type and group, and the folds are all known only once the repair has happened. None of them is a model input. `align_inputs` now refuses to run if any metadata column appears among the features, with a test. Before this change it was true but not enforced.
3. Fitted steps. Filling missing values, scaling, model fitting, settings and cutoffs are fit on training folds only (D8, D18, D19).
4. How the flights were chosen. The dataset keeps only flights within 2 days of an unscheduled repair, and it picked them using the repair dates. A live system would not know them. This is why the share of problem flights here (49%) is far above a real fleet's. It is handled by the costs at assumed shares (D16, D22) and checked in D36.
5. Time order. Not checked: the files have no dates and the index has no time order (D33), so a model can be trained on flights flown after its test flights. This is not leakage, because no test flight's own information enters training. The risk is different: if the fleet, its sensors or its maintenance changed over the years, scores on truly later flights could be lower. UNVERIFIED.

**Options considered.**
- Treat both under one heading, as D32 and D33 did. Lost: it hid which check covers which risk.
- Separate them and enforce check 2 in code. Chosen.

**Limits.** Check 5 cannot be done with the public files.

## D38. Keep the main split as the answer; the leave-types-out split is a robustness check (replaces D34's choice of split and reading rule)

**Decision.** The main question is answered on the main split (the authors' folds), as in D12. The leave-types-out split is reported beside it as a robustness check. The bootstrap keeps whole maintenance types as blocks on both splits (D34). Reading rule, fixed before any interval was read (no run has written `significance.csv` yet):
- Gradient boosting is called cheaper than logistic regression at a share if, on the main split with whole-type blocks, the difference is below zero with a Holm-adjusted p below 0.05 at R = 50. The same rule decides "cheaper than the no-model rule".
- If the leave-types-out split at that share shows a difference with the other sign, or a Holm-adjusted p of 0.05 or more, the README says the advantage was not shown on problem types the model never trained on.

**Why the main split (the user's decision, with the reasons recorded).**
- No split can be shown to keep repairs apart. That would need a link from each flight to the repair carried out, and the files have none. The leave-types-out split keeps a repair's flights together only if every repair is listed under one maintenance type. A visit that fixed two problems could be listed under both, and the same aircraft can be in both training and test data. Neither can be checked. D33 stated this too strongly.
- It answers the question a fleet faces. A fleet mostly sees the same problem types again. The leave-types-out split tests only problem types never seen in training, which is a different, harder question.
- It is the protocol of the published benchmark, so the results can be compared.

**Why the leave-types-out split is still reported.** Leakage, if present, helps the model that can learn more detail from the training flights, which is gradient boosting. If its advantage holds on problem types it never trained on, leakage is not the whole explanation. If it does not hold, the advantage may depend on seeing the same repairs or problem types in training. Either result is reported.

**Why whole-type blocks also on the main split.** Every repair lies inside one type (with the caveat above), whatever the split. Blocks that cut through repairs would make the interval too narrow.

**Options considered.**
- The leave-types-out split as the answer (D34). Lost: it cannot be shown to remove leakage without repair links, and it answers a harder question than the one asked.
- The main split as the answer, with no robustness check. Lost: the leakage risk shown in D33 would go unmeasured.
- The main split as the answer, and the leave-types-out split as a check. Chosen.

**Limits.** The main split's scores may include leakage: its scores match the random split's (D33). How much leakage changes the comparison between the models is not known. The robustness check shows whether the conclusion depends on it, not the size of the leakage.

## D39. Withdraw the limit on missed repairs; keep the catch rate by position as a lead-time description (replaces part of D35)

**Decision.** Remove the statement that the share of missed repairs is at most the miss rate at position 0. Keep `results/recall_by_position.csv` only as a description of lead time: how often each model inspects a flight, by how many flights it comes before the repair. Lead time means how early before a repair a problem is flagged.

**Why the limit is withdrawn.** It made a statement about repairs without a link from flights to repairs.
- It assumed that every repair kept exactly one last flight in the data. This cannot be checked.
- It said nothing useful. Catching a problem on the last flight before a repair that was carried out anyway saves little, and the concern in D31 is about costs per repair, which the limit does not measure.

**What the position table can and cannot say.** `number_flights_before` is a fact about each flight, recorded by the dataset authors from the repair records. So catch rates by position need no repair link. They show whether a model flags early flights as often as the last ones. They do not give a cost per repair, and they do not change the answer to the main question, which is scored per flight (D31) because the decision is made before each flight.

**Options considered.**
- Keep the limit. Lost: it rests on an unchecked assumption and measures nothing a manager needs.
- Drop the position table too. Lost: it needs no repair link, and it tells a manager how early each model flags a problem.
- Withdraw the limit and keep the table as a description. Chosen.

**Limits.** Position 4 is the earliest flight kept in the data, not the first flight with the fault.

## D40. How the significance result is read (written after the result was seen, by the rule fixed in D38; what the signal is, questioned in D42)

**Result, read by the D38 rule.** Main split, whole-type blocks, R = 50 (a missed problem costs 50 false alarms), Holm-adjusted across the 11 shares (`results/significance.csv`):
- Gradient boosting makes cheaper decisions than logistic regression at assumed shares of 1%, 5% and 7.5%. Per 1,000 flights, it saves 22.7 false alarms' worth of cost at 1% (95% interval 12.9 to 33.5, adjusted p 0.014), 67.5 at 5% (50.6 to 98.8, adjusted p 0.003) and 110.3 at 7.5% (73.8 to 127.3, adjusted p 0.003).
- At the data's own share (49%) and at 2%, 3%, 10%, 15%, 20%, 30% and 40%, a difference is not shown. That means the data cannot tell the two models apart there. It does not show that they are equal.
- Robustness check (leave-types-out split): at 5% and 7.5% it agrees (adjusted p 0.003 and 0.010). At 1% it does not (adjusted p 0.18), so at 1% the advantage was not shown on problem types the model never trained on.
- Against the cheaper of "always inspect" and "never inspect": gradient boosting is cheaper at 1%, 2%, 3% and 5% (adjusted p 0.032, 0.003, 0.003, 0.032); logistic regression only at 2% and 3%.

**Checks of the assumptions.**
- Reweighting (D36): the sign of the difference between the models is the same with false alarms from all healthy flights and from flights 2 days after a repair, at all 10 shares. Flights 2 days after scored slightly lower than flights 1 day after (ROC AUC 0.466 to 0.477 on the main split). By the D36 rule, the conclusion does not depend on that assumption over the range the data can show.
- Lead time (D39): at 5%, gradient boosting inspects 92.9% to 93.6% of problem flights at every position from 4 flights before the repair to the last one, and logistic regression 89.4% to 90.5%. The per-flight result is not driven by the flights next to the repair.
- Blocks (D34): with the smaller type-within-fold blocks, 10% would also count (adjusted p 0.003). This is why the block choice was fixed before the result; the reading uses whole types.

**Plain answer to the main question.** If problem flights are 5% to 7.5% of a fleet's flights and a missed problem costs 50 times a false alarm, the complex model makes cheaper decisions than the simple one, beyond chance, and this holds on problem types it never trained on. At the other shares tested, the data cannot separate them.

**Limits of this reading.** The shares where the difference is shown are not all next to each other (1%, then 5% and 7.5%, not 2% and 3%). Each share gets its own cutoffs, chosen in training, and 19 blocks give wide intervals, so a small change in cutoffs can move a share across the line. The real share of this fleet is not known (D26), so the answer depends on which share applies. Only R = 50 is tested.

## D41. Why the data cannot tell the two models apart at most shares (written after the results were seen)

D40 found a difference at 1%, 5% and 7.5% only. This entry records why the other shares show none. There are three separate reasons. The numbers are from the main split at R = 50 (`results/decisions_per_1000.csv`, `results/low_score_likelihood_ratio.csv`).

**Reason 1. At high shares both models inspect almost every flight, so their decisions are the same.** Skipping an inspection lowers the expected cost only where problem flights are rare enough. With share s and cost ratio R, the likelihood ratio among the skipped flights must be below (1 - s) / (R x s). The likelihood ratio is the share of all problem flights that fall in a group divided by the share of all healthy flights that fall in it. At R = 50 that limit is 1.98 at 1%, 0.98 at 2%, 0.65 at 3%, 0.38 at 5%, 0.25 at 7.5%, 0.18 at 10%, 0.08 at 20%, 0.03 at 40% and 0.021 at the data's own 49% (`fault_checks.skip_limit`). Inspected flights per 1,000:

| Share | Gradient boosting | Logistic regression |
|---|---|---|
| 1% | 115 | 134 |
| 5% | 679 | 662 |
| 10% | 865 | 1,000 |
| 20% | 957 | 1,000 |
| 49% (data) | 996 | 1,000 |

Logistic regression inspects 999.5 of 1,000 flights at 10% and above. At the data's own share both are within 4 flights of "always inspect". Two rules that make the same decisions have the same cost. This is not a failure of the test. It follows from how well the scores separate the two classes (ROC AUC about 0.75 to 0.78).

**Reason 2. Gradient boosting's whole advantage comes from a small group of flights it scores as clearly healthy.** Likelihood ratio among the lowest-scored flights (mean over 5 seeds):

| Lowest share of scores | Gradient boosting | Logistic regression |
|---|---|---|
| 1% | 0.038 | 0.43 |
| 2% | 0.052 | 0.43 |
| 5% | 0.072 | 0.30 |
| 10% | 0.12 | 0.26 |

Logistic regression never reaches a group where problems are rarer than about 1 in 4 relative to healthy flights. So it can skip few flights once the limit falls to about 0.26 (0.25 at 7.5%) and none at 10% and above (limit 0.18). Gradient boosting can skip a few flights down to a limit of about 0.04. The two models differ only at shares where that small group is worth skipping and logistic regression has nothing comparable. That is about 5% to 10%.

**Reason 3. At low shares the differences are small next to the uncertainty from 19 maintenance types.** At 2% and 3% the two models inspect a similar number of flights (315 against 328, and 490 against 440 per 1,000). The difference in cost is a few false alarms per 1,000 flights. The 95% intervals come from resampling 19 whole types (D34, D38), so they are wide, and a difference that size is not shown.

**What this means.** The tie at high shares is a property of a weak score, not a lack of data. More flights of the same kind would not change it. Only a score that separates the classes better can make skipping worthwhile at higher shares. D42 to D44 look at what the scores detect and at better inputs.

## D42. The main risk: the models may detect a change made at the shop visit, not a developing fault (written after the results were seen; the oil figures by position are replaced by D50 and corrected in D52)

**What was found.** Oil pressure (95th percentile over a flight, `results/oil_step_by_type.csv`) is about 71.7 before a repair and about 73.1 after it, a step of 1.43. Oil pressure alone separates before from after with ROC AUC 0.654. The step has the same size across repair types that have no physical link to oil pressure:

| Repair type | Step (after minus before) | ROC AUC of oil pressure alone |
|---|---|---|
| Intake gasket leak | +1.63 | 0.66 |
| Rocker cover leak | +1.66 | 0.70 |
| Baffle crack | +1.81 | 0.71 |
| Baffle screw | +1.10 | 0.66 |
| Engine failure | -0.22 | 0.51 |
| Engine run rough | +0.13 | 0.50 |
| Engine/propeller overspeed | +0.19 | 0.50 |
| Pilot-noticed issue | -0.31 | 0.48 |

Before the repair, oil pressure does not move from 4 flights before to the last flight (71.69 to 71.75). It steps up after the visit. The types with no step are also the types the models detect at chance level (ROC AUC 0.45 to 0.56 for engine failure, run rough, overspeed and pilot-noticed, `results/auc_by_type_summary.csv`).

Exploratory checks with fixed model settings (not the nested pipeline) pointed the same way (confirmed in the full pipeline in D47). Gradient boosting reached ROC AUC 0.715 with the 14 oil features alone. With every feature except oil it reached 0.601, and logistic regression 0.596, so the gap between the models closed. These numbers came from one-off scripts. D43 repeats the comparison in the full pipeline.

**Why this is a risk.** A loose baffle screw has no way to change oil pressure. A step of the same size across unrelated repairs, with no trend before it, points to something done at the visit itself. Possible causes are an oil and filter change or a replaced sensor. None of this can be checked: the release has no work orders (UNVERIFIED). Intake gasket (4,310 flights) and rocker cover (2,260) make up 57% of the data, and both show the step.

If this is right, the models mostly answer "has this aircraft just been to the shop?" and not "does this engine have a fault?". The cost savings in D40 would then come partly from a timing pattern the maintenance schedule already knows. A model like that would not catch a fault on an aircraft that is not near a shop visit.

**How the leave-types-out check can be passed without detecting a fault.** D38 used the leave-types-out split to ask whether the advantage holds on problem types the model never trained on. A change made at every visit is shared by all types. A model that learns it passes the check on new types without learning anything about any fault. So passing that check does not by itself show fault detection. D40's sentence "this holds on problem types it never trained on" stays true as a measurement. It does not show the model detects those faults.

**What was not concluded.** A fault and a visit change can both produce a step at the repair. The data cannot separate them for one flight. The pattern across types is the evidence, and it is indirect. The oil cooler type (75 problem flights) may carry a real oil signal.

## D43. Fix what the models are given: three feature sets, with reading rules fixed before the runs

**Decision.** Run the full pipeline (nested cross-validation, 5 seeds, thresholds chosen in training) on three feature sets and compare them:
1. `all`: the 162 whole-flight features (the current run, repeated so every output comes from the same code).
2. `no_oil`: the same without the 14 oil pressure and oil temperature features (148 columns).
3. `steady_no_oil`: 34 features from steady cruise only, without oil sensors, including cylinder-to-cylinder comparisons (D44).

Commands: `uv run amp run --feature-set no_oil --schemes main new_types` and the same with `steady_no_oil`. They write to `results/feature_sets/NAME/`. `uv run amp compare` then writes `results/feature_set_significance.csv` and `results/feature_set_metrics.csv`.

**Options considered.**
- Keep all features (the status quo). Loses: it cannot tell whether any signal exists beyond the oil step (D42).
- Remove the oil step by adjusting oil pressure for "after a visit". Loses: whether a flight follows a visit is the label itself. Using it would put the answer in the inputs (leakage, rule 2).
- Compare each aircraft with its own earlier flights. This is how an engine trend monitoring program works. Loses: the release has no aircraft ID.
- Swap in another model (XGBoost, random forest). Loses: it would learn the same oil step. The limit is in the inputs, not in model capacity.
- A sequence model on the per-second data. Loses: hours of CPU time per run, and it would also learn the step unless oil is removed.
- Drop oil, and separately build features from how the faults show up in the engine sensors. Chosen. Dropping oil is the smallest change that removes the step. The steady-cruise set also removes the flight-phase and cold-start differences, which no whole-flight summary can.

**Why the random split is left out of the two new runs.** It checks whether the flight index carries time or repair order (D33). That is a property of the data, not of the features, and the `all` run still includes it.

**Reading rules, fixed before the runs.**
- The main question for each feature set uses the D38 rule: main split, whole-type blocks, R = 50, Holm-adjusted across 11 shares, difference shown where adjusted p < 0.05. `p_holm_all_sets` (Holm across all three sets) is also reported, for a reader who asks whether any set shows a difference.
- "Gradient boosting's advantage depends on the oil signal" is read if a share shows a difference with `all` and not with `no_oil`.
- "Signal other than the visit step exists" is read for a feature set if its main-split ROC AUC is above 0.5 for every seed and the build-up check (D46) has a lower 95% bound above 0.5.
- No feature set replaces `all` as the reported answer after its result is seen. All three are reported side by side.

**Limits.** Dropping oil also drops any real oil fault (the oil cooler type, 75 problem flights, 1.3%). Other sensors may still carry visit changes that the data cannot reveal. The steady-cruise limits were chosen by me (D44). The three runs add tests, which `p_holm_all_sets` accounts for.

## D44. How steady cruise is defined and which features come from it

**Decision.** A second counts as steady cruise when engine RPM is at least 2,000, indicated airspeed is at least 65 kt, the median vertical speed over a centred 30-second window is within 300 ft/min, and RPM varied by at most 150 over the previous 60 seconds (`operating_state.py`). From those seconds, each flight gets 34 features:
- steady seconds and the steady share of the flight;
- mean RPM, airspeed, altitude, outside air temperature and fuel flow, as context;
- spread (standard deviation) of RPM, fuel flow and normal acceleration;
- mean exhaust gas temperature (EGT) and cylinder head temperature (CHT) of each of the 4 cylinders;
- the spread between the hottest and coolest cylinder in the same second (mean and 95th percentile), for EGT and for CHT;
- each cylinder minus the mean of the four in the same second, for EGT and CHT;
- the spread of each cylinder's EGT over time.

**Why steady cruise.** The whole-flight features mix taxi, climb, cruise and descent, and they include the cold start. Two flights can then differ because of how they were flown or the weather, not because of the engine. Instruction flights vary a lot in this. Steady cruise compares like with like.

**Why cylinder-to-cylinder comparisons.** Without an aircraft ID, no flight can be compared with the same engine's earlier flights. The four cylinders of one engine in the same second share the weather, altitude and power setting. A difference between them is more likely to come from that engine. Expected fault signatures: a missing or damaged baffle lets cooling air bypass the cylinder fins and degrades cooling (S19), so the cylinder it cools may run a higher CHT (that last step is not stated by the source). An intake leak lets extra air into one cylinder, which leans its mixture and changes its EGT (UNVERIFIED). A misfiring cylinder shows a low or unsteady EGT (UNVERIFIED).

**How the limits were chosen.** Coverage only, before any model was fit on these features. On every fifth flight, a first rule with RPM 2,100, airspeed 70 kt, vertical speed 250 ft/min, RPM range 75 and a 120-second hold left 53% of flights with no steady second. Most of the loss came from the hold and the tight RPM range, because instruction flights rarely hold one power setting for long. The chosen rule leaves 490 of 11,446 flights (4.3%) with no steady second. Those flights get NaN, which the pipeline imputes with values from the training data only.

**Options considered.** Whole-flight features with the cold start trimmed: loses because climbs, descents and manoeuvres stay mixed in. A tighter steady rule: loses half the flights. Per-phase features (climb, cruise, descent): more columns and more choices to tune, for a first test.

**Limits.** The share of flights with no steady second differs a little by label: 3.8% after a repair and 4.8% before. So the steady share itself carries a small amount of label information that is not engine condition. The cylinder spread is missing on 8.9% of flights (the 540 flights with one CHT sensor, plus flights with no steady second). Sensor faults are kept as recorded, as in the whole-flight features: 539 of 20.6 million steady seconds have an EGT at or below zero, in 14 flights. The thresholds are my choice and were not tuned on results.

## D45. Unequal severity: a missed engine or cylinder problem costs more

**Decision.** Repeat the cost comparison with a heavier cost for missed problems in the severe class. The severe class is maintenance group "engine" or "cylinder" (the dataset's own `hierarchy` column). Other groups are baffle, oil and other. With severity weight k, a missed severe problem costs k x R, any other missed problem costs R, and a false alarm costs 1. k is 1 (the main cost), 3 or 10. Each model's threshold is chosen again for each k on the inner out-of-fold predictions only (`severity.py`, `results/severity_costs.csv`, `results/severity_summary.csv`). The miss rate is reported separately for each class, at the data's share and at assumed shares of 1%, 5% and 10%.

**Options considered.**
- One cost for every miss (the current method). Loses: a missed engine failure and a missed baffle screw are not equally costly to a maintenance manager.
- A separate weight for each of the 19 types. Loses: 19 numbers I would have to invent, with no source.
- Two classes from the dataset's own group column, with the weight swept over 1, 3 and 10. Chosen. The split is not my judgment of each type, and sweeping the weight shows how much the answer depends on it.
- Scale the weights so the average cost of a miss stays R. Loses: it hides that severe misses raise the stakes, and R is already swept.

**Why the decision does not use the type.** Before the inspection the type of problem is not known. The type is used only to weight the cost when choosing the threshold in training and when scoring the test folds.

**What is reported and what is not.** Costs and miss rates by class, with the mean, minimum and maximum across seeds. No significance test is added. One test family (D38) is the answer to the main question, and more tests would raise the number of chance findings.

**Limits.** The group labels are coarse. "Engine seal/tube/bolt loose" is in the engine group but may be minor. "Intake gasket leak" is in "other" but can make an engine run rough. The weights 3 and 10 are assumptions. The models detect engine types at near chance level (D42), so a heavier weight is expected to push both models towards inspecting more.

## D46. A test the shop visit cannot pass: does the score rise as the repair gets closer?

**Decision.** Among flights before a repair only, compare the scores of the last two flights before the repair (`number_flights_before` 0 and 1) with flights 4 and 5 before it (3 and 4). Position 2 is left out so the groups do not touch. Report the ROC AUC of the seed-averaged score, its range over seeds, and a 95% interval from resampling whole maintenance types (`fault_checks.buildup_check`, `results/buildup_check.csv`).

**Why this test.** No shop visit happens between these flights. A change made at the visit, such as an oil change, cannot make them differ. If a fault develops, the flights closest to the repair should score higher.

**Reading rule, fixed before the feature-set runs.** A sign of a developing fault is read when the lower 95% bound is above 0.5.

**Limits.**
- A fault present at the same level on all five flights gives no rise. So no rise does not show the models miss the fault.
- The authors do not define `number_flights_before`. D27 checked against the data that 0 marks the last flight before a repair. It also agrees with the days: position 0 is 78% day -1, and position 4 is 63% day -2.
- Other things change with position. In the whole-flight data the share of cold starts is about 30% at position 0 and 41% at position 4 (an exploratory count). That can move a whole-flight score without any fault. The steady-cruise set leaves out the start of the flight.
- For the `all` set, this result was seen before the rule was written: ROC AUC 0.531 for gradient boosting (95% interval 0.520 to 0.554) and 0.532 for logistic regression (0.519 to 0.552) on the main split. For `all` it is a description, not a test fixed in advance. For `no_oil` and `steady_no_oil` the rule was fixed first.

## D47. Result without the oil features, read by the D43 rules (written after the result was seen)

`results/feature_sets/no_oil/`: the full pipeline on the 148 features left after removing oil pressure and oil temperature. Main split, R = 50, whole-type blocks, Holm across 11 shares (D38), unless stated.

**1. Most of the separation came from oil.** ROC AUC on the main split falls from 0.775 (gradient boosting) and 0.749 (logistic regression) with all features to 0.596 (seed range 0.594 to 0.598) and 0.594. On the leave-types-out split it is 0.575 and 0.583. ROC AUC 0.5 is chance, so about two thirds of the separation above chance came from the 14 oil features (65% for gradient boosting, 62% for logistic regression).

**2. Gradient boosting's advantage depends on the oil signal (D43 rule met).** With all features, gradient boosting was cheaper at 1%, 5% and 7.5% (D40). Without oil, none of those shares shows gradient boosting cheaper. Instead it is a little more expensive than logistic regression at three shares:

| Share | Gradient boosting minus logistic regression, per 1,000 flights | 95% interval | Adjusted p |
|---|---|---|---|
| 7.5% | +2.8 | +1.1 to +7.1 | 0.015 |
| 10% | +2.2 | +0.9 to +5.7 | 0.018 |
| 15% | +3.0 | +1.6 to +6.3 | 0.003 |

The unit is the cost of one false alarm. With the extra Holm step across all three feature sets (`results/feature_set_significance.csv`), 7.5% and 15% still count (0.045 and 0.008) and 10% does not (0.056). The `all` set's advantages at 1%, 5% and 7.5% also survive that step (0.045, 0.008, 0.008). On the leave-types-out split, gradient boosting is more expensive at the data's share and at every share from 5% to 40% (adjusted p 0.003 to 0.009).

**3. Why the advantage went away (reason 2 of D41).** Gradient boosting's group of clearly healthy flights is gone. Among its lowest 1% of scores, the likelihood ratio is now 0.31, against 0.038 with oil. Logistic regression's is 0.48. Neither model has a group pure enough to skip at most shares.

**4. Both models now make close to the same decisions as a rule with no model.** Per 1,000 flights at R = 50:
- at 1%, gradient boosting inspects 20 and logistic regression 11. That is close to "never inspect", and the cost (501) is about the same as never inspecting (500);
- at 3%, both inspect 872;
- from 5% upward, both inspect 980 or more, close to "always inspect".

A model is cheaper than the better of the two no-model rules only at 2% (gradient boosting saves 126 false alarms' worth per 1,000 flights and logistic regression 130, both adjusted p 0.003), and for gradient boosting also at 3% (26, adjusted p 0.0495).

**5. What the remaining signal looks like.** The top features of both models are electrical current (amp1 and amp2), outside air temperature, RPM, airspeed, and the minimum cylinder head temperatures (`results/feature_sets/no_oil/top_features.csv`). Outside air temperature reflects the weather on the day of the flight. Minimum cylinder head temperature reflects a cold start. Electrical current may reflect the battery and charging state, which could also change at a shop visit (UNVERIFIED). None of these is a direct sign of the faults in the data. Engine-group problems are detected at ROC AUC 0.54 (gradient boosting) and 0.55 (logistic regression).

**6. The build-up check (D46).** Gradient boosting 0.545 (95% interval 0.529 to 0.562) and logistic regression 0.531 (0.520 to 0.547). Both lower bounds are above 0.5, and ROC AUC is above 0.5 for every seed, so the D43 rule "signal other than the visit step exists" is met. One limit applies: these whole-flight features include cold-start minimums, and cold starts are less common close to the repair (D46). So this rise cannot be separated from a change in how the flights started.

**7. Severity (D45).** Without oil, a heavier cost for missed engine and cylinder problems does not change the reading at the data's share or at 5% and 10%: both models already inspect almost every flight. At 1% with weight 10, both move to inspecting far more flights (false alarm rate 67% for gradient boosting and 60% for logistic regression) and still miss 21% and 28% of engine and cylinder problems.

**Plain reading.** The complex model's cost advantage came from the oil-pressure step at the shop visit. Without the oil features, the simple model is as cheap or slightly cheaper, and both models make close to the same decisions as "always inspect" or "never inspect". This supports the D42 risk. It does not prove that no fault signal exists in the other sensors.

## D48. Result with steady-cruise features without oil, read by the D43 rules (written after the result was seen)

`results/feature_sets/steady_no_oil/`: 34 features from steady cruise only (D44).

**1. Weak separation.** ROC AUC on the main split is 0.564 for gradient boosting (seed range 0.559 to 0.567) and 0.563 for logistic regression; on the leave-types-out split 0.536 and 0.554.

**2. The main question.** Gradient boosting and logistic regression show no cost difference at any share on the main split (smallest adjusted p 0.099; 0.24 across all three sets) or the leave-types-out split. The data cannot tell them apart.

**3. Against the no-model rules.** At 2%, gradient boosting saves 80 false alarms' worth per 1,000 flights against the better no-model rule and logistic regression 85 (adjusted p 0.003 and 0.020). At 3%, logistic regression is 7.5 more expensive than that rule (adjusted p 0.011). At the other shares no model differs from the rule.

**4. The build-up check (D46).** Gradient boosting 0.500 (95% interval 0.478 to 0.515): not met. Logistic regression 0.518 (0.501 to 0.530): met, with the lower bound 0.001 above the line. So by the rule fixed in advance, logistic regression's steady-cruise score shows a sign of rising towards the repair. The margin is so small that a different resampling seed could move it either way. This set leaves out the start of each flight, so a cold start cannot cause it.

**5. What the signal looks like.** Gradient boosting's top features include the CHT of cylinder 2, the spread of normal acceleration (turbulence), outside air temperature, and four cylinder-minus-mean features (EGT of cylinders 4, 2 and 3, CHT of cylinders 2 and 3). The cylinder-to-cylinder comparisons are used, as D44 expected. Detection is highest for cylinder-group problems (ROC AUC 0.585 for gradient boosting) and at chance for engine-group problems (0.51 and 0.48).

**Plain reading.** Steady cruise without oil leaves a weak signal, a little above chance. The simple and complex models are equally cheap on it. A fault building up is shown for logistic regression only, at the edge of the rule.

## D49. Result with a heavier cost for missed engine and cylinder problems (written after the result was seen)

`results/severity_summary.csv`, all features, main split, R = 50. Severity weight k: a missed engine or cylinder problem costs k x 50 false alarms (D45).

- **Both models miss engine and cylinder problems more often than other problems,** at every share and weight. At 1% with k = 1, gradient boosting misses 63% of engine and cylinder problem flights and 55% of the others; at 5%, 9.8% against 6.2%. This matches D42: the signal the models use is weakest on engine types.
- **A heavier weight makes both models inspect more,** as expected. At 1%, going from k = 1 to k = 10 raises gradient boosting's false alarm rate from 11% to 40% and lowers its miss rate on engine and cylinder problems from 63% to 27%.
- **The complex model stays cheaper at 1% and 5% at every weight, but a heavy weight removes its advantage at 10% and at the data's share.** At 1% it is cheaper by 22.7, 26.9 and 20.0 per 1,000 flights at k = 1, 3 and 10, in every seed. At 5%, gradient boosting is cheaper than logistic regression at every weight (per 1,000 flights: 67.5 at k = 1, 121 at k = 3, 20 at k = 10, cheaper in every seed). At 10% with k = 10 it is no longer cheaper: the mean difference is +9.0 per 1,000 flights and the seeds range from -14 to +34. At the data's share with k = 10, gradient boosting costs more than "always inspect" (534 against 511 per 1,000 flights, mean over seeds).
- No significance test was run on these rows (D45). They are the mean, minimum and maximum over 5 seeds.

**Plain reading.** If missing an engine or cylinder problem is much worse than missing a baffle or gasket problem, neither model is a safe way to skip inspections: both miss the severe problems more often. The complex model still saves money at assumed shares of 1% to 5%, but less of it.

## D50. Oil pressure by flight position, computed in the run with intervals (replaces the position figures in D42)

**Decision.** Add two tables to the run, from the oil readings only (no model): `results/oil_by_position.csv` and `results/oil_change_tests.csv` (`fault_checks.oil_by_position` and `fault_checks.oil_change_tests`).
- `oil_by_position`: the median of each oil pressure column on before flights at positions 4, 3, 2, 1 and 0 (0 is the last flight before the repair, D27), and on after flights on day 1 and day 2. After flights have no flight count, only the day.
- `oil_change_tests`: two comparisons. Build-up: the last two flights before the repair (positions 0 and 1) against flights 4 and 5 before it (positions 3 and 4), the same groups as D46. Visit step: after flights on day 1 against the last two flights before the repair. Each gives the difference in medians and the ROC AUC of oil pressure alone (0.5 means no difference).
- Every value has a 95% interval from 2,000 draws of whole maintenance types with replacement.

**Why.** D42 says oil pressure "does not move from 4 flights before to the last flight (71.69 to 71.75)", and the README uses that as one of three reasons for the shop-visit reading. Those two numbers came from a one-off script. No committed code produces them, and they have no interval. A reader who reruns the project could not check them.

**Options considered.**
- Keep the one-off figures with a note. Lost: they cannot be reproduced, and a difference of 0.06 means nothing without its uncertainty.
- A separate command outside the run. Lost: `results/` is the output of one full run (CLAUDE.md). Two sources at different commits would make the provenance harder to follow.
- Compare the same repair's flights with each other (position 0 against position 4 of one repair). This would remove differences between aircraft. Lost: the data has no repair ID (D12), so flights cannot be linked to their repair.
- Fit a straight line of oil pressure against position. Lost: it assumes a shape, and after flights have no position. Comparing groups needs no shape.
- Medians by position and the two comparisons, with intervals from whole types. Chosen.

**Why these choices.** The median is not moved by a few extreme readings. ROC AUC is on the same scale as the build-up check of the scores (D46). Whole maintenance types are resampled for the same reason as in D38 and D46: flights of one repair come from one aircraft and are listed under one type, so they stay together in each draw.

**How the result will be read (fixed before the run).** For `E1 OilP__p95`, the column used in D42 (the mean is reported too):
- "No build-up" if both build-up intervals (median difference and ROC AUC) contain "no change" (0 and 0.5).
- "Build-up" if both exclude "no change" on the same side.
- "Unclear" otherwise.
- "Visit step" if both visit-step intervals exclude "no change". "No visit step" if both contain it.

**Limits.**
- The medians at positions 4 and 0 were seen in the one-off script. For the build-up part this run confirms a known figure and adds its uncertainty. It is not a blind test. The visit-step comparison on day 1 was not computed before.
- The groups are not paired, so differences between aircraft add noise.
- The share of cold starts changes with position (D46) and could move oil pressure without any fault.
- The visit step compares flights 2 to 3 days apart, so weather differs too. The step across unrelated repair types (D42) is the stronger evidence.

## D51. No sequence model on the per-second data; model work on this release stops here (extends D13)

**Decision.** No sequence model is fit: no convolution, recurrent or attention model over the per-second readings. Model work on this release ends with the three feature sets of D43. This entry records why, after the oil finding (D42, D47).

**Options considered.**
- Train the published deep model (ConvMHSA, D10) on all sensors, on a GPU. Lost: it would see the oil step too. A higher score would carry the same doubt as gradient boosting's: it could come from the visit, not the fault. The time cost is in D13.
- Train a sequence model without the oil sensors. This is the one option that could change the answer. Per-second readings can hold short patterns that a whole-flight summary loses, such as a temperature spike in one cylinder during climb (D13 limits). Lost for now, for four reasons:
  - Time. One pass over the training flights took about 85 minutes on this laptop's CPU (D13). Nested cross-validation with 5 seeds needs many such fits per split.
  - The targeted check has been run. The steady-cruise set (D44) looks where engine faults are expected to show, and found weak separation (ROC AUC 0.56, D48).
  - Other sensors may carry visit changes as well (electrical current, D47, UNVERIFIED). A sequence model can find such a change as easily as a fault. Without work orders, a gain could not be credited to the fault.
  - Size. The data has 11,446 flights from 1,386 repairs seen (D27). The published model has 10,153,857 parameters (D10). This is a judgment, not a measured result: a model of that size on this many flights is likely to fit the training flights closely and generalise poorly.
- A small sequence model on short windows of one flight phase, such as climb. Kept as future work (README, "What I would do next", item 4). It needs the same work orders to be read.
- Stop model work and report what the data can and cannot show. Chosen.

**Reason.** The limit is the data, not the model. Three facts of this release cap what any model can show:
- No work orders. What was done at each visit cannot be checked, so a visit change (such as an oil change) cannot be told apart from a fault (D42).
- No aircraft IDs and no dates. An engine cannot be compared with its own history, and flights cannot be linked to their repair (D12).
- Only 2 days, at most 5 flights, before each repair. A fault present at the same level on all of them gives no rise (D46).

A better model on these inputs can raise ROC AUC. It cannot show that the gain comes from the fault. That is the question the oil finding raised, and the data cannot answer it.

**Limits.** This project cannot say whether per-second patterns, without the oil sensors, carry a fault signal. That stays open. The decision would change with work orders for the repairs, aircraft IDs with flights far from any repair, or a GPU and time for nested runs of a sequence model.

## D52. Result of the oil-by-position check, read by the D50 rule (written after the result was seen)

**What was found** (`results/oil_by_position.csv`, `results/oil_change_tests.csv`, full run at commit f3c0204). Median of `E1 OilP__p95`, with 95% intervals from resampling whole maintenance types:

| Flights | Number of flights | Median | 95% interval |
|---|---|---|---|
| 4 flights before the repair | 859 | 71.75 | 71.63 to 72.19 |
| 3 before | 1,009 | 71.81 | 71.69 to 72.06 |
| 2 before | 1,126 | 71.74 | 71.63 to 72.13 |
| 1 before | 1,221 | 71.63 | 71.50 to 71.94 |
| Last flight before | 1,386 | 71.69 | 71.56 to 71.91 |
| Day 1 after | 4,282 | 73.06 | 72.88 to 73.19 |
| Day 2 after | 1,562 | 73.27 | 72.94 to 73.44 |

| Comparison (`E1 OilP__p95`) | Difference in medians (95% interval) | ROC AUC (95% interval) |
|---|---|---|
| Build-up: last 2 flights before minus flights 4 and 5 before | -0.07 (-0.31 to 0.00) | 0.487 (0.473 to 0.494) |
| Visit step: day 1 after minus last 2 flights before | +1.38 (+1.06 to +1.56) | 0.656 (0.625 to 0.675) |

**Reading by the D50 rule.**
- Build-up: "unclear". The interval of the difference reaches 0, but the ROC AUC interval lies below 0.5. The direction is a small fall towards the repair, not a rise.
- Visit step: "visit step". Both intervals exclude "no change".
- The mean column (reported, not used by the rule) gives the same picture: build-up -0.21 (-0.47 to -0.06), ROC AUC 0.484 (0.464 to 0.494), so a small fall; visit step +0.97 (+0.51 to +1.15), ROC AUC 0.590 (0.556 to 0.602).

**Correction to D42.** D42 says oil pressure "does not move from 4 flights before to the last flight (71.69 to 71.75)". The two numbers were in reverse order. Four flights before is 71.75 and the last flight is 71.69, in the one-off script and in this run alike. The change is a fall of about 0.06, not a rise. The README said "does not change over the last 5 flights". That was too strong, and it is replaced.

**What the result supports.** Before the repair, oil pressure is close to flat: the median at each of the last 5 flights lies between 71.6 and 71.8. After the visit it is 73.1 to 73.3. The step at the visit (+1.38) is about 20 times the change before it (-0.07), and in the opposite direction. So the level after the visit is not the end of a gradual rise before it.

**What it does not settle.**
- The small fall before the repair has more than one possible cause: the mix of cold starts, which are more common far from the repair (D46); a change in the oil as it ages since the last oil change (UNVERIFIED); or a fault. The data cannot separate them.
- The shop-visit reading rests mainly on the step of the same size across unrelated repair types (D42). This check confirms the step with an interval. It does not add a test that rules out a fault.
