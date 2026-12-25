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

**Limits.** The aircraft are Cessna 172 training aircraft at flight schools, not military jets. Labels say whether a flight came before or after a maintenance event, not how long until a failure.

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
