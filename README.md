# aircraft-maintenance-prediction

Before an aircraft's next flight, should it be sent for inspection? This project compares a simple model (logistic regression) with a complex one (gradient boosting) on real fleet flight recordings, and scores each by the total cost of the problems it misses and the false alarms it raises.

## The problem

Maintenance prediction systems read aircraft sensor data and flag aircraft that may need work. They make two kinds of error. A **false alarm** sends an aircraft for inspection, or removes a part, when nothing is wrong. A **missed problem** clears an aircraft to fly when it has a fault. Both errors are common and both are expensive. Sources and exact quotes are in [docs/sources.md](docs/sources.md).

- The Pentagon's independent test office reported that F-35 production aircraft (Block 2B) went **0.71 flight hours between diagnostic false alarms, against a requirement of 50**, and logged **14 false alarms for every valid maintenance event** (DOT&E FY2017 Annual Report, data as of February 2017; S13).
- In April 2021 Gregory Ulmer of Lockheed Martin told the House Armed Services Committee that when the F-35 was first fielded its diagnostic system produced false alarms "on the order of 60 percent". He said most of that has since been fixed (S1).
- GAO found that the **mission capable rate** (the share of time an aircraft can fly and perform at least one mission) fell for **34 of 53** US military aircraft fleets between fiscal years 2016 and 2025. Maintenance for these fleets cost **$27.5 billion** in fiscal year 2024 (GAO-27-109568; S2).
- GAO also found that the military services "generally lack metrics to evaluate the results of predictive maintenance" (GAO-23-105556; S9).
- Delta TechOps: "There is no single accuracy threshold that automatically triggers maintenance action," and "The analytic itself does not make maintenance decisions" (Alice Belcher, Aviation Week, October 2026; S5).

**Unscheduled maintenance** is work done because a problem was found, not because a fixed interval came due. This project predicts it.

What is missing: prediction models are usually reported by accuracy, the share of correct decisions. Accuracy counts a missed problem and a false alarm as equally bad. In maintenance they are not. Scania's experts priced a missed truck failure at up to 500 and an unnecessary workshop check at 7 to 10, and wrote that "the cost of false negative prediction is much higher than that of false positive prediction" (S11). Navy metrics rest on the premise that "unplanned maintenance is more expensive" (S9). A model can have the higher accuracy and still lead to the more expensive decisions.

## The question

Across a range of assumed costs for a missed problem relative to a false alarm, does gradient boosting lead to cheaper inspect-or-fly decisions than logistic regression, on the same inputs? If it does, from what cost ratio onward?

This matters because complex models cost more to build, validate and explain to the engineers who must act on them. Logistic regression gives one coefficient per input that an engineer can read and check. A complex model should be used only if it leads to better decisions, and accuracy alone cannot show that.

## Data

The NGAFID aviation maintenance dataset (Yang and Desell, NeurIPS 2022 datasets track; Zenodo record 6624956; CC BY 4.0; S12). The authors call it "the largest publicly available, non-simulated, fleet-wide aircraft flight recording and maintenance log data". This project uses the authors' benchmark subset, `2days`:

- 11,446 real flights (not simulated) of Cessna 172 training aircraft at a flight school, 17,542.7 recorded hours.
- 5,602 flights one or two days **before** an unscheduled maintenance event (label 1) and 5,844 flights one or two days **after** it (label 0).
- 19 maintenance types, such as intake gasket leak or engine running rough.
- 23 named sensors recorded every second, including engine RPM, oil temperature, oil pressure, cylinder head and exhaust gas temperatures.
- The download's md5 checksum matches Zenodo's and is recorded in `data/checksums.md5`.

The authors removed the aircraft serial number and the flight dates from the public files, and there is no maintenance event ID. So flights cannot be grouped by aircraft or by event, and a split that keeps each aircraft on one side is not possible. The split therefore uses the authors' own 5 folds, which are contiguous blocks of flights within each maintenance type (D12). Full counts and data quality checks are in [docs/data.md](docs/data.md).

## Method

1. **Features.** Each flight becomes one row: for each sensor, the mean, standard deviation, minimum, maximum, 5th and 95th percentile and the share of missing seconds, plus flight duration (162 columns). *Why:* both models get the same inputs, an engineer can read each one, and the whole run fits on a laptop. Missing values are filled and inputs scaled inside the model pipeline, fit on training data only.
2. **Two models.** Logistic regression is the baseline (D3). Gradient boosting is the complex model, the standard choice for tabular data (D13). *Why:* with identical inputs, any difference in cost comes from model complexity alone.
3. **Cost scoring.** Each flight is decided "inspect" or "fly". R is the cost ratio: the cost of one missed problem divided by the cost of one false alarm. R = 50 means one missed problem costs as much as 50 unnecessary inspections. Total cost = (missed problems x R) + (false alarms x 1), computed for R from 5 to 100. R = 50, from Scania's published cost table, is marked as a real-world reference (D5, S11). "Always inspect" and "never inspect" are scored as reference lines, and accuracy is also reported. *Why:* no public cost figure exists for these aircraft, so one ratio would decide the result. The range shows where, if anywhere, the ranking of the two models changes.
4. **Thresholds.** For each cost ratio, the probability threshold for "inspect" is the one with the lowest cost on out-of-fold predictions inside the training folds. It is then applied unchanged to the test fold. Ties go to the lower threshold, which inspects more (D8). *Why:* a fixed 0.5 threshold is right only when both errors cost the same, and choosing the threshold on test data would overstate performance.
5. **Split.** 5-fold cross-validation over the authors' folds. Each fold is tested once. Thresholds and any tuning use only folds inside the training data (nested cross-validation). The fold assignment is fingerprinted before any model runs (D12). *Why:* it is the best grouping the public data allows, it gives every flight one test prediction, and it is the protocol the published results used.
6. **Two extra checks.** A random flight-level split, to measure how much leakage between training and test data raises scores. Leaving out whole maintenance types, to test problems the model has never seen (D12).
7. **Repeats.** Everything runs with 5 random seeds, and results show the mean and the range across seeds.
8. **Break-even cost ratio.** The value of R at which gradient boosting's decisions start to cost less than logistic regression's, if there is one (D15). *Why:* it turns the comparison into one number. If a missed problem costs more than that many false alarms, the complex model pays for itself; below it, the simple model is enough.

Every choice, with the options that lost and why, is in [docs/decisions.md](docs/decisions.md).

## What the published benchmark got wrong

The dataset authors report 76.1% binary accuracy for their deep learning model, ConvMHSA (always predicting "after" scores 51.1%). Their code used the test fold as its validation data and kept the weights from the epoch with the lowest loss on that fold, out of 200 epochs, then reported that same fold. It also scaled each sensor with minimum and maximum values computed from all the data, test flights included. Both steps let test data influence the model, so the published number is likely too high. The size of the effect is not reported. The model's training loss was 0.003 against a test loss of 0.526, and the paper reports no false alarm rate, missed problem rate or cost. Details and code references are in [docs/published_benchmark.md](docs/published_benchmark.md).

This project keeps test data out of every fitted step: imputation, scaling, model fitting and threshold choice.

The deep model is not trained here (D13). One pass over the training flights takes an estimated 85 minutes on the laptop CPU and the published schedule would take about 770 hours per fold, and the model changes two things at once (raw per-second input and a complex architecture), so a difference could not be assigned to either.

## Result

Main split (the authors' folds), 5 seeds. Cost per flight is total cost divided by 11,446 flights; lower is better. Gradient boosting shows the mean, with the range across seeds in brackets. Logistic regression gives the same result in every seed under this split, because nothing in it is random. Source: `results/summary.csv`.

| Cost per flight | R = 5 | R = 10 | R = 20 | R = 50 | R = 100 |
|---|---|---|---|---|---|
| Logistic regression | 0.511 | 0.511 | 0.512 | 0.515 | 0.519 |
| Gradient boosting | 0.470 (0.465 to 0.472) | 0.495 (0.491 to 0.499) | 0.513 (0.505 to 0.520) | 0.510 (0.507 to 0.515) | 0.513 (0.507 to 0.523) |
| Always inspect | 0.511 | 0.511 | 0.511 | 0.511 | 0.511 |
| Never inspect | 2.45 | 4.89 | 9.79 | 24.47 | 48.94 |
| Seeds where gradient boosting costs less than logistic regression | 5 of 5 | 5 of 5 | 2 of 5 | 4 of 5 | 4 of 5 |

1. **Gradient boosting ranks flights better.** ROC AUC (the chance that a random "before" flight gets a higher score than a random "after" flight) is 0.775 (0.773 to 0.776) against 0.749, higher in every seed. Accuracy at a 0.5 threshold is 0.702 against 0.695.
2. **Logistic regression never beats "always inspect".** At every cost ratio its cheapest threshold inspects all but 4 flights: it has 1 missed problem and 5,841 of the 5,844 possible false alarms. It costs 0.5107 per flight against 0.5106 for inspecting everything.
3. **Gradient boosting beats "always inspect" only when R is about 10 or lower.** At R = 5 it misses 122 problem flights and avoids about 1,078 false alarms. From R = 20 upward it also inspects almost every flight, and its difference from logistic regression is inside the spread across seeds.
4. **The break-even cost ratio is not stable.** Gradient boosting is cheaper at R = 5 and 10 in every seed. Above that, the cheaper model changes two or three times, and the ratio at which gradient boosting becomes cheaper again is 17.5, 23.9, 24.5 and 75.5 in four seeds, with no change in the fifth (`results/break_even.csv`). It cannot be reported as one number.
5. **The leakage check finds no effect.** A random flight-level split gives the same ROC AUC (0.749 and 0.775). Leaving out whole maintenance types lowers it to 0.722 and 0.737: both models do worse on problem types they have not seen.
6. **No sign that a fault becomes easier to detect closer to maintenance.** Flights 1 day before maintenance score the same as flights 2 days before: ROC AUC 0.773 against 0.777 for gradient boosting, 0.749 against 0.749 for logistic regression (D17, `results/auc_by_days_before.csv`).
7. **Both models rely mostly on oil pressure** (its 95th percentile and standard deviation over the flight; `results/top_features.csv`).

## What the result means

- **Better ranking did not lead to cheaper decisions above R = 10.** In this data 49% of flights are "before maintenance" flights. A model should send a flight for inspection when its chance of a problem is above 1 / (1 + R): 0.17 at R = 5, 0.02 at R = 50 (the same rule decision curve analysis uses; S16). Almost every flight scores above that, so inspecting everything is close to the cheapest choice, whatever the model.
- **A real fleet is different.** Flights in the two days before unscheduled maintenance are a small share of all flights, not half. At a real share the cheapest choice changes (D16). Results at assumed real shares of 1%, 5% and 10% are PENDING: they need a run with cost ratios down to 0.05.
- **What the models detect.** The models separate flights before maintenance from flights after it. The 1-day and 2-day check gives no evidence that they detect a developing fault, rather than the changes servicing makes (new parts, new oil). The claim stops at "separates before from after".
- **Answer so far.** Gradient boosting ranks flights better than logistic regression and gives cheaper decisions when a missed problem costs 10 false alarms or fewer. When a missed problem costs more than that, neither model does better than inspecting every flight in this data.

## Limits

- The aircraft are small Cessna 172 training aircraft at one flight school, not military jets or airliners. One fleet only.
- There are no aircraft or event IDs, so flights from the same aircraft, and possibly the same event, can fall in different folds. Some leakage may remain (D12, UNVERIFIED in docs/data.md).
- The cost ratio is assumed. It is shown as a range, and the reference value of 50 comes from trucks, not aircraft.
- Per-flight summaries lose patterns within a flight, such as a short temperature spike.
- Labels say whether a flight was one or two days before or after maintenance, not how long until a failure. A "before" flight is not known to show the problem.
- Readings are stored as float16, about three significant digits. Some readings are physically impossible, for example cylinder head temperatures down to -297.5 and exhaust gas temperatures down to -336.3. They are kept as recorded.

## What I would do next

1. Train the published sequence model on a GPU, with its leak removed, to test whether per-second patterns add value over summaries.
2. Get data with aircraft IDs and split by aircraft.
3. Replace the assumed cost ratio with real cost figures from a maintenance organization.
4. Test on the full dataset: 28,935 flights and 36 maintenance types.
5. Calibrate the predicted probabilities, so that a predicted 30% means a problem about 30% of the time.

## Run it

```
uv sync
uv run pytest -q
```

Download `2days.tar.gz` (about 1.1 GB) from Zenodo record 6624956 into `data/raw/ngafid/` and check it against `data/checksums.md5`. Steps are in [docs/data.md](docs/data.md). Then:

```
uv run amp features   # build the per-flight feature table
uv run amp run        # cross-validate both models over all cost ratios and seeds; writes results/
uv run amp report     # print the main numbers from results/summary.csv
```

The full run took about 102 minutes on a laptop CPU with 8 parallel jobs. `uv run amp run --quick` is a short smoke run that writes to `artifacts/quick/`.

## Repository map

- `src/aircraft_maintenance/data.py`: loads the flight header and per-second readings, with a restricted unpickler.
- `src/aircraft_maintenance/features.py`: the per-flight summary features.
- `src/aircraft_maintenance/splits.py`: folds, the random-split check and split fingerprints.
- `src/aircraft_maintenance/scoring.py`: cost, threshold choice per cost ratio and summaries across seeds.
- `src/aircraft_maintenance/plots.py`: the cost curve plot.
- `src/aircraft_maintenance/models.py`: the two models and their tuning grids.
- `src/aircraft_maintenance/experiment.py`: nested cross-validation, pooled costs, break-even and summaries.
- `src/aircraft_maintenance/analysis.py`: the 1-day against 2-day check.
- `src/aircraft_maintenance/cli.py`: the `amp` commands.
- `results/`: the committed output of the full run (summary, cost curves, break-even, fold record, plots).
- `tests/`: tests, with trimmed fixtures of the real data.
- `docs/decisions.md`: every design choice, the options that lost, and the limits.
- `docs/sources.md`: every outside claim, its primary source and exact quote.
- `docs/data.md`: dataset facts, counts and data quality checks.
- `docs/published_benchmark.md`: the authors' protocol, results and leaks.
- `data/checksums.md5`: checksum of the downloaded archive.
