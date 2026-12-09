# NYC Housing World Model — findings memo (empirical MVP, 2026-12-07)

**Bottom line.** On a sealed 2025 test, a parcel model built from public, point-in-time data ranks where new
residential buildings will be permitted much better than simple rates, and the improvement holds under community-district
bootstrap and geographic transfer. Its unit quantities are badly biased downward. AI-extracted base zoning rules
added no measurable predictive information beyond the structured fields. The policy simulator runs and passes
its accounting checks, but its magnitudes are driven by assumed parameters. Only signs and rankings should be read from it.

**Update (2024 holdout).** A pre-registered holdout on the 2024 origin had never been fit or scored before; it was opened
once. It confirms the forecast result: M2 beats cell rates and the logit with intervals below zero, and its top decile
holds 86% of events. It replicates the null for AI base-FAR rules. The selected size fix (S4) improves size in every band
but is not confirmed statistically, and unit totals remain outside ±15% (city 0.82, Brooklyn 0.56). See §1b.

**Update (rezoning event study, 2026-12-08).** Lots upzoned by the city's 2016–2021 neighborhood plans, where housing was
already allowed, showed no detectable rise in permit rates in the three years after adoption. The hazard multiplier is 0.99,
with a 95% interval of [0.45, 2.69], against matched never-rezoned lots. The data are thin: 18 post-period permits. The
interval includes every response the simulator used to assume. Units per lot rose 2.3×, but that interval also includes 1.
The estimate now sets the simulator's FAR-channel σ, which cut the upzoning scenario from +13,090 to +9,565 permits. See §3b.

Every number comes from files under `outputs/`. The app (`make app`) shows them with observed, fitted and assumed values labeled.

---

## 1. Prediction: which parcels get a first new-building permit in the next 12 months, and how many units?

**Design.** The unit is the tax lot in the PLUTO vintage available at each January-1 origin. Origins 2020 and 2021 train, 2023
validates and 2025 is the sealed test. The event is the first permit of a Housing Database "New Building" job with ≥1
proposed Class A unit, de-duplicated, from release 26q2.1 with inactive jobs included. Lots already in the active pipeline are
excluded from the risk set. The test universe is 855,160 lots with 748 events (prevalence 0.087%) and 18,379 units. Model
choices were frozen at 13:49:50 on 2026-12-07 and the test was opened once, 24 seconds later (`test_opened.json`).

**Results (sealed 2025 test, identical rows for every model).**

| Model | Log loss | Avg. precision | ROC AUC | Events in top decile | Units predicted (obs. 18,379) | Tract unit MAE |
|---|---|---|---|---|---|---|
| M0 cell rates | 0.00604 | 0.009 | 0.80 | 59% | 15,377 | 11.9 |
| M1 logit hurdle | 0.00548 | 0.019 | 0.94 | 84% | 22,229 | 13.9 |
| **M2 boosting** | **0.00511** | **0.038** | **0.95** | **90%** | **10,016** | **9.5** |
| M3 = M2 + AI rules | 0.00512 | 0.037 | 0.95 | 90% | 10,076 | 9.5 |
| M2 + pipeline (separate) | 0.00464 | 0.106 | 0.96 | 90% | 10,602 | 9.0 |
| Predict zero units everywhere | n/a | n/a | n/a | n/a | 0 | 7.9 |

**Which model wins, and by how much.** M2 wins on the primary metric. Paired cluster bootstrap over 71 community
districts (500 reps) gives M2−M0 log loss **−0.00093 [−0.00111, −0.00074]**, about 15% lower, and M2−M1 **−0.00037
[−0.00048, −0.00026]**, about 7% lower. Neither interval comes close to zero. In ranking terms, the top 10% of lots by M2
risk contain 90% of 2025 permit events and 97% of permitted units, against 59% of events for M0. M2 beats M0
at every origin in the rolling diagnostic (2021: 0.00539 vs 0.00663; 2023: 0.00510 vs 0.00619). With 14 community
districts held out of fitting entirely (96,695 lots, 116 events), M2's log loss on those districts rises only from 0.00674
to 0.00687. Its top-decile capture falls from 90% to 82%, and it still beats M1 on the same rows.

**Where it fails.**

1. **Quantities.** M2's expected units total 10,016 against 18,379 observed, a 45% undercount, and its mean probability
   (0.00068) is 22% below prevalence. The miss sits in big projects. The 91 projects with ≥50 units carry 13,397 of the
   18,379 units, and M2 under-predicts them by 13,110 units, even though 89–95% of them sit in its top decile. The largest
   single miss is a 1,124-unit Bronx project on a lot given p = 0.019 and 2.9 expected units. The event model ranks
   these lots well. The size model, trained on about 1,500 positive windows, shrinks toward small buildings. M1 overshoots
   (+3,850 units).
2. **Geography.** Borough bias for M2 is −4,985 units in the Bronx and −2,881 in Brooklyn. Only 68% of Manhattan's 22
   events fall in its top decile, against 94% in Brooklyn.
3. **Lot changes and special rules.** Events credited through a lot split or merger reach the top decile 86% of the time
   (vs 90% for exact BBL matches). Lots in special purpose districts have 1.8× the per-lot log loss. Commercial and
   mixed districts reach 76% top-decile capture vs 91% in residence districts.
4. **Tract totals.** Tract correlation of predicted and observed units is only 0.23. The constant "zero units"
   forecast has the lowest tract MAE (7.9), because most tract-years have no permit. That is why the contract made log loss primary.
5. **Pipeline information is worth more than any parcel feature.** Adding two as-of-origin filing counts (an NB
   filed but not yet permitted; a recent demolition filing) cuts log loss by another 0.00048 [−0.00071, −0.00029] and
   nearly triples average precision. It is reported separately because it partly forecasts permits that are already in process.

---

## 2. Institutions: do AI-extracted zoning constraints improve on strong structured baselines?

**What was extracted.** An in-session Claude Code subagent read verbatim packets of the residential FAR sections
(ZR 23-14…23-154, or 23-20…23-22 after City of Yes) and the commercial-to-residential equivalence tables (34-11…34-112)
from four dated Zoning Resolution PDFs. It produced 698 cited records, each with a verbatim excerpt, section and page,
and a source hash. No API spending was involved. Each origin uses the latest snapshot dated before it (2019-12-23 for 2020, 2021 and 2023,
because the FAR sections are byte-identical in their numeric content across 2019–2021; 2024-10-02 for 2025).

**Provisional audit (no human review yet).** PLUTO `ResidFAR` is the reference. For the pre-City of Yes text, 95% of lots sit in a
district the extraction covers. Among those, the extracted base FAR equals PLUTO for 89.6% of lots, and the extraction contains
PLUTO's value somewhere among its as-of-right alternatives for 98.7%. The failures are systematic, not random:
numeric-suffix districts (R7-1, R7-2, R7-3, R9-1) got a null base because the table's grouping was ambiguous,
and that propagated to five commercial districts that map to R7-2. R1-2 and R7-1 were not covered at all (about 28k lots). On the
post-City of Yes text, the extraction reports R6 values of 2.20 / 3.00 (wide street) / 3.90 (affordable), where PLUTO 26v3
reports 2.43. Either PLUTO is stale or the provision lives outside the supplied sections. A human has to decide.
An 82-record review queue (43 flagged disagreements, 39 random) is in `outputs/zoning/review_queue.csv` with blank
reviewer columns. **Model self-checks are not human review. The audit is provisional.**

**Predictive value: none measurable.** The pre-specified rule was that M3 adds information only if its test log
loss is below M2's with a 95% interval excluding zero. Result: M3−M2 = **+0.000008 [−0.000018, +0.000036]**. On the
common sample of AI-supported lots (783,454 lots, 640 events, 68 clusters): +0.000008 [−0.000025, +0.000040]. Average
precision, top-decile capture and tract MAE do not move either. Scoring the same M3 with post-City of Yes rules, a document
dated after the origin and so a sensitivity only, makes it slightly worse (0.005172 vs 0.005119).

**Why, and what it means.** In PLUTO, `ResidFAR` is a deterministic function of the zoning district, and M2 already sees
both the district and `ResidFAR`. A correct extraction of *base* FAR therefore mostly re-derives information the model already
has. This is a negative finding about base-FAR extraction, not about AI rule measurement in general. The candidates for
real value are rules missing from PLUTO: inclusionary and affordable bonuses tied to mapped areas, special-district
overrides, height limits, parking, and changes after a reform when PLUTO lags. Testing them needs map designations and a
post-reform outcome window. Neither was available for this test origin.

---

## 3. Simulation: capacity, delivered housing and rents under two interventions (assumption-dependent)

**Model.** It starts 2026-07-01 from 855,037 lots (PLUTO 26v3), 2,286 tracts (DCP stock plus ACS rents, renter shares and
occupancy) and 67,120 permitted-but-unfinished units, and runs 5 annual steps. Baseline permit hazards come from the adopted
models refit on all labeled contract origins: M2a for events (M2 plus assemblage features) and S4 for size. Until 2026-12-08
the baseline used M2 with its own size model; decision log entry 29 records the change. Completions follow the measured permit-to-certificate-of-occupancy lag (2% in year 1, 16% in year 2, 40% in
year 3, 92% within 8 years). A logistic feasibility multiplier responds to tract rent minus cost, and nested-logit tract demand with an outside
option clears rents with partial adjustment. Since 2026-12-08 the FAR channel has its own dispersion, σ_FAR = 2.0,
**estimated** from the rezoning event study (§3b). With σ_FAR equal to σ the model is the one used before. Parameter classes
are recorded in `parameters_provenance.csv`. The other response parameters (cost-channel σ, α, land share θ, share of added
FAR used, demand growth, demolition rule) are **assumed**.

**Checks (all pass, `checks.json`).** A zero-size shock on the exposed set reproduces the baseline exactly. Stocks stay nonnegative,
no parcel develops more than once, the feasible set weakly expands under upzoning, unexposed parcels' capacity is unchanged,
the market-clearing residual stays ≤ 4×10⁻¹⁵, permits never complete in their own year, and the stock identity holds.

**Results (default parameters, citywide; 5-year sums vs baseline).**

| | Modeled capacity | Permitted units | Completed units | Year-5 rent index |
|---|---|---|---|---|
| Baseline | 3.07M units | 64,474 | 76,440 | +0.42% vs 2026 |
| +25% FAR on 673,877 supported lots (σ_FAR = 2.0, estimated) | 4.04M (+31%) | **+9,565** | **+3,277** | **−0.34%** |
| −10% construction cost | unchanged | **+8,054** | **+3,048** | **−0.28%** |

With σ_FAR = 0.30, the previous shared value, upzoning gave +13,090 / +4,587 / −0.45%. With the previous M2 baseline the rows
were 60,940 / 74,628 / +0.60%, +13,058 / +4,471 / −0.44%, and +7,838 / +2,819 / −0.26%.

**Which conclusions survive the 54-cell sensitivity grid** (cost σ ∈ {0.15, 0.3, 0.6} × σ_FAR ∈ {0.059, 0.3, 2.0} × α ∈ {0.5, 1, 2}
× delivery lags {base, slow}):

* *Survive:* signs. Both interventions raise permits and completions and lower rents in all 108 cells. Completions lag
  permits heavily, because most of the 5-year response is still under construction in year 5.
* *Do not survive:* magnitudes, or which intervention is larger.
  * Upzoning permits range from +9.3k (σ_FAR = 2.0) to +39.6k (σ_FAR = 0.059, the event study's upper end). Cost-cut
    permits range from +3.9k to +18.2k; the assumed cost σ alone moves them 4.5×.
  * At the estimated σ_FAR, upzoning beats the cost cut on permits, completions and rents only when the assumed cost σ is
    0.3 or 0.6 (12 of 18 cells). Overall it does so in 42 of 54 cells. Before the split it beat the cost cut on permits in
    18 of 18 cells, but only because one assumed σ drove both channels.
  * Year-5 rent effects range from −0.07% to −2.73% for upzoning. They scale roughly with 1/α and halve under slow delivery.
* *Mechanical, not behavioral:* at the estimated σ_FAR almost all of the upzoning permit gain comes from the assumed 100%
  use of added FAR, that is, larger projects on lots that would have been permitted anyway. The event study's units
  multiplier (2.3×) points the same way but is not significant. Rent effects stay below 1.3% because 5-year extra
  completions are about 0.1% of a 3.8M-unit stock.
* *Calibration warning:* baseline completions (14–17k per year) are far below the 38,689 gross new-building completions
  observed in 2025. This follows from the model's unit undercount and the omission of alterations and conversions. Baseline levels
  should not be read as forecasts.


---

## 3b. Rezoning event study: does upzoning raise permit rates? (`docs/rezoning_event_study_protocol.md`)

**Design.** It was written before any outcome was read.
* **Treatment.** Lots inside Mandatory Inclusionary Housing areas adopted 2016–2021 whose zoning district changed to one
  with higher residential FAR. FAR before and after comes from one district lookup table, because PLUTO's 19v2 change in
  how it derives ResidFAR moved 44% of lots without any rezoning.
* **Primary sample.** Neighborhood plans on lots where housing was already allowed: 1,931 lots, 88% of them in East New
  York and East Harlem, with a mean FAR increase of about 90%.
* **Controls.** Five never-rezoned lots per treated lot, more than 1,000 ft from any MIH area. Each is matched on the
  permit risk the forecast model's recipe assigns before rezoning, using data available then (PLUTO 14v2–21v3, ACS 2009–13
  to 2015–19), within the same borough and zoning family.
* **Estimator.** Ratio-in-ratios difference-in-differences, years 1–3 after adoption against years −4 to −2, with a
  block-cluster bootstrap.

**Results** (permits per 1,000 lot-years)
| | Before | After | Multiplier [95% interval] |
|---|---|---|---|
| Upzoned lots, housing already allowed | 2.07 | 3.11 | **0.99 [0.45, 2.69]** relative to controls |
| Matched controls | 1.42 | 2.14 | |
| Units per lot (same lots) | | | 2.29 [0.61, 10.4] |
| Housing newly allowed (neighborhood plans) | 0.45 | 9.21 | 30.8 [6.5, —] |
| Site rezonings, housing already allowed | 1.17 | 36.3 | 54.6 [20.2, —] (owners apply when they plan to build) |

* **No pre-trend is flagged.** In the year before adoption, treated lots had no permits, consistent with owners waiting for
  the new rules.
* **Sensitivities range from 0.72 to 1.79**, and all of their intervals include 1.
* **The two big plans pull in opposite directions.** East New York alone gives 2.11; East Harlem alone gives 0.14
  [0.00, 0.75].
* **What it says.** Where housing was already allowed, these upzonings did not detectably change how often lots got permits
  within three years. The interval is wide: it runs from a halving to a 2.7× rise and includes every response the simulator
  assumed. Upzonings that newly allow housing do move permits.
* **Caveats.** Each upzoning came with MIH's affordability requirement. Three years may be too short for large sites. The
  sample is essentially two neighborhoods.

**Effect on the simulator.** By the pre-set rule, the point estimate (at or below 1) sets the FAR-channel σ to its cap, 2.0,
which is a near-zero hazard response. The interval sets its range to 0.059–2.0. The rule was amended after the results, for
a reason independent of them: a separate σ_FAR now keeps the estimate out of the cost-cut channel. Upzoning falls to +9,565
permits, +3,277 completions and −0.34% rent; the range is +9.3k to +39.6k permits.

## 1b. Confirmation on the 2024 holdout (`docs/holdout_2024_protocol.md`)
Origin 2024-01-01 was an embargo year in contract v1.0, so no model had been fit or scored on it. The protocol, decision rules
and one amendment were written before any score was seen. Features come from PLUTO 23v3 and ACS 2018–22, both published before
the origin, and the models are the frozen validation-fit configurations trained on 2020 and 2021. The holdout has 854,671 lots,
674 events and 15,146 units.

| | M0 | M1 | **M2** | M3 |
|---|---|---|---|---|
| Log loss | 0.00566 | 0.00509 | **0.00472** | 0.00474 |
| Top-decile event capture | 55% | 77% | **86%** | 86% |
| Units predicted (obs. 15,146) | 16,217 | 22,751 | 11,881 (12,454 with S4) | 13,146 |

* **Forecast GO confirmed.** M2 − M0 = −0.00095 [−0.00114, −0.00077] and M2 − M1 = −0.00038 [−0.00048, −0.00026], about
  17% and 7% of log loss, close to the 2025 gaps of 15% and 7%.
* **AI base-FAR rules: still no added information.** M3 − M2 = +0.000023 [−0.000005, +0.000055], and the same holds on
  AI-supported lots.
* **Size fix not confirmed.** S4 − S0 Poisson deviance = −0.15 [−0.55, +0.16]. Every size band moves toward 1
  (≥50 units: 0.78 → 0.81), but the gain is within noise.
* **Unit totals.** City expected units are 0.82 of observed. Event probabilities sum to 0.91 of realized events, and S4 size on realized events is 0.96 of observed units. Brooklyn is at 0.56 and
  accounts for the whole city shortfall; its largest project (634 units) sits on a lot the model gave p ≈ 0. Staten Island is
  at 1.54. The go/no-go condition of ±15% by borough is not met.
* **Data issue found before opening.** ACS codes "built 1939 or earlier" as 0 in the 2018, 2019 and 2021 files that trained
  the models, and as 1938 from 2022 on. The 2025 test carried this mismatch. On 2024, scoring with and without harmonizing
  the code changes M1 by 0.00001 and M2 not at all, so the mismatch did not drive the results. It should still be fixed in
  the next contract version.

## 1c. Assemblage signals and the Brooklyn gap (`docs/assemblage_protocol.md`)
Common ownership on the block (raw PLUTO owner names) and recent lot mergers or splits (PLUTO APPDATE) are both known at the
origin. Lots merged in the prior 3 years have a 39‰ permit rate against 0.8‰. Added to M2 with frozen settings, they cut 2023
validation log loss by −0.00025 [−0.00039, −0.00013] and nearly double average precision, so the event model was adopted
(M2a). The same direction holds post-hoc on 2024 and 2025. They do **not** fix the Brooklyn unit gap: 0.56 → 0.57 at 2024.
82% of Brooklyn's 2024 units were already on lots in M2's top decile, and 14 projects of 100+ units carried 4,464 units
against 41 expected on those lots. The miss is the level of probability on high-risk Brooklyn lots, not which lots rank high.
It is also far outside chance: the model's own 90% band for Brooklyn is [0.79, 1.33]. That band also shows ±15% by borough
in a single year is stricter than a perfect model can reliably meet.

Recalibrating probability levels by borough (`docs/recalibration_protocol.md`; recipe fixed in advance, scored post-hoc)
fixes the citywide total at 2024 (0.75 → 0.99) and improves it at 2025 (0.62 → 0.73). Brooklyn reaches only 0.59–0.73,
still below its chance band. The reason is timing: in 2023, the latest year a 2025 forecast could calibrate on, Brooklyn was
not under-predicted. Its shortfall appeared in 2024–2025. The 2026 origin, calibrated on 2024, is the first window where
recalibration can catch it.

---

## Answers to the six decision questions

1. **Is data coverage adequate?** For permit events, yes: four dated parcel vintages, matured labels that reconcile
   exactly to DCP's official totals, and under 2% of units lost in linking. For quantities it is marginal, because labels
   revise by up to 6% and large projects are rare. For institutions it is partial (base FAR only). For rents it is weak
   (ACS medians of the existing stock).
2. **Which model wins, and by how much?** Boosting (M2): log loss 15% below cell rates and 7% below a regularized
   logit, with bootstrap intervals far from zero, and it holds up out of sample geographically and on the 2024 holdout
   (17% and 7%). It loses on unit totals (−45% at 2025; −22% at 2024, −18% with the S4 size model).
3. **Do AI-extracted rules add value?** Not for base FAR: the difference is +0.000008 with an interval spanning zero. Extraction accuracy is
   high but provisional, and the features duplicate what PLUTO already encodes.
4. **Where do failures concentrate?** In projects of 50+ units (≈all of the unit undercount), the Bronx and Brooklyn,
   Manhattan ranking, lots that split or merged, special districts, and commercial and mixed districts.
5. **Which scenario conclusions survive?** Directions survive in all 108 cells. Which intervention is larger depends on
   the assumed cost-channel σ, and magnitudes do not survive. Past upzonings show no detectable permit-rate response where
   housing was already allowed (0.99 [0.45, 2.69]), so the upzoning scenario now rests mostly on the assumed use of added
   FAR. Treat the simulator as an accounting-consistent sandbox, not a forecast.
6. **What is the next decisive experiment?** Below, and in `go_no_go.md`.

## Material limitations
Labels are a reconstructed benchmark from the latest Housing Database release, not real-time records. "Permit" means DOB first
permit, not construction start. Alterations and conversions are excluded. At most two validation-window events (none in the test window) come from
DOB records whose description reads "test". Bootstrap intervals condition on the fitted models and ignore year-to-year
variation. The ZR archive gap (2022 to mid-2024) forced reuse of 2021 text for the 2023 origin. The 2022 embargo year is never scored (74,022 permitted NB units, about 3–4× a typical year); 2024 is now scored as a holdout. ACS median year built is coded differently before and after 2022 (0 vs 1938 for "1939 or earlier"); this had no material effect on the 2024 holdout. Every simulator response parameter except σ_FAR is assumed, and σ_FAR's interval is wide.

## Three highest-value next steps
1. **Fix quantities.** Capacity anchoring did not help and binned smearing (S4) was not confirmed on the 2024 holdout. The
   remaining gap is the level of event probability on high-risk Brooklyn lots; assemblage signals sharpened ranking but did
   not move it. Recalibrate probabilities by borough on the most recent labeled origin (pre-registered for 2026), and
   re-test on the 2026 origin when its labels mature.
2. **Measure the rules PLUTO lacks.** Add inclusionary and MIH map designations, special-district text and height limits,
   have a zoning expert review the 82-record queue, and run M3 on a post-City of Yes window (origin 2026), where PLUTO lags the text.
3. **Pin down the supply response.** The rezoning event study (§3b) was too thin to narrow σ_FAR, and it says nothing
   about the cost channel.
   * Extend the post window as 2025–2027 labels mature (the 2021 Gowanus and SoHo/NoHo plans are mostly newly allowed housing).
   * Add City of Yes (December 2024) as a citywide shock with lot-level variation in added FAR.
   * Estimate project size directly, since the units response, if real, runs through larger buildings.
