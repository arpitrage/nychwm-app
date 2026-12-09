# Borough recalibration: protocol (written 2026-12-07, before any recalibrated model was fit or scored)

## Why
Brooklyn's predicted units were 0.56 of observed on the 2024 holdout and 0.53 on the 2025 test. 82% of its 2024 units sat
on lots already in the model's top decile, so the problem is the *level* of probability (and, less, size) on those lots, not
which lots rank high. Assemblage signals sharpened ranking but did not move Brooklyn (`docs/assemblage_protocol.md`).
Recalibration re-estimates the level from the most recent labeled year without refitting the ranking model.

## Recipe (fixed now; no alternatives are searched)
For a target origin O:
1. **Calibration window R** = the latest built origin at or before O − 2. Its 12-month labels end by O − 1 and appear in a
   Housing Database release published before O. **Base models** are fit on built origins before R, so predictions on R
   are out of sample.
   * Target 2025: R = 2023, base fit 2020 + 2021.
   * Target 2024: R = 2021 (2022 is an embargo year with no panel), base fit 2020.
   * Target 2026 (future confirmation): R = 2024, base fit 2020 + 2021 + 2023.
2. **Base models:** M2a event model (frozen M2 hyperparameters, base + assemblage features) and S4 size model.
3. **Event intercepts.** Add a borough intercept on the logit scale, logit p′ = logit p + a_b. Each a_b is the maximum-likelihood
   shift on R and is shrunk toward the citywide shift: a_b ← (E_b a_b + k a_city) / (E_b + k), where E_b is R's events in the
   borough and k = 50 events.
4. **Size multipliers (C3 only).** m_b = observed units ÷ predicted S4 size, summed over R's events in the borough. log m_b is
   shrunk the same way toward the citywide value (k = 50).

## Variants scored
| id | Event probability | Size |
|---|---|---|
| U | uncalibrated base M2a | S4 |
| C1 | citywide intercept only | S4 |
| **C2 (primary)** | borough intercepts | S4 |
| C3 | borough intercepts | S4 × borough multipliers |

The reference is the model already reported for each window, fit with no recalibration on all labeled origins the contract
allows (M2a + S4, fit 2020 + 2021 for 2024 and 2020 + 2021 + 2023 for 2025).

## What can be claimed
* **2024 and 2025 are opened windows**, and Brooklyn's gap there motivated this. Every number is **post-hoc** and decides
  nothing. The recipe is fixed above so that no choice is made after seeing them.
* Reported: log loss; city and borough unit ratios; Brooklyn's ratio against the model's own chance band; and a paired
  cluster bootstrap (community districts, 500 reps) of log loss for C1, C2 and C3 against U.
* **Confirmation (origin 2026, labels from Housing DB 27q2 or later)**, already listed in `docs/assemblage_protocol.md`, is
  made concrete here. C2 is adopted if both hold:
  * Brooklyn's unit ratio is closer to 1 than U's;
  * the 95% interval of C2 − U log loss has its upper end below +0.00005.
  C3 is reported against C2 under the same two conditions.

## Results (post-hoc; appended after running; `outputs/runs/recalibration/`)
Ratios are predicted ÷ observed units. The chance band is the 90% range of Brooklyn's ratio if the variant were exactly right
(Bernoulli events, sizes fixed).

**Target 2025** (calibrate on 2023; base fit 2020 + 2021)
| Variant | Log loss | City | Manhattan | Bronx | **Brooklyn** | Queens | Staten Island |
|---|---|---|---|---|---|---|---|
| U uncalibrated | 0.00507 | 0.62 | 0.86 | 0.44 | 0.62 | 0.88 | 1.27 |
| C1 city intercept | 0.00504 | 0.73 | 1.01 | 0.52 | **0.73** | 1.04 | 1.48 |
| C2 borough intercepts (primary) | 0.00505 | 0.73 | 1.08 | 0.51 | 0.69 | 1.05 | 1.54 |
| C3 C2 + size multipliers | 0.00505 | 0.69 | 1.01 | 0.45 | **0.73** | 1.00 | 1.35 |
| Ref: refit on 2020 + 2021 + 2023 | 0.00498 | 0.71 | 0.74 | 0.42 | 0.53 | 1.74 | 1.56 |

Brooklyn's chance band is [0.79, 1.32]. C2 − U log loss is −0.000018 [−0.000036, +0.000002], and C2 − Ref is
+0.000068 [−0.000003, +0.000145].

**Target 2024** (calibrate on 2021; base fit 2020 only, the weaker base the recipe allows)
| Variant | Log loss | City | Manhattan | Bronx | **Brooklyn** | Queens | Staten Island |
|---|---|---|---|---|---|---|---|
| U uncalibrated | 0.00475 | 0.75 | 0.89 | 1.03 | 0.41 | 0.85 | 3.33 |
| C1 city intercept | 0.00475 | 0.99 | 1.18 | 1.36 | 0.54 | 1.14 | 4.42 |
| C2 borough intercepts (primary) | 0.00474 | 0.99 | 1.11 | 1.31 | 0.59 | 1.15 | 4.17 |
| C3 C2 + size multipliers | 0.00474 | 1.04 | 1.25 | 1.30 | **0.70** | 1.35 | 2.00 |
| Ref: fit 2020 + 2021, uncalibrated | 0.00461 | 0.81 | 0.85 | 1.10 | 0.57 | 0.93 | 1.75 |

Brooklyn's chance band is [0.84, 1.20]. C2 − U log loss is −0.000009 [−0.000048, +0.000025], and C2 − Ref is
+0.000136 [+0.000046, +0.000241]: the 2020-only base is clearly weaker.

**What this shows**
* **Recalibration fixes the citywide level, not Brooklyn.** City totals rise to 0.99 at 2024 and 0.73 at 2025 (from 0.75
  and 0.62). Brooklyn rises to 0.59–0.73 with C2/C3; C3 is 0.13–0.20 above the reference fits. It stays
  below its chance band in both years.
* **Borough intercepts add nothing for Brooklyn at 2025.** The 2023 calibration year showed no Brooklyn-specific shortfall:
  Brooklyn's shift (+0.12) was *smaller* than the city's (+0.18). So the city-only C1 lifts Brooklyn more than C2 does.
  Brooklyn's under-prediction appeared in 2024–2025 and could not be learned from labels available two years earlier.
* **Size multipliers help Brooklyn (C3)** and tame Staten Island's overshoot at 2024 (4.17 → 2.00). Other boroughs move
  around, including Bronx at 0.45 in 2025.
* **Log loss.** Recalibration changes log loss by at most about 0.00002; only C1 at 2025 has an interval
  below 0. It does not beat a model
  refit on more recent labels.
* The real test is the 2026 origin. There the calibration year is 2024, which already contains Brooklyn's shift, and the
  pre-registered rules above decide adoption.
