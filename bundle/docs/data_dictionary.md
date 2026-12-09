# Data dictionary

Source field definitions are those of the PLUTO data dictionary (`data/raw/pluto_dictionary_current/`) and the
Housing Database data dictionary (`data/raw/hdb_dictionary/`). This file documents **derived** tables and fields.

## `data/processed/panel_full.parquet`: lot × forecast origin (3,436,921 rows, 74 columns)
One row per tax lot in the PLUTO vintage available at the origin (19v2→2020, 20v8→2021, 22v3→2023, 24v4→2025).
`panel_smoke.parquet` is the same table for Staten Island only.

| Field(s) | Meaning | Source / timing |
|---|---|---|
| `bbl` | 10-digit borough-block-lot, normalized (`ingest.norm_bbl`) | origin PLUTO |
| `origin`, `pluto_version` | forecast origin year (Jan 1) and PLUTO release used | contract |
| `boro`, `cd`, `zonedist1`, `landuse`, `bldgclass1`, `ownertype`, `lottype` | PLUTO categoricals | origin PLUTO |
| `lotarea`, `bldgarea`, `resarea`, `comarea`, `numbldgs`, `numfloors`, `unitsres`, `unitstotal`, `lotfront`, `lotdepth`, `builtfar`, `residfar`, `commfar`, `facilfar`, `assessland`, `assesstot` | PLUTO numerics | origin PLUTO |
| `bldg_age` | origin year − `yearbuilt` (NaN if unknown) | origin PLUTO |
| `vacant_no_bldg` | `bldgarea ≤ 0` or `numbldgs == 0` | origin PLUTO |
| `zone_family` | R / C / M / MX / PARK / OTHER / NONE from `zonedist1` | derived |
| `r_level` | numeric residence level parsed from `zonedist1` (R6A → 6); NaN for non-R districts | derived |
| `has_overlay`, `has_spdist`, `has_ltdheight`, `splitzone`, `histdist`, `landmark`, `edesig`, `condo`, `irregular` | flags from PLUTO overlay, special district, limited height, split zone, historic district, landmark, E-designation number, condo billing lot (lot number 75xx), irregular-lot code | origin PLUTO |
| `res_capacity_sqft` | `residfar × lotarea` | derived |
| `unused_res_sqft` | `max(0, residfar × lotarea − bldgarea)` | derived |
| `far_gap`, `far_util` | `residfar − builtfar`; `builtfar / residfar` | derived |
| `land_share`, `assess_land_psf`, `units_per_kft` | assessed land / total; assessed land per sq ft lot; units per 1,000 sq ft lot | derived |
| `x_ft`, `y_ft`, `latitude`, `longitude` | lot centroid (EPSG:2263 feet; WGS84) | origin PLUTO |
| `geoid10`, `geoid20` | 2010 / 2020 census tract (`geoid20` used for aggregation, clusters, maps) | derived |
| `blk_nb_permits_3y`, `blk_nb_units_3y`, `blk_demo_permits_3y`, `tract_nb_permits_3y`, `tract_nb_units_3y` | qualifying NB permits / units and demolition permits on the tax block / 2020 tract in the 3 years before origin | Housing DB 26q2.1, event dates < origin |
| `acs_*` | ACS 5-yr tract renter share, vacancy, for-rent vacancy, median gross rent, median household income, median value, median year built, housing units | ACS release ending 2018/2019/2021/2023 |
| `pl_nb_filed_pending`, `pl_demo_recent` | count of NB jobs filed in the 3 years before origin and not permitted by origin; count of demolition jobs filed in the 2 years before origin (used only by `M2_pipeline`) | as-of release 20q2/22q2/24q2; NaN for 2020 |
| `pl_alt_recent` | placeholder, always 0 (not computed in v1; not a model input) | n/a |
| `in_active_pipeline` | lot linked to an NB job permitted in [origin−5y, origin) and not completed before origin | Housing DB 26q2.1 |
| `eligible` | in risk set: `lotarea > 0` and not `in_active_pipeline` | contract |
| `y` | 1 if ≥1 qualifying NB project receives its first permit in [origin, origin+12m) | label, 26q2.1 |
| `y_units` | sum of `ClassAProp` of those projects (gross proposed Class A units) | label |
| `y_projects` | number of qualifying projects | label |
| `y_ambiguous` | any linked project used an ambiguous spatial match | label audit |

## AI rule features (`data/processed/ai_features*.parquet`, joined by `zonedist1` and regime)
| Field | Meaning |
|---|---|
| `ai_far_base` | extracted base as-of-right residential FAR for the district (equivalent R district for commercial) |
| `ai_far_max_asofright` | max of base and conditional as-of-right alternatives |
| `ai_far_affordable_max` | highest FAR conditional on affordable / inclusionary / senior housing |
| `ai_far_gap_vs_pluto` | `ai_far_max_asofright − residfar` |
| `ai_unused_sqft_max` | `max(0, ai_far_max_asofright × lotarea − bldgarea)` |
| `ai_supported` | district has a non-null extracted FAR |
| `ai_unsupported_special` | district is supported but the lot is in a special purpose district (extracted value may not apply) |
| `ai_equiv_r_level` | numeric level of the extracted residential equivalent |

## Extraction records (`outputs/zoning/extractions/<regime>.jsonl`, `extraction_records_all.csv`)
Keys: `rule_id, district_scope, rule_name, value, units, conditions, effective_date, document_version, source_url,
section_or_page, supporting_excerpt, source_hash, extraction_method, model_if_known, confidence,
ambiguity_or_unsupported_reason` (defined in `outputs/zoning/prompts/extraction_prompt_v1.md`). `source_hash` is the
SHA-256 of the whitespace-normalized section text. `review_queue.csv` adds blank reviewer columns.

## Benchmark outputs (`outputs/runs/benchmark_full/`)
* `validation_scores.csv`: every tuning configuration × model on the 2023 validation origin.
* `frozen_choices.json`: selected configurations, panel hash, and freeze time.
* `test_opened.json`: log of sealed-test openings (exactly one).
* `test_scores.csv`: metrics by model × sample (`all_eligible`, `ai_supported_subset`). `units_pred` is the sum of expected
  units, and `city_bias_units` / `bias_boro*` are predicted minus observed units.
* `test_predictions.parquet`: lot-level `p_<model>` (event probability) and `eu_<model>` (expected units) with outcomes.
* `test_bootstrap*.csv`: paired community-district cluster bootstrap of metric differences (`mean_diff`, 95% interval).
* `test_calibration.csv`: decile calibration; `geo_transfer_scores.csv`, `by_origin_scores.csv`, `error_breakdown.csv`,
  `representative_errors.csv`, `m3_postcoy_sensitivity.csv`: diagnostics.

## Scenario outputs (`outputs/scenarios/`)
* `annual_city.csv`: scenario × year: permitted units/projects, completions, losses, stock, rental stock, rental-stock-weighted
  rent index (1 = 2026 level), occupancy, exposed parcels, modeled capacity (units) under baseline and scenario rules.
* `annual_city_with_diffs.csv`: the same with `_diff` columns (scenario − baseline).
* `tract_year5.parquet`: per 2020 tract 5-year permits/completions and year-5 stock, rent index, occupancy per scenario.
* `sensitivity.csv`: 18-cell grid per intervention (σ × α × delivery).
* `parameters_provenance.csv`: every parameter with class (estimated / measured / calibrated / assumed) and range.
* `checks.json`, `diagnostics.json`: invariants and per-year solver diagnostics. `inputs_provenance.json`: input build summary.
