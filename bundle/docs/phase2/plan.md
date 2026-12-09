# Phase 2 work plan, ownership and interfaces (written 2026-12-08, before any phase-2 fit or scoring)

Phase 2 extends the phase-1 repository; nothing in `outputs/runs/`, `data/raw/`, the frozen choice files or the phase-1 protocols
is overwritten. Every phase-2 artifact lives under `outputs/phase2/<workstream>/` and `docs/phase2/`, and every phase-2 data
source is registered in `config/phase2_sources_<ws>.yaml` (fetched with `nychwm.acquire.fetch`, which caches, hashes and logs).

## Workstreams and file ownership
| WS | Scope | Owns (writes) |
|---|---|---|
| 0 (lead) | results ledger, ratio bridge, ACS contract v1.1, evaluation registry, forecast freeze, integrated engine, scenarios, app, public bundle, hosting, paper, Makefile, shared tests | `src/nychwm/{ledger,contract11,forecast,engine,interventions,bundle}.py`, `app/`, `Makefile`, `tests/test_core.py`, `tests/test_engine.py`, `docs/phase2/{plan,evaluation_registry,results_ledger,...}.md`, `paper/`, `deploy/`, `outputs/phase2/{ledger,engine,benchmarks,forecasts,bundle}/` |
| 1 | project identity, lineage, label audit, Brooklyn project audit, tax-incentive registrations, portfolios, quantity evaluation, pipeline inventory, transitions, delivery backtests, 2025 completion reconciliation | `src/nychwm/{projects,pipeline}.py`, `config/phase2_projects.yaml`, `config/phase2_sources_projects.yaml`, `outputs/phase2/{projects,pipeline}/`, `docs/phase2/{project_audit,pipeline_delivery,decisions_ws1}.md`, `tests/test_projects_pipeline.py` |
| 2 | institutional alternatives pilot (incl. 485-x rules), expert review queue, 3-way common-sample comparison, City of Yes exposure, rezoning-study audit | `src/nychwm/{institutions,coy,rezoning_audit}.py`, `config/phase2_institutions.yaml`, `config/phase2_sources_institutions.yaml`, `outputs/phase2/{institutions,coy,rezoning_audit}/`, `docs/phase2/{institutional_pilot,coy_exposure,rezoning_audit,decisions_ws2}.md`, `tests/test_institutions_coy.py` |
| 3 | transit graph + travel-cost matrices, household groups, LODES workplace weights, tract demand model and solver, Take-the-Q-Train and remote-work replay benchmarks (fixed stock) | `src/nychwm/{transport,demand}.py`, `config/phase2_transport.yaml`, `config/phase2_demand.yaml`, `config/phase2_sources_transport.yaml`, `outputs/phase2/{transport,demand}/`, `docs/phase2/{transport_demand,decisions_ws3}.md`, `tests/test_transport_demand.py` |

Shared files (`Makefile`, `config/sources.yaml`, `config/scenarios.yaml`, `tests/test_core.py`, `app/app.py`,
`docs/decision_log.md`, `docs/status_update.md`, and phase-1 modules) are edited only by WS0. Workstreams record decisions in
their own `decisions_ws*.md`; WS0 folds them into the decision log. No new Python dependencies without WS0.

## Interfaces (the integrated engine consumes exactly these)
**WS1 → engine** (`outputs/phase2/pipeline/`)
* `inventory_<asof>.parquet`: one row per deduplicated economic project (not per job) alive at `asof`: `project_id, bbls
  (list), bbl_primary, geoid20, boro, stage` ∈ {`filed`, `permitted`, `partially_completed`}, `stage_entry_date`,
  `units_proposed` (Class A, net of existing on the site where known), `units_completed_to_date`, `job_type` (NB / A1),
  `tenure_hint`, `link_confidence`.
* `transitions.json`: annual hazards by stage and years-in-stage (life tables with right censoring and delayed entry),
  separately for advancing, completing (unit shares) and lapsing; with sample sizes and the estimation window.
* `delivery_schedule.json`: for a newly permitted cohort, share of units completed k = 0..10 years after permit, with the
  censoring treatment stated.
**WS2 → engine** (`outputs/phase2/coy/coy_exposure_lots.parquet`): one row per pre-reform lot (PLUTO 24v4 geometry/state):
  `bbl, geoid20, boro, zonedist1, supported (bool), cap_pre_sqft, cap_post_unrestricted_sqft, cap_post_uap_sqft,
  uap_affordable_share, parking_change, adu_eligible, tod_eligible, town_center_eligible, conversion_eligible,
  coverage_note`. Unsupported cases stay flagged, never imputed.
**WS3 → engine** (`src/nychwm/demand.py`, data in `outputs/phase2/demand/` and `outputs/phase2/transport/`)
* `DemandModel.load()` reads precomputed arrays only (no downloads, no fitting).
* Attributes: `tracts` (geoid20, I), `zones` (Z workplace zones incl. outside-NYC zones), `groups` (G dicts: income band,
  work arrangement, remote-capable, base office days), `N[G]` potential households (NYC residents + outside pool),
  `w[G,Z]` workplace weights (rows sum to 1; nonworking groups have no commute), `base_stock[I]`, `vacancy[I]`.
* `networks()` → names of cached network configurations; `costs(network, time_multiplier=None)` → `time[I,Z]` minutes,
  `fare[I,Z]` dollars.
* `solve_static(stock[I], office_days[G], network, time_multiplier=None)` → long-run equilibrium.
* `step(prev, stock[I], office_days[G], network, mobility[G], forced_movers[I,G])` → one-year transition with incumbents fixed.
* Both return: `log_cost[I]` (housing-cost index, log, relative to baseline), `hh[I,G]`, `outside[G]`, `converged`,
  `iterations`, `max_rel_residual`, and access outcomes (`commute_minutes[G]`, `weekly_commute_cost[I,G]`).

## Order of work
1. Thin end-to-end slice first: real inputs → baseline → one transit, one remote-work, one zoning shock → app results.
2. Empirical components improve in parallel and replace the slice's simpler pieces when they meet the interface.
3. Benchmarks are registered in `docs/phase2/evaluation_registry.md` before any phase-2 model comparison is scored.
