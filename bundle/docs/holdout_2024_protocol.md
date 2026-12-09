# Holdout 2024: protocol (written 2026-12-07, before the 2024 panel was built or any model scored on it)

## Purpose
A clean out-of-sample confirmation on a window that no model in this project has been scored on. The 2025 sealed
test has been opened and its large misses inspected, so it can no longer confirm anything chosen afterwards.

Origin **2024-01-01** was an embargo year in contract v1.0. No model was fit or scored on its labels: not the
benchmark, not the size-fix selection, not the scenario baseline (which used 2020, 2021, 2023 and 2025). The only
2024 information seen so far is the citywide yearly NB total in the app's City data chart (15,968 units).

## Data, dated before the origin
| Block | Source | Evidence |
|---|---|---|
| Lots, zoning | PLUTO **23v3** | HTTP Last-Modified 2023-10-31 |
| Neighborhood | ACS 5-year **2018–2022** (2020 tracts) | Census 2022 data release schedule lists 2023-12-07 for 5-year detailed tables and summary file |
| Development history | Housing DB 26q2.1, events dated before 2024-01-01 | same rule as v1.0 |
| AI rules (M3) | regime A (ZR 2019-12-23 extraction; latest reachable snapshot before origin is 2021-11-29 with identical FAR tokens) | ZR §23-142 was amended 2023-12-06, but its numeric tokens are unchanged in the 2024-10-02 snapshot |
| Pipeline features | none (no as-of 23q2 release downloaded) | `M2_pipeline` is not scored |

Labels, event, risk set, de-duplication and linking follow contract v1.0 exactly, with 26q2.1 labels for the window
[2024-01-01, 2025-01-01). Later vintages for APPBBL linking are 24v4 and 26v3. The frozen 2020–2025 panel is not
rebuilt or modified.

## Fits (no tuning; configurations frozen in `benchmark_full/frozen_choices.json` and `sizefix/size_choice.json`)
* **Primary: train on origins 2020 + 2021** (the validation fit). These are exactly the models whose configurations
  were selected, and their labels were published before 2024-01-01.
* Secondary: train on 2020 + 2021 + 2023. The 2023 window's labels would not have been published by 2024-01-01, so this
  fit is a diagnostic only.

## Questions and decision rules (primary fit; paired cluster bootstrap over community districts, 500 reps)
1. **Size fix.** S4 vs S0 mean Poisson deviance of predicted units on realized 2024 events. *Confirmed* if the 95% interval
   of (S4 − S0) is entirely below 0. Also reported: size ratios by band, Σ p × E[units] vs observed, borough bias, tract MAE.
2. **Forecast GO.** M2 vs M0 and M2 vs M1 event log loss: *confirmed* if each 95% interval is entirely below 0 and M2's
   top-decile event capture is ≥ 80%.
3. **AI rules.** M3 vs M2 log loss: adds information only if the 95% interval is entirely below 0 (same rule as v1.0).

The holdout is opened once; `outputs/runs/holdout_2024/holdout_opened.json` records when.

## Amendment 1 (written 2026-12-07 after the 2024 panel was built and before any model was scored on it)
**Finding.** In the feature check run before opening (non-null shares and means vs the 2023 origin; no labels involved),
the ACS feature `acs_med_year_built` (B25035 median year built) uses a different code for "1939 or earlier" in different
releases. The 2018, 2019 and 2021 summary files code it as **0** (845, 863 and 847 NYC tracts). The 2022, 2023 and 2024
files code it as **1938** (819, 782 and 764 tracts). For the same 2020 tracts, 756 of the 847 tracts coded 0 in 2021
are coded 1938 in 2022. All training origins (2020, 2021, 2023) use the 0 code. The 2025 sealed test (ACS 2023) and the
2024 holdout (ACS 2022) use 1938. So the frozen models met a code they never saw in training at the 2025 test, and
would meet it again here. Linear M1 is the model most affected, because it standardizes the raw value; tree models
may route these tracts with newer ones.

**Change (decided before opening).** Two feature codings are scored in the same single opening:
* **Primary (harmonized):** in holdout features only, `acs_med_year_built == 1938` is recoded to 0, the code the
  frozen models were trained on. No model is refit or re-tuned; training features are unchanged.
* **Sensitivity (as built):** the raw 1938 code, exactly as the 2025 sealed test was scored.

The decision rules above apply to the primary. The as-built result shows how much the coding mismatch could have
affected the 2025 numbers; it does not re-score 2025.

**Added report (no new decision rule).** The go/no-go condition for the unit-quantity forecast asks for citywide and
borough unit bias within ±15% on a fresh origin. That condition is reported for M2 event probabilities × S4 sizes.

## Results (appended after the single opening at 2026-12-07T15:43:34; files in `outputs/runs/holdout_2024/`)
Holdout: 854,671 eligible lots, 674 events (prevalence 0.079%), 15,146 units. Primary fit (2020 + 2021), harmonized coding,
paired cluster bootstrap over community districts (500 reps).

| Question | Rule | Result | Decision |
|---|---|---|---|
| Forecast GO | M2−M0 and M2−M1 log-loss CIs < 0; top decile ≥ 80% | M2−M0 −0.00095 [−0.00114, −0.00077]; M2−M1 −0.00038 [−0.00048, −0.00026]; top decile 86.4% | **Confirmed** |
| AI rules | M3−M2 log-loss CI < 0 | +0.000023 [−0.000005, +0.000055]; AI-supported lots +0.000017 [−0.000013, +0.000052] | **No added information** (replicates 2025) |
| Size fix | S4−S0 Poisson deviance CI < 0 | −0.15 [−0.55, +0.16] (S0 11.92, S4 11.78) | **Not confirmed**: same direction, interval includes 0 |
| Unit totals (go/no-go) | city and borough within ±15% | city 0.82; Manhattan 0.89, Bronx 1.15, Brooklyn 0.56, Queens 0.95, Staten Island 1.54 | **Not met** |

| Model (primary, harmonized) | Log loss | Avg. precision | ROC AUC | Top-decile events | Top-decile units | Units predicted (obs. 15,146) | Tract MAE |
|---|---|---|---|---|---|---|---|
| M0 | 0.00566 | 0.007 | 0.751 | 54.7% | 62.4% | 16,217 | 11.26 |
| M1 | 0.00509 | 0.020 | 0.919 | 76.6% | 95.2% | 22,751 | 12.85 |
| **M2** | **0.00472** | **0.038** | **0.945** | **86.4%** | 92.7% | 11,881 | **8.95** |
| M3 | 0.00474 | 0.036 | 0.943 | 85.8% | 92.6% | 13,146 | 9.32 |
| M2 + S4 sizes | 0.00472 | 0.038 | 0.945 | 86.4% | 92.6% | 12,454 | 9.11 |

**Size given an event (S0 → S4).** All events 0.92 → 0.96; 50–199 units 0.93 → 0.96; 200+ 0.65 → 0.67; ≥50 0.78 → 0.81.
S4 moves every band in the intended direction, as on 2023 validation, but the gain is small relative to sampling noise.

**Where the unit gap comes from.** City expected units (Σ p × S4 size over all lots) are 0.82 of observed. Σp / events = 0.91,
and S4 size summed over realized events is 0.96 of their units. Brooklyn carries more than the whole city shortfall (−3,005 of −2,692 units). There, Σp is 0.77 of events and
size is 0.85, and the largest event (634 units) sits on a lot with p ≈ 0. Staten Island is over-predicted (+170 units on 315).
This breakdown was examined after opening and is descriptive only.

**Coding sensitivity (Amendment 1).** The as-built coding changes M1 log loss by +0.00001 and leaves M2, M3 and every
decision unchanged. The year-built code mismatch did not materially affect the 2024 results. By the same mechanism, it is
unlikely to have affected the 2025 test results, but 2025 was not re-scored.

**Secondary fit (2020 + 2021 + 2023; diagnostic; no bootstrap).** M2 0.00471, M3 0.00469, M1 0.00509, M0 0.00566. Adding 2023
labels worsens size given an event (S0 0.81, S4 0.87). The rankings of models are unchanged.
