# Phase 2 completion report (2026-12-08)

The phase-2 specification ("Paper and Public Simulator", §1–§14) was carried through this release. Every item is
classified as **completed**, **restricted** (done with a stated limitation), **blocked** (attempted, stopped by
something outside the build) or **not attempted**. Synthetic fixtures appear only in labeled numerical tests
(`tests/test_engine.py`, `tests/test_projects_pipeline.py`). No research table or app screen contains synthetic
results.

## 1. Status by spec item

| Item | Status | Where |
|---|---|---|
| Evaluation registry written before comparisons (R1–R11, classes A/E/P/U/F) | completed | `docs/phase2/evaluation_registry.md` |
| Results ledger + ratio reconciliation | completed | `outputs/phase2/ledger/results_ledger.csv`, `docs/phase2/results_ledger.md`, `outputs/phase2/projects/ratio_bridge.csv` |
| ACS year-built fix as contract v1.1 + rescore | completed (class E) | `src/nychwm/contract11.py`, `contract11_comparison.csv` |
| Brooklyn 14-project audit, lineage, label audit, waterfall, nondevelopers | completed | `docs/phase2/project_audit.md`, `outputs/phase2/projects/` |
| 421-a / 485-x sources | restricted | HPD pages and 421-a/485-x open data used. RPTL §485-x statute returned 403 (blocked; not retried another way) |
| Quantity evaluation R1, portfolios R2 | restricted (class E) | `ws1_R1_*`, `ws1_R2_portfolios.csv`. Pipeline sizes are taken from release 26q2.1 for 64% of 2024 open filings |
| Pipeline inventory, censoring-aware life table, R3 delivery backtest | completed | `docs/phase2/pipeline_delivery.md`, `outputs/phase2/pipeline/`, `ws1_R3_*` |
| 2025 completion reconciliation | completed | `reconcile_2025_completions.csv`, `reconcile_cohorts.csv` |
| AI institutional-alternatives pilot (30–50 cases), review queue, R4 3-way | restricted | 37 cases and 182 alternatives, extracted in-session at $0. Review queue has 145 items, **none reviewed**. R4 not supported |
| City of Yes exposure (frozen) + R6 protocol | completed; R6 reserved (U) | `docs/phase2/coy_exposure.md`, `outputs/phase2/coy/` |
| Rezoning audit: plan-level, leave-one-plan-out, staggered / not-yet-treated, per-area | completed (class E) | `docs/phase2/rezoning_audit.md` |
| Tract household demand (ACS × LODES), MTA GTFS transit graph, office days | completed | `docs/phase2/transport_demand.md` |
| Interborough Express network | not attempted | station coordinates could not be verified |
| Staten Island Ferry GTFS | restricted | feed returned 403, so the ferry is a manual link with assumed timing |
| Integrated annual engine, single intervention schema, joint scenarios, interactions, numerical checks | completed | `src/nychwm/engine.py`, `docs/phase2/engine.md`, `outputs/phase2/engine/` |
| R7 Take the Q Train | completed (E): direction and gradient match | `ws3_r7_take_the_q_train.json` |
| R8 remote-work replay | completed (E): **failed** | `ws3_r8_remote_work_replay.json` |
| R6 City of Yes | reserved (U), 2027–2029 permits | protocol in `coy_exposure.md` |
| R9 2026 confirmation | completed as a *retrospectively assembled* forecast, not prospective | `outputs/phase2/forecasts/R9_2026/` |
| R10 2027 forecast frozen before 2027-01-01 | completed (F): issued 2026-12-08T21:31:02Z | `outputs/phase2/forecasts/R10_2027/` |
| R11 engine vs conventional spatial benchmark | not attempted | registry row open |
| Public app: scenario explorer, export/import/share link, versioned bundle | completed | `app/explorer.py`, `app/phase2_views.py`, `outputs/phase2/bundle/0.2.0` |
| Container / hosting package | completed; container build **not run** (no Docker on this machine) | `deploy/` |
| Local production test | completed | §3 |
| Public deployment | **blocked**: no authorized destination | `deploy/README.md` lists what is missing |
| Paper (Markdown + bib), research memo, evidence-to-claim, go/no-go | completed | `paper/`, `docs/phase2/` |
| Make targets | completed | `Makefile` (phase-2 section) |

## 2. Exact commands run (this release)

```bash
uv run python -m nychwm.ledger
uv run python -m nychwm.contract11 run                       # ~45 min
uv run python -m nychwm.acquire pluto_25v3 hdb_25q2_full && uv run python -m nychwm.ingest pluto_25v3 hdb_25q2_full
uv run python -m nychwm.forecast freeze R9_2026              # frozen 2026-12-08T21:18:17Z
uv run python -m nychwm.forecast freeze R10_2027             # frozen 2026-12-08T21:31:02Z
uv run python -m nychwm.forecast verify                      # 7/7 hashes ok
uv run python -m nychwm.projects lineage|evidence|bridge|audit|evaluate        # WS1
uv run python -m nychwm.pipeline build|backtest|reconcile                      # WS1
uv run python -m nychwm.coy build|retro                                        # WS2
uv run python -m nychwm.rezoning_audit run                                     # WS2
uv run python -m nychwm.institutions rules|cases|bunching|compare              # WS2 (~60 min)
uv run python -m nychwm.transport feed|zones|build base sas2 g_freq pre_sas1|summary   # WS3
uv run python -m nychwm.demand acs 2024 2023 2019 | build base | build r2019 | tables | r7 | r8   # WS3
uv run python -m nychwm.engine prepare
uv run python -m nychwm.engine run                           # 112 s, peak RSS 3.5 GB
uv run python -m nychwm.bundle derive
uv run python -m nychwm.bundle build 0.2.0-rc1 && uv run python -m nychwm.bundle build 0.2.0
uv run python -m nychwm.bundle check outputs/phase2/bundle/0.2.0
deploy/run_local_production.sh outputs/phase2/bundle/0.2.0 8765
make paper
uv run pytest -q                                              # 57 passed
```

## 3. Key numbers

* **Ledger.** The only single-opening unit ratios are 0.54 (2025, M2+S0) and 0.82 (2024, M2+S4); Brooklyn is 0.53–0.56.
  Under contract v1.1 the 2025 ratio is 0.66 for both M2 and M2a, and log-loss changes are ≤ 3×10⁻⁵.
* **Projects.** In Brooklyn 2024, 15 large jobs carried 4,464 units against 41 expected; 13 were filed before the origin
  and 13 were HPD-financed. 71–85% of permitted units were filed at the origin. P1 lifts average precision from 0.056 to
  0.248 but over-shoots totals (1.72 / 1.43).
* **Pipeline.** At mid-2026 there are 9,238 projects and 168,186 proposed units. 2025 completions were 43,654 (38,676
  NB, of which 23,668 came from the 2022 cohort). R3 error at 1/2/3 years: life table 0.24/0.10/0.29, phase-1 method
  0.36/0.26/0.23, persistence 0.19/0.16/0.25.
* **City of Yes.** 85.1% of lots are supported. Added capacity is +1.46B sf UAP/MIH and +391M sf unrestricted. In the
  retrospective, exposed lots rose 1.42× and unexposed 1.54× (E, descriptive).
* **Rezoning audit.** The pooled 0.99 [0.45, 2.69] rests on East New York 2.11 and East Harlem 0.14. Plan-level p = 0.75.
  Not-yet-treated controls give 1.29 [0.51, 4.11]. Units per 100 acres per year rose by +258 (DiD).
* **Pilot.** 37 cases, 182 alternatives. R4 adds 3×10⁻⁵ log loss in 2023, nothing in 2025, and −3.1 points of
  top-decile capture. On 485-x bunching, 116 filings fall at 95–99 units against 1 at 100–104 (odds ratio 209).
* **Transit and demand.**
  * Graph: 13,963 stops, 741,571 edges.
  * Calibration reproduces ACS households to 7×10⁻¹².
  * R7: direction and gradient match (+0.77% at α = 2).
  * R8: fails, with the wrong spatial sign (ρ = −0.06).
* **Engine, 10-year changes vs baseline:**

  | Scenario | Permitted units |
  |---|---|
  | +25% capacity | +6,811 |
  | City of Yes UAP | +10,541 |
  | −10% cost | +10,831 |
  | One fewer office day | −4,396 |
  | Second Ave Phase 2 | +36 |
  | G every 5 minutes | +80 |
  | Remote × upzoning interaction | −334 (−14%) |

  Sensitivity for +25% capacity spans +382 to +58,889. All checks pass, and zero shock equals the baseline exactly.
* **Forecasts.**

  | Forecast | Events | Units | 90% interval |
  |---|---|---|---|
  | R9 (2026) | 752 | 14,329 | 10.4k–22.7k |
  | R10 (2027) | 921 | 16,261 | 12.0k–25.0k |

* **App and bundle.**
  * Bundle 0.2.0: 216 files, 30.8 MiB, no hash mismatches or scan findings.
  * Health check `ok` within 2 s of start.
  * Server RSS about 780–806 MB.
  * A scenario runs in 0.7–1.4 s.
  * Every tab renders with no exception.
  * The share link reproduces runs exactly and records `model_version` 0.2.0.

## 4. Failures and fixes during integration

* The engine prepare step had a `lotarea` merge collision and mixed BBL types (WS2 stored int64). Both were fixed.
* City of Yes multiplier. My first version used the ratio of unused square feet, which is infinite on 218k built-out lots
  and made the demand solve diverge. Replaced by the post/pre allowed-FAR ratio (median 1.25, max 2.0).
* The `transit` scenario picked `g_freq` by list order. It now uses `sas2` explicitly, with its 2032 opening read from
  config. Corrected before any result was reported.
* The explorer's City of Yes option was unreachable because its flag was never set. It is now a checkbox shown when
  the bundle carries the exposure columns.
* Network labels and opening years were missing in the explorer. They are now read from `config/phase2_transport.yaml`.
* App views expected file names the workstreams did not use. The views now list the files actually present.
* pandoc 2.2 lacks `--citeproc`. `make paper` falls back to `pandoc-citeproc`.
* The Dockerfile pinned uv 0.5.11, older than the uv that wrote `uv.lock`. It is now pinned to 0.12.9.
* The ingest subset run overwrote `data/processed/ingest_summary.json`. This is a log only and is recorded in the
  decision log.

## 5. Assumptions that drive results

* **Engine parameters.**
  * far_use_share 0.5 (assumed).
  * σ_FAR 2.0 (weakly calibrated).
  * Feasibility σ 0.30 (assumed).
  * Land-cost share 0.25 (assumed).
* **Demand.**
  * α = 2 (assumed).
  * Remote-capable office days 3.0 (assumed; ACS implies 3.2).
  * Regional household total is fixed, so the baseline cost index falls 9.6%. Read scenarios as differences.
* **Transit.**
  * Second Ave Phase 2 opens in 2032, with assumed station locations and run times.
  * G every 5 minutes is hypothetical.
* **City of Yes UAP.** The affordable floor-area requirement is not priced, so the scenario is an upper bound.
* **Delivery.** Filed-stage deliveries are an upper bound: never-withdrawn abandoned filings still count as open.

## 6. Versions

| Component | Version |
|---|---|
| Python | 3.12.14 |
| uv | 0.12.9 |
| pandas | 3.1.2 |
| numpy | 2.5.5 |
| scikit-learn | 1.9.1 |
| scipy | 1.18.1 |
| streamlit | 1.68.0 |
| plotly | 7.2.0 |
| pandoc (paper only) | 2.2.3.2 |

Model versions:
* R10 forecast: M2a + S4, hyperparameters frozen in its manifest.
* ACS contract: v1.1.
* Bundle: 0.2.0, with code SHA-256 values in `bundle_manifest.json`.

There is no VCS. Code identity is recorded as module hashes in the ledger, the forecast manifests and the bundle
manifest.

## 7. Launch instructions

```bash
make app                                            # development tree, http://localhost:8501
make app-production BUNDLE_VERSION=0.2.0            # bundle only, http://127.0.0.1:8765 (health /_stcore/health)
docker build -f deploy/Dockerfile --build-arg BUNDLE=outputs/phase2/bundle/0.2.0 -t nychwm-app:0.2.0 .   # not run here
```

**Public URL: none.** No deployment occurred. `deploy/README.md` lists the destinations and the configuration each
one needs.

## 8. Top three next actions

1. **Archive dated monthly pipeline snapshots from now on.** This removes the size information that later releases
   leak into every pipeline evaluation (64% of 2024 open filings).
2. **Score R10 when HDB 28q2 is released, and freeze the R6 City of Yes analysis code before 2027 permits arrive.**
   These are the first untouched tests of the forecast and of the capacity response.
3. **Replace assumed demand parameters.** Estimate α from rent capitalization, add a regional household-growth path, and
   rebuild the remote-work channel until it passes R8. Until then remote-work outputs stay illustrative, and capacity
   magnitudes stay unidentified (+0.4k to +59k).
