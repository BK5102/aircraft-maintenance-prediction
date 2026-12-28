# Data: the NGAFID 2days subset

Facts about the dataset used in this project. Each number says where it comes from: "files" means it was counted from the downloaded files on 2026-12-24 with the code in `src/aircraft_maintenance/data.py`; "paper" means Yang and Desell, arXiv 2210.07317 v1 (October 2022). Anything that could not be checked is marked UNVERIFIED.

## Source and download

- Zenodo record 6624956, licence CC BY 4.0. It holds two files (Zenodo API, 2026-12-24):
  - `2days.tar.gz`, 1,133,631,195 bytes, md5 `83d70602c5cda57bba3512035c8abab0`.
  - `all_flight.tar.gz`, 4,288,990,644 bytes, md5 `8d7501a4ea02eb113172938abdc76cf1`. Not downloaded.
- `2days.tar.gz` was downloaded to `data/raw/ngafid/` and its md5 matched the Zenodo value. The checksum is in `data/checksums.md5`. To check it: `cd data/raw/ngafid && md5sum -c ../../checksums.md5`.
- Paper: https://arxiv.org/abs/2210.07317. Code: https://github.com/hyang0129/NGAFIDDATASET.

## What "2days" means

The name does not appear in the paper. The paper describes a "subset of data used for benchmarking" (Section 3.2): "all flights within two days of the maintenance period, excluding any flights during the maintenance period", keeping only maintenance types with at least 50 flights before or after maintenance. The files agree with this description:

- `date_diff` takes only the values -2, -1, 1 and 2 (files). No flight is on the day of maintenance or during it.
- The paper gives 5,844 flights after and 5,602 flights before maintenance in 19 classes (paper, Section 3.2). The files have exactly these counts and 19 maintenance types.
- The full dataset (`all_flight.tar.gz`) has 28,935 flights, 31,177 hours, and 2,111 unplanned maintenance events in 36 types (paper, abstract). It also keeps flights during maintenance.

The paper's Appendix Table 3 lists subset counts for only 17 of the 19 types. Those counts sum to 5,403 before-maintenance flights, not 5,602. The two types missing from the table, "baffle rivet loose/miss/damage" (55 before) and "baffle tie/tie rod loose or damage" (144 before), account for the difference of 199 exactly (files).

## Files

`2days.tar.gz` extracts to `2days/` with three files (files):

| File | Size (bytes) | Content |
|---|---|---|
| `flight_header.csv` | 701,271 | One row per flight. 11,446 rows, 11 columns. |
| `flight_data.pkl` | 2,905,792,336 | A Python pickle (protocol 3) of a dict: `Master Index` to a numpy float16 array of shape (seconds, 23), Fortran order. |
| `stats.csv` | 496 | Row 0 is a per-sensor maximum, row 1 a per-sensor minimum, used by the authors for min-max scaling. |

`stats.csv` was computed on more than the 2days subset: it has `timestep` and `cluster` columns, its `timestep` maximum is 30,058 while the longest 2days flight has 20,679 seconds, and its `E1 OilT` maximum is 404.5 while the 2days maximum is 234.25 (files). This project does not use it. Scaling is fit on training data inside the model pipeline.

Loading the pickle runs arbitrary code if the file has been changed. `read_flight_arrays` uses an unpickler that only accepts the numpy array classes and refuses anything else. A test checks this.

### Header columns

| Column | Values (files) | Meaning |
|---|---|---|
| `Master Index` | 1 to 32,820, unique, 11,446 values | Flight key. Same keys as the pickle dict. |
| `before_after` | 1: 5,602; 0: 5,844 | 1 = before maintenance, 0 = after. Every row with 1 has `date_diff` < 0 and every row with 0 has `date_diff` > 0 (files). |
| `date_diff` | -2: 2,151; -1: 3,451; 1: 4,282; 2: 1,562 | Days between the flight and the maintenance. Negative = before. |
| `flight_length` | 605 to 20,679 | Seconds. Equal to the pickle array length for all 11,446 flights (files). |
| `label` | 19 text values | Maintenance issue type. After-maintenance flights carry the type of the maintenance they follow. |
| `hierarchy` | baffle 2,286; engine 1,217; cylinder 468; oil 139; missing 7,336 | Group of the issue type. The paper lists five groups: engine, baffle, oil, cylinder and other (Section 3.7.3). Missing values are read as "other". |
| `fold` | 0: 2,290; 1 to 4: 2,289 each | The authors' 5-fold split (paper, Section 4.2.5: "5-fold cross validation"). |
| `class` | 1 to 19 | Integer code of `label`, the same for before and after flights. |
| `target_class` | 0 for all after flights, else equal to `class` | The authors' 20-class target. |
| `hclass` | 0 for all after flights and all "other" flights, 1 to 4 for before flights in the four named groups | The authors' group target. |
| `number_flights_before` | -1: 5,845; 0: 1,386; 1: 1,221; 2: 1,126; 3: 1,009; 4: 859 | -1 on every after flight and on one before flight. Values 0 to 4 on before flights. Not defined in the paper or the code. It is probably the number of flights between this flight and the maintenance, since the paper says "Only the first 5 flights before and after ... are extracted" (Section 3.1) and 0 is more common at `date_diff` -1 (1,080) than at -2 (306) (files). UNVERIFIED. |

### Sensors

23 sensors, one reading per second ("Each flight record contains readings from 23 different sensors every second", paper, Section 3.1). Names and descriptions are from the paper's Table 1. The paper gives no units. The order is the column order of every pickle array, and it matches the header of `stats.csv` (files).

| # | Name | Description (paper, Table 1) | Missing seconds (files) | Flights with no value at all (files) | Observed range (files) |
|---|---|---|---|---|---|
| 1 | volt1 | Main electrical system bus voltage (alternators and main battery) | 0.010% | 0 | 0 to 30.3 |
| 2 | volt2 | Essential bus (standby battery) bus voltage | 4.743% | 540 | 0 to 31.7 |
| 3 | amp1 | Ammeter on the main battery (+ charging, - discharging) | 0.013% | 0 | -157.4 to 98.8 |
| 4 | amp2 | Ammeter on the standby battery (+ charging, - discharging) | 4.744% | 540 | -4.2 to 18.0 |
| 5 | FQtyL | Fuel quantity left | 0.010% | 0 | 0 to 54.0 |
| 6 | FQtyR | Fuel quantity right | 0.010% | 0 | 0 to 54.0 |
| 7 | E1 FFlow | Engine fuel flow rate | 0.012% | 0 | 0 to 177.1 |
| 8 | E1 OilT | Engine oil temperature | 0.012% | 0 | 1.0 to 234.3 |
| 9 | E1 OilP | Engine oil pressure | 0.013% | 0 | -13.7 to 162.3 |
| 10 | E1 RPM | Engine rotations per minute | 0.013% | 0 | 0 to 2,950 |
| 11 | E1 CHT1 | 1st cylinder head temperature | 0.521% | 54 | 2.0 to 633.5 |
| 12 | E1 CHT2 | 2nd cylinder head temperature | 4.764% | 540 | -297.5 to 748.0 |
| 13 | E1 CHT3 | 3rd cylinder head temperature | 4.754% | 540 | -185.6 to 615.0 |
| 14 | E1 CHT4 | 4th cylinder head temperature | 4.749% | 540 | -70.1 to 573.5 |
| 15 | E1 EGT1 | 1st Exhaust gas temperature | 0.035% | 2 | -296.0 to 2,140 |
| 16 | E1 EGT2 | 2nd Exhaust gas temperature | 0.052% | 0 | -321.5 to 1,861 |
| 17 | E1 EGT3 | 3rd Exhaust gas temperature | 0.044% | 0 | -336.3 to 2,004 |
| 18 | E1 EGT4 | 4th Exhaust gas temperature | 0.015% | 0 | 1.0 to 1,726 |
| 19 | OAT | Outside air temperature | 0.055% | 1 | -57.2 to 43.0 |
| 20 | IAS | Indicated air speed | 0.045% | 0 | -1.7 to 274.8 |
| 21 | VSpd | Vertical speed | 0.046% | 0 | -17,440 to 13,024 |
| 22 | NormAc | Normal acceleration | 0.081% | 0 | -2.41 to 2.53 |
| 23 | AltMSL | Altitude above mean sea level (the paper prints "Altitude miles above sea level") | 0.069% | 3 | -2,882 to 14,544 |

Units are not documented. The value ranges fit the units a Garmin G1000 avionics system records (volts, amps, gallons, gallons per hour, degrees Fahrenheit, psi, rpm, knots, feet per minute, g, feet), but this is UNVERIFIED.

## Counts

All from the files unless marked.

- Flights: 11,446. Before maintenance (label 1): 5,602. After maintenance (label 0): 5,844.
- Recorded seconds: 63,153,737, which is 17,542.7 hours.
- Flight length in seconds: minimum 605, 5th percentile 2,255, median 5,282.5, mean 5,517.5, 95th percentile 9,942.75, maximum 20,679. 8,925 flights (78%) are longer than 4,096 seconds, the length the paper's deep models keep ("Flights are truncated to the last 4096 time steps", paper, Section 4.2.5).
- Missing values: 1.08% of all sensor readings are NaN (the paper says "Approximately 1% of all datapoints contain NaN values"). 1,713 seconds have all 23 sensors missing. No infinite values.
- Aircraft: unknown. There is no aircraft column.
- Maintenance events: unknown. There is no event column. The full dataset has 2,111 events (paper).
- Duplicate flights: none. No two pickle arrays are byte-identical.

Flights per maintenance type:

| Maintenance type | Group | After (0) | Before (1) | Total |
|---|---|---|---|---|
| intake gasket leak/damage | other | 2,212 | 2,098 | 4,310 |
| rocker cover leak/loose/damage | other | 1,236 | 1,024 | 2,260 |
| baffle crack/damage/loose/miss | baffle | 296 | 304 | 600 |
| intake tube/bolt/seal/boot loose or damage | other | 328 | 269 | 597 |
| baffle plug need repair/replace | baffle | 258 | 254 | 512 |
| baffle screw miss/loose | baffle | 192 | 211 | 403 |
| baffle seal loose/damage | baffle | 186 | 197 | 383 |
| engine failure/fire/time out | engine | 138 | 161 | 299 |
| baffle tie/tie rod loose or damage | baffle | 131 | 144 | 275 |
| engine run rough | engine | 132 | 141 | 273 |
| cylinder compression issue | cylinder | 122 | 143 | 265 |
| cylinder crack/fail/need part repair | cylinder | 95 | 108 | 203 |
| engine/propeller overspeed or damage | engine | 82 | 94 | 176 |
| pilot/in-flight noticed issue | other | 94 | 75 | 169 |
| engine idle/rpm issue | engine | 69 | 93 | 162 |
| engine seal/tube/bolt loose or damage | engine | 78 | 76 | 154 |
| engine need repair/reinstall/clean | engine | 73 | 80 | 153 |
| oil cooler need maintenance | oil | 64 | 75 | 139 |
| baffle rivet loose/miss/damage | baffle | 58 | 55 | 113 |

Flights per group: other 7,336 (3,870 after, 3,466 before); baffle 2,286 (1,121, 1,165); engine 1,217 (572, 645); cylinder 468 (217, 251); oil 139 (64, 75).

Flights per original fold: fold 0 has 1,167 after and 1,123 before; fold 1 1,123 and 1,166; fold 2 1,162 and 1,127; fold 3 1,192 and 1,097; fold 4 1,200 and 1,089.

## How labels are defined

Label 1 means the flight took place one or two days before an unplanned maintenance event, so the aircraft had the problem that maintenance later fixed. Label 0 means the flight took place one or two days after that maintenance. The paper assigns labels "based on the date of the flight and the date of the maintenance" (Section 3.6). The maintenance types come from logbook text clustered into 36 types and "validated by domain experts" (Section 3.1); the clustering method and the log text are not public.

The label is not "time until failure". A before flight is not known to show the problem; it only happened before the fix. A flight two days after one event may also be two days before another event of the same aircraft; the files cannot show this, because aircraft and dates are removed.

## Aircraft ID, event ID and dates

None of the three exist in the public files.

- Aircraft: the paper says "information regarding the serial number of the aircraft of the flight and the date of the flight have been removed from the publicly released dataset" (Section 3.5). The paper says all flights are Cessna 172 aircraft but does not give the number of aircraft.
- Dates: removed (same quote). The only time information is `date_diff`, the day offset from the maintenance.
- Maintenance event: no column. I tested whether the order of `Master Index` identifies events. Rule tested: within one maintenance type, a new event starts each time a before flight follows an after flight. It gives 2,863 events, more than the 2,111 events of the whole full dataset, and in 581 of the inferred events two before flights share the same `number_flights_before` value, which should not happen within one event. The rule does not recover events, and no other key was found. `event_id` is therefore missing in `load_metadata`.

What the `fold` column does show: within each maintenance type, the folds are contiguous blocks of `Master Index` in the order 0, 1, 2, 3, 4 (files: 96 runs of equal fold in index order. 18 types have 5 runs each. "intake gasket leak/damage" appears in two index ranges, 1 to 6,859 with folds 0, 1, 2 and 20,182 to 26,215 with folds 2, 3, 4, which gives 6 runs). The paper does not say how the folds were made or whether flights of one event or one aircraft can fall in different folds. If `Master Index` was assigned in the order of maintenance records, contiguous blocks keep most flights of an event together, but this is UNVERIFIED. The test below finds no such order.

Test of the index order (D33, `results/index_order.csv`). Within each maintenance type, in `Master Index` order, the correlation of a flight's average outside air temperature (`OAT__mean`) with the next flight's is 0.011 over all types pooled, against 0.017 after shuffling the flights within each type. The share of consecutive before-repair flights whose `number_flights_before` drops by exactly 1 is 0.164, against 0.158 shuffled. `OAT__mean` ranges from -21.7 (1st percentile) to 27.7 (99th percentile). The index shows no time order and no repair order, so the authors' contiguous fold blocks do not keep a repair's flights together.

Consequence for the split design: a split by aircraft or by event is not possible with the public files. The options are the original folds, a random split, or a split by contiguous `Master Index` blocks. The choice is recorded in `docs/decisions.md`, D12: the original folds are the main split, and a random split and a leave-out-types split are extra checks. After the index test above, the main split stays the answer (D38). The leave-out-types split is reported beside it as a check, because it keeps a repair's flights on one side as long as each repair is listed under one maintenance type, which the files cannot confirm.

## Data quality issues

- Storage precision: all readings are float16. A float16 value has about three significant digits. The spacing between representable values is 2 for values from 2,048 to 4,096 (for example RPM) and 8 for values from 8,192 to 16,384 (for example altitude in feet). The original precision is lost before the data reaches us (files).
- Physically impossible values: some cylinder head temperatures go down to -297.5, exhaust gas temperatures to -336.3, oil pressure to -13.7, and vertical speed reaches -17,440 (files). These look like sensor faults. They are kept as recorded; the 5th and 95th percentile features are less affected by them than the minimum and maximum.
- 540 flights have no values at all for volt2, amp2, CHT2, CHT3 and CHT4 (files). The same 540 flights for all five sensors suggests an avionics installation that records one cylinder head temperature and no standby battery, which would mean these flights come from a subset of aircraft. UNVERIFIED.
- 82 flights have a maximum RPM below 100 (files), so the engine data shows no engine run. They may be recordings with a faulty RPM sensor or a ground recording. Kept as recorded.
- 1,713 seconds have all 23 sensors missing (files).
- Row order in each array is taken to be time order. The pickle has no time column; the authors' loader keeps "the last 4096 time steps" by taking the last rows (paper and code), which relies on the same assumption.

## Processed files

`cache_processed()` writes, in `data/processed/` (gitignored):

- `metadata.parquet`: the output of `load_metadata`, 11,446 rows.
- `flights.parquet`: long format, one row per flight second (63,153,737 rows), columns `flight_id`, `timestep` and the 23 sensors as float32. The float16 to float32 conversion is exact. Sorted by `flight_id`, 200 flights per row group. 1.49 GB with zstd compression.

`build_feature_table()` writes `features.parquet`: one row per flight, indexed by `flight_id`. For each sensor: mean, standard deviation (ddof=0), minimum, maximum, 5th and 95th percentile (numpy linear interpolation), and the fraction of missing seconds. Plus `duration_s`, the number of recorded seconds. That is 23 x 7 + 1 = 162 columns.

Missing values in the features: statistics skip missing seconds. If a sensor has no value in a flight, its six statistics are NaN and its missing fraction is 1.0. No imputation or scaling happens in `features.py`; both belong in the model pipeline and must be fit on training data only.

On the real data (files): 546 of the 11,446 flights have at least one NaN feature. Flights with NaN statistics per sensor: volt2, amp2, CHT2, CHT3 and CHT4 540 each; CHT1 54; AltMSL 3; EGT1 2; OAT 1; all other sensors 0. Building the caches took about 90 seconds and the feature table about 95 seconds on the owner's laptop (32 GB memory).

`build_steady_table()` (`operating_state.py`, D44) writes `features_steady.parquet`: one row per flight with 34 features from steady-cruise seconds only, without oil sensors. On the real data (files): 20,612,393 steady seconds in total; median 1,352 per flight; 490 flights (4.3%) have none, 3.8% of after-repair flights and 4.8% of before-repair flights. The cylinder spread columns are NaN on 8.9% of flights. 539 steady seconds in 14 flights have an EGT at or below zero; they are kept as recorded.
