# NYC Housing World Model: summary of all work (as of 2026-12-08)

## In brief
* **The parcel permit forecast works, and it held up on a clean holdout.** It beats simple benchmarks on the sealed 2025 test
  and again on 2024, a year it had never seen. Its top tenth of lots holds 86–90% of next-year permits.
* **Assemblage signals improve it.** These are common ownership on a block and recent lot mergers. The improved model (M2a)
  passed its validation rule and is now the scenario baseline.
* **Unit totals are not reliable.** The model under-predicts Brooklyn by 40–45% in 2024–2025. This is a level shift, not a
  ranking failure and not chance. No fix tried so far closes it: a size model, assemblage signals, borough recalibration.
* **AI-extracted zoning rules add nothing to prediction** (replicated), though they work as measurement.
* **Past upzonings show no detectable permit response where housing was already allowed.** For the 2016–2021 neighborhood
  plans the multiplier is 0.99 [0.45, 2.69], against matched never-rezoned lots. The data are thin. Where housing was newly
  allowed, permits jumped about 30×.
* **The policy simulator is a sandbox.** Its accounting is exact and the signs of effects are robust. The upzoning response
  is now set from the event study, but its interval is wide; everything else is assumed.

## Scorecard
| Component | Decision | Key evidence |
|---|---|---|
| Parcel permit forecast (M2) | **GO**, confirmed on 2024 | Beats cell rates and logit, with intervals below zero, in 2025 and 2024 |
| Assemblage-informed event model (M2a) | **GO**, pending 2026; scenario baseline since 2026-12-08 | 2023 validation log loss −0.00025 [−0.00039, −0.00013]; average precision 0.047 → 0.091 |
| Unit totals | **NO-GO** | City 0.82 of observed (2024); Brooklyn 0.53–0.57 in 2024–2025, unchanged by every fix tried |
| AI-extracted base FAR as a predictor | **NO-GO** (replicated) | M3 − M2 ≈ 0 in 2025 and 2024 |
| AI extraction as measurement | GO, conditional | 89.6% match to PLUTO; awaits expert review of 82 records |
| Pipeline-informed variant | GO (separate product) | Log loss −0.00048 [−0.00071, −0.00029] in 2025 |
| Rezoning event study | Done; inconclusive where housing was already allowed | Hazard multiplier 0.99 [0.45, 2.69]; units per lot 2.29 [0.61, 10.4]; newly allowed housing 30.8× |
| Scenario simulator | Sandbox only | Checks pass; signs hold in 108/108 sensitivity cells; upzoning σ estimated (wide), cost σ assumed |

---

## 1. Empirical MVP
**Data.** All real and public, cached and hashed. The manifest now has 83 rows, all retrieved: 63 for the forecast and
holdout, and 20 added for the rezoning event study (§7).
* Lot data: PLUTO 19v2, 20v8, 22v3, 23v3, 24v4, 26v3.
* Permits and labels: Housing Database 26q2.1, plus as-of releases.
* Neighborhoods: ACS 5-year 2018–2024.
* Zoning text: six dated Zoning Resolution snapshots.

**Panel.** Lots as of January 1 of each year, labeled with the first new-building residential permit in the following 12 months.
* Origins: 2020 and 2021 train, 2023 validates, 2025 is the sealed test.
* Every feature comes from a source published before its origin.
* Linking, de-duplication and unit conservation are audited.

**Sealed 2025 test (opened once)**
| Model | Log loss |
|---|---|
| M0 cell rates | 0.00604 |
| M1 logit | 0.00548 |
| **M2 boosting** | **0.00511** |
| M3 = M2 + AI rules | 0.00512 |
| M2 + permit pipeline | 0.00464 |

* M2 − M0 = −0.00093 [−0.00111, −0.00074].
* M2's top decile holds 90% of events and 97% of units.
* M2 predicts 10,016 units against 18,379 observed.

**AI zoning extraction.** Run in this session; no paid API was used.
* It covers 95% of lots, and base FAR matches PLUTO on 89.6% of them.
* Every record cites its source excerpt.
* An optional runner with a spending cap is written but has not been run.

## 2. Unit-size fix
The 2025 unit gap split about evenly between event probability (0.78) and size given an event (0.77). Five size models were
compared on 2023 validation only.

| | Size error | ≥50-unit ratio |
|---|---|---|
| S0 current | 11.78 | 0.86 |
| S1 capacity offset | 13.12 | 0.83 |
| S2 Poisson | 11.32 | 0.78 |
| S3 Poisson × capacity | 15.22 | 0.76 |
| **S4 binned smearing (selected)** | 11.48 | 0.90 |

* Capacity anchoring failed because big projects routinely exceed a single lot's capacity.
* On 2024, S4 was **not confirmed**: −0.15 [−0.55, +0.16].

## 3. 2024 holdout
* 2024 had never been fit or scored. The protocol and rules were written before it was built.
* The panel has 854,671 lots, 674 events and 15,146 units.
* A dry run on 2023 reproduced the recorded numbers exactly. Then the holdout was opened once.

| Question | Result | Verdict |
|---|---|---|
| Forecast GO | M2 − M0 −0.00095 [−0.00114, −0.00077]; M2 − M1 −0.00038 [−0.00048, −0.00026]; top decile 86% | ✅ confirmed |
| AI rules | M3 − M2 +0.000023 [−0.000005, +0.000055] | ❌ no information |
| Size fix | −0.15 [−0.55, +0.16] | ❌ not confirmed |
| Unit totals ±15% | City 0.82; Brooklyn 0.56; Staten Island 1.54 | ❌ not met |

**Bug found before opening.** The Census year-built field codes "1939 or earlier" as 0 before 2022 and as 1938 from 2022 on.
The 2025 test had the same mismatch. Scoring both ways changed M2 not at all, so the mismatch drove no result.

## 4. Assemblage signals
* **Signals.** Common ownership on the block, from raw PLUTO owner names. Recent lot mergers or splits, from PLUTO
  apportionment dates.
* **Pre-fit check (2020–2023 only).** Lots merged in the last 3 years had a 39‰ permit rate, against 0.8‰ for other lots.
* **Validation (2023).** The event model with these signals (M2a) was adopted. The size model with them (S4a) was rejected
  because its size error was 2.5% worse.
* **Post-hoc (2024, 2025).** The M2a gain repeats in both years, but Brooklyn doesn't move (0.56 → 0.57 and 0.53 → 0.53).
* **Diagnosis.**
  * 82% of Brooklyn's 2024 units were on lots already in the top decile.
  * 14 projects of 100+ units carried 4,464 units. The model expected 41 units on those lots.
  * If the model were exactly right, Brooklyn's ratio would fall in 0.79–1.33 nine years out of ten. So 0.56 is not chance.
* **Side finding.** A ±15% target per borough in one year is stricter than a perfect model can reliably meet.

## 5. Borough recalibration (post-hoc)
The recipe was fixed in advance: re-level probabilities by borough, using the latest labeled year that was available two years
earlier.

| | City | Brooklyn (best variant) | Usual model, Brooklyn |
|---|---|---|---|
| 2024 | 0.75 → 0.99 | 0.70 | 0.57 |
| 2025 | 0.62 → 0.73 | 0.73 | 0.53 |

* It fixes the citywide level but not Brooklyn.
* Brooklyn's shortfall first appeared in 2024. The 2023 calibration year showed none, so nothing calibrated on it could have
  caught the shift. Nothing was adopted.

## 6. M2a + S4 as the scenario baseline (2026-12-08)
* The scenario baseline now uses M2a for event probability and S4 for size. Both are the frozen validation choices.
* The fit uses the same labeled years as before (2020, 2021, 2023, 2025) with unchanged settings. 2024 was not added, so the
  only change is the model.
* The 2026 starting state now has assemblage features, built only from mergers recorded before July 2026. Features for
  earlier years are byte-identical.

**Simulator, 5 years, default assumptions**
| | Before (M2) | Now (M2a + S4) |
|---|---|---|
| Baseline permitted units | 60,940 | 64,474 |
| Baseline completed units | 74,628 | 76,440 |
| +25% FAR: permits / completions / rent | +13,058 / +4,471 / −0.44% | +13,090 / +4,587 / −0.45% |
| −10% construction cost: permits / completions / rent | +7,838 / +2,819 / −0.26% | +8,054 / +3,048 / −0.28% |
| Expected first-year permitted units | 13,662 | 15,139 |

* Intervention effects moved by 0.2–9%. All accounting checks passed, and signs held in all 36 sensitivity cells.
* Upzoning lowered rents more than the cost cut in 15 of 18 assumption sets, down from 18. The 3 exceptions were ties.
* **These upzoning numbers were superseded the same day:** the event study (§7) replaced the assumed upzoning response.
* Baseline completions (about 14–17k a year) are still far below the roughly 39k observed in 2025. Baseline levels are not
  forecasts.

## 7. Rezoning event study (2026-12-08)
**Question.** How much does an upzoning raise a lot's yearly chance of a new-building permit? The simulator's upzoning
scenario turns on this number, and until now it was assumed.

**Design.** It was written before any permit outcome was read (`docs/rezoning_event_study_protocol.md`).
* **Upzonings.** The city's Mandatory Inclusionary Housing areas adopted 2016–2021, with zoning before and after from eight
  added PLUTO vintages (2014–2021).
* **Primary sample.** 1,931 lots in neighborhood plans where housing was already allowed, 88% of them in East New York and
  East Harlem. FAR rose by about 90% on average.
* **Controls.** Five never-rezoned lots per treated lot with the same pre-rezoning permit risk (the forecast model's recipe
  on data available then), borough and zoning family.
* **Comparison.** Years 1–3 after adoption against years −4 to −2.

**Results** (permits per 1,000 lot-years)
| | Before | After | Multiplier [95% interval] |
|---|---|---|---|
| Upzoned, housing already allowed | 2.07 | 3.11 | **0.99 [0.45, 2.69]** |
| Matched controls | 1.42 | 2.14 | |
| Units per lot | | | 2.29 [0.61, 10.4] |
| Housing newly allowed | 0.45 | 9.21 | 30.8 |
| Site rezonings (owner-requested) | 1.17 | 36.3 | 54.6 |

* **Thin data.** Only 18 permits on treated lots after adoption.
* **No pre-trend.** In the year before adoption treated lots had no permits, consistent with owners waiting for the new rules.
* **The two big plans pull in opposite directions:** East New York 2.11, East Harlem 0.14.
* **Sensitivities range from 0.72 to 1.79,** all with intervals that include 1.
* **A data fix before any outcomes were read.** The 2015 and 2017 PLUTO files store empty fields as blanks, which made every
  lot look like a landmark. Blanks are now read as missing, and treatment and risk were rebuilt. The forecast's own vintages
  have no blanks.

**Effect on the simulator**
* The simulator used one dispersion σ for both the upzoning and the cost-cut channels. The upzoning channel now has its own,
  σ_FAR, set by the pre-set rule to 2.0 (a near-zero hazard response), with a range of 0.059–2.0. At the old values the
  outputs are unchanged.
* The split was an amendment written after the results. Its reason does not depend on them: the pre-set rule would otherwise
  have carried an upzoning estimate into the cost-cut scenario, which the study does not measure.
* **+25% FAR now gives +9,565 permits, +3,277 completions and −0.34% rent,** down from +13,090 / +4,587 / −0.45%. Across
  σ_FAR's range it gives +9.3k to +39.6k permits. The cost cut is unchanged.
* Most of the remaining upzoning gain comes from the assumed full use of added FAR on projects that would happen anyway.
* Signs hold in all 108 sensitivity cells. Upzoning beats the cost cut in 42 of 54, depending on the still-assumed cost σ.

## 8. App
A local Streamlit app with four views: city data, forecast evidence, policy scenarios and institutional audit.
* **Forecast evidence** has sections on the 2024 holdout, assemblage signals and the Brooklyn gap, and borough recalibration.
  Post-hoc results are labeled as such.
* **Policy scenarios** shows which model drives the baseline, and its live re-simulation reproduces the numbers above. It
  now has a σ_FAR control (estimated, green) and a section showing the event study's estimates and event-time chart.
* The 2025 test tables still show M2, because those are the scores recorded at the single opening.

---

## Discipline kept throughout
* Every change had a written protocol before any fitting, or, for the event study, before any outcome was read.
* Model selection used 2023 validation only.
* The 2025 test, the 2024 holdout and the event study's outcome step were each run once.
* Post-hoc results and after-the-fact amendments are labeled as such.
* Synthetic test fixtures never feed the empirical screens.
* All decisions are recorded in `docs/decision_log.md` (30 entries).

## Deliverables
* **Code:** `src/nychwm/`, including the `sizefix`, `holdout`, `assemblage`, `recalib` and `rezoning` modules.
* **Make targets:** `data`, `benchmark`, `sizefix`, `holdout`, `assemblage`, `recalib`, `rezoning`, `scenarios`, `report`, `app`, `test`.
* **Tests:** 30, all passing.
* **Docs:** findings memo, go/no-go, five protocols (size fix, holdout, assemblage, recalibration, rezoning event study), availability report, data
  dictionary, related work, experiment contract, decision log.

## Open items
1. **2026 confirmation**, when labels mature (Housing DB 27q2 or later). The rules are already written: M2a vs M2, S4a vs S4,
   and borough recalibration calibrated on 2024.
2. **Brooklyn's 2024–2025 shift.** Probably needs outside information, such as rezonings, the 485-x incentive or developer
   pipelines.
3. **Fix the ACS year-built coding** in the next contract version.
4. **Expert review** of the 82 AI-extraction records.
5. **Narrow the supply response to upzoning.** The event study ran (§7) but was too thin. The next step is City of Yes
   (December 2024), which changed allowable FAR on most lots at once, with 2025–2027 permits. The cost channel is still
   assumed.
6. **Calibrate the simulator's baseline** to observed completions.
