# aircraft-maintenance-prediction

Before each flight, a maintenance team decides: inspect this aircraft, or let it fly? This project asks one question about that decision: **does a complex model make cheaper inspect-or-fly decisions than a simple one?** "Cheaper" counts both kinds of mistake, weighted by what each costs.

**Short answer: no, not for a reason that would hold in a real fleet.** The complex model first looked cheaper. A closer look showed its edge came from a change in oil pressure made at the repair visit itself, not from the fault. With the oil sensors removed, the simple model is just as cheap.

## The problem

A model that flags aircraft for inspection can be wrong in two ways:

- A **false alarm**: the aircraft is inspected and nothing is wrong.
- A **missed problem**: the aircraft flies with a fault.

Both happen in practice: F-35 aircraft went 0.71 flight hours between diagnostic false alarms, against a requirement of 50 (S13). And they do not cost the same: Scania priced a missed truck failure at up to 500 and an unnecessary workshop check at 7 to 10 (S11). Accuracy counts both mistakes as equal, so this project scores each model by the total cost of its decisions instead. Sources and quotes are in [docs/sources.md](docs/sources.md).

## The data

The NGAFID maintenance dataset (Yang and Desell, NeurIPS 2022; Zenodo record 6624956; S12). It comes from Cessna 172 training aircraft at one flight school.

- **11,446 flights.** 5,602 were flown in the 2 days before an **unscheduled repair** (a repair made because a problem was found). 5,844 were flown in the 2 days after one. The first group is "problem flights", the second "healthy flights".
- **19 repair types,** such as an intake gasket leak, a loose baffle screw or an engine running rough.
- **23 sensors, one reading per second:** engine RPM, oil pressure, oil temperature, fuel flow, the exhaust and head temperature of each of the 4 cylinders, airspeed, altitude, voltages and others. A flight lasts 10 minutes to 5.7 hours, so one flight is a table of 605 to 20,679 rows by 23 columns.
- **What is missing:** no aircraft ID, no dates, no work orders. This limits what any model can show (below).

The download (1.1 GB) holds a header file, one row per flight with its label, repair type, days from the repair and test group, and a file of per-second arrays. Data checks are in [docs/data.md](docs/data.md).

## From raw readings to model inputs

Each flight is turned into one row of numbers, so both models see the same table.

1. **Read each flight's array** of seconds x 23 sensors.
2. **Summarise each sensor over the flight** into 7 numbers: average, spread (standard deviation), lowest, highest, 5th and 95th percentile, and the share of seconds with no reading. A missing second is skipped, not set to zero. 23 sensors x 7 + flight length = **162 numbers per flight.**
3. **Fill gaps using training flights only.** If a sensor has no reading at all in a flight, the simple model fills the gap with the median of the training flights. The complex model handles gaps itself.
4. **A second input set, steady cruise only,** for the follow-up checks. It keeps only seconds where the engine and the flight are steady (RPM at least 2,000, airspeed at least 65 knots, level flight, RPM stable over 60 seconds). It then compares each cylinder's temperature with the average of all four in the same second. A cylinder running hotter than the others points to that cylinder, whatever the weather. This gives 34 numbers per flight (D44).

Summaries give both models one row per flight that can be checked and explained. They lose short events, such as a brief temperature spike (D13, D51).

## How the models were compared

**The two models.** Logistic regression is the simple one: one readable weight per input, added up into a risk score. Gradient boosting is the complex one: many small decision trees, each correcting the errors of the ones before it. Both get the same 162 numbers, so any difference comes from the model, not the inputs.

**From risk score to decision.** Each model gives every flight a risk score from 0 to 1. Flights above a cutoff are inspected. The cutoff is the one that gives the lowest cost on the training flights.

**Pricing the decisions.** Cost = missed problems x R + false alarms x 1. R is how many unnecessary inspections one missed problem is worth. R = 50 is the reference; R from 5 to 100 is tested too. Two rules with no model are scored as well: "inspect every aircraft" and "inspect none". A model is only useful if it beats both.

Example: in 1,000 flights with 50 problem flights and R = 50, "inspect every aircraft" costs 950 (950 false alarms) and "inspect none" costs 2,500 (50 misses x 50).

**Keeping test data out.** The flights are split into the authors' 5 groups. Each model is built on 4 and tested on the fifth, five times over. Every fitted step (gap filling, scaling, model settings, the cutoff) uses the 4 training groups only. Everything is repeated with 5 random seeds. A second split holds out whole repair types, to test problems the model has never seen (D38).

**Real fleets have fewer problem flights.** Half the flights here are problem flights because the authors chose them that way. The real share cannot be worked out from public data (D26), so costs are recomputed for assumed shares from 1% to 40%, reweighting each flight and choosing the cutoff again on training data (D16, D22). In flight hours between unscheduled repairs of one aircraft, 1% is about 620 hours, 5% about 124 and 10% about 62 (D27).

**Could a difference be luck?** The cost difference is recomputed 4,000 times on resampled data. Whole repair types are resampled together, because flights from one repair come from one aircraft. The p-values are corrected for testing 11 shares (Holm), and the reading rule was written down before the test was run (D38).

Every choice, the options that lost and why, is in [docs/decisions.md](docs/decisions.md).

## What I found

**1. With all sensors, the complex model looked cheaper.** Cost per 1,000 flights at R = 50 (mean of 5 seeds):

| Share of problem flights | Inspect every aircraft | Inspect none | Simple model | Complex model |
|---|---|---|---|---|
| 49% (this dataset) | 511 | 24,471 | 515 | 510 |
| 10% | 900 | 5,000 | 900 | 844 |
| 5% | 950 | 2,500 | 869 | 802 |
| 1% | 990 | 500 | 414 | 391 |

The difference is larger than chance at 1%, 5% and 7.5% (D40). At other shares the data cannot tell the models apart, partly because both models then inspect almost every aircraft (D41).

**2. Then I checked what the models rely on. Most of it is oil pressure, and oil pressure tracks the repair visit, not the fault** (D42):

- Oil pressure is about 1.4 units higher after the repair than before it. The step is the same for intake gasket leaks, rocker cover leaks and loose baffle screws. None of those repairs has any link to oil pressure.
- It does not change over the last 5 flights before the repair, so it does not build up as a fault would.
- The repairs with no oil step (engine failure, rough running, overspeed) are the ones both models detect no better than guessing.

The likely cause is something done at every visit, such as an oil change. Without work orders this cannot be confirmed, so it is reported as likely, not proven.

**3. Without oil, the complex model's advantage is gone.** I reran the whole pipeline without the 14 oil numbers, and again on steady-cruise readings only (D43, D47, D48):

| Inputs | How well the models separate the flights (ROC AUC) | Cheaper model at R = 50 |
|---|---|---|
| All 162 numbers | complex 0.77, simple 0.75 | Complex, at 1%, 5%, 7.5% |
| Without the oil numbers | complex 0.60, simple 0.59 | Simple, at 7.5%, 10%, 15% (by 2 to 3 per 1,000 flights) |
| Steady cruise, no oil | complex 0.56, simple 0.56 | Neither |

ROC AUC is the chance that a model scores a random problem flight above a random healthy flight. 0.5 is guessing, 1 is perfect. Removing oil removes about two thirds of what the models can tell apart. Without it, both models make almost the same decisions as "inspect every aircraft" or "inspect none".

**4. Little sign of a fault building up.** A shop visit cannot change flights flown before it. So a model that sees a developing fault should score the last 2 flights before a repair higher than flights 4 and 5 before it. The scores barely rise (ROC AUC 0.50 to 0.55). On steady-cruise readings only the simple model passes, by a margin of 0.001 (D46).

**5. Severe problems are missed more often.** Both models miss engine and cylinder problems more often than others. If a missed engine or cylinder problem costs 10 times more, the complex model's advantage holds at 1% and 5% and disappears at 10% (D49).

Full tables and every check are in [docs/results.md](docs/results.md).

## What this means

- **For the main question:** the complex model's cost advantage came from a signal tied to the repair visit. Without it, the simple model is as good. The first result is not a reason to choose the complex model.
- **For a maintenance manager:** these models mostly tell whether an aircraft has just come out of the shop, which the records already show. They do worst on the engine problems that matter most.
- **For model evaluation:** the complex model passed the leakage checks, the significance test and the test on unseen repair types, and was still detecting something other than the fault. A change made at every repair visit passes all three. Checking what the model relies on, and removing it, is what showed this.

## Why I stopped here

The limit is the data, not the model. With no work orders, a change made at the visit cannot be told apart from a fault. With no aircraft IDs or dates, an engine cannot be compared with its own history. With at most 5 flights before each repair, a fault that is already present looks the same on all of them.

A sequence model on the raw per-second readings, like the authors' deep model, was considered and not built (D51). With oil it would learn the same visit step. Without oil it might find short patterns the summaries lose, but a gain could still not be credited to the fault without work orders. It would also take about 85 minutes of laptop time per training pass (D13). The authors' published accuracy of 76.1% is likely too high: their code chose the model by its test score and scaled readings using test flights ([docs/published_benchmark.md](docs/published_benchmark.md)).

## Limits

These limit the answer to the main question:

- **Every healthy flight in the data is a flight just after a repair.** How the models score ordinary flights is not measured. This is also why a change made at the repair visit can look like a warning sign to a model.
- **There are no work orders,** so what was done at each visit (for example an oil change) cannot be confirmed. The oil-pressure explanation is likely, not proven.
- **The cost ratio R is assumed.** The reference value of 50 comes from trucks. Costs for R from 5 to 100 are in `results/cost_curves.csv`.
- **The share of problem flights in a real fleet is assumed.** The answer is reported for each share from 1% to 40%.
- **A "before" label means a repair followed, not that the flight showed the fault.** Some problem flights may look normal, which caps how well any model can do.

Other limits:

- No aircraft IDs, so flights from the same aircraft can be in both training and test data.
- Flight summaries lose short events within a flight, such as a brief temperature spike.
- One fleet of small training aircraft at one flight school. Not airliners or military jets.

## What I would do next

1. Get work orders for the repairs, to confirm what was done at each visit (for example whether the oil was changed).
2. Get data with aircraft IDs and flights far from any repair, so each engine can be compared with its own history.
3. Replace the assumed share and cost ratio with real figures from a maintenance organization.
4. Look for fault signals in shorter windows of the per-second data (for example one cylinder heating up during climb) rather than in whole-flight summaries, once work orders can confirm what was found.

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

- `src/aircraft_maintenance/`: the code. `data.py` reads the files, `features.py` and `operating_state.py` build the per-flight inputs, `models.py` the two models, `splits.py` the test groups, `scoring.py` costs and cutoffs, `significance.py` the resampling test, `fault_checks.py` the oil and build-up checks, `experiment.py` runs everything, `cli.py` the `amp` commands.
- `results/`: committed output of the full run. `results/feature_sets/` holds the no-oil and steady-cruise runs.
- `docs/`: `results.md` (all tables), `decisions.md` (every choice and why), `data.md` (dataset facts), `sources.md` (outside claims with quotes), `published_benchmark.md`.
- `tests/`: tests, with small extracts of the real data.
