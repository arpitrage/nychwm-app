# Audit of the phase-1 rezoning event study (registry R5)

* **Code and outputs.** Code: `src/nychwm/rezoning_audit.py` (`run`). Outputs: `outputs/phase2/rezoning_audit/`.
* **Frozen run untouched.** The phase-1 run in `outputs/runs/rezoning/` is read-only and was not rewritten.
* **Evidence class.** Every result below is class E (retrospective). The audit was designed after the phase-1 estimate was
  known.

## 1. Reproduction

The study re-estimates from the saved `contributions_K5.parquet`:
* It reproduces the frozen primary multiplier exactly: **0.9919 [0.45, 2.69]**. A test checks this.
* A full rebuild gives 0.9919 too. The rebuild redoes the matching while keeping control identities, lot areas and a
  not-yet-treated pool.

## 2. Timing against ZAP certification (`timing_vs_certification.csv`)

* **Certification lead.** Primary-cohort plans were certified 6.7–7.4 months before adoption.
* **Reference window.** The window (e = −4..−2) ends at least one calendar year before certification for every plan, so no
  reference year falls after certification.
* **Earlier announcements.** Plan studies, scoping and press can precede certification by years. They are not in the data,
  so the reference window may already contain anticipation.
* **Post window.** Post windows run to 2024 and cover all three post years for every primary cohort.

## 3. Anticipation and pre-trends (`audit_summary.json` → `anticipation`)

Event profile (permits per 1,000 lots):

| e | −4 | −3 | −2 | −1 | 0 | 1 | 2 | 3 |
|---|---|---|---|---|---|---|---|---|
| Treated | 1.04 | 1.55 | 3.63 | **0** | 1.04 | 3.11 | 1.55 | 4.66 |
| Control | 0.52 | 1.97 | 1.76 | 3.42 | 0.83 | 2.90 | 1.55 | 1.97 |

* **Pre-adoption dip.** Zero treated permits at e = −1 against 4.0 expected at the treated reference rate (p = 0.018).
  Against the control rate, 6.6 were expected (p = 0.0014). This is modest evidence of a pre-adoption dip, meaning owners
  waited for the new rules.
* **Pre-trends.** The dip says nothing about pre-trends. The e = −2 rate is high, and the contrast of e = −2 against
  e = −4..−3 (1.98 [0.43, 12.2]) is uninformative.

## 4. Leakage in the nuisance (matching-risk) model (`leakage`)

* **Training data.** The risk score used the M2 recipe fitted on the 2020 and 2021 origins: 1,708,657 lot-years and 1,562
  events. Those outcomes are dated after most adoptions (2016–2019).
* **Where the events fall.** 8 training events are on primary treated lots, 25 on any upzoned candidate and 70 (4.5%)
  inside an MIH area.
* **No direct leak, but a learned one.** Features are origin-dated, so no lot's own post-period outcome enters its own
  score directly. The score function, though, partly learned from post-rezoning permits in rezoned areas.
* **Direction of bias.** Controls drawn to look like rezoned lots are higher-risk, which pushes the multiplier toward 1 or
  below.
* **No clean refit.** A nuisance model fitted only on the pre-period is impossible with the phase-1 labels: the earliest
  origin is 2020.

## 5. Inference at the level of the plan (`plan_level.csv`)

| Plan | Lots | Treated events ref → post | Multiplier [95%] | Pooled multiplier without this plan |
|---|---|---|---|---|
| East New York (2016) | 1,041 | 2 → 9 | 2.11 [0.42, —] | 0.78 |
| East Harlem (2017) | 660 | 7 → 1 | 0.136 [0, 0.75] | 1.78 |
| Jerome Avenue (2018) | 156 | 3 → 5 | 0.95 [0, —] | 0.97 |
| Inwood (2018) | 17 | 0 → 1 | undefined | 0.95 |
| Bay Street (2019) | 47 | 0 → 1 | ∞ | 0.90 |
| Gowanus (2021) | 10 | 0 → 1 | undefined | 0.94 |

* **Few usable plans.** Only 3 of the 6 plans give a finite positive ratio.
* **Plan-weighted estimate.** The geometric mean across plans is **0.648**.
* **No plan-level inference.** Sign-flip randomization over plans gives two-sided p = 0.75. The smallest p attainable with
  so few plans is 0.25, so plan-level inference cannot reject anything.
* **What the pooled number is.** The pooled 0.99 is a lot-weighted average of two large plans with opposite signs.
  Dropping either one moves it to 0.78 or 1.78.

## 6. Cohorts and controls not yet treated

* **Cohort estimates** (`cohort_level.csv`):

  | Cohort | Multiplier |
  |---|---|
  | 2016 | 2.11 |
  | 2017 | 0.136 |
  | 2018 | 1.00 |
  | 2019 | ∞ |
  | 2021 | undefined |

  The equal-weight geometric mean over the finite cohorts is **0.659**.
* **Not-yet-treated controls.** Here the controls are 716 lots inside 72 later MIH actions adopted at least 4 years after
  the treated cohort, matched on the same risk score. This gives **1.29 [0.51, 4.11]**, with a units multiplier of 14.6.
  The comparison is staggered-adoption style, with no never-treated lots, so the post-2020 risk model is not needed for
  the comparison group. The interval is about as wide as the primary one.

## 7. Cumulative events and units per land area (`per_area_cumulative.csv`)

Measured per 100 acres per year, treated pre → post, and the difference-in-differences against matched controls:

| Group | Measure | Treated pre → post | DiD vs matched controls |
|---|---|---|---|
| Neighborhood, housing already allowed (intensive) | Events | 2.56 → 3.83 | **+0.92** |
| Neighborhood, housing already allowed (intensive) | Units | 86.7 → 369.8 | **+258** |
| Neighborhood, housing newly allowed (extensive) | Events | 0.28 → 5.78 | **+5.52** |
| Neighborhood, housing newly allowed (extensive) | Units | 0.28 → 1,233 | **+1,232** |
| Site rezonings (intensive) | Units | 1.1 → 1,862 | **+1,818** |
| Site rezonings (extensive) | Units | 0 → 3,865 | **+3,857** |

* **Why per area.** Per land area, the intensive margin shows a positive difference in units, driven by project size: the
  units multiplier is 2.29 [0.61, 10.4]. The phase-1 headline about the permit hazard hides this.
* **Why not ratios.** The extensive-margin gain is better reported per area than as the phase-1 rate ratio of 30.8×, which
  has a near-zero base.
* **Site rezonings are selected.** Owners request them for projects they intend to build. They are reported, flagged as
  selected, and not used for any elasticity.

## 8. Corrections to phase-1 statements

These refer to `docs/status_update.md` §7 and its summary bullets, and to `docs/decision_log.md` entry 30. Those files are
not edited here; this document records the corrections.

| Phase-1 wording | Correction |
|---|---|
| "No pre-trend." / "no pre-trend flag" | The e = −1 zero is evidence of an anticipation dip, not of parallel pre-trends. Pre-trends are not tested with power: the e = −2 contrast is 1.98 [0.43, 12.2]. |
| "Controls … with the same pre-rezoning permit risk (the forecast model's recipe on data available then)" | Features were origin-dated. The risk model was fitted on 2020–2021 outcomes, after most adoptions (§4). The likely bias is toward ≤1. |
| "Past upzonings show no detectable permit response where housing was already allowed." | The estimate is inconclusive, not null. The interval [0.45, 2.69] includes halving and nearly tripling. The two plans that dominate disagree (0.14 vs 2.11). Plan-level inference cannot reject (p = 0.75 with 6 plans). Other weightings give 0.65 (plan or cohort geometric mean) and 1.29 (not-yet-treated controls). |
| "Housing newly allowed … 30.8×", "Site rezonings 54.6×" | These are ratios of rates from near-zero bases. Per area the DiD is +5.5 events and +1,232 units per 100 acres per year on the extensive margin. Site rezonings are selected by owners and are not a causal response. |
| σ_FAR "estimated (green)" and set to 2.0 | The point estimate falls below 1 and maps to the imposed cap of 2.0. σ_FAR is a weakly identified calibration for this treatment population, not an estimated elasticity (§9). |
| "FAR rose by about 90% on average" | The mean Δlog FAR is 0.645, a geometric-mean ratio of 1.91. FAR is the district maximum, not the FAR any project used. |

## 9. How the estimate maps to σ_FAR (`sigma_far_mapping`)

* **Estimand.** The permit-hazard multiplier for years 1–3 against years −4..−2, on intensive-margin lots in DCP
  neighborhood plans from 2016–2021.
* **Population.** 1,931 lots in 6 plans. East New York and East Harlem hold 88% of them.
* **Elasticity.** Mean Δlog FAR is 0.645. The log elasticity is log(m)/ΔlogFAR = −0.0126 [−1.24, 1.53].
* **Mapping.** The multiplier at +25% FAR is M = exp(elasticity · log 1.25). σ solves M = 2·logistic(a/σ) at the median
  tract, with bounds imposed at [0.05, 2.0].
  * The point estimate maps to **2.0**, the cap, which means essentially no hazard response.
  * The upper 95% limit maps to **0.059**.
* **What σ_FAR leaves out:**
  * project size given a permit;
  * the extensive margin;
  * site rezonings;
  * timing and anticipation;
  * spillovers;
  * delivery and completion.
* **Status.** A weakly identified calibration of one simulator parameter for this treatment population. It is not a
  universal elasticity. The engine should carry the whole interval [0.059, 2.0], not the point.

## Conclusion

The phase-1 study is reproducible, but its headline is fragile:
* **Two plans.** It is driven by two plans with opposite responses.
* **Risk model.** Its matching model was fitted on post-adoption outcomes.
* **Wrong margin.** It measures a margin, the per-lot hazard, that misses the size response.

The defensible statement is that the hazard response to upzoning where housing was already allowed is not identified in
these data. Per land area, both unit output and the extensive margin rose more in rezoned areas than in matched areas.
