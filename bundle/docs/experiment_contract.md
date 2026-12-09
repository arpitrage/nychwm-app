# Experiment contract (frozen 2026-12-07, before any model comparison)

Machine-readable version: `config/experiment.yaml` (contract_version 1.0). Any change after this
point is logged in `docs/decision_log.md` with its reason and whether test results had been seen.

## Unit, universe, event

* **Unit of observation:** a tax lot (BBL) as published in the PLUTO vintage available at the forecast origin,
  × forecast origin.
* **Forecast origins (Jan 1):** 2020, 2021 (training), 2023 (validation), 2025 (sealed test).
  2022 and 2024 are embargo gaps so each fit uses only labels that had matured and been published
  before the next claimed forecast (Housing DB releases appear ~6–12 months after quarter end).
* **Eligible universe (risk set):** all lots in the origin vintage with a valid 10-digit BBL and `lotarea > 0`,
  **excluding** lots linked to a qualifying NB job that was permitted in the five years before origin and not
  completed before origin (the active pipeline; tracked separately, not forecast as "new").
  The risk set is defined from origin-dated information only; future outcomes are never used to define it.
* **Event:** at least one qualifying project receives its *first* permit (`DatePermit`, DOB status Q = first
  partial permit) within [origin, origin + 12 months). A permit is an authorization event, not a construction start.
* **Qualifying project:** Housing Database job with `Job_Type = New Building` and `ClassAProp ≥ 1`,
  from release **26q2.1 with inactive jobs included**, so permits on projects later withdrawn/inactive remain
  events. Duplicate filings (same BBL & BIN, proposed units within max(1, 5%), permits within 365 days) are
  collapsed to the earliest permit. Enlargements and conversions (Alteration jobs) are **not** in v1.
* **Quantity:** sum of `ClassAProp` across all qualifying projects linked to the lot in the window
  (≥ 0, gross proposed Class A units). This is *the retrospectively recorded proposed unit count associated with
  a permit* (latest release), not units authorized in that vintage and not delivered homes.
  Net change (`ClassANet`), demolition losses and completions are tracked separately.
* **Expected quantity:** `P(event) × E[units | event]` where the conditional model is fit on parcel-windows
  with ≥ 1 event and predicts the **total** units across all qualifying projects in the window (so no
  one-project assumption is needed).

## Linking projects to origin lots
Order: (1) exact BBL in the origin vintage; (2) the job BBL appears in a *later* PLUTO vintage whose
apportionment BBL (`APPBBL`) exists in the origin vintage (lot splits/condo apportionment/mergers);
(3) nearest origin-vintage lot centroid in the same tax block within 250 ft (ambiguous if the second
candidate is within 15 ft of the first). A project is credited to exactly one lot. Unmatched and ambiguous
links are reported by origin, borough, and unit share (`outputs/audits/`).

## Features: information available at origin
| Block | Source | Availability rule |
|---|---|---|
| Lot, building, zoning fields (incl. `ResidFAR`, zoning district) | PLUTO 19v2 / 20v8 / 22v3 / 24v4 | readme/HTTP dates precede origin |
| Prior local development (block & 2020-tract NB permits/units, demolitions, last 3 y) | Housing DB 26q2, events dated before origin | past event dates only; revision risk audited |
| Neighborhood (renter share, vacancy, median gross rent, income, value, year built) | ACS 5-yr ending 2018 / 2019 / 2021 / 2023 | released Dec of the following year, before origin |
| Pipeline-informed extras (pending NB filing, recent demolition filing on the lot) | as-of Housing DB 20q2 / 22q2 / 24q2 | published before origin; none for 2020 (variant only) |
| AI-extracted zoning rules (M3) | ZR snapshots 2019-12-23 / 2020-12-21 / 2021-11-29 / 2024-10-02 | latest archived snapshot dated before origin |

No current-vintage building area, units, age, zoning or later neighborhood outcomes are back-filled.
2020 tract codes are used only for aggregation, clustering and block/tract history counts; ACS features use the
tract vintage of the ACS release.

## Models (identical evaluation rows)
* **M0:** training-period event rate by (borough × zoning family × vacant-lot flag) with empirical-Bayes
  shrinkage toward the borough rate; quantity = shrunken mean units per event in the same cell.
* **M1:** L2-regularized logistic event model (standardized numeric + one-hot categoricals) and a
  log-linear (ridge on log1p units) positive-size model → hurdle forecast.
* **M2:** histogram gradient boosting (scikit-learn `HistGradientBoosting*`; LightGBM could not load
  without a system OpenMP library) for event and log-size, same structured inputs including zoning district,
  `ResidFAR`, `CommFAR`, `FacilFAR`, overlays and special-district flags.
* **M3:** M2 architecture and tuning budget + AI-extracted institutional features.
* **Principal exercise:** no lot-level pipeline information. A pipeline-informed M2 is reported separately.

## Fitting and tuning boundaries
* Validation fit: train on origins {2020, 2021}, evaluate on 2023. Test fit: refit chosen configs on
  {2020, 2021, 2023}, evaluate once on 2025.
* All preprocessing (imputation, scaling, encoding, category vocabularies), tuning and early stopping are
  fit on the training origins only. Fixed tuning grid (3 boosting configs, 3 logit C values) chosen on
  validation log loss. Full population, natural prevalence; no negative subsampling.
* The sealed test is opened once after model choices are frozen (`outputs/<run>/test_opened.json` records
  the timestamp). Bug-driven reruns are logged.

## Metrics (decided now)
* **Primary:** event log loss on the 2025 test, natural prevalence.
* Secondary: Brier score, average precision (PR-AUC) vs prevalence, calibration (deciles), top-decile capture
  of events and of units; parcel MAE of expected units; 2020-tract MAE of expected units; city and borough
  aggregate bias (predicted − observed units).
* **Uncertainty:** paired cluster bootstrap over community districts (500 reps) for metric differences.
  This captures sampling variability of the held-out parcels across space, conditional on the fitted models;
  it does not capture model-fitting variance, temporal (year-to-year) variability, or label error.
* **Geographic transfer test:** ~20% of community districts (seeded) held out of fitting entirely and
  evaluated at 2025.
* **Success thresholds for AI (pre-specified):** M3 "adds information" only if its test log loss is below M2's
  and the 95% bootstrap interval of the difference excludes zero; otherwise reported as no measurable gain.

## Known limitations accepted up front
* Labels come from the latest release (26q2.1): this is a **reconstructed historical benchmark**, not a fully
  contemporaneous replay. A revision audit compares 20q4/22q2/24q2 vintages against 26q2 for overlapping windows.
* Pandemic conditions in the 2020/2021 training windows; the 2022 421-a expiration rush is in an embargo gap;
  City of Yes for Housing Opportunity (adopted 2024-12-05) changed residential FAR rules just before the test
  origin, while both PLUTO 24v4 and the latest archived ZR snapshot (2024-10-02) predate it.
