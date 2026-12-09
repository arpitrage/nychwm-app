# Institutional project-alternatives pilot (spec §7; registry R4)

* **Question.** Does document-derived information about a site's feasible project alternatives add useful information beyond
  structured parcel data and pipeline records?
* **Code and outputs.** Code: `src/nychwm/institutions.py` (`rules`, `cases`, `bunching`, `compare`). Config:
  `config/phase2_institutions.yaml`. Outputs: `outputs/phase2/institutions/`.
* **Extraction method.** Extraction was done in-session by Claude (a Claude Code fork, claude-opus-5-5), with no paid API
  and $0 API cost. Every excerpt was located by regex in a cached document and copied verbatim.
* **Not reviewed.** No human or legal expert has reviewed any record. Independent model checks below are consistency
  checks, not validation.

## 1. Shared rule records (`rule_records.csv`)

* **What there is.** 30 records: one per rule, document and applicable period.
* **Fields.** Each record carries:
  * source URL, section, and PDF page or "web page";
  * applicable_from and applicable_to;
  * a verbatim excerpt, a structured value and its units;
  * conditions and unresolved exceptions;
  * method and confidence;
  * `expert_reviewed = False`.
* **Coverage.** 17 records are from the Zoning Resolution (pre and post City of Yes), 10 from HPD's 485-x page, and 2 from
  HPD's Inclusionary Housing/UAP page.
* **Excerpts.** 29 of the 30 excerpts were found.
* **Missing statute.** The 30th record, the RPTL §485-x statute itself, is `unavailable`: nysenate.gov returned HTTP 403. No
  statutory definitions are filled in from memory.
* **485-x rules recorded** (from HPD):
  * **Adoption.** Adopted 2024-04-20. Commencement must fall from 2022-06-16 to 2034-06-15 and completion by 2038-06-15.
  * **Options:**

    | Option | Projects | Benefit and affordability |
    |---|---|---|
    | A | ≥100 units | 35 years; 25% affordable at an 80% AMI average |
    | A, very large | ≥150 units in Zones A/B | 40 years; 25% at 60% AMI |
    | B | 6–99 units | 20% at 80% AMI |
    | C | 6–10 units outside Manhattan, ≤12,500 sf | 10 years; half rent-stabilized |
    | D | homeownership, AV ≤ $89/sf | 20 years |

  * **Zones.** Zone A is Manhattan south of 96th St plus NTAs BK0101–0104 and QN0201. Zone B is NTAs BK0201–0204,
    BK0601–0602, BK0801, QN0105 and QN0102.
  * **Wages:**
    * at ≥100 units, a construction wage floor of $40/hr;
    * at ≥150 units, $72.45 in Zone A and $63 in Zone B, or 65%/60% of the prevailing wage;
    * building-service prevailing wage unless the building has <30 units or is fully affordable.

## 2. Cases and dated alternatives (`cases.csv`, `alternatives.csv`)

There are 37 cases.

| Group | n | Selection |
|---|---|---|
| Brooklyn 2024 large | 14 | Every Brooklyn lot with an NB event of ≥100 units in the 2024 holdout labels (4,464 units) |
| Large 2025 | 10 | The largest 2025-origin NB events by borough |
| 485-x thresholds | 5 | NB filings after 2024-04-20 with 95–105 or 145–155 units, one per block. The 150–155 bucket had none. |
| Non-developer sites | 8 | Private, non-institutional R6+ lots of 20k–300k sf with FAR utilization <0.3 and no 2024 event |

**State at origin.** Each case uses the PLUTO vintage available at its origin (23v3 for 2024 and 24v4 for 2025), the rule
regime in force at that date (pre- or post-CoY), and MIH areas adopted before the origin.

**Alternatives.** A total of 182 dated alternatives.

| Code | Alternative | Basis |
|---|---|---|
| A0 | wait / no build | |
| A1 | as-of-right on the existing lot | Narrow-street FAR from the cited tables |
| A2 | common-owner same-block assemblage | PLUTO owner name. Contiguity and zoning match are not verified, so confidence is low. |
| A3 | affordability-linked density | MIH, UAP, QRS or the R10 bonus |
| A4 | conversion | ZR 15-01 vintage test on commercial floor area |
| T | 485-x option at the realized scale | Zone from the NTA |

Results:
* **Confidence.** By confidence level, the alternatives are:

  | Confidence | Alternatives |
  |---|---|
  | High (the A0 rows) | 37 |
  | Medium | 41 |
  | Low | 47 |
  | Missing | 37 |
  | Unsupported | 20 |

* **A1 coverage.** A1 could be computed for only 17 of 37 cases (46%). Of the 20 failures, 13 are in special purpose
  districts (DB, CI, G, J, EHC, LIC, MX-1, MX-8, DJ, and others), 5 are split zoning lots, and the rest have paired or
  untabulated districts. **The large projects concentrate in exactly the places the base tables do not cover.**
* **A3 coverage.** A3 could be computed for 9 of 19 cases.
* **Assemblage evidence.** 17 cases have at least one same-owner lot on the block in the origin PLUTO. 10 of these have a
  computable A2.
* **Context flags.** 11 cases are in MIH areas at origin. For the 485-x zone, 8 cases are in Zone A, 6 in Zone B, 22 in
  neither, and 1 is unresolved (Manhattan CD 7 straddles 96th St).
* **Expert review queue.** `expert_review_queue.csv` has 145 items: every alternative below high confidence. All reviewer
  fields are blank.

## 3. Reliability (`pilot_metrics.json`, `realized_vs_feasible.csv`)

* **Rule FAR against PLUTO `residfar`.** These are two independent derivations, and they agree on 11 of 17 lots (65%).
  * All 6 disagreements are definitional, not extraction errors. R6 gives 2.20 here (Quality Housing, narrow street)
    against 2.43 in PLUTO (height-factor maximum). R3-2 gives 0.60 here (with the attic allowance) against 0.50 in PLUTO.
  * Agreement is not legal validation.
* **Realized against feasible.** The realized outcome is learned after the origin and is used only for this check.
  * 31 cases were developed and 16 of them have a computed new-building alternative.
  * The realized units were ≤1.2× the largest computed alternative in **9 of 16 (56%)**.
  * The realized units exceeded single-lot as-of-right in **14 of 16 (88%)**.
* **Lot-level view understates large projects.** A large project usually exceeds what its origin lot allows. It assembles
  lots (C06: a 1,282 sf lot with 301 units; C13: 2,000 sf with 142 units), uses affordability-linked density, or sits in an
  unsupported special district. This matches phase 1, where size was the failure, and it is the main substantive finding of
  the pilot.
* **Labor and cost.**
  * One in-session agent run of about 1.5 hours, including the CoY rule reading the pilot reuses.
  * Compute: 5 s for the cases and about 60 min wall-clock for the R4 refits and bootstraps.
  * No human time; API cost $0.
  * A reviewer working through the queue would need roughly 145 items × 5–15 min, about 12–36 hours of expert time. This
    is an estimate, not a measurement.

## 4. 485-x size bunching (diagnostic only; `bunching_*.csv`)

* **What was tested.** HDB 26Q2 NB filings, deduplicated by (BBL, proposed units), counted below and above each threshold
  in three periods:

  | Period | Dates |
  |---|---|
  | Pre (421-a) | 2019-01 to 2022-06-15 |
  | Gap | 2022-06-16 to 2024-04-19 |
  | Post (485-x) | 2024-04-20 to 2026-06 |

* **Result at 100 units.**

  | Period | 95–99 units | 100–104 units | Filings at exactly 99 units |
  |---|---|---|---|
  | Pre | 10 | 18 | 3 |
  | Gap | 10 | 2 | 6 |
  | Post | 116 | 1 | **90 (on 90 lots and 69 blocks)** |

  The post-vs-pre odds ratio is 209 (Fisher p = 6×10⁻¹⁵).
* **Other thresholds:**
  * **150 units:** no excess mass (2 vs 2 post).
  * **6 and 30 units:** no change against pre.
  * **11 units:** the share below 11 has fallen slightly. MIH exempts ≤10 units, and this mass existed before 485-x.
* **Reading.** Developers are filing at 99 units, avoiding the Option A requirements at ≥100 units: the $40/hr wage floor
  and 25% affordability instead of 20%. This is evidence that **document-derived program thresholds shape project size**,
  so a size model without them will miss the mass at 99.
* **What it is not.** It is not a regression-discontinuity design: project size is chosen. It does not measure how many
  units are lost. Tenure is unknown, so some of these filings may not be 485-x rentals at all.

## 5. Three-way predictive comparison (R4)

**Design.** The comparison runs on a common sample: every eligible lot-origin, with the same rows for all three specs.
* **Specs.** (1) `base+asm` (M2a structured); (2) plus the pipeline; (3) plus rule-derived alternative features.
* **Alternative features.** Standard and affordable FAR, the matching capacities, assemblage capacity at the affordable
  FAR, MIH at origin, conversion eligibility and convertible area. They come from the cited rule tables of the regime in
  force at each origin and are computed for every lot.
* **Model.** One set of frozen phase-1 M2 hyperparameters for all specs, with the S4 size model.
* **Folds.** Fit on 2020+2021 and score 2023; fit on 2020+2021+2023 and score 2025.
* **Uncertainty.** A paired bootstrap over 71 CD clusters with 500 replications.
* **Evidence class.** E. These labels were opened in phase 1.

The document-derived lists of alternatives (A0–A4) exist for only 37 cases and cannot support a predictive comparison.
The scalable, rule-derived part of them is what is tested here.

| Eval | Spec | Log loss | Avg precision | Top-decile capture | Units ratio city | Units ratio Brooklyn |
|---|---|---|---|---|---|---|
| 2023 | (1) structured | 0.004850 | 0.091 | 0.853 | 0.87 | 0.81 |
| 2023 | (2) + pipeline | 0.004101 | 0.171 | 0.912 | 0.94 | 0.81 |
| 2023 | (3) + alternatives | 0.004069 | 0.171 | 0.910 | 0.89 | 0.81 |
| 2025 | (1) structured | 0.004981 | 0.053 | 0.894 | 0.73 | 0.54 |
| 2025 | (2) + pipeline | 0.004607 | 0.107 | 0.914 | 0.65 | 0.58 |
| 2025 | (3) + alternatives | 0.004621 | 0.109 | 0.878 | 0.70 | 0.60 |

Paired bootstrap differences, as mean [95%]:

| Contrast | Eval | Δ log loss | Δ avg precision | Δ top-decile capture | Δ tract unit MAE |
|---|---|---|---|---|---|
| (2) − (1) | 2023 | −0.00077 [−0.00101, −0.00055] | +0.082 [0.047, 0.115] | +0.055 [0.028, 0.090] | −0.73 [−2.02, 0.65] |
| (2) − (1) | 2025 | −0.00038 [−0.00061, −0.00017] | +0.057 [0.034, 0.085] | +0.015 [−0.013, 0.045] | −2.38 [−5.48, −0.40] |
| (3) − (2) | 2023 | −0.00003 [−0.00006, −0.00001] | −0.000 [−0.006, 0.006] | +0.004 [−0.010, 0.019] | −0.44 [−0.86, −0.10] |
| (3) − (2) | 2025 | +0.00001 [−0.00001, 0.00004] | +0.002 [−0.005, 0.010] | **−0.031 [−0.059, −0.011]** | +0.32 [−0.00, 0.66] |

**Reading.**
* **Pipeline records help.** They improve every discrimination metric in both years.
* **Rule-derived alternatives do not, beyond the pipeline.**
  * **2023:** a gain in log loss of 3×10⁻⁵, which is statistically distinguishable from zero but negligible, plus a small
    gain in tract MAE.
  * **2025:** no gain in log loss, and top-decile capture is 3.1 points worse.
  * Neither year's gain replicates in the other.
* **Brooklyn.** The Brooklyn shortfall moves from 0.58 to 0.60, which does not close it.
* **R4 outcome.** Not supported, so it stays **exploratory**. This is consistent with phase 1's finding that AI-extracted
  zoning rules add little to prediction.
* **Where the value is.** It does not lie in lot-level feasible capacity. The pilot points instead to project-level facts
  that the lot tables miss:
  * the 99-unit 485-x bunching;
  * multi-lot assemblage;
  * special-district rules where large projects concentrate.
* **Not tested.** No predictive test of those facts was possible at this sample size.

## 6. What is restricted or missing

* **Not retrieved.** The RPTL 485-x statute text (HTTP 403).
* **Not measured:**
  * special-district rules, which affect 13 of 37 cases;
  * wide-street frontage;
  * Appendix F IH areas;
  * flood rules;
  * contiguity for assemblage;
  * tenure, commencement and registration for 485-x (WS1 registration data were not joined here).
* **No expert review.** Nothing has been reviewed by an expert. The queue is the hand-off, and the pilot makes no legal
  claims.
