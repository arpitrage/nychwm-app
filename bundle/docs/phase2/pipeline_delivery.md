# WS1 — Pipeline inventories, life tables and delivery

Code: `src/nychwm/pipeline.py`. Commands:

```bash
uv run python -m nychwm.pipeline build
```

```bash
uv run python -m nychwm.pipeline backtest
```

```bash
uv run python -m nychwm.pipeline reconcile
```

Outputs are in `outputs/phase2/pipeline/` and `outputs/phase2/benchmarks/ws1_R3_*`.

## Unit measures (never mixed)

| measure | definition | where |
|---|---|---|
| permit events | NB jobs whose first permit falls in the window (phase-1 label: lot-window event) | R1/R2 |
| permitted / proposed units | `units_gross` = ClassAProp (NB) or ClassANet (A1) of pipeline jobs | inventories (`units_proposed`) |
| completed gross additions | `units_gross` of jobs whose **first** CO falls in the period | delivery schedule, backtests |
| net stock change | ClassANet incl. demolitions (DCP CompYYYY convention) | 2025 reconciliation only |
| rental units | **not observed**. Only a tenure *hint* (HPD-financed ⇒ mostly rental) is given; tenure is otherwise unknown | `tenure_hint` |

## Universe, stages and approximations

* Jobs: NB with ClassAProp ≥ 1, deduplicated with the phase-1 rule, plus A1 with ClassANet > 0. Each record is keyed by
  DOB job number and grouped into projects (`projects.build_projects`; see `project_audit.md` §3).
* Stages at as-of date S:
  * `filed`: filed by S, no permit by S.
  * `permitted`: first permit by S, no first CO by S.
  * `partially_completed`: project level; some jobs have a first CO and others are still open.
  * Withdrawn jobs (status 9) and inactive jobs (in the inactive-included file but not the active file) lapse at their
    last-update date, a proxy.
* **First-CO approximation.** Completion is the first certificate of occupancy (DCP's DateComplt), the same convention as
  DCP's official CompYYYY. Units that receive their CO after the first CO of the same job are not tracked separately.
  Phased multi-building projects *are* tracked, job by job.
* **Filed-stage lapse caveat.** Abandoned applications that were never withdrawn stay "filed" in the database. The filed
  lapse hazard (about 1–6% a year) is therefore probably too low, and the filed share of inherited deliveries is an upper
  bound. Treat expected deliveries from the filed stage as less reliable than those from the permitted stage.

## Life tables (`transitions.json`)

* Piecewise-constant competing-risk hazards (advance vs lapse) on annual age intervals 0..9 and a pooled 10+. Age is
  years since entering the stage, and the tables are units-weighted.
* They are estimated by stage, job type and size band (1-2, 3-9, 10-49, 50-99, 100+), with pooled `NB|all` and `A1|all`.
* **Right censoring and delayed entry are exact.** Exposure counts only time inside the window [C − 5 years, C], where
  C is the release cutoff. A job that entered before the window contributes from the window start, at its age then. A job
  still open at C is censored at C.
* **Left truncation.** Jobs filed before 2010-01-01 are excluded from estimation, because the database keeps old jobs
  only if they were completed.
* Annual probabilities convert to constant monthly rates for projection. Mass is conserved:
  completed + lapsed + still open = 1 (tested).
* A synthetic test with a constant hazard recovers the true annual probability under censoring and delayed entry
  (`tests/test_projects_pipeline.py`).
* NB permitted → first CO (window 2021-06-30 to 2026-06-30), annual advance probability by age 0..10+:
  0.03, 0.19, 0.54, 0.52, 0.45, 0.41, 0.31, 0.27, 0.23, 0.55, 0.44. Lapse is at most 1.5% a year.

## Engine interface files (produced; coordinator notified)

| file | content |
|---|---|
| `inventory_2026-06-30.parquet` | one row per deduplicated project alive at 2026-06-30 (from release 26q2.1, data to 2026-06-30). Columns include geoid20, stage, age_years, units_proposed, units_net, units_completed_to_date, n_jobs, jobs, hpd_affordable, link_confidence, tenure_hint. 9,238 projects, 168,186 proposed units: filed 75,413; permitted 91,502; partially completed 1,271. NB 133,356; A1 34,724. |
| `inherited_deliveries_2026.parquet` | geoid20 × calendar year, expected first-CO units from that inventory, split permitted/filed. **2026 = second half only** (13,613); 2027 = 31,067; 2028 = 31,546; 2029 = 26,497; 2030 = 18,737; total to 2040 = 155,976. 15 rows have no location (`geoid20 = "unknown"`). Engine year 1 = 2027. |
| `delivery_schedule.json` | `share_completed_by_year` {"0".."15"}: the unconditional share of a new NB permitted cohort's units with a first CO k calendar years after the permit year (permits uniform within the year; the remainder lapses or is open after 15 years; sum 0.975). Peak at k = 2 (0.333) and k = 3 (0.257). Also by type/size and a phase-1-compatible version. |
| `transitions.json` | the life tables above, with exposures and event counts |
| `inventory_<release>.parquet`, `inventory_jobs_<release>.parquet` | as-of snapshots 20q2, 20q4, 22q2, 24q2, 26q2 (each built from that release's own records and status) |
| `inventory_recon_2025-01-01`, `inventory_recon_2026-01-01` | **retrospective** reconstructions from 26q2.1 dates truncated at S. These know about later withdrawals, so they are not what was public at the date. |

## R3 delivery backtests (`ws1_R3_delivery_backtest.csv`, `_summary.csv`)

Each prediction uses the snapshot release and hazards estimated with data up to that cutoff only. The target is first-CO
units in the following 12, 24 or 36 months from jobs in the inventory (26q2.1 outcomes). Comparisons:

* life-table model (NB + A1);
* the phase-1 method (NB only; completion lag over the 5-year pipeline window);
* naive total = the previous 12 months' completions.

| years ahead | snapshots | MAPE life table | MAPE phase-1 method | MAPE naive |
|---|---|---|---|---|
| 1 | 5 | 0.24 | 0.36 | **0.19** |
| 2 | 3 | **0.10** | 0.26 | 0.16 |
| 3 | 3 | 0.29 | **0.23** | 0.25 |

* The life table beats the phase-1 method at 1–2 years but **under-predicts year 1 at every snapshot** (ratios 0.59–0.93).
  It over-predicts year 3 (1.23–1.36).
* The naive "last year again" benchmark is best at 1 year. The life-table model is not better than naive persistence at
  the shortest horizon. Its timing is too slow early and too fast later, consistent with the age-0 hazard being diluted
  by jobs whose first permit is a foundation or equipment permit (see `project_audit.md` §2).
* The comparison set is small: 5, 3 and 3 snapshots, overlapping and serially correlated, so no significance is claimed.
  Class E: these windows are historical and were used in development.

## 2025 completions reconciliation (`reconcile_2025_completions.csv`, `reconcile_cohorts.csv`)

| item | units |
|---|---|
| official DCP 2025 (net Class A, NB + A1 + demolitions, first-CO year) | 43,654 |
| of which NB net / A1 net / demolitions | 38,689 / 5,911 / −946 |
| NB gross, first CO 2025, phase-1 qualifying + deduplicated | 38,676 |
| … from jobs permitted in 2022 (421-a deadline cohort) | 23,668 |
| … from jobs permitted 2023–2025 | 8,947 |
| … from jobs permitted before 2021-07-01 (outside phase-1's 5-year window) | 5,031 |
| backtest from 2025-01-01, phase-1 method (inherited NB only) | 30,563 |
| backtest from 2025-01-01, life-table model (inherited NB + A1) | 35,320 |
| actual 2025 first-CO units from the 2025-01-01 inventory, NB / NB + A1 | 38,664 / 45,360 |

* 2025 completions are dominated by the 2022 permit cohort (73,989 units permitted in 2022; 21,727 still open at
  2026-06-30). New NB permits since 2023 run at 16,000–18,500 units a year.
* The phase-1 baseline's lowness has three causes: it excludes A1 (about 5,000–6,000 units a year), its 5-year pipeline
  window drops older jobs (5,031 units in 2025), and its hazards are slow. It is **not** caused by a definitional error
  in counting NB units: deduplication removed only 13 units in 2025.
