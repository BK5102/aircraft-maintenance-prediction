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
2. **Logistic regression never beats "always inspect".** At every cost ratio its cheapest threshold inspects all but 4 flights: it has 1 missed problem and 5,841 of the 5,844 possible false alarms. That one missed problem makes it cost slightly more than inspecting everything: 0.5107 per flight against 0.5106 at R = 5, and 0.5190 against 0.5106 at R = 100.
3. **Gradient boosting beats "always inspect" in every seed only up to R = 11.98** (the grid point nearest 12). At R = 5 it misses 122 problem flights on average and avoids about 1,078 false alarms. Above R = 11.98 it also inspects almost every flight. It is then cheaper than inspecting everything in 0 to 4 of the 5 seeds, depending on R. At R = 50 it is cheaper in 3 of 5, with a mean cost of 0.5104 against 0.5106. These differences are inside the spread across seeds (`results/cost_curves.csv`).
4. **The break-even cost ratio is not stable.** Gradient boosting is cheaper at R = 5 and 10 in every seed. Above that, the cheaper model changes two or three times, and the ratio at which gradient boosting becomes cheaper again is 17.5, 23.9, 24.5 and 75.5 in four seeds, with no change in the fifth (`results/break_even.csv`). It cannot be reported as one number.
5. **The leakage check finds no effect.** A random flight-level split gives almost the same ROC AUC: 0.748 for logistic regression and 0.775 for gradient boosting, against 0.749 and 0.775 on the authors' folds. Leaving out whole maintenance types lowers it to 0.722 and 0.737: both models do worse on problem types they have not seen.
6. **No sign that a fault becomes easier to detect closer to maintenance.** Flights 1 day before maintenance score the same as flights 2 days before: ROC AUC 0.773 against 0.777 for gradient boosting, 0.749 against 0.749 for logistic regression (D17, `results/auc_by_days_before.csv`).
7. **Both models rely mostly on oil pressure** (`results/top_features.csv`). For gradient boosting the two most important features are its 95th percentile and its standard deviation over the flight. For logistic regression the two largest coefficients on standardised features are its 95th percentile (-4.35) and its mean (+4.04); its standard deviation is third (-1.27).
8. **Detection is weakest for engine faults** (D23, `results/auc_by_type_summary.csv`). ROC AUC within each maintenance group, gradient boosting: baffle 0.813 (0.808 to 0.818), other 0.794, oil 0.774, cylinder 0.722, engine 0.588 (0.583 to 0.593). Logistic regression: baffle 0.783, oil 0.783, other 0.768, cylinder 0.672, engine 0.592. Within single types, gradient boosting scores between 0.46 and 0.53 for "engine run rough", "engine/propeller overspeed or damage" and "pilot/in-flight noticed issue". An AUC of 0.5 means the model ranks no better than chance. The reading rule was fixed before the result was seen. Under it, no engine, oil or cylinder group is clearly higher than the others, so the check gives no support for a signal specific to those faults. The baffle group's range lies above every other group's range. The rule did not say how to read that case, so no reading is claimed. The oil group has only 139 flights.

### Results at assumed real shares of problem flights

In a real fleet, flights in the two days before unscheduled maintenance are a small share of all flights, not 49%. The table reweights the same test predictions to assumed shares of 1%, 5% and 10% (D16, D22). Thresholds are chosen again for each share inside the training folds, and no test label is used. Cost per flight is in units of one false alarm. Main split, 5 seeds; source: `results/real_share_summary.csv`.

| Share | Cost per flight | R = 5 | R = 10 | R = 20 | R = 50 | R = 100 |
|---|---|---|---|---|---|---|
| 1% | Gradient boosting | 0.050 (0.050 to 0.051) | 0.099 (0.098 to 0.100) | 0.189 (0.187 to 0.191) | 0.391 (0.389 to 0.394) | 0.594 (0.588 to 0.599) |
| 1% | Logistic regression | 0.050 | 0.100 | 0.202 | 0.414 | 0.611 |
| 1% | Cheaper of always or never inspect | 0.050 (never) | 0.100 (never) | 0.200 (never) | 0.500 (never) | 0.990 (always) |
| 1% | Seeds where gradient boosting costs less than logistic regression | 3 of 5 | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 |
| 5% | Gradient boosting | 0.228 (0.224 to 0.230) | 0.386 (0.384 to 0.388) | 0.579 (0.575 to 0.583) | 0.802 (0.796 to 0.806) | 0.883 (0.874 to 0.898) |
| 5% | Logistic regression | 0.243 | 0.407 | 0.599 | 0.869 | 0.950 |
| 5% | Cheaper of always or never inspect | 0.250 (never) | 0.500 (never) | 0.950 (always) | 0.950 (always) | 0.950 (always) |
| 5% | Seeds where gradient boosting costs less than logistic regression | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 |
| 10% | Gradient boosting | 0.379 (0.373 to 0.381) | 0.562 (0.560 to 0.566) | 0.731 (0.724 to 0.734) | 0.844 (0.834 to 0.855) | 0.884 (0.873 to 0.893) |
| 10% | Logistic regression | 0.402 | 0.581 | 0.776 | 0.900 | 0.901 |
| 10% | Cheaper of always or never inspect | 0.500 (never) | 0.900 (always) | 0.900 (always) | 0.900 (always) | 0.900 (always) |
| 10% | Seeds where gradient boosting costs less than logistic regression | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 |

1. **At 5% and 10%, gradient boosting is cheaper than every other option.** In every seed and at every cost ratio from 5 to 100, it costs less than logistic regression and less than both reference lines. The break-even search finds it cheaper over the whole range in every seed (`results/real_share_break_even.csv`).
2. **Logistic regression sometimes does no better than inspecting everything.** At 10% it costs as much as or more than "always inspect" at most ratios from R = 36.8 upward. At 5% it does at R = 77.9 and 100.
3. **At 1%, gradient boosting is clearly cheapest only when a missed problem costs 10 false alarms or more.** Below R = 10 both models cost about the same as never inspecting. Logistic regression beats both reference lines in every seed only from R = 22.4. Gradient boosting is cheaper than logistic regression in 2 to 4 of the 5 seeds there, and in every seed from R = 10 upward. The last change of the cheaper model is at R = 5.7, 5.9, 9.3 and 9.5 in four seeds. In the fifth, gradient boosting is cheaper over the whole range. At a 1% share the thresholds are chosen at effective ratios of about 0.05 to 1, where they can rest on few out-of-fold flights (D22).
4. **These numbers rest on two assumptions.** The shares themselves are assumed (UNVERIFIED). The method also assumes that the scores measured on this data hold at a different share. In this data the healthy flights are all flights just after maintenance, and a real fleet's other healthy flights may score differently (D22).
5. **On maintenance types the models have not seen, the advantage over logistic regression is not stable.** With whole types left out, gradient boosting is cheaper than logistic regression in every seed at 19 of the 28 cost ratios at a 5% share, and at 12 of 28 at 10%. At some ratios it is cheaper in none of the 5 seeds, for example R = 20 at 5%. It still costs less than both reference lines in every seed at all 28 ratios at 5%, and at 22 of 28 at 10%. The random flight-level split gives the same pattern as the main split (`results/real_share_costs.csv`, `results/real_share_break_even.csv`).

## What the result means

- **Better ranking did not lead to clearly cheaper decisions above R = 12.** In this data 49% of flights are "before maintenance" flights. A model should send a flight for inspection when its chance of a problem is above 1 / (1 + R): 0.17 at R = 5, 0.02 at R = 50 (the same rule decision curve analysis uses; S16). Almost every flight scores above that, so inspecting everything is close to the cheapest choice, whatever the model.
- **At a real share the ranking advantage becomes a cost advantage.** When problem flights are rare, inspecting everything is expensive, so the model's ranking decides which flights to inspect. At assumed shares of 5% and 10%, gradient boosting's better ranking gives the cheapest decisions at every cost ratio tested. This holds only under the assumptions in the previous section.
- **What the models detect.** The models separate flights before maintenance from flights after it. The 1-day and 2-day check gives no evidence that they detect a developing fault, rather than the changes servicing makes (new parts, new oil). The per-type check gives no support for a signal specific to engine, oil or cylinder faults, and engine faults are detected least well. The claim stops at "separates before from after".
- **Answer so far.** Gradient boosting ranks flights better than logistic regression. At the data's own 49% share, it gives cheaper decisions in every seed only when a missed problem costs about 12 false alarms or fewer. Above that, neither model is clearly cheaper than inspecting every flight. Gradient boosting's difference from "always inspect" is inside the spread across seeds, and logistic regression costs slightly more. At assumed real shares of 5% and 10%, gradient boosting is the cheapest option at every cost ratio from 5 to 100. At 1% it is the cheapest from R = 10 upward. On maintenance types the models have not seen, its advantage over logistic regression is not stable. The real-share answer depends on an assumed share and on after-maintenance flights standing in for all healthy flights.

## Limits

- The aircraft are small Cessna 172 training aircraft at one flight school, not military jets or airliners. One fleet only.
- There are no aircraft or event IDs, so flights from the same aircraft, and possibly the same event, can fall in different folds. Some leakage may remain (D12, UNVERIFIED in docs/data.md).
- The cost ratio is assumed. It is shown as a range, and the reference value of 50 comes from trucks, not aircraft.
- Per-flight summaries lose patterns within a flight, such as a short temperature spike.
- Labels say whether a flight was one or two days before or after maintenance, not how long until a failure. A "before" flight is not known to show the problem.
- Every healthy flight in the data is a flight just after maintenance. Most of a real fleet's flights are neither just before nor just after maintenance, so false alarm rates on them are not measured here.
- Readings are stored as float16, about three significant digits. Some readings are physically impossible, for example cylinder head temperatures down to -297.5 and exhaust gas temperatures down to -336.3. They are kept as recorded.

## What I would do next

1. Train the published sequence model on a GPU, with its leak removed, to test whether per-second patterns add value over summaries.
2. Get data with aircraft IDs and split by aircraft.
3. Replace the assumed cost ratio with real cost figures from a maintenance organization, and the assumed share of problem flights with one counted from the fleet's maintenance logs.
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
- `src/aircraft_maintenance/scoring.py`: cost, threshold choice per cost ratio, costs at assumed real shares and summaries across seeds.
- `src/aircraft_maintenance/plots.py`: the cost curve plot.
- `src/aircraft_maintenance/models.py`: the two models and their tuning grids.
- `src/aircraft_maintenance/experiment.py`: nested cross-validation, pooled costs, break-even and summaries.
- `src/aircraft_maintenance/analysis.py`: the 1-day against 2-day check and ROC AUC within each maintenance type and group.
- `src/aircraft_maintenance/cli.py`: the `amp` commands.
- `results/`: the committed output of the full run: summary, cost curves, break-even, fold record and plots; `real_share_*.csv` and `cost_curves_main_share_*.png` for the assumed real shares; `auc_by_days_before.csv` and `auc_by_type*.csv` for the checks of what the models detect.
- `tests/`: tests, with trimmed fixtures of the real data.
- `docs/decisions.md`: every design choice, the options that lost, and the limits.
- `docs/sources.md`: every outside claim, its primary source and exact quote.
- `docs/data.md`: dataset facts, counts and data quality checks.
- `docs/published_benchmark.md`: the authors' protocol, results and leaks.
- `data/checksums.md5`: checksum of the downloaded archive.
