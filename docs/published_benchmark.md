# The published benchmark for the NGAFID maintenance dataset

This file records what the dataset authors measured, how they measured it, and where their method could give scores that are too high. Every number has a source. Anything that could not be confirmed is marked UNVERIFIED.

Sources read on 2026-12-24:

- [P1] Yang and Desell, "A Large-Scale Annotated Multivariate Time Series Aviation Maintenance Dataset from the NGAFID", arXiv 2210.07317v1 (13 Oct 2022; v1 is the only version), HTML and PDF. NeurIPS 2022 Datasets and Benchmarks track.
- [P0] Yang, LaBella and Desell, "Predictive Maintenance for General Aviation Using Convolutional Transformers", arXiv 2110.03757v3, AAAI 2022. The earlier, smaller version of the dataset (NGAFID-MC).
- [R] Code repository https://github.com/hyang0129/NGAFIDDATASET, branch `main`: `README.md`, `ngafiddataset/dataset/dataset.py`, `ngafiddataset/dataset/utils.py`, `NGAFID_DATASET_TF_EXAMPLE.ipynb` (InceptionTime and ConvMHSA), `NGAFID_DATASET_MINIROCKET_EXAMPLE.ipynb`, `NGAFID_DATASET_DASK_EXAMPLE.ipynb`.
- [H] The released `2days/flight_header.csv` and `2days/stats.csv`, taken from `2days.tar.gz` in Zenodo record 6624956. Only these two files were read; the flight arrays were not downloaded for this check.

## 1. The task

Each flight is labelled before maintenance (positive, 1) or after maintenance (negative, 0). [P1 section 4.1: "we assign after maintenance flights with a negative label and before maintenance flights with a positive label."] In the header, `before_after = 1` rows have `date_diff` of -1 or -2 days, and `before_after = 0` rows have `date_diff` of +1 or +2 days [H].

The paper frames this as binary remaining useful life: the probability that a part's remaining useful life is more than 2 days. Flights within 2 days before maintenance get P(RUL > 2 days) = 0. Flights within 2 days after maintenance get P(RUL > 2 days) = 1, "as such flights contain brand new parts" [P1 section 3.2].

There are three benchmark tasks, all on the same subset [P1 section 4.1]:

1. Binary: before or after maintenance.
2. Multiclass: after maintenance is class 0; a before-maintenance flight gets its issue type, 1 to 19.
3. Both: one network with two output heads trained on tasks 1 and 2 together.

This project uses task 1.

## 2. The subset: `2days`

The benchmark uses the `2days` subset, not `all_flights` [P1 section 3.2; R notebooks call `NGAFID_Dataset_Manager('2days')`].

- Flights within two days of a maintenance period, excluding flights during the maintenance period [P1 section 3.2].
- Only issue types with at least 50 flights before or after maintenance [P1 section 3.2].
- 11,446 flights: 5,602 before and 5,844 after maintenance, in 19 issue types [P1 section 3.2; confirmed in H: 11,446 rows, 5,602 with `before_after = 1`, 5,844 with 0, 19 distinct labels].
- 23 sensors recorded once per second [P1 section 1.1, Table 1].
- Flight length in the header: median 5,282 s, mean 5,518 s, minimum 605 s, maximum 20,679 s. 78.0% of flights are longer than 4,096 s [H, `flight_length`].

Discrepancy: P1 Table 3 gives a "subset count" per issue type. These counts equal the before-maintenance counts in the header for 17 types, but Table 3 lists 0 for "baffle rivet loose/miss/damage" and "baffle tie/tie rod loose or damage", while the header has 55 and 144 before-maintenance flights for them [H]. The 17 nonzero Table 3 counts sum to 5,403, not 5,602. The text's "19 classes" matches the header, so Table 3 appears to have two missing entries.

## 3. Preprocessing

| Step | What the authors did | Source |
|---|---|---|
| Fixed length | Keep the last 4,096 time steps of each flight; pad shorter flights at the end to 4,096 | P1 section 4.2.5; R `dataset.py` `construct_data_dictionary`: `flight_data_array[index][-max_length:, :]`, written into a zero array from row 0 |
| Padding value | 0 in raw sensor units, before scaling | R `dataset.py` (zeros array, then scaler applied to the whole array) |
| Scaling | Min-max to [0, 1] per sensor: `(x - min) / (max - min)` | P1 section 3.3; R `utils.py` `get_scaler` |
| Min and max from | "all of the data" | P1 section 3.3; R reads them from `stats.csv` row 0 (max) and row 1 (min). The `timestep` maximum in `stats.csv` is 30,058, longer than any flight in `2days` (maximum 20,679), so the statistics come from the full dataset, not from training folds [H] |
| Missing values | NaN replaced by 0 after scaling. About 1% of values are NaN | P1 section 3.3; R `utils.py` `replace_nan_w_zero` |
| Numeric type | Arrays stored as float16, converted to bfloat16 tensors, then float32 | R `dataset.py`, `get_tf_dataset` |

Because 78% of flights are longer than 4,096 s, the model sees only the last 68 minutes of most flights. The start of those flights (engine start, run-up, takeoff) is cut.

## 4. Train and test protocol

- 5-fold cross-validation. The fold of each flight is fixed in the `fold` column of the header (values 0 to 4) [P1 sections 4.2.5 and checklist 3(c): "the splits are available in the dataset"; R `utils.py` `get_slice`; H].
- For fold k, the model trains on the other four folds and is evaluated on fold k [R `get_tf_dataset(fold=fold, training=True)` returns `fold != k`].
- Fold sizes are 2,289 or 2,290 flights, with 1,089 to 1,166 before-maintenance flights each [H].
- The paper does not say how folds were assigned. The header shows the method: within each issue type, flights are sorted by `Master Index` and cut into 5 contiguous blocks of equal size (for example "engine run rough": blocks of 55, 54, 54, 55, 55 flights) [H]. Adjacent flights in `Master Index` order share a fold 99.2% of the time; a random assignment would give about 20% [H, computed in this project].
- No separate validation set. The test fold is passed as `validation_data`, and a `ModelCheckpoint` keeps the weights with the lowest loss on that fold. Those weights are then evaluated on the same fold [R TF notebook cell 19: `validation_data = test_ds`, `ModelCheckpoint(save_best_only=True, monitor="val_loss")`, `model.load_weights('best.h5')`].
- P1 Table 2 is titled "Validation metrics ... averaged across 5 folds". P1 Figure 2 says each fold's best model was chosen "based on validation accuracy", but the code monitors validation loss. Which value each Table 2 cell reports (best epoch, last epoch) is UNVERIFIED; the notebook does not save the final metrics.
- Error bars: none for Table 2. P1 checklist 3(c): "The overall results in 4.3 only report mean values."

## 5. Could the protocol leak?

"Leak" here means information about a test flight is available during training or model selection, so the score is higher than it would be on new data.

1. **Model selection on the test fold. Yes, this inflates scores.** The epoch is chosen by loss on the same fold that is reported (section 4). With 200 epochs to choose from, the reported value is the best of 200 noisy measurements. The size of the effect is not reported.
2. **Scaling statistics from all data. Yes, but small.** The minimum and maximum include the test fold and flights outside the subset. This only sets the scale of each sensor and does not use labels.
3. **Same maintenance event in train and test. Mostly no, by inference.** Within an issue type, `Master Index` runs in small groups that mix before and after flights (for example indices 1, 2 before; 7 after; 9 before; 11 after) [H], which fits flights being stored event by event, as P1 section 3.1 describes the extraction ("we extract that aircraft's flights occurring before and after the maintenance period"). Contiguous blocks would then keep an event's flights together, except for at most one event at each of the 76 places where the fold changes within a maintenance type (4 in each of the 19 types; counted from H in `Master Index` order). The header has no event ID, so this is an inference, not a check. UNVERIFIED.
4. **Same aircraft in train and test. Probably yes. UNVERIFIED.** The aircraft serial number was removed from the public data [P1 section 3.5]. The full dataset has 2,111 unplanned maintenance events from one flight school's fleet [P1 abstract], and P1 does not give the number of aircraft, so an aircraft is likely to have several events. (P1 section 3.1 mentions "Five years of textual maintenance records", but that describes the records used to group maintenance types, not the period the flights cover.) If the order is by event, one aircraft's events fall in several folds. P1 does not say that folds are grouped by aircraft. In contrast, P0 (the earlier dataset) states: "the validation data is only composed of flights from tail numbers (unique identifier for planes) not present in the training data" [P0, Training Setup]. That guarantee is not repeated in P1 and cannot be checked with the public files.
5. **One flight in two events. Not stored twice in `2days`; the rest is UNVERIFIED.** A flight after one maintenance event can also be a flight before the next event on the same aircraft. P0 removed after-maintenance flights "within 5 flights of any other maintenance issue". P1 does not say whether it did the same. The flight arrays were later checked: no two arrays in `flight_data.pkl` are byte-identical (docs/data.md, "Counts"). So no flight is stored twice under two `Master Index` values, and no flight appears as both a train and a test row by being copied. What this does not settle:
   - A copy of a flight that differs in any byte (for example a different length or a different cut) would not be found by a byte-identity check.
   - A flight that is stored once has one label. It can still lie within two days after one event and within two days before another event of the same aircraft. Its label then describes only one of the two. Dates and aircraft IDs are removed, so this cannot be checked with the public files.
   - The check covers the `2days` files only, not `all_flight.tar.gz`.

Consequence for this project: the public data has no aircraft ID or event ID, so a split by aircraft or event is not possible. D12 (which replaced D6 and D7) uses the authors' folds as the main split, with a random flight-level split to show how much the split method changes the score and a leave-out-types split as a further check.

## 6. Models

| Model | Architecture | Framework | Optimizer and schedule | Hardware | Source |
|---|---|---|---|---|---|
| ConvMHSA | 5 Conv1D layers (kernel 7, ReLU, "same" padding): 128 s1, 128 s2, 256 s1, 256 s2, 512 s2, cutting 4,096 steps to 512; 4 encoder layers (width 512, 8 heads of 64 units, feed-forward 1,024, dropout 0.1, post-norm, LayerNorm epsilon 1e-6); no positional encoding; global average pooling; Dense(1, sigmoid) | TensorFlow / Keras | Adam, learning rate 3e-5, batch 128, binary cross-entropy | Google Colab TPU v2-8 | P1 sections 4.2.4, 4.2.5; R TF notebook cell 10 `get_mhsa_model` |
| InceptionTime (one model, no ensemble) | 6 Inception modules (bottleneck 32, 32 filters, kernel sizes 40, 20, 10 plus max-pool branch), residual connection every 3 modules, global average pooling, dense head | TensorFlow / Keras | Adam, learning rate 1e-4, batch 128 | TPU v2-8 | P1 sections 4.2.3, 4.2.5; R TF notebook cell 9 `Classifier_INCEPTION` (`kernel_size=41`, stored as 40) |
| MiniRocket | tsai `MiniRocketFeatures` plus `MiniRocketHead` | PyTorch (tsai, fastai) | Adam, learning rate 2.5e-5, 200 epochs of 143 steps, batch 64 | NVIDIA V100 | P1 section 4.2.5; R MiniRocket notebook |
| HIVE-COTE v2 | not run: training exceeded the 24 h Colab limit | sktime | | | P1 section 4.2.2 |

ConvMHSA details from the code:

- The author's comment in the code: "I realize that I did not include a positional embedding, but its too late now." [R cell 10]
- Parameter count printed by `model.summary()` for the two-head version: backbone 10,153,344, total 10,154,883 [R cell 10 output]. The binary model has 10,153,344 + 513 = 10,153,857. P0 Table 1 gives 7.9M for its ConvMHSA; the difference is UNVERIFIED but is consistent with a smaller feed-forward width in P0.
- No padding mask is used in attention; padded steps are attended to like real steps.

Training length:

- P1 section 4.2.5: "200 epochs with 200 steps per epoch using a batch size of 128, with 5-fold cross validation." That is 5,120,000 flight passes per fold, about 560 passes over a training set of 9,157 flights.
- The notebook code uses `steps_per_epoch = 100, epochs = 200` [R cell 19], half of what the paper states.
- Total training time is not reported. The notebook log for InceptionTime (two-head run) shows 15 to 16 s per epoch of 100 steps, 154 to 156 ms per step, on the TPU v2-8 [R cell 19 output]. No ConvMHSA log is saved. P0 Table 1 reports about 50 ms per training step for ConvMHSA on a TPU (batch 32 in P0).

## 7. Published results

P1 Table 2, "Validation metrics for model and task combinations, averaged across 5 folds. Train loss is included to measure overfitting":

| Model | Task | Binary acc. | Multiclass acc. | Loss | Train loss |
|---|---|---|---|---|---|
| ConvMHSA | Binary | 76.0% | N/A | 0.526 | 0.003 |
| ConvMHSA | Multi | N/A | 52.8% | 2.168 | 1.097 |
| ConvMHSA | Both | 76.1% | 56.3% | 1.756 | 1.377 |
| InceptionTime | Binary | 75.5% | N/A | 0.569 | 0.214 |
| InceptionTime | Multi | N/A | 54.1% | 2.251 | 1.365 |
| InceptionTime | Both | 74.0% | 55.4% | 1.667 | 1.038 |
| MiniRocket | Binary | 59.8% | N/A | 0.667 | 0.395 |
| MiniRocket | Multi | N/A | 50.4% | 1.800 | 0.424 |

Notes on Table 2:

- The classes are close to balanced (48.9% before), so always predicting "after" scores 51.1% accuracy [H].
- The best binary accuracy is ConvMHSA trained on both tasks (76.1%). ConvMHSA trained on the binary task alone scores 76.0%. Both use the same network body.
- ConvMHSA binary train loss is 0.003 against test loss 0.526: the model fits the training flights almost perfectly.
- Only accuracy and loss are reported. No ROC AUC, precision, recall, false alarm rate or cost.

P1 section 4.4, early detection: recall on before-maintenance flights of the intake gasket class, by number of flights before maintenance, with the InceptionTime two-head model. Reported only as a figure (Figure 2, min, mean and max over folds). The paper states there is "no statistically significant difference in recall across the number of flights before maintenance." The values are not given in the text. UNVERIFIED.

P0 Table 2, "Mean of the best metrics for each configuration" (earlier, smaller dataset; validation on unseen tail numbers; A = trained with augmentation). Conv-MHSA rows only:

| Data | Model | A | Loss | ROC AUC | PR AUC | Acc. |
|---|---|---|---|---|---|---|
| C28 (intake gasket) | Conv-MHSA | Y | 0.528 | 0.826 | 0.802 | 0.744 |
| C28 (intake gasket) | Conv-MHSA | N | 0.557 | 0.819 | 0.792 | 0.751 |
| C37 (rocker cover) | Conv-MHSA | Y | 0.601 | 0.775 | 0.711 | 0.723 |
| C37 (rocker cover) | Conv-MHSA | N | 0.680 | 0.559 | 0.485 | 0.590 |

P0 trained for 30 epochs, batch 32, 250 steps per epoch, Adam with a decaying learning rate starting at 1e-5 for MHSA [P0, Training Setup]. The row-to-value mapping was checked with `pdftotext -raw`, which keeps the table's reading order. "Mean of the best metrics" means P0 also reports the best epoch per fold, not a fixed epoch.

## 8. This project's port (removed)

This project wrote a PyTorch port of ConvMHSA (D10) and then removed it (D13). The port is not in the current code and was never trained to a result. It remains in git history: it was added in commit 594e8c6 as `src/aircraft_maintenance/deep.py` and removed in commit 578f018. To read it: `git show 594e8c6:src/aircraft_maintenance/deep.py`. This section records what the port was and the timings measured with it, because those timings are the reason for D13.

The port reimplemented ConvMHSA (binary task) with the published layer sizes. A test checked that it had 10,153,857 parameters, the same as the Keras binary model. Differences from the original, chosen so that no test-fold information is used:

| Original | Port | Reason |
|---|---|---|
| Min and max from all data | Fit on training flights only | No information from test flights |
| Raw padding 0, then scaled | Padding NaN, becomes 0 after scaling | Padded steps get the same value as missing readings; the min and max are not pulled toward 0 by padding |
| Best epoch chosen on the test fold | Early stopping on a validation split passed in by the caller | The test fold is used once |
| Fixed batches per epoch from a repeated dataset | One epoch = one pass over the training flights | Simpler to state and reproduce |
| Sigmoid then binary cross-entropy | `BCEWithLogitsLoss` on the logit | Same loss, more stable in float32 |
| Two-head model gave 76.1% | Binary head only | The binary-only model (76.0%) is the binary task as defined |
| TPU, bfloat16 inputs | CPU, float32 | Hardware available |

### CPU training time, measured with the removed port

Measured with the port from commit 594e8c6 on this laptop (Intel Core i7-8650U, 4 cores, 8 threads, 31.8 GB RAM; torch 2.16.0+cpu; 4 torch threads), full model, input 4,096 steps by 23 sensors, one training step (forward, backward, Adam update):

| Batch | Seconds per step | Seconds per flight |
|---|---|---|
| 16 | 9.16 | 0.57 |
| 32 | 17.30 | 0.54 |
| 128 | 83.39 | 0.65 |

The batch 128 run shared the CPU with a test run, so its time per flight is an upper value; it fit in memory. Prediction (no gradient) took 0.13 to 0.19 s per flight. These are 3 timed steps per batch size after one warm-up step, not a long run.

Estimate for one epoch on `2days`: with about 9,000 training flights (four of five folds is 9,157), 9,157 x 0.54 s = about 4,950 s, plus about 1,150 validation flights x 0.14 s = about 160 s. **About 85 minutes per epoch.** The paper's schedule (5,120,000 flight passes per fold) would take about 770 hours per fold on this CPU, so it cannot be repeated here. A run cut short to fit the laptop would leave the model undertrained. For this reason D13 dropped the deep model from the comparison.

## 9. UNVERIFIED items

- Which epoch's metrics are reported in P1 Table 2 (best by loss, best by accuracy, or last).
- Whether `Master Index` order is by maintenance event (inferred, not documented), and so whether any event spans two folds.
- Whether any aircraft appears in more than one fold (no aircraft ID in the public data).
- Whether a flight stored once is also within two days of a second maintenance event of the same aircraft (section 5, item 5). No flight array is stored twice, so the narrower question of a duplicated flight is settled.
- P1 Figure 2 early-detection values.
- The reason ConvMHSA has 7.9M parameters in P0 and 10.15M in the P1 code.
