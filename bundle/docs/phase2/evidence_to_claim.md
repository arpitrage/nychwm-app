# Evidence-to-claim table (phase 2, 2026-12-08)

Every claim made in `paper/paper.md`, the research memo or the app is listed here with its evidence and its
evidence class. Class key:

| Class | Meaning |
|---|---|
| A | single sealed opening |
| E | exploratory: opened or reused window, post-hoc, or external comparison |
| P | production refit |
| U | reserved, unopened |
| F | forecast frozen before its outcome |
| — | descriptive fact from data, or an assumption |

A claim may be stated only as strongly as its "Allowed wording" column.

| # | Claim | Evidence (file) | Class | Allowed wording | Not allowed |
|---|---|---|---|---|---|
| 1 | The parcel model ranks where NB permits occur far better than cell rates | `outputs/runs/benchmark_full/test_scores.csv`, bootstrap | A (2025), A (2024) | "ranks well out of time; top decile 86–90% of events" | "predicts permits accurately" (quantities fail) |
| 2 | Quantities are under-predicted | ledger rows P1-TEST-2025, P1-HOLD-2024 | A | "city ratio 0.54 (2025, M2+S0), 0.82 (2024, M2+S4); Brooklyn 0.53–0.56" | any single "the ratio is X" without the experiment |
| 3 | The M2 vs M2a 2025 level gap was mostly an ACS coding artifact | `contract11_comparison.csv` | E | "under consistent coding both give 0.66" | "assemblage features raise 2025 levels" |
| 4 | AI base-zoning rules add no predictive information | phase-1 test, 2024 holdout | A | "no measurable gain beyond structured fields" | "AI zoning extraction is useless" (only base FAR was tested) |
| 5 | The quantity miss is mainly the pipeline already filed at the origin | `waterfall_brooklyn_2024.csv`, `audit_large_projects_2024.csv`, R1 | E | "71–85% of permitted units were filed at origin; the Brooklyn gap is dominated by visible pipeline" | "subsidies don't matter" (the flags overlap the pipeline) |
| 6 | Adding the pipeline improves ranking | `ws1_R1_*` | E | "AP 0.056 → 0.248 (2024); totals over-shoot (1.72/1.43)" | "pipeline model is calibrated"; P1 uses sizes from after the origin for 64% of 2024 open filings |
| 7 | Permit-year label mixes approval and construction start | `label_audit_bis_sample.csv`, `label_audit_separate_foundation_by_year_boro.csv` | — | as stated, with era differences | — |
| 8 | 2025's high completions are a 2022-cohort effect | `reconcile_2025_completions.csv`, `reconcile_cohorts.csv` | — / E | "23.7k of 38.7k NB completions from the 2022 permit cohort" | "supply has recovered" |
| 9 | Life-table delivery beats the phase-1 method at 1–2 years | `ws1_R3_delivery_backtest_summary.csv` | E | "beats phase-1 at 1–2 yrs; persistence wins at 1 yr" | "accurate delivery forecasts" |
| 10 | City of Yes added mostly affordability-linked capacity | `coy/exposure_by_borough.csv`, `coverage.json` | — (rule computation) | "on 85.1% of lots that are supported: +1.46B sf UAP/MIH vs +391M sf unrestricted" | any citywide total including unsupported lots |
| 11 | City of Yes effects on permits | `retro_units_rate_ratio.csv` | E (descriptive) | "rates rose ~1.5× everywhere; exposed lots 1.42× vs 1.54× unexposed; no differential; not causal" | "City of Yes increased permits by X" |
| 12 | Upzoning's permit-hazard effect (intensive margin) | `rezoning_audit/*` | E | "not informative: 0.99 [0.45, 2.69], decided by two plans of opposite sign" | "upzoning has no effect" |
| 13 | Upzoning raises units per area through project size | `per_area_cumulative.csv` | E | "+258 units/100 acres/yr DiD; size multiplier 2.29 [0.61, 10.4]" | a precise elasticity |
| 14 | Document-derived alternatives add little beyond pipeline | `institutions/r4_scores.csv`, `r4_bootstrap.csv` | E | "R4 not supported: +3e-5 log loss in 2023, none in 2025, top-decile −3.1 pts [−5.9, −1.1] (37 cases, not expert reviewed)" | "LLM extraction validated" |
| 15 | Transit graph reproduces Take the Q Train direction and gradient | `ws3_r7_take_the_q_train.json` | E (external, known result) | "direction and distance gradient match; magnitude scales with assumed α" | "model validated on SAS1" |
| 16 | Remote-work channel fails the 2019→2023 replay | `ws3_r8_remote_work_replay.json` | E | "fails: wrong spatial sign (ρ = −0.06)" | any remote-work magnitude as a prediction |
| 17 | Engine accounting is exact | `engine/checks.json`, `tests/test_engine.py` (synthetic, labeled) | — | "all checks pass in every scenario" | — |
| 18 | Remote work and upzoning interact negatively | `engine/interactions.csv` | — (model output under assumptions) | "in the model, −14% of the sum of standalone effects" | an empirical interaction |
| 19 | Scenario magnitudes | `engine/sensitivity.csv` | — (assumed / weakly calibrated) | "signs and rankings robust; +25% capacity gives +0.4k to +59k permits over 10 yrs" | any single magnitude as an estimate |
| 20 | 2026 permit forecast | `forecasts/R9_2026/*` | retrospective (issued after the window opened) | "retrospectively assembled Jan-2026 information set" | "prospective forecast" |
| 21 | 2027 permit forecast | `forecasts/R10_2027/*` | F | "frozen 2026-12-08T21:31:02Z; 921 events, 16.3k units, 90% 12.0k–25.0k" | "calibrated interval" (likely optimistic) |
| 23 | 485-x size thresholds shape filings | `institutions/bunching_tests.csv` | — (descriptive) | "116 filings at 95–99 vs 1 at 100–104 after 485-x; OR 209" | "485-x reduced supply" |
| 22 | Public app | `deploy/README.md`, bundle manifest | — | "tested locally in production mode; not deployed" | any public URL |
