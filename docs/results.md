# Results in detail

The README gives the short version. This file gives the numbers behind it. Every number comes from the committed files in `results/`, written by `uv run amp run`.

How to read the tables:
- R is the cost ratio: the cost of one missed problem divided by the cost of one false alarm.
- Cost per flight is total cost divided by the number of flights, counted in false alarms. Lower is better.
- Gradient boosting shows the mean over 5 random seeds, with the lowest and highest value in brackets. Logistic regression gives the same result in every seed on the authors' folds, because nothing in it is random there.
- ROC AUC is the chance that a model scores a random "before maintenance" flight above a random "after maintenance" flight. 0.5 is chance and 1 is perfect.

## How uncertainty and significance are measured

A cost difference between two models can come from three places other than a real difference between the models. Each is measured separately.

1. **Random parts of the model (the seed).** Gradient boosting uses random numbers when it trains. The leave-types-out check also uses them to choose which types are held out together. Every run is repeated with 5 seeds (D14), and the tables give the mean, lowest and highest value. Why: one seed can be lucky. A difference smaller than the spread across seeds is not a difference between the models.
2. **Which fold is tested.** Each of the 5 test folds gives its own cost. `summary.csv` counts in how many of the 25 fold and seed pairs gradient boosting was cheaper. Why: a difference that comes from one fold only does not carry over.
3. **Which flights happen to be in the data (the significance test).** The same models, given another sample of flights from the same fleet, would give a somewhat different cost. The block bootstrap measures how much (D29, D34):
   - How: keep every flight's inspect-or-fly decision as it is, averaged over the 5 seeds. Draw 19 maintenance types at random, with replacement, from the 19 in the data, and compute both models' costs on the drawn flights. Repeat 4,000 times. The middle 95% of the 4,000 differences is the 95% interval. The p-value is twice the share of draws on the less common side of zero.
   - Why paired: both models are scored on the same drawn flights, so a draw full of easy flights helps both and does not show up as a difference.
   - Why whole maintenance types: flights of the same repair share an aircraft, an engine state and the same days, so they are not independent. The flight index is in no order (D33), so a smaller piece, such as one type within one fold, would split a repair's flights. That makes the interval too narrow and calls differences real when they are not. A repair lies inside one type, as far as the files show (D38).
   - Why the Holm adjustment: the test is run at 11 shares. With 11 tests at the 5% level, the chance that at least one shows a difference by luck is up to about 43%. Holm raises the p-values so that this chance stays at 5% or below.
   - Which split: the main split (the authors' folds) gives the answer, because it tests problem types a fleet sees again and matches the published benchmark. Its scores may include leakage, since flights of one repair can fall on both sides (D33). The same test on the leave-types-out split checks whether the answer still holds on problem types the model never trained on (D38).
   - The reading rule, fixed before any interval was seen (D38): gradient boosting is called cheaper at a share if its difference against logistic regression is below zero with a Holm-adjusted p below 0.05 at R = 50 on the main split. If the leave-types-out split does not agree, that is reported with the result. A result that does not meet the rule means "not shown", not "no difference".
   - What it leaves out: the models and cutoffs are not retrained for each draw, so variation from training enters only through the 5 seeds. With 19 blocks, the intervals are wide, so a real but small difference can fail the rule.

## 1. At the data's own share of problem flights (49%)

Main split (the authors' folds). Source: `results/summary.csv`, `results/cost_curves.csv`.

| Cost per flight | R = 5 | R = 10 | R = 20 | R = 50 | R = 100 |
|---|---|---|---|---|---|
| Logistic regression | 0.511 | 0.511 | 0.512 | 0.515 | 0.519 |
| Gradient boosting | 0.470 (0.465 to 0.472) | 0.495 (0.491 to 0.499) | 0.513 (0.505 to 0.520) | 0.510 (0.507 to 0.515) | 0.513 (0.507 to 0.523) |
| Always inspect | 0.511 | 0.511 | 0.511 | 0.511 | 0.511 |
| Never inspect | 2.45 | 4.89 | 9.79 | 24.47 | 48.94 |
| Seeds where gradient boosting costs less than logistic regression | 5 of 5 | 5 of 5 | 2 of 5 | 4 of 5 | 4 of 5 |

1. **Ranking.** ROC AUC is 0.775 (0.773 to 0.776) for gradient boosting against 0.749 for logistic regression, higher in every seed. Accuracy at a 0.5 threshold is 0.702 against 0.695.
2. **Logistic regression never beats "always inspect".** At every cost ratio its cheapest threshold inspects all but 4 flights: 1 missed problem and 5,841 of the 5,844 possible false alarms. That one missed problem makes it cost slightly more than inspecting everything: 0.5107 against 0.5106 at R = 5, and 0.5190 against 0.5106 at R = 100.
3. **Gradient boosting beats "always inspect" in every seed only up to R = 11.98** (the grid point nearest 12). At R = 5 it misses 122 problem flights on average and avoids about 1,078 false alarms, 8% cheaper than inspecting everything. Above R = 11.98 it also inspects almost every flight, and it is cheaper than inspecting everything in 0 to 4 of the 5 seeds, depending on R. At R = 50 it is cheaper in 3 of 5, with a mean of 0.5104 against 0.5106. These differences are inside the spread across seeds.
4. **The break-even cost ratio is not stable** (D15). Gradient boosting is cheaper than logistic regression at R = 5 and 10 in every seed. Above that, the cheaper model changes two or three times. The ratio at which gradient boosting becomes cheaper again is 17.5, 23.9, 24.5 and 75.5 in four seeds, with no change in the fifth (`results/break_even.csv`).
5. **Leakage check.** A random flight-level split gives almost the same ROC AUC: 0.748 for logistic regression and 0.775 for gradient boosting. Leaving out whole maintenance types lowers it to 0.722 and 0.737.
6. **1 day against 2 days before maintenance** (D17, `results/auc_by_days_before.csv`). ROC AUC 0.773 against 0.777 for gradient boosting, and 0.749 against 0.749 for logistic regression. No rise closer to maintenance.
7. **Top features** (D21, `results/top_features.csv`). For gradient boosting the two most important features are oil pressure's 95th percentile and its standard deviation over the flight. For logistic regression the two largest coefficients on standardised features are oil pressure's 95th percentile (-4.35) and its mean (+4.04); its standard deviation is third (-1.27).

## 2. By maintenance type

ROC AUC within each maintenance group, main split (D23, `results/auc_by_type_summary.csv`). Each value compares a group's before flights with its own after flights.

| Group | Flights | Gradient boosting | Logistic regression |
|---|---|---|---|
| Baffle | 2,286 | 0.813 (0.808 to 0.818) | 0.783 |
| Other (intake gasket and intake tube repairs, rocker cover repairs, issues noticed by the pilot) | 7,336 | 0.794 (0.792 to 0.796) | 0.768 |
| Oil | 139 | 0.774 (0.768 to 0.789) | 0.783 |
| Cylinder | 468 | 0.722 (0.716 to 0.726) | 0.672 |
| Engine | 1,217 | 0.588 (0.583 to 0.593) | 0.592 |

Within single types, gradient boosting's lowest scores are "pilot/in-flight noticed issue" 0.464, "engine/propeller overspeed or damage" 0.506, "engine run rough" 0.524, "engine failure/fire/time out" 0.551 and "engine idle/rpm issue" 0.561. Its highest are "engine seal/tube/bolt loose or damage" 0.832 and the baffle types, 0.758 to 0.831.

**Reading fixed before the result (D23).** A group counts as clearly higher only if its range across seeds lies above every other group's range. No engine, oil or cylinder group is clearly higher, so the check gives no support for a signal specific to those faults.

**Reading made after the result (D25).** The models separate before from after best for baffle repairs and for loose or leaking seals, gaskets and covers, and close to chance for engine running problems such as rough running and overspeed. Together with the 1-day against 2-day check, this fits the models mostly detecting a change that the maintenance work makes, more than a fault building up. The data cannot confirm this.

## 3. At assumed real shares of problem flights

The same test predictions, reweighted as if problem flights were 1%, 5% or 10% of all flights (D16, D22). Thresholds are chosen again for each share inside the training folds. The shares are assumptions, not measured (UNVERIFIED): see "Where the shares come from" in the README. Main split; source: `results/real_share_summary.csv`.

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

1. **At 5% and 10%,** gradient boosting costs less than logistic regression and less than both reference lines, in every seed and at every cost ratio from 5 to 100. The break-even search finds it cheaper over the whole range in every seed (`results/real_share_break_even.csv`).
2. **Logistic regression** costs as much as or more than "always inspect" at most ratios from R = 36.8 upward at 10%, and at R = 77.9 and 100 at 5%.
3. **At 1%,** below R = 10 both models cost about the same as never inspecting, and gradient boosting is cheaper than logistic regression in 2 to 4 of the 5 seeds. From R = 10 upward it is the cheapest option in every seed. Logistic regression beats both reference lines only from R = 22.4. At this share the thresholds are chosen at effective ratios of about 0.05 to 1, where they can rest on few out-of-fold flights (D22).
4. **Unseen maintenance types.** With whole types left out, gradient boosting is cheaper than logistic regression in every seed at 19 of the 28 cost ratios at 5%, and at 12 of 28 at 10%. At some ratios it is cheaper in none of the 5 seeds, for example R = 20 at 5%. It still costs less than both reference lines in every seed at all 28 ratios at 5%, and at 22 of 28 at 10%. The random flight-level split gives the same pattern as the main split (`results/real_share_costs.csv`).
5. **Assumptions.** Besides the share itself, the method assumes that the scores measured on this data hold at a different share. Every healthy flight in this data is a flight just after maintenance, and a real fleet's other healthy flights may score differently.

## 4. Is the difference larger than chance?

Cost difference per 1,000 flights at R = 50, with a 95% block bootstrap interval (whole maintenance types as blocks, 4,000 draws) and the Holm-adjusted p-value across the 11 shares. Negative: gradient boosting is cheaper. Source: `results/significance.csv`. How the test works is explained at the top of this file. The reading is in `docs/decisions.md`, D40.

| Share of problem flights | Main split: difference (interval) | adjusted p | Leave-types-out: difference (interval) | adjusted p |
|---|---|---|---|---|
| data (49%) | -4.3 (-14.2 to 9.6) | 1.000 | -5.6 (-18.9 to 3.4) | 1.000 |
| 1% | -22.7 (-33.5 to -12.9) | 0.014 | -19.2 (-25.2 to -4.0) | 0.185 |
| 2% | -16.6 (-27.4 to 7.5) | 0.801 | 2.7 (-17.4 to 17.0) | 1.000 |
| 3% | -18.2 (-37.3 to 6.5) | 0.718 | 1.2 (-22.1 to 17.4) | 1.000 |
| 5% | -67.5 (-98.8 to -50.6) | 0.003 | -40.3 (-67.4 to -21.8) | 0.003 |
| 7.5% | -110.3 (-127.3 to -73.8) | 0.003 | -56.5 (-72.5 to -40.5) | 0.010 |
| 10% | -56.5 (-78.0 to 8.9) | 0.588 | -23.0 (-39.8 to 16.8) | 1.000 |
| 15% | -30.9 (-48.0 to 20.5) | 0.801 | -1.9 (-14.9 to 32.5) | 1.000 |
| 20% | -10.6 (-25.9 to 31.2) | 1.000 | 6.1 (-5.5 to 35.5) | 1.000 |
| 30% | 1.7 (-10.0 to 31.7) | 1.000 | 1.8 (-10.3 to 25.3) | 1.000 |
| 40% | -3.3 (-12.4 to 12.5) | 1.000 | -5.0 (-16.3 to 2.3) | 1.000 |

Gradient boosting is cheaper beyond chance at 1%, 5% and 7.5% on the main split; the leave-types-out check agrees at 5% and 7.5%.

Checks (D36, D39): the sign of the difference stays the same at all 10 assumed shares when false alarms are counted only on flights 2 days after a repair (`results/real_share_sensitivity.csv`). At 5%, both models catch problem flights at the same rate from 4 flights before the repair to the last one (`results/recall_by_position.csv`).

## 5. What the models detect: the oil-pressure finding

The models were checked for what they actually pick up. The finding: most of their skill comes from a step in oil pressure at the shop visit, not from a fault building up. Readings in `docs/decisions.md`, D41, D42, D47, D48 and D52.

**The oil-pressure step** (`results/oil_step_by_type.csv`, 95th percentile of oil pressure over a flight). Before a repair it is about 71.7; after it, about 73.1. The step is about the same for repairs with no link to oil pressure, and close to zero for engine running problems:

| Repair type | Problem flights | Step (after minus before) | ROC AUC of oil pressure alone |
|---|---|---|---|
| All types | 5,602 | +1.43 | 0.65 |
| Intake gasket leak | 2,098 | +1.63 | 0.66 |
| Rocker cover leak | 1,024 | +1.66 | 0.70 |
| Baffle crack | 304 | +1.81 | 0.71 |
| Baffle screw | 211 | +1.10 | 0.66 |
| Oil cooler | 75 | +1.41 | 0.63 |
| Engine failure | 161 | -0.22 | 0.51 |
| Engine run rough | 141 | +0.13 | 0.50 |
| Engine/propeller overspeed | 94 | +0.19 | 0.50 |
| Pilot-noticed issue | 75 | -0.31 | 0.48 |

**Oil pressure by flight position** (`results/oil_by_position.csv`, `results/oil_change_tests.csv`; D50, D52). Median of the 95th percentile of oil pressure, with 95% intervals from resampling whole types:

| Flights | Number | Median (95% interval) |
|---|---|---|
| 4 before the repair | 859 | 71.75 (71.63 to 72.19) |
| 3 before | 1,009 | 71.81 (71.69 to 72.06) |
| 2 before | 1,126 | 71.74 (71.63 to 72.13) |
| 1 before | 1,221 | 71.63 (71.50 to 71.94) |
| Last before | 1,386 | 71.69 (71.56 to 71.91) |
| Day 1 after | 4,282 | 73.06 (72.88 to 73.19) |
| Day 2 after | 1,562 | 73.27 (72.94 to 73.44) |

Last 2 flights before minus flights 4 and 5 before: -0.07 (-0.31 to 0.00), ROC AUC 0.487 (0.473 to 0.494); "unclear" by the D50 rule, and a small fall if anything. Day 1 after minus last 2 before: +1.38 (+1.06 to +1.56), ROC AUC 0.656 (0.625 to 0.675); a clear step at the visit, about 20 times the change before it.

**Three feature sets in the same pipeline** (`results/feature_set_metrics.csv`, `results/feature_set_significance.csv`; D43). ROC AUC on the main split, mean over 5 seeds (range in brackets):

| Feature set | Columns | Gradient boosting | Logistic regression | Cheaper model at R = 50 (adjusted p < 0.05) |
|---|---|---|---|---|
| All features | 162 | 0.775 (0.773 to 0.776) | 0.749 | Gradient boosting at 1%, 5%, 7.5% |
| No oil | 148 | 0.596 (0.594 to 0.598) | 0.594 | Logistic regression at 7.5%, 10%, 15% |
| Steady cruise, no oil | 34 | 0.564 (0.559 to 0.567) | 0.563 | Neither, at any share |

Gradient boosting minus logistic regression without oil, per 1,000 flights at R = 50 (main split; `results/feature_sets/no_oil/significance.csv`):

| Share | Difference (95% interval) | adjusted p | adjusted p across all three sets |
|---|---|---|---|
| data (49%) | +2.8 (+0.3 to +5.6) | 0.084 | 0.273 |
| 1% | -0.6 (-6.4 to +3.2) | 1.000 | 1.000 |
| 5% | -2.9 (-5.4 to +1.5) | 0.426 | 1.000 |
| 7.5% | +2.8 (+1.1 to +7.1) | 0.015 | 0.045 |
| 10% | +2.2 (+0.9 to +5.7) | 0.018 | 0.056 |
| 15% | +3.0 (+1.6 to +6.3) | 0.003 | 0.008 |

Positive: gradient boosting is more expensive. Without oil, both models inspect close to every flight from 5% upward (980 or more per 1,000) and close to none at 1% (20 and 11 per 1,000). Among gradient boosting's lowest 1% of scores, problem flights are 0.31 times as common as healthy flights, against 0.038 with oil (`low_score_likelihood_ratio.csv`).

**A test the shop visit cannot pass** (`buildup_check.csv`; D46). Among flights before a repair, ROC AUC of the score for the last two flights against flights 4 and 5 before the repair, main split, with a 95% interval from resampling whole types:

| Feature set | Gradient boosting | Logistic regression |
|---|---|---|
| All features | 0.531 (0.520 to 0.554) | 0.532 (0.519 to 0.552) |
| No oil | 0.545 (0.529 to 0.562) | 0.531 (0.520 to 0.547) |
| Steady cruise, no oil | 0.500 (0.478 to 0.515) | 0.518 (0.501 to 0.530) |

The whole-flight sets include the cold start, and cold starts are less common close to the repair (D46). The steady-cruise set leaves the start out; there only logistic regression passes, by 0.001.

## 6. Unequal severity

A missed engine or cylinder problem costs k x R and any other missed problem R (D45, D49). All features, main split, R = 50, mean over 5 seeds (`results/severity_summary.csv`):

| Share | k | Gradient boosting cost per 1,000 | Logistic regression cost per 1,000 | Gradient boosting misses: engine and cylinder / other |
|---|---|---|---|---|
| 1% | 1 | 391 | 414 | 63% / 55% |
| 1% | 10 | 696 | 716 | 27% / 20% |
| 5% | 1 | 802 | 869 | 9.8% / 6.2% |
| 5% | 10 | 930 | 950 | 1.4% / 0.7% |
| 10% | 1 | 844 | 900 | 2.9% / 1.3% |
| 10% | 10 | 909 | 900 | 0.3% / 0.1% |
| data (49%) | 10 | 534 | 515 | 0.07% / 0.00% |

"Always inspect" costs 990, 950, 900 and 511 per 1,000 flights at these shares. No significance test was run on these rows.

## 7. The runs

- The full run was done twice, at commits fb2b5d7 and d88aa40. Every output file of the first run came out byte-identical in the second. The second run added the real-share and per-type files.
- The first run took about 102 minutes on a laptop CPU with 8 parallel jobs. The second run's recorded time (61,662 s) includes hours when the laptop was asleep.
- Both runs recorded `uncommitted_changes: true` in `results/run_info.json`. That value was read at the end of the run, after the run had written its own files, so it does not show whether the code was committed (D24). The code now reads it at the start.
- The run at commit 31831be (6,209 s, with other work on the laptop) repeated every file of the earlier run byte for byte and added the oil-step, build-up, likelihood-ratio and severity files. The two feature-set runs took 480 s (steady cruise, commit ab710e6) and 1,515 s (no oil, commit 31831be), on the main and leave-types-out splits only (D43).
- The runs at 31831be recorded `uncommitted_changes: true`. The only uncommitted files at their start were the untracked outputs of the earlier feature-set runs in `results/feature_sets/`; `git status` counts untracked files. The code at ab710e6 and 31831be is the same (31831be changed only `docs/`).
- The full run at commit f3c0204 (5,250 s) started from a clean tree and recorded `uncommitted_changes: false`. It added `oil_by_position.csv` and `oil_change_tests.csv` (D50). Every other output file was byte-identical to the run at 31831be.
- The no-oil run was repeated twice. The first repeat, at 2ac1389, again recorded `uncommitted_changes: true`, because the full run's new files were untracked when it started. After those files were committed, the second repeat at fedca67 (1,620 s) started from a clean tree and recorded `uncommitted_changes: false`. Both repeats wrote every output file byte-identical to the run at 31831be, apart from `run_info.json`. The code is the same at f3c0204, 2ac1389 and fedca67; the commits between them changed only `README.md`, `docs/` and `results/`.
- `amp compare` was run again after the second repeat. Its two output files did not change.
- The steady-cruise run at ab710e6 already recorded `uncommitted_changes: false`, so it was not repeated. The code added since then (D50) writes the oil tables only when the oil columns are present, and this set has none. Its outputs are therefore expected to be the same; this was not checked by a new run.
