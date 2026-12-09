# Assemblage signals: protocol (written 2026-12-07, before any model with these features was fit)

## Why
On the 2024 holdout, M2 + S4 predicted 0.82 of observed units citywide and 0.56 in Brooklyn. Brooklyn had more than the
whole city shortfall. Two failure patterns explain it: event probabilities that are too low, and large projects on lots
the model rates unlikely. Large projects often combine several lots. Of the 296 training and validation events with ≥50 units,
140 exceed twice the origin lot's base capacity.

## Signals (all from the origin-vintage PLUTO, published before the origin; `src/nychwm/assemblage.py`)
| Feature | Definition |
|---|---|
| `asm_owner_block_lots` | other lots on the same tax block with the same normalized owner name (private owners only) |
| `asm_owner_block_area` | lot area of all same-owner lots on the block, including this one |
| `asm_owner_block_cap` | residential base capacity (ResidFAR × lot area) of those lots |
| `asm_owner_block_vacant` | other same-owner vacant lots on the block |
| `asm_owner_city_lots` | lots held citywide by the same owner name (portfolio size) |
| `asm_recent_app` | DOF apportionment (lot merger or split; PLUTO APPDATE) within 3 years before the origin |
| `asm_years_since_app` | years from the last apportionment to the origin |
| `asm_block_recent_app` | other lots on the block with a recent apportionment |

Owner names are read from the raw PLUTO downloads (they are not in the processed files), uppercased and stripped of
punctuation. Placeholder names and public owner types (C, M, O, X) are excluded from the common-ownership features.
Exact name matching misses owners that use different LLC names. That bias is toward finding no effect.

**Diagnostic run before writing this protocol (training and validation origins 2020, 2021, 2023 only; no 2024 or 2025 labels).**
* Lots with same-owner neighbors (6.7% of lots): event rate 3.4‰ vs 0.7‰.
* Lots apportioned in the last 3 years (0.4% of lots): 39‰ vs 0.8‰.
* Together the two signals cover 35% of events and 50% of units in ≥50-unit projects (Brooklyn: 42%).

None of this shows that M2 lacks the information already.

## Candidates (no tuning: frozen M2 hyperparameters from `benchmark_full/frozen_choices.json`; S4 recipe from `sizefix`)
* **M2a**: M2 event model with base + assemblage features.
* **S4a**: S4 size model with base + assemblage features.
* Fit on origins 2020 + 2021. Evaluate on 2023 validation, the same rows as every earlier selection.

## Adoption rules (decided now)
* **Event model.** Adopt M2a if the 95% interval of M2a − M2 validation log loss is entirely below 0. The interval is a paired
  cluster bootstrap over community districts with 500 reps. This rule is stricter than the original tuning rule (a point
  estimate) because no clean confirmation window remains before 2026.
* **Size model.** Adopt S4a if its 2023 Poisson deviance is more than 2% below S4's (the size-fix tie margin). The bootstrap
  interval is also reported.
* The two decisions are independent. The adopted combination is frozen in `outputs/runs/assemblage/asm_choice.json` before
  anything is scored on 2024 or 2025.

## What can and cannot be claimed afterwards
* **2024 holdout and 2025 test: post-hoc.** Both are opened, and the 2024 Brooklyn gap motivated this work. Rescoring them
  is labeled post-hoc and decides nothing.
* **Confirmation: origin 2026-01-01**, when its labels mature (Housing DB 27q2 or later). Pre-registered rules for that look:
  * M2a − M2 log-loss interval entirely below 0, if M2a is adopted;
  * city and borough unit ratios for the adopted model within ±15%;
  * Brooklyn's ratio closer to 1 than the current model's.

## Result of the validation step (appended after running; frozen 2026-12-07T18:22:57 in `outputs/runs/assemblage/asm_choice.json`)
| 2023 validation (fit 2020 + 2021) | M2 + S4 (current) | **M2a + S4 (adopted)** | M2 + S4a | M2a + S4a |
|---|---|---|---|---|
| Log loss | 0.00510 | **0.00485** | 0.00510 | 0.00485 |
| Average precision | 0.047 | **0.091** | 0.047 | 0.091 |
| Top-decile event capture | 85.2% | 85.3% | 85.2% | 85.3% |
| Units, predicted ÷ observed: city | 0.87 | 0.84 | 0.91 | 0.87 |
| Brooklyn | 0.88 | 0.80 | 0.91 | 0.81 |

* **Event model: M2a adopted.** M2a − M2 log loss = −0.00025 [−0.00039, −0.00013] (about 5%); average precision nearly
  doubles. Top-decile capture is unchanged: the gain is sharper probabilities on assemblage lots, not a different top 10%.
* **Size model: S4a not adopted.** Its deviance is 2.5% *worse* than S4 (11.77 vs 11.48; interval −1.1 to +1.7), although its
  ≥50-unit ratio is closer to 1 (0.93 vs 0.90).
* **Unit totals on validation do not improve.** M2a moves probability toward assemblage lots and away from others, which
  lowers expected units in Brooklyn (0.88 → 0.80).

## Post-hoc rescoring of the opened windows (decides nothing; `outputs/runs/assemblage/posthoc_*.csv`)
| | 2024 holdout (fit 2020 + 2021) | 2025 test (fit 2020 + 2021 + 2023) |
|---|---|---|
| M2a − M2 log loss | −0.00011 [−0.00021, −0.00003] | −0.00013 [−0.00023, −0.00004] |
| Top-decile capture, M2 → M2a | 86.4% → 87.8% | 89.6% → 89.4% |
| S4a − S4 Poisson deviance | −2.3 [−4.3, −0.7] | −1.9 [−4.3, +0.1] |
| City units ÷ observed, M2+S4 → M2a+S4 | 0.82 → 0.81 | 0.59 → 0.71 |
| Brooklyn | 0.56 → 0.57 | 0.53 → 0.53 |
| Staten Island | 1.54 → 1.75 | 0.95 → 1.56 |
| Queens | 0.95 → 0.93 | 1.06 → 1.74 |

* The event-model gain repeats in both opened windows, which is consistent with the validation result.
* S4a, rejected on validation, does better on size in both opened windows. It cannot be adopted on post-hoc evidence. It is
  added below as a pre-registered comparison for 2026.
* **Brooklyn does not move.** Assemblage signals do not fix the Brooklyn gap.

## What the Brooklyn gap is (post-hoc diagnosis, 2024)
* It is not ranking. 82% of Brooklyn's 2024 event units (5,652 of 6,896) sit on lots in M2's top decile.
* It is the level. 14 projects of 100+ units carry 4,464 units; the model expected 41 units on those 14 lots, since each had p
  of about 0.3–2%. Predicted units across Brooklyn's top-decile lots total 3,677.
* It is not chance. Simulating outcomes from the model's own probabilities and sizes (Bernoulli events, sizes fixed, which
  understates the noise), Brooklyn's ratio would fall in [0.79, 1.33] 90% of the time. 0.56 never occurred in 2,000 draws.
  Citywide, 0.82 sits at the 1.3% tail.
* Brooklyn was at 0.88 in 2023 and at 0.53–0.57 in 2024 and 2025. This is consistent with a shift after the 2020–2021
  training years in how often high-risk Brooklyn lots get large projects, rather than with missing lot-level signals. It is
  not tested here.

**Consequence for the go/no-go target.** The same simulation shows that a perfectly calibrated model would often miss ±15% by
borough in a single year: Brooklyn's chance band alone is −21% to +33%. The target is left unchanged here because it is a
pre-set rule. A fairer rule would compare each borough's ratio to the model's own chance band, or pool several years.

## Added to the 2026 confirmation (pre-registered now, before 2026 labels exist)
* S4a vs S4 Poisson deviance (95% interval entirely below 0 to adopt S4a).
* Borough-level probability recalibration on the most recent labeled origin, scored against the uncalibrated model on
  Brooklyn's ratio and on log loss.
