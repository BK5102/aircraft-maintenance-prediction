# aircraft-maintenance-prediction

Should an aircraft be sent for inspection before its next flight? This project compares a simple model with a complex one on real flight recordings from a fleet of training aircraft. The question is one: **does the complex model make cheaper inspection decisions than the simple one?** Cheaper means fewer missed problems and fewer unnecessary inspections, weighted by what each costs.

## In short

- **Data:** 11,446 real flights of Cessna 172 training aircraft. Each flight was flown in the two days before an unscheduled repair or in the two days after it.
- **Models:** logistic regression (simple: one readable weight per input) against gradient boosting (complex: many small decision trees). Both get the same inputs.
- **First answer:** the complex model looked cheaper. If 5% of flights are problem flights and a missed problem costs as much as 50 unnecessary inspections, it saved about 68 inspections' worth of cost per 1,000 flights, beyond chance.
- **Then I checked what the models were detecting.** Most of their skill came from one thing: oil pressure is about 1.4 units higher after the shop visit than before it. The step is the same for repairs that have nothing to do with oil, such as a loose baffle screw, and there is no build-up before the repair. That points to something done at the visit (for example an oil change), not to the fault.
- **Without the oil sensors, the complex model's advantage is gone.** The simple model is as cheap or slightly cheaper, and both models make close to the same decisions as "inspect every aircraft" or "inspect none".
- **Conclusion:** in this data, the complex model does not make cheaper decisions for a reason that would hold in a real fleet. Its edge came from a signal tied to the shop visit. The simple model is enough for what the data can show.

## The problem

Maintenance prediction systems read aircraft sensor data and flag aircraft that may need work. They make two kinds of mistake:

- A **false alarm** sends an aircraft for inspection when nothing is wrong.
- A **missed problem** clears an aircraft to fly when it has a fault.

Both are common. The Pentagon's test office found that F-35 production aircraft went 0.71 flight hours between diagnostic false alarms, against a requirement of 50 (DOT&E FY2017; S13). GAO found that the US military services "generally lack metrics to evaluate the results of predictive maintenance" (GAO-23-105556; S9).

Accuracy counts both mistakes as equally bad. In maintenance they are not: Scania priced a missed truck failure at up to 500 and an unnecessary workshop check at 7 to 10 (S11). So this project scores the models by the cost of their decisions. Sources and exact quotes for every outside claim are in [docs/sources.md](docs/sources.md).

## Data

The NGAFID aviation maintenance dataset (Yang and Desell, NeurIPS 2022; Zenodo record 6624956, CC BY 4.0; S12), the authors' benchmark subset:

- 11,446 flights of Cessna 172 training aircraft at one flight school: 5,602 in the two days before an **unscheduled repair** (a repair done because a problem was found, not a planned service), and 5,844 in the two days after one.
- 19 kinds of repair, such as an intake gasket leak or an engine running rough.
- 23 sensors recorded every second, including engine RPM, oil pressure, oil temperature and the temperatures of each of the 4 cylinders.

The public files have no aircraft ID and no dates, so the project uses the dataset authors' own train and test groups (D12, D38). Data checks are in [docs/data.md](docs/data.md).

## What I did

1. **Summarised each flight** into 162 numbers: for each sensor the average, spread, lowest, highest and share of missing readings, plus flight length.
2. **Trained both models on the same numbers,** so any difference comes from the model.
3. **Priced the decisions.** Cost = missed problems x R + unnecessary inspections x 1, for R from 5 to 100. R = 50 is the reference. Two rules with no model are scored too: inspect every aircraft, and inspect none.
4. **Kept test data out of every step.** Each model is trained on 4 of 5 groups and tested on the fifth, five times. Settings and the inspection cutoff are chosen inside the training groups only. Everything is repeated with 5 random seeds.
5. **Recomputed costs for rarer problems.** Half the flights in this dataset are problem flights; in a real fleet far fewer are. Costs were recomputed for assumed shares from 1% to 40% (below).
6. **Tested whether differences are larger than chance.** Whole repair types are resampled 4,000 times to get 95% intervals, and the p-values are corrected for testing 11 shares (Holm). The reading rule was written down before the test was run (D38).
7. **Checked what the models detect,** and then tested fixes:
   - oil pressure before and after each kind of repair;
   - the full pipeline again without the oil sensors;
   - the full pipeline on steady-cruise readings only, comparing each cylinder with the other three in the same second;
   - a test a shop visit cannot pass: among flights before a repair, does the risk score rise as the repair gets closer?
   - a higher cost for missing an engine or cylinder problem than a baffle or gasket problem.

Every choice, with the options that lost and why, is in [docs/decisions.md](docs/decisions.md). The rules for reading each fix were written down before its run (D43).

## Results

**1. With all sensors, the complex model looked cheaper at some shares.** Cost per 1,000 flights at R = 50, in units of one unnecessary inspection (gradient boosting: mean over 5 runs):

| Share of flights that are problem flights | Inspect every aircraft | Inspect none | Logistic regression | Gradient boosting |
|---|---|---|---|---|
| 49% (this dataset) | 511 | 24,471 | 515 | 510 |
| 10% (assumed) | 900 | 5,000 | 900 | 844 |
| 5% (assumed) | 950 | 2,500 | 869 | 802 |
| 1% (assumed) | 990 | 500 | 414 | 391 |

The difference is larger than chance at 1%, 5% and 7.5% (D40). At the other shares the data cannot tell the models apart. One reason is that at higher shares both models inspect nearly every aircraft, so their decisions are the same (D41).

**2. The models mostly detect the shop visit, through oil pressure** (D42, D47):

| Inputs | How well the models separate problem flights (ROC AUC) | Cheaper model at R = 50 |
|---|---|---|
| All 162 numbers | 0.77 complex, 0.75 simple | Complex, at 1%, 5%, 7.5% |
| Without the 14 oil numbers | 0.60 complex, 0.59 simple | Simple, at 7.5%, 10%, 15% (by 2 to 3 per 1,000 flights) |
| Steady cruise only, no oil | 0.56 complex, 0.56 simple | Neither |

ROC AUC is the chance that a model gives a random problem flight a higher risk score than a random healthy flight: 0.5 is guessing, 1 is perfect. Removing oil removes about two thirds of what the models can tell apart.

Why oil pressure points to the visit and not the fault:
- It is about 1.4 units higher after the repair than before it, for intake gasket leaks, rocker cover leaks and loose baffle screws alike. None of those repairs has a link to oil pressure.
- It does not change over the last 5 flights before the repair, so nothing builds up.
- The repairs with no oil step (engine failure, rough running, overspeed) are also the ones both models detect no better than guessing.

**3. Little sign of a fault building up.** Among flights before a repair, the risk score is only a little higher on the last two flights than on flights 4 and 5 before (ROC AUC 0.50 to 0.55). On steady-cruise readings, only the simple model passes this test, and by a margin of 0.001 (D46 to D48).

**4. Severe problems are missed more often.** Both models miss engine and cylinder problems more often than other problems. If a missed engine or cylinder problem costs 10 times more, the complex model's advantage remains at 1% and 5% and disappears at 10% (D49).

Full tables, the spread across runs and every check are in [docs/results.md](docs/results.md).

## What this means

- **For the main question:** the complex model's cost advantage came from a signal tied to the shop visit. Without it, the simple model is as good. A complex model should not be chosen here on the strength of the first result.
- **For a maintenance manager:** these models mostly tell whether an aircraft has just come out of the shop, which the maintenance records already show. They do worst on the engine problems that matter most.
- **For model evaluation in general:** a model can pass leakage checks, significance tests and a test on repair types it never saw, and still be detecting something other than the fault. A signal shared by every repair visit passes all three. Checking what the model relies on, and removing it, is what showed this.

## Where the assumed shares come from

The real share is the fraction of a fleet's flights that fall in the two days before an unscheduled repair. It cannot be worked out from public data: the paper gives neither the number of aircraft nor the fleet's total flights, and no public figure for repairs per training aircraft was found (D26). So the project tests 10 shares from 1% to 40%, spaced so that each step multiplies the share by a similar amount, and reports where each answer holds.

To make a share concrete, it is turned into flight hours between unscheduled repairs of one aircraft, using this dataset's own counts (4.04 flights before each repair, 1.53 hours per flight; D27). For example, 1% means about 620 flight hours between repairs, 5% about 124 hours, and 10% about 62 hours.

The costs are reweighted as if problem flights were that rare, and the cutoffs are chosen again on training data (D16, D22). This assumes healthy flights far from any repair look like the after-repair flights in this data (checked in D36).

## The published benchmark

The dataset's authors report 76.1% accuracy for their deep learning model. Their code kept the version of the model that scored best on the test data and reported that score, and it scaled the sensor readings using test flights too. Both let test data influence the model, so the reported number is likely too high. Details are in [docs/published_benchmark.md](docs/published_benchmark.md). The deep model is not retrained here: on this laptop the published schedule would take about 770 hours per test group (D13).

## Limits

- One fleet of small training aircraft at one flight school. Not airliners or military jets.
- No aircraft IDs, so flights from the same aircraft can be in both training and test data.
- The cost ratio R is assumed. The reference value of 50 comes from trucks.
- The share of problem flights in a real fleet is assumed.
- Every healthy flight in the data is a flight just after a repair. How the models score ordinary flights is not measured.
- A "before" label means a repair followed, not that the flight showed the fault.
- Flight summaries lose short events within a flight, such as a brief temperature spike.

## What I would do next

1. Get work orders for the repairs, to confirm what was done at each visit (for example whether the oil was changed).
2. Get data with aircraft IDs and flights far from any repair, so each engine can be compared with its own history.
3. Replace the assumed share and cost ratio with real figures from a maintenance organization.
4. Look for fault signals in shorter windows of the per-second data (for example one cylinder heating up during climb) rather than in whole-flight summaries.

## Run it

```
uv sync
uv run pytest -q
```

Download `2days.tar.gz` (about 1.1 GB) from Zenodo record 6624956 into `data/raw/ngafid/` and check it against `data/checksums.md5` (steps in [docs/data.md](docs/data.md)). Then:

```
uv run amp features   # build the per-flight summary tables
uv run amp run        # train and test both models for every R, share and seed; writes results/
uv run amp run --feature-set no_oil --schemes main new_types         # without oil sensors
uv run amp run --feature-set steady_no_oil --schemes main new_types  # steady cruise, no oil
uv run amp compare    # compare the three feature sets
uv run amp report     # print the main numbers
```

The full run takes about 100 minutes on a laptop with 8 parallel jobs; the two feature-set runs take about 8 and 25 minutes. `uv run amp run --quick` is a short test run that writes to `artifacts/quick/`.

## Repository map

- `src/aircraft_maintenance/`: the code. `data.py` loads the flights, `features.py` builds the whole-flight summaries and selects a feature set, `operating_state.py` builds the steady-cruise features, `models.py` defines the two models, `splits.py` makes the train and test groups, `scoring.py` computes costs and cutoffs, `significance.py` runs the block bootstrap, `severity.py` the severity-weighted costs, `fault_checks.py` the oil-step and build-up checks, `method_checks.py` and `analysis.py` the other checks, `experiment.py` runs everything, `cli.py` holds the `amp` commands.
- `results/`: the committed output of the full run; `results/feature_sets/` holds the two other feature sets.
- `tests/`: tests, with small extracts of the real data.
- `docs/results.md`: all result tables and checks.
- `docs/decisions.md`: every design choice, the options that lost, and the limits.
- `docs/sources.md`: every outside claim with its source and exact quote.
- `docs/data.md`: dataset facts and data checks.
- `docs/published_benchmark.md`: the published benchmark and its leak.
