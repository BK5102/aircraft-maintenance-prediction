# aircraft-maintenance-prediction

Should an aircraft be sent for inspection before its next flight? This project trains two machine learning models on real flight recordings from a fleet of training aircraft. It compares them by what their decisions would cost, not by how often they are right.

## In short

- **Data:** 11,446 real flights of Cessna 172 training aircraft. Each flight is labelled as flown in the two days before an unscheduled repair, or in the two days after it.
- **Models:** logistic regression, a simple model whose every input has one readable weight, against gradient boosting, a more complex model that is usually stronger on tables of numbers. Both get the same inputs.
- **Scoring:** each flight gets one decision, "inspect" or "fly". A missed problem is counted as R times as costly as an unnecessary inspection, for R from 5 to 100.
- **Result 1:** gradient boosting is better at telling problem flights from healthy ones.
- **Result 2:** in this dataset half of all flights are problem flights. Inspecting every aircraft is then almost as cheap as using either model. Gradient boosting saves money only when a missed problem costs about 12 unnecessary inspections or fewer.
- **Result 3:** when problem flights are rare, the better model does save money. If 5% of flights are problem flights and a missed problem costs 50 inspections, gradient boosting costs 16% less than inspecting every aircraft and 8% less than logistic regression. The 5% is an assumption: the real figure for this fleet is not published.
- **Result 4:** the models may be detecting that maintenance was done, not a fault building up. They do worst on engine running problems.
- **Also:** the benchmark published with this dataset let test data influence training, so its reported accuracy is probably too high.

## The problem

Maintenance prediction systems read aircraft sensor data and flag aircraft that may need work. They make two kinds of mistake:

- A **false alarm** sends an aircraft for inspection when nothing is wrong.
- A **missed problem** clears an aircraft to fly when it has a fault.

Both are common. The Pentagon's test office found that F-35 production aircraft went 0.71 flight hours between diagnostic false alarms, against a requirement of 50, and had 14 false alarms for every valid maintenance event (DOT&E FY2017; S13). GAO found that the US military services "generally lack metrics to evaluate the results of predictive maintenance" (GAO-23-105556; S9).

Models are usually judged by accuracy, the share of correct decisions. Accuracy counts both mistakes as equally bad. In maintenance they are not: Scania priced a missed truck failure at up to 500 and an unnecessary workshop check at 7 to 10 (S11). So a model with higher accuracy can still lead to more expensive decisions. This project scores the models by cost instead.

Sources and exact quotes for every outside claim are in [docs/sources.md](docs/sources.md).

## Data

The NGAFID aviation maintenance dataset, published by Yang and Desell at NeurIPS 2022 (Zenodo record 6624956, CC BY 4.0; S12). This project uses the authors' benchmark subset:

- 11,446 real flights of Cessna 172 training aircraft at one flight school.
- 5,602 flights in the two days before an unscheduled repair, and 5,844 flights in the two days after one. **Unscheduled maintenance** is a repair done because a problem was found, not because a planned service came due.
- 19 kinds of repair, such as an intake gasket leak or an engine running rough.
- 23 sensors recorded every second, including engine RPM, oil pressure, oil temperature and cylinder temperatures.

The public files have no aircraft ID and no dates. So the flights cannot be split by aircraft, and the project uses the dataset authors' own split instead (D12). Data checks are in [docs/data.md](docs/data.md).

## What I did

1. **Summarised each flight.** For each sensor: average, spread, lowest, highest and share of missing readings, plus flight length. That gives 162 numbers per flight.
2. **Trained the two models on the same numbers,** so that any difference comes from the model and not from its inputs.
3. **Priced the decisions.** Cost = (missed problems × R) + (unnecessary inspections × 1). R = 50 is marked as a reference, from Scania's published cost table. Two simple rules are scored as well: inspect every aircraft, and inspect none.
4. **Chose a cutoff for each R.** A model gives each flight a risk score. A flight is inspected when its score is above a cutoff. The cutoff is chosen on training data only, then used unchanged on test data.
5. **Kept test data out of every step.** The flights are split into 5 groups. Each model is trained on 4 groups and tested on the fifth, five times, so every flight is tested once by a model that never saw it (cross-validation). Everything is repeated with 5 random seeds to show how much results vary from run to run.
6. **Checked what the models detect:** flights 1 day before a repair against 2 days before, results by kind of repair, and repair kinds the model never saw in training.
7. **Recomputed costs for rarer problems.** In a real fleet, problem flights are far fewer than half. Costs were recomputed as if they were 1%, 5% or 10% of flights.

Every choice, with the options that lost and why, is in [docs/decisions.md](docs/decisions.md).

## Results

Cost per 1,000 flights when a missed problem costs 50 unnecessary inspections (R = 50). Lower is better. Gradient boosting's values are averages over 5 runs.

| Share of flights that are problem flights | Inspect every aircraft | Inspect none | Logistic regression | Gradient boosting |
|---|---|---|---|---|
| 49% (this dataset) | 511 | 24,471 | 515 | 510 |
| 10% (assumed) | 900 | 5,000 | 900 | 844 |
| 5% (assumed) | 950 | 2,500 | 869 | 802 |
| 1% (assumed) | 990 | 500 | 414 | 391 |

1. **Gradient boosting ranks flights better.** ROC AUC is 0.77 against 0.75 for logistic regression, higher in every run. ROC AUC is the chance that a model gives a random problem flight a higher risk score than a random healthy flight: 0.5 is guessing, 1 is perfect.
2. **In this dataset, inspecting every aircraft is almost as cheap as either model.** When half the flights are problem flights, nearly every flight is worth inspecting. Gradient boosting's 510 against 511 is smaller than the variation between runs. It is clearly cheaper only when a missed problem costs about 12 inspections or fewer: at R = 5 it costs 8% less than inspecting everything.
3. **When problems are rarer, the better ranking saves money.** At 5% and 10%, gradient boosting is the cheapest option at every R from 5 to 100, in every run. At 1% it is the cheapest from R = 10 upward. Logistic regression is sometimes no cheaper than inspecting everything.
4. **On kinds of repair the model never saw in training, the advantage is not reliable.** There, gradient boosting is cheaper than logistic regression at some values of R and not at others.
5. **The models may be detecting the repair, not the fault.** Both rely mostly on oil pressure readings. Flights 1 day before a repair score about the same as flights 2 days before, although a developing fault should be easier to see closer to the repair. The models do best on repairs of engine baffles (metal plates that guide cooling air) and of leaking seals, gaskets and covers. They do close to guessing on engine running problems, such as rough running and overspeed. My reading, made after seeing these results: the models mostly detect a change that the repair work makes, not a fault building up before it. The data cannot prove this, because it has no flights far from a repair (D25).

Full tables, the spread across runs and every check are in [docs/results.md](docs/results.md).

## Where the 1%, 5% and 10% come from

They are my assumptions. They are not measured and not taken from any source.

The real share is the fraction of all the fleet's flights that fall in the two days before an unscheduled repair. It cannot be worked out from public data: the dataset's paper gives neither the number of aircraft nor the fleet's total flights, and the dataset keeps only flights close to a repair. So I picked round values. For scale, if an aircraft flies about the same amount every day, a 10% share means one unscheduled repair every 20 days of flying, 5% means every 40 days, and 1% every 200 days.

To get the costs, the test results are reweighted as if problem flights were that rare, and the cutoffs are chosen again on training data (D16, D22). This also assumes that healthy flights far from any repair look like the after-repair flights in this data.

## The published benchmark

The dataset's authors report 76.1% accuracy for their deep learning model, where always guessing "after" scores 51.1%. Their code trained for 200 rounds, kept the version of the model that scored best on the test data, and then reported its score on that same test data. It also scaled the sensor readings using all flights, test flights included. Both let test data influence the model, so the reported number is likely too high. Details are in [docs/published_benchmark.md](docs/published_benchmark.md).

The deep model is not retrained here: on this laptop the published training schedule would take about 770 hours per test group (D13).

## Limits

- One fleet of small training aircraft at one flight school. Not airliners or military jets.
- No aircraft IDs, so flights from the same aircraft can be in both training and test data.
- The cost ratio R is assumed. The reference value of 50 comes from trucks.
- The share of problem flights in a real fleet is assumed.
- Every healthy flight in the data is a flight just after a repair. How the models score ordinary flights is not measured.
- A "before" label means a repair followed, not that the flight showed the fault.
- Flight summaries lose short events within a flight, such as a brief temperature spike.

## What I would do next

1. Get the fleet's flight and repair counts, to replace the assumed share with a measured one.
2. Get data with aircraft IDs and flights far from any repair.
3. Replace the assumed cost ratio with real costs from a maintenance organization.
4. Train the published sequence model on a GPU, with its leak removed, to see whether second-by-second patterns add anything over flight summaries.

## Run it

```
uv sync
uv run pytest -q
```

Download `2days.tar.gz` (about 1.1 GB) from Zenodo record 6624956 into `data/raw/ngafid/` and check it against `data/checksums.md5` (steps in [docs/data.md](docs/data.md)). Then:

```
uv run amp features   # build the per-flight summary table
uv run amp run        # train and test both models for every R, share and seed; writes results/
uv run amp report     # print the main numbers
```

The full run takes about 100 minutes on a laptop with 8 parallel jobs. `uv run amp run --quick` is a short test run that writes to `artifacts/quick/`.

## Repository map

- `src/aircraft_maintenance/`: the code. `data.py` loads the flights, `features.py` builds the summaries, `models.py` defines the two models, `splits.py` makes the train and test groups, `scoring.py` computes costs and cutoffs, `experiment.py` runs everything, `analysis.py` holds the checks of what the models detect, `cli.py` holds the `amp` commands.
- `results/`: the committed output of the full run.
- `tests/`: tests, with small extracts of the real data.
- `docs/results.md`: all result tables and checks.
- `docs/decisions.md`: every design choice, the options that lost, and the limits.
- `docs/sources.md`: every outside claim with its source and exact quote.
- `docs/data.md`: dataset facts and data checks.
- `docs/published_benchmark.md`: the published benchmark and its leak.
