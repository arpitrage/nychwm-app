# WS1 — Project identity, label construction and the 2024 Brooklyn supply audit

Evidence class: **E** throughout. The 2024 and 2025 windows are already opened, so nothing here is a prospective test.
Registrations (421-a LOI, 485-x) are statements of intent filed by owners, used for diagnosis only, and became public
after the 2024 origin. Code: `src/nychwm/projects.py` (`evidence`, `lineage`, `audit`, `bridge`); rules fixed in
`config/phase2_projects.yaml`; sources in `config/phase2_sources_projects.yaml` (every fetch hashed in
`data/acquisition_log.jsonl`; Socrata queries cached under `data/raw/socrata_queries/`).

## 1. Sources and dates

Each record keeps four dates apart: submission (owner filed the form), event (reported commencement or permit), first
public (dataset made public) and retrieval (in the acquisition log).

| source | Socrata createdAt | Socrata publicationDate | "Date Made Public" (agency metadata) | rows updated | use |
|---|---|---|---|---|---|
| 421-a(16) extension letters of intent (pq4c-wbq4) | 2024-10-01 | 2024-10-08 | **2024-10-16** | 2024-10-08 (historical, closed) | diagnosis |
| 485-x prospective registrations (rrtd-iyd7) | 2025-04-08 | 2025-05-07 | **2025-05-23** | 2026-10-14 (rows added every 6 months) | diagnosis |
| HPD Affordable Housing Production by Building (hg8x-zxpr) | 2016-12-13 | 2021-05-18 | — | 2026-09-30 | diagnosis (lagged) |
| Housing Database project-level files (br6q-ssj3) | 2024-05-13 | 2026-09-30 | — | 2026-09-30 | universe |

* The reported first-public dates (2024-10-16, 2025-05-23) are **verified**: they are the agency's "Date Made Public"
  field in the dataset metadata. The platform's own publicationDate is 8 and 16 days earlier respectively. Use the agency
  date as first public. Both are after the 2024-01-01 origin, so neither can inform a 2024 forecast.
* 485-x rows are appended semiannually and HPD states published rows are not changed. The dataset date is therefore the
  first-public date of the earliest batch only; a row's own first-public date is unknown (between the dataset date and
  the next refresh after its submission date).
* HPD program pages (fetched): the 421-a(16) completion deadline (2026-06-15) was extended to 2031-06-15 for projects
  that filed an LOI by 2024-09-12 (law of 2024-04-20); construction had to commence by 2022-06-15. 485-x covers projects
  commencing after 2022-06-15 and by 2034-06-15. Registration was due 2024-12-14 for commencements before 2024-04-20, and
  six months after commencement afterwards.
* **Blocked:** statute text RPTL 485-X (nysenate.gov) returned HTTP 403 to the scripted fetch. It was not retried with a
  disguised client. Program rules above come from the HPD pages only.
* Absence from the 421-a LOI list does not mean ineligibility. Only projects with completion after 2026-06-15 that chose
  options A, B, D, E or F needed to file.

## 2. Label construction (what "permit year" measures)

The phase-1 label is the Housing Database `DatePermit` of NB jobs (status Q: the earliest permit on the job).

* **BIS era.** A random sample of 200 BIS NB jobs (seed 20261208; `label_audit_bis_sample.csv`): DatePermit equals the
  job's first permit issuance in 99.5%. That first permit is often a foundation (FO, 38.5%) or equipment (EQ, 33%)
  permit, not the NB building permit. So in BIS the label dates the start of site work.
* **DOB NOW era.** Foundation and earthwork are often filed as **separate jobs**, which the Housing Database does not
  contain. The NB job's DatePermit then falls *after* construction has legally commenced.
  `nb_commencement_dobnow.parquet` links each DOB NOW NB job to earlier Foundation, Earth Work or Support of Excavation
  jobs on the same BIN/BBL.
* Units in NB jobs with an earlier separate foundation permit (`label_audit_separate_foundation_by_year_boro.csv`):

| permit year | Brooklyn units | of which separate foundation job >90 days before NB permit | of which separate foundation job dated ≤ 2022-06-15 |
|---|---|---|---|
| 2022 | 23,283 | 1,151 | 7,169* |
| 2023 | 3,323 | 640 | 563 |
| 2024 | 5,933 | 1,275 | 1,229 |
| 2025 | 5,400 | 254 | 192 |

  \*The two columns are not nested. In 2022 most deadline-dated foundation jobs were issued within 90 days of the NB
  permit (the pre-deadline rush), so they count in the last column but not in the 90-day column. The linking key is the
  same BIN, and a foundation job counts only if it is not itself an NB job of the universe.
* Consequence: in 2024 Brooklyn, 1,229 of 5,933 NB-permitted units (21%) were on sites whose foundation permit was issued
  by the 421-a commencement deadline. These are economic decisions of 2022 that the label records in 2024. Example: job
  B00754062 (497 units) received its NB permit on 2024-03-20. Its foundation job B00753935 was permitted 2022-06-13, and
  its 421-a LOI reports commencement on 2022-06-14.
* The label is therefore **era-inconsistent**. The phase-1 label is left unchanged (archived results stand). Any label
  change for phase 2 must be decided in the forecast protocol, not here.

## 3. Project identity and lineage

`build_projects` keys every record by DOB job number, so a BBL that changes across releases never creates a new job or
project. It links jobs into economic projects with only two kinds of edge (`project_edges.csv`):
same HPD project id (high confidence), and NB jobs on the same BBL filed within 365 days (medium). Common owner,
adjacency, lot mergers and splits, foundation jobs and registrations are kept as **evidence edges only** in
`lineage.parquet`; they never merge projects.

* `projects_jobs.parquet`: 58,549 jobs in 54,389 projects; 1,401 multi-job projects holding 77,373 units.
* `lineage.parquet` (many-to-many; columns a_type, a_id, relation, b_type, b_id, evidence_source, confidence):

| relation | edges |
|---|---|
| job member_of project | 58,549 |
| job filed_on tax_lot | 58,549 |
| job builds building (BIN) | 58,546 |
| job financed_by hpd_project | 4,570 |
| job preceded_by_foundation_job dob_job | 454 |
| job registered_or_financed 421a_ext_loi / 485x_registration / hpd_financed | 758 / 510 / 3,523 |
| tax_lot apportioned_from tax_lot (PLUTO 24v4, 26v3) | 145,270 |

## 4. Audit of the 2024 Brooklyn large projects (`audit_large_projects_2024.csv`)

Scope: 2024 NB events of at least 100 units in Brooklyn, plus a comparison sample of all at least-100-unit 2024 events
in other boroughs. Model = archived M2+S4 (holdout primary). Each job's expectation is its lot expectation split by the
job's share of the lot's observed units.

| group | jobs | linked lots | units | model expected | filed before origin | foundation permit before origin | HPD project id | 421-a LOI | 485-x | apportioned link | ZAP action ≤6y before permit | size revised up |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Brooklyn ≥100 | 15 | 14 | 4,464 | 41 | 13 | 3 | 13 | 3 | 0 | 4 | 6 | 7 |
| other boroughs ≥100 | 22 | 22 | 3,821 | 106 | 21 | 5 | 15 | 8 | 1 | 1 | 2 | 8 |

* 13 of the 15 Brooklyn jobs were already **filed and public** before 2024-01-01. 13 carry an HPD project id (HPD
  financed), and 9 are essentially all affordable (HPD affordable units ≥95% of units).
* 4 Brooklyn jobs reached their lot only through apportionment: the lot was created by a merger after the origin, and the
  model had scored the pre-merger parent lots.
* The other-borough sample has the same profile (21 of 22 filed before origin), so this is not a Brooklyn quirk.
* Only 3 Brooklyn jobs had a 421-a LOI and none a 485-x registration. The tax transition is not the dominant explanation
  for this group. Most are HPD-financed and therefore subsidized under other terms.

## 5. Missing-unit waterfall, Brooklyn 2024 (`waterfall_brooklyn_2024.csv`)

The total gap is observed 6,896 minus expected 3,891, which equals **+3,005** units over all eligible Brooklyn lots. It
splits into positive residuals on event lots and −3,760 on lots that had no 2024 event. Each job's positive residual
goes to the first applicable category; `revised_size` takes only the size increase. The allocation depends on the order,
so both orders are reported, and the flag overlaps are in `waterfall_brooklyn_2024_overlaps.csv`.

| category | ≥100-unit events (primary order) | ≥100 (visible first) | <100-unit events (primary) | <100 (visible first) |
|---|---|---|---|---|
| linkage (post-origin lot merger) | 1,382 | 368 | 319 | 52 |
| visible: commenced (foundation permit before origin) | 919 | 919 | 334 | 342 |
| visible: filed or HPD start before origin | 1,765 | 2,779 | 1,413 | 1,671 |
| revised size | 142 | 142 | 0 | 0 |
| exceptional permissions (ZAP / special district) | 215 | 215 | 49 | 49 |
| institutional (LOI, 485-x, HPD id) | 0 | 0 | 82 | 82 |
| unexplained | 0 | 0 | 148 | 148 |

Reading:
* The missing mass is dominated by pipeline that was **already visible** at the origin: filed applications and
  commenced sites, worth 3,698 of the 4,464 units in ≥100-unit events under visible-first order. Phase 1 excluded
  active permitted jobs from the risk set but gave lots with open filings no special treatment.
* "Institutional" gets about 0 after ordering. That is because the institutional flags almost always co-occur with
  visible-pipeline flags (see the overlaps file), **not** because subsidy and tax status do not matter. The waterfall
  cannot separate cause from visibility: an HPD-financed project is both subsidized and visible.
* Only 148 units of the <100-unit events, and none of the ≥100-unit events, are unexplained by any flag.

## 6. Ex-ante nondevelopers (`audit_exante_nondevelopers_brooklyn_2024.csv`)

The 40 Brooklyn lots with the highest expected units under M2+S4 that had no 2024 event. Sum of event probabilities
5.6; expected units 803. Afterwards, 3 were permitted later (945 units, all after the window), and 4 had an open NB
filing at the origin (361 units). The model's top sites are not systematically wrong: they are mostly vacant or
underbuilt high-capacity lots whose timing is uncertain.

## 7. Ratio bridge (`outputs/phase2/projects/ratio_bridge.csv`)

The city and Brooklyn ratios (predicted / observed units) reported in different places differ because of the model,
the size model, the fit origins, recalibration and the sample, not because of any error:

* 2025, city: 0.545 is the archived test (M2 with its own size model S0). It becomes 0.59 with M2+S4 and 0.71 with
  M2a+S4 (fit 2020+21+23). The recalibration recipe's base fit (2020+21, excluding 2023) gives 0.62.
* 2024, city: 0.82 is the archived primary (M2+S4) and 0.81 is M2a+S4. The recalibration recipe base (fit 2020 only)
  gives 0.75; adding borough intercepts gives 0.99.
* 2024, Brooklyn: 0.56 (M2+S4), 0.57 (M2a+S4), 0.41 (2020-only base), 0.59 (with borough intercepts), 0.70 (with borough
  intercepts and size multipliers).

## 8. R1/R2 quantity evaluation (class E: opened windows 2024 and 2025)

Command: `uv run python -m nychwm.projects evaluate`. Outputs are in `outputs/phase2/benchmarks/`:
`ws1_R1_quantity_by_borough.csv`, `ws1_R1_event_and_intervals.csv`, `ws1_R1_bootstrap.csv` and `ws1_R2_portfolios.csv`.
The cached base predictions and the open-filing reconstructions at each origin are in `outputs/phase2/projects/r1_*`.

Specifications (two new, fixed in `config/phase2_projects.yaml`):

* **M2a+S4** is the reference. It is refit with frozen settings: 2024 on 2020+21, 2025 on 2020+21+23.
* **P1 (pipeline-enhanced).** Lots with an open NB filing at the origin take the filed-stage life-table expectation
  (12-month permit probability × proposed units); open filings off eligible lots are added.
* **B (simple pipeline benchmark).** 12-month conversion of all open filings plus the previous year's
  filed-and-permitted units.

### Aggregate permitted NB units (target: all NB units permitted in the window, all lots)

| window | observed | of which filed before origin | M2a+S4 | P1 | B |
|---|---|---|---|---|---|
| 2024 city | 15,951 | 13,489 | 12,291 (0.77) | 27,502 (1.72) | 17,745 (1.11) |
| 2024 Brooklyn | 6,907 | 5,836 | 3,950 (0.57) | 8,210 (1.19) | 5,003 (0.72) |
| 2025 city | 18,535 | 13,194 | 13,044 (0.70) | 26,446 (1.43) | 17,181 (0.93) |
| 2025 Brooklyn | 5,835 | 3,919 | 3,025 (0.52) | 6,630 (1.14) | 4,995 (0.86) |

* 85% (2024) and 71% (2025) of permitted units came from jobs **already filed at the origin**. Open filings at the
  origin held 35,386 units (2024) and 34,590 units (2025). The filed-stage life tables expected 16,589 and 14,719 of
  them to be permitted within 12 months.
* **P1 over-predicts the level by 1.4–1.7×.** Its pipeline expectation is close to or above what the pipeline
  delivered, and it keeps M2a+S4's mass on lots without open filings. Those lots realised far fewer units than M2a+S4
  gives them. M2a+S4 is therefore too low on pipeline lots and too high elsewhere. P1 is **not** a usable level forecast
  as specified.
* The simple benchmark B is closest at city level (1.11, 0.93) but is unstable by borough (0.60–2.90).
* None of the three is accurate by borough. Staten Island and Queens are over-predicted by every model in at least one
  window.

### Event-level (eligible lots) and paired CD cluster bootstrap (500 reps, 71 clusters)

| window | metric | M2a+S4 | P1 | P1 − M2a+S4 (95% CI) |
|---|---|---|---|---|
| 2024 | log loss | 0.00461 | 0.00299 | −0.0016 (−0.0020, −0.0013) |
| 2024 | average precision | 0.056 | 0.248 | +0.197 (+0.150, +0.252) |
| 2024 | top-decile event capture | 0.878 | 0.966 | +0.088 (+0.067, +0.109) |
| 2024 | tract unit MAE | | | +2.97 (+1.11, +5.23) (P1 worse) |
| 2025 | log loss | 0.00498 | 0.00367 | −0.0013 (−0.0018, −0.0010) |
| 2025 | average precision | 0.053 | 0.201 | +0.152 (+0.113, +0.196) |
| 2025 | top-decile event capture | 0.894 | 0.953 | +0.059 (+0.042, +0.077) |
| 2025 | tract unit MAE | | | +1.07 (−0.86, +3.34) |

* Event calibration and ranking improve strongly. Open filings are public at the origin, and on 1,564 (2024) and 1,665
  (2025) eligible lots they account for 514 and 470 events and 11,224 and 12,715 observed units.
* Conditional total units on event lots (Poisson deviance): M2a+S4 11.8 (2024) and 14.3 (2025); P1 9.9 (2025). P1's
  2024 value is **infinite**. Some open filings in a size band and age with a zero filed-stage advance hazard get a
  predicted size of 0 on a lot that then had an event (`u_p1 = e/p` with e = 0). This is a defect of P1 as coded and is
  not fixed here.
* Aggregate error, event calibration and conditional size are kept separate: P1 wins on events, loses on tract units in
  2024, and over-shoots the aggregate.

### Uncertainty (city, 90% predictive intervals)

| window | model | independent sites | with CD and city shocks |
|---|---|---|---|
| 2024 | M2a+S4 | 10,452–14,244 | 3,734–28,886 |
| 2024 | P1 | 24,782–30,176 | 8,916–60,470 |
| 2025 | M2a+S4 | 10,979–15,212 | 4,018–29,364 |
| 2025 | P1 | 23,858–29,155 | 8,064–59,682 |

* Independent Bernoulli intervals exclude the observed totals in every case: they are far too narrow.
* The CD shock σ was estimated as 0: method of moments on the 2023 CD errors left no variance beyond the Bernoulli
  variance. The city shock σ = 0.60 is the s.d. of the annual log change in NB permitted units over 2011–2021, a span
  dominated by the 2015 421-a expiry spike and the 2016 collapse. The shocked interval is therefore an upper envelope,
  not a calibrated interval. A policy-deadline-aware shared shock is the open problem.

### R2 large-site portfolios (rules fixed a priori; all sites scored, nondevelopers included)

| origin | portfolio sites | large lot-windows (≥100 units) | captured events | captured units | of which PIPE | M2a+S4 top-k events | top-k units | nondevelopers in portfolio |
|---|---|---|---|---|---|---|---|---|
| 2020 | 3,362 | 45 | 0.76 | 0.72 | 0.44 | — | — | 98.4% |
| 2021 | 3,216 | 66 | 0.83 | 0.85 | 0.48 | — | — | 97.8% |
| 2023 | 3,038 | 40 | 0.73 | 0.73 | 0.50 | 0.70 | 0.65 | 98.7% |
| 2024 | 3,047 | 37 | 0.97 | 0.98 | 0.70 | 0.57 | 0.58 | 98.6% |
| 2025 | 3,064 | 36 | 0.81 | 0.85 | 0.69 | 0.67 | 0.69 | 98.7% |

* About 3,000 of 855,000 sites (0.36%) capture 73–97% of large lot-windows. That beats M2a+S4's top-k at the same k in
  every scored window (2023–2025).
* About 98.5% of portfolio sites do not develop in the window. The portfolio identifies where large projects come from,
  not which sites will be developed in a given year.
* The CAP rule alone captures 25–50% of large events, ASM 22–33% and PIPE 44–70%.
* Caveat: 2020, 2021 and 2023 are training or validation origins (in-sample for M2a+S4), so only the 2023–2025 top-k
  comparison is out of sample for the model. The portfolio rules have no fitted parameters.

### Restrictions on R1/R2

* **Retrospective reconstruction.** The pipeline at each origin is rebuilt from 26q2.1 dates truncated at the origin.
  Jobs purged from the database before 26q2.1 are missing, so filed-stage hazards may be biased upward.
* **Post-origin sizes.** The proposed size of an open filing comes from the latest release with a cutoff before the
  origin, else from 26q2.1. That fallback covers **64% of 2024 open filings** (no release between 22q2 and the origin)
  and 21% in 2025. The PIPE rule's ≥100-unit threshold and P1's sizes therefore partly use information from after the
  origin. The event-level results (which job has an open filing) do not depend on size.
* Everything in this section is class E: the windows were opened before these specifications were written.
