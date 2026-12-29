# aircraft-maintenance-prediction

Before each flight, a maintenance team makes a choice: inspect the aircraft, or let it fly. A computer model can help by reading the aircraft's sensor data and flagging the flights that look risky. This project asks one question about such models: **does a complex model make cheaper inspect-or-fly decisions than a simple one?** Here, "cheaper" means fewer mistakes, with each kind of mistake weighted by what it costs.

**Short answer: no.** At first, the complex model did look cheaper. However, a check of what the models were reading showed that the advantage came from a change in oil pressure made at the repair visit itself, not from the fault. Once the oil sensors were removed, the simple model was just as cheap.

## The problem

A model that flags aircraft for inspection can make two kinds of mistake:

- A **false alarm**: the aircraft is inspected, but nothing is wrong.
- A **missed problem**: the aircraft flies with a fault.

Both mistakes happen in practice. For example, the Pentagon's test office found that F-35 aircraft went 0.71 flight hours between diagnostic false alarms, against a requirement of 50 (S13). Moreover, the two mistakes do not cost the same. A missed fault can mean a much larger repair or an unsafe flight, while a false alarm costs one unneeded inspection.

For this reason, accuracy is the wrong measure here. Accuracy counts both mistakes as equally bad. This project therefore scores each model by the total cost of its decisions. Sources and exact quotes for every outside claim are in [docs/sources.md](docs/sources.md).

## The data

To answer this question with real flights, the project uses the NGAFID maintenance dataset (Yang and Desell, NeurIPS 2022; Zenodo record 6624956; S12). It comes from Cessna 172 training aircraft at one flight school.

- **11,446 flights.** Of these, 5,602 were flown in the 2 days before an **unscheduled repair** (a repair made because a problem was found). The other 5,844 were flown in the 2 days after one. This project calls the first group "problem flights" and the second "healthy flights".
- **19 repair types,** such as an intake gasket leak, a loose baffle screw or an engine running rough.
- **23 sensors, each read once per second.** They include engine RPM, oil pressure, oil temperature, fuel flow, the exhaust and head temperature of each of the 4 cylinders, airspeed, altitude and electrical voltage. Since a flight lasts from 10 minutes to 5.7 hours, each flight is a table of 605 to 20,679 rows by 23 columns.
- **What is missing:** there are no aircraft IDs, no dates and no work orders. As the results show, this limits what any model can prove.

The download (1.1 GB) holds two parts: a header file with one row per flight (its label, repair type, days from the repair and test group), and a file with each flight's per-second readings. Checks of the data are in [docs/data.md](docs/data.md).

## From raw readings to model inputs

Both models need the same input: one row of numbers per flight. So each flight's table of readings is first turned into a short list of numbers.

1. **Read each flight's readings:** one row per second, one column per sensor.
2. **Summarise each sensor over the whole flight** with 7 numbers: the average, the spread (standard deviation), the lowest and highest values, the 5th and 95th percentiles, and the share of seconds with no reading. Seconds with no reading are skipped, not counted as zero. With 23 sensors, this gives 23 x 7 = 161 numbers. Adding the flight length makes **162 numbers per flight.**
3. **Fill gaps using the training flights only.** Sometimes a sensor has no reading at all in a flight. In that case the simple model fills the gap with the middle value (median) of the training flights, so test flights never affect it. The complex model handles gaps on its own.
4. **Build a second set of inputs from steady cruise only,** for the follow-up checks. This keeps only the seconds when the aircraft is cruising with the engine at a steady setting: RPM at least 2,000, airspeed at least 65 knots, climbing or descending at less than 300 feet per minute, and RPM stable over 60 seconds. It then compares each cylinder's temperature with the average of all four cylinders in the same second. Those four cylinders share the same weather, altitude and power setting. So if one cylinder runs hotter than the other three, the cause is more likely to be in that cylinder. This gives 34 numbers per flight (D44).

Summaries make the inputs easy to check and explain. On the other hand, they lose short events, such as a brief temperature spike (D13, D51).

## How the models were compared

**The two models.** Logistic regression is the simple model. It gives each input one weight and adds them up into a risk score, so each weight can be read directly. Gradient boosting is the complex model. It builds many small decision trees, where each new tree corrects the errors of the trees before it. Both models get the same 162 numbers. As a result, any difference between them comes from the model, not from the inputs.

**From risk score to decision.** Each model gives every flight a risk score between 0 and 1. A flight whose score is above a cutoff is sent for inspection. The cutoff is set to whatever value gives the lowest cost on the training flights.

**Counting the cost of the decisions.** The cost of a set of decisions is:

> Cost = (number of missed problems x R) + (number of false alarms x 1)

Here R is the **cost ratio**: how many unneeded inspections one missed problem is worth. For example, R = 50 means that missing one problem is as bad as 50 unneeded inspections.

**How R was set.** No public cost figures exist for these aircraft, so the reference value of R was taken from a related field (D5). Scania, the truck maker, published a cost table for predicting truck failures, with each cost set by the company's own experts (S11). The table has two kinds of cost. A missed or late warning of a failure costs 200 to 500. An unneeded workshop check costs 7 to 10. The values used here are the two costs for a failure that is about to happen. If the truck is about to fail and no warning is given, the cost is 500. If the truck is healthy but a warning of an imminent failure sends it to the workshop, the cost is 10. These are also the largest cost of each kind. Dividing one by the other gives **R = 500 / 10 = 50**.

Other pairs of costs in the same table give other ratios. The lowest is 20: the cheapest missed or late warning (200, for example a warning that comes one step too late) against the most expensive check (10). The highest is about 71: a missed imminent failure (500) against the cheapest check (7). In addition, a truck is not an aircraft, so any single value is uncertain. For both reasons, the project also tests every R from 5 to 100, a range that covers all of these ratios. There are 28 values in all: 25 values spaced so that each step multiplies R by about 1.13, plus 10, 20 and 50. The results then show where, if anywhere, the cheaper model changes.

As a baseline, two rules that use no model at all are scored too: "inspect every aircraft" and "inspect none". A model is only useful if it beats both. For example, take 1,000 flights with 50 problem flights and R = 50. Inspecting every aircraft gives 950 false alarms, so it costs 950. Inspecting none misses all 50 problems, so it costs 50 x 50 = 2,500.

**Keeping test data out.** The flights are split into the dataset authors' 5 groups. Each model is built on 4 groups and tested on the fifth, and this is repeated so that every group is tested once. Every step that learns from data (gap filling, scaling, model settings and the cutoff) uses the 4 training groups only. In addition, the whole process is repeated with 5 random seeds, and the spread across them is reported. A second split holds out whole repair types, to test the models on problems they have never seen (D38).

**Adjusting for real fleets.** In this dataset, half the flights are problem flights, because the authors chose them that way. In a real fleet, far fewer are. The real share cannot be worked out from public data (D26). Instead, costs are recomputed for assumed shares from 1% to 40%. To do this, each flight is given a weight as if problem flights were that rare, and the cutoff is chosen again on the training flights (D16, D22). To put the shares in plain terms: 1% means about 620 flight hours between unscheduled repairs of one aircraft, 5% about 124 hours and 10% about 62 hours, based on this dataset's own counts (D27).

**Checking that a difference is not luck.** Finally, the cost difference between the models is recomputed 4,000 times on resampled data. Whole repair types are resampled together, because flights from one repair come from one aircraft and are not independent. The results are then corrected for testing 11 shares at once (the Holm method). The rule for reading this test was written down before the test was run (D38).

Every choice, the options that lost and the reasons, is in [docs/decisions.md](docs/decisions.md).

## What I found

**1. With all sensors, the complex model looked cheaper.** The table shows the cost per 1,000 flights at R = 50, averaged over 5 seeds:

| Share of problem flights | Inspect every aircraft | Inspect none | Simple model | Complex model |
|---|---|---|---|---|
| 49% (this dataset) | 511 | 24,471 | 515 | 510 |
| 10% | 900 | 5,000 | 900 | 844 |
| 5% | 950 | 2,500 | 869 | 802 |
| 1% | 990 | 500 | 414 | 391 |

The difference is larger than luck would explain at shares of 1%, 5% and 7.5% (D40). At the other shares, the data cannot tell the two models apart. One reason is that at higher shares both models inspect almost every aircraft, so they make the same decisions (D41).

**2. However, most of what the models used was oil pressure, and oil pressure changes at the repair visit, not with the fault** (D42). Three facts support this:

- Oil pressure is about 1.4 units higher after the repair than before it. The change is the same size for intake gasket leaks, rocker cover leaks and loose baffle screws, and none of those repairs has anything to do with oil pressure.
- Oil pressure stays almost flat over the last 5 flights before the repair, and if anything falls slightly. Then, after the visit, it jumps by about 1.4 units. The jump is about 20 times the size of the change over the flights before it, and in the opposite direction, so it is not the end of a gradual rise (D52).
- The repairs with no oil step (engine failure, rough running, overspeed) are the same ones that both models detect no better than guessing.

The most likely cause is something done at every visit, such as an oil change. Without work orders this cannot be confirmed, so it is reported as likely, not proven.

**3. Without oil, the complex model's advantage disappeared.** To test this, I reran the whole process without the 14 oil numbers, and then again using steady-cruise readings only (D43, D47, D48):

| Inputs | How well the models separate the flights (ROC AUC) | Cheaper model at R = 50 |
|---|---|---|
| All 162 numbers | complex 0.77, simple 0.75 | Complex, at 1%, 5%, 7.5% |
| Without the oil numbers | complex 0.60, simple 0.59 | Simple, at 7.5%, 10%, 15% (by 2 to 3 per 1,000 flights) |
| Steady cruise, no oil | complex 0.56, simple 0.56 | Neither |

ROC AUC is the chance that a model gives a random problem flight a higher score than a random healthy flight. A value of 0.5 means guessing, and 1 means perfect. Removing oil took away about two thirds of what the models could tell apart. Without it, both models make almost the same decisions as "inspect every aircraft" or "inspect none".

**4. There was little sign of a fault building up.** A repair visit cannot change the flights flown before it. So if a model detects a developing fault, it should score the last 2 flights before a repair higher than flights 4 and 5 before it. In fact, the scores barely rise (ROC AUC 0.50 to 0.55). On steady-cruise readings, only the simple model passes this test, and only by a margin of 0.001 (D46).

**5. Severe problems were missed more often.** Both models miss engine and cylinder problems more often than other problems. If a missed engine or cylinder problem is counted as 10 times more costly, the complex model stays cheaper at shares of 1% and 5% but not at 10% (D49).

Full tables and every check are in [docs/results.md](docs/results.md).

## What this means

- **For the main question:** the complex model's cost advantage came from a change tied to the repair visit. Without that change, the simple model is just as good. So the first result is not a reason to choose the complex model.
- **For a maintenance manager:** these models mostly tell whether an aircraft has just had a repair visit, which the maintenance records already show. Moreover, they do worst on the engine problems that matter most.
- **For anyone testing models:** the complex model passed the leakage checks, the significance test and the test on unseen repair types. Even so, it was detecting something other than the fault, because a change made at every repair visit passes all three. Only checking what the model relied on, and then removing it, revealed this.

## Why I stopped here

The main limit is the data, not the model. Without work orders, a change made at the visit cannot be told apart from a fault. Without aircraft IDs or dates, an engine cannot be compared with its own history. And with at most 5 flights before each repair, a fault that is already present looks the same on all of them.

I also considered a sequence model that reads the raw per-second readings, like the dataset authors' deep learning model, and decided not to build it (D51). With the oil sensors, it would learn the same visit change. Without them, it might find short patterns that the summaries lose. Even then, without work orders, no one could show that a gain came from the fault. It would also take about 85 minutes of laptop time per training pass (D13). As for the authors' published accuracy of 76.1%, it is likely too high, because their code picked the model by its test score and scaled the readings using test flights ([docs/published_benchmark.md](docs/published_benchmark.md)).

## Limits

These limit the answer to the main question:

- **Every healthy flight in the data is a flight just after a repair.** How the models score ordinary flights is not measured. This is also why a change made at the repair visit can look like a warning sign to a model.
- **There are no work orders,** so what was done at each visit (for example an oil change) cannot be confirmed. The oil-pressure explanation is likely, not proven.
- **The cost ratio R is assumed.** The reference value of 50 comes from trucks, not aircraft. Costs for R from 5 to 100 are in `results/cost_curves.csv`.
- **The share of problem flights in a real fleet is assumed.** The answer is reported for each share from 1% to 40%.
- **A "before" label means a repair followed, not that the flight showed the fault.** Some problem flights may look normal, which limits how well any model can do.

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
