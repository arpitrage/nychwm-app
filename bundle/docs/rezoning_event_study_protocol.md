# Rezoning event study: protocol (written 2026-12-08, after the treatment build and before any permit outcome was read)

## Question
How much does an upzoning raise the annual probability that a lot gets a new residential building permit? The simulator's
upzoning scenario turns on this one number. Today it comes from an assumed parameter, the feasibility dispersion σ = 0.30
with a range of 0.15–0.60. This study replaces that assumption with an estimate.

## Data (all public; registered in `config/sources.yaml`, recorded in `data_manifest.csv`)
* **Rezonings.** DCP's Mandatory Inclusionary Housing (MIH) areas (NYC Open Data m79g-k9r4), with adoption dates. Since
  March 2016, MIH has been mapped whenever a rezoning adds significant residential capacity, so these polygons list the
  city's upzonings.
* **Applicant type** from the Zoning Application Portal (hgx4-8ukb), joined on project id.
* **Zoning before and after.** PLUTO 14v2, 15v1, 16v1, 16v2, 17v1, 18v1, 18v2.1 and 21v3 were added from DCP's archive.
  Release months come from each bundled readme or data dictionary, because the archive's HTTP dates are all 2023 re-uploads.
  19v2, 20v8, 22v3, 23v3 and 24v4 were already cached.
* **Permits:** Housing Database 26q2.1. The event is the same as in the forecast contract: a new-building job with at
  least one proposed unit, de-duplicated and linked to the lot by the same `Linker`.
* **Pre-period risk:** ACS 5-year 2013–2017, downloaded from the Census summary files. Each file's HTTP Last-Modified date
  is before the January 1 origin where it is used. The 2018 and 2019 files were already cached.

## Treatment (built before writing this; `python -m nychwm.rezoning treatment`)
* **Rezoning action:** one MIH project id and adoption date. Its polygons are merged.
* **Kind:**
  * *Neighborhood plan:* DCP is the applicant, or another public agency on 20 acres or more. For 2016–2021 these are East
    New York, East Harlem, Jerome Avenue, Inwood, Bay Street, Gowanus, SoHo/NoHo and Downtown Far Rockaway.
  * *Site rezoning:* everything else, usually requested for a specific planned project.
* **Cohort** = adoption year c. **Stack origin** = January 1 of year c − 1. The lot universe is the latest PLUTO vintage
  released before that date.
* **Upzoned lot:** a lot whose centroid lies in the action's area, whose zoning district differs in the first vintage
  released at least two months after adoption, and whose residential FAR rises.
  * FAR comes from one lookup table for every vintage: the most common ResidFAR for each district in 23v3. PLUTO changed
    how it derives ResidFAR in 19v2, which moved 44% of lots without any rezoning. Raw PLUTO ResidFAR would mistake that
    change for rezonings.
* **Intensive margin:** residential FAR was above 0 before. **Extensive margin:** housing was not allowed before (mostly
  manufacturing to residential).
* **Treated counts, 2016–2021**
  | | Lots | Actions | Mean Δlog FAR | Median Δlog FAR |
  |---|---|---|---|---|
  | **Neighborhood, intensive (primary)** | 1,946 | 6 | 0.64 | 0.51 |
  | Neighborhood, extensive | 1,536 | 7 | — | — |
  | Site, intensive | 289 | 75 | 0.69 | 0.56 |
  | Site, extensive | 196 | 43 | — | — |

  East New York (1,043 lots) and East Harlem (670) make up 88% of the primary sample. 1,432 lots inside MIH areas were not
  upzoned; they belong to neither group.
* **Control pool:** 688,304 lots with the same zoning district in every vintage from 14v2 to 23v3, located more than 1,000 ft
  from every MIH area of any date. They saw no rezoning, mapped or text-based district change, and are not next to one.

## Outcome and windows
* y = 1 if at least one qualifying new-building permit is linked to the lot in that calendar year; units are the proposed
  units on those permits.
* Event time e = year − c.
  * Reference years: e = −4, −3, −2.
  * e = −1: the anticipation year (certification and public review). Reported, but in neither average.
  * e = 0: the adoption year (partial). Reported.
  * **Post years: e = 1, 2, 3.**
* **Primary cohorts: 2016–2021**, all with three post years before 2025. Permits from 2025 on are excluded because City of
  Yes (adopted 2024-12-05) changed allowable FAR for every lot. Cohorts 2022–2023 are reported with the post years they have.

## Matching
* **Risk score.** M2's recipe (frozen hyperparameters, base features) is fit on the forecast contract's training origins
  2020 and 2021. It is applied to each stack's origin frame, built by the same `panel.origin_frame` code with that origin's
  vintage and ACS. The score is the predicted one-year permit probability at the stack origin, before adoption.
* **Matching rule.** Each treated lot gets the 5 nearest controls on logit risk, with replacement. Controls must have the
  same borough and zoning family (R, C, mixed, M), with a caliper of 0.25 SD of logit risk. Treated lots with no control
  inside the caliper are dropped and counted. A control's weight is the number of times it is matched divided by 5.

## Estimator
For each group, sum events over stacks and lots (controls weighted). With T and C the treated and matched-control totals:

* **Hazard multiplier** m = (T_post / T_ref) ÷ (C_post / C_ref). There are three post and three reference years, so the
  year counts cancel. This is the ratio-in-ratios (Poisson) difference-in-differences.
* **Event-time profile** r_e = (T_e / mean T_ref) ÷ (C_e / mean C_ref).
* **Units multiplier:** the same ratio, computed on units.
* **Elasticity** ε = log m ÷ mean Δlog FAR of the treated lots (intensive margin only).
* Differences in rates per 1,000 lot-years are reported alongside.

## Inference
* **Primary interval:** cluster bootstrap over tax blocks, 500 reps. A block's treated lots and their matched controls are
  resampled together, with percentile intervals.
* The primary sample has only 6 neighborhood plans, too few to bootstrap over plans. Block clustering does not capture
  shocks common to a whole neighborhood. So each plan's own estimate and the estimate leaving out each plan are also reported.

## Estimands
1. **Primary:** neighborhood plans, intensive margin, cohorts 2016–2021, hazard multiplier m and elasticity ε.
2. **Secondary:**
   * the units multiplier;
   * the event-time profile;
   * the extensive margin (neighborhood);
   * site rezonings, intensive and extensive. These are expected to be larger because owners ask for them when they plan
     to build, so they do not measure a policy upzoning.
3. **Sensitivities:**
   * drop calendar 2022 (the permit rush before 421-a expired);
   * use 10 controls per treated lot;
   * no matching (all pool lots in the same borough and zoning family);
   * include e = −1 in the reference years;
   * split at the median Δlog FAR (dose response);
   * cohorts 2016–2023.
4. **Pre-trend check:** the treated-vs-control ratio for e = −2 against e = −4 and −3. If its 95% interval excludes 1, the
   estimate is flagged as affected by a pre-trend.

## How the result enters the simulator (decided now)
In the simulator, a FAR multiplier f lowers land cost per buildable foot. At the median tract its hazard multiplier is
M(f; σ) = G(−log(0.75 + 0.25/f)) / G(0), where G is the logistic function with scale σ.

* **Implied σ.** Solve M(1.25; σ) = exp(ε̂ · log 1.25), which is the estimated elasticity carried to a +25% FAR change.
* The default `feasibility_sigma` becomes the implied σ, labeled *estimated*. Its sensitivity range comes from the 95%
  interval of ε.
  * If the interval's lower end is at or below 0, the data cannot rule out no response. The range's upper end is then set
    to 2.0, where the simulator's response is near zero.
  * If the implied σ falls outside 0.05–2.0, it is reported but clipped to that range.
* **Units.** If the units multiplier implies a size response, `far_use_share` is set the same way, clipped to [0, 1].
  Otherwise it stays assumed.
* No other parameter changes. Results are reported with and without the change.

## Build notes (before any outcome was read)
* **Blank fields in the 2015 and 2017 PLUTO files.** These two files write empty fields as blanks rather than leaving them
  empty. Every lot in those years therefore looked like a landmark with an overlay, a special district and an E-designation,
  and the first risk run scored them on that basis. The ingest now treats blank strings as missing. This changes nothing in
  the forecast's vintages, which contain no blank strings (checked). Treatment and risk were then rebuilt.
* **Side output.** `panel.origin_frame` prints citywide 12-month event counts for each stack origin. These are not split by
  treatment and carry no information about the effect.

## What cannot be claimed
* **Upzonings are not random.** The city chooses neighborhoods it expects to grow. Matching on pre-period risk and checking
  pre-trends address this only partly.
* **MIH comes bundled with every upzoning,** and its affordability requirement lowers profitability. The estimate is the
  effect of an MIH upzoning, not of extra FAR alone.
* **Most changes are large.** The primary sample's median FAR increase is about 66%. Carrying it to +25% assumes a constant
  elasticity.
* **The sample is small.** It is two neighborhoods, East New York and East Harlem, plus four small ones.

## Results (appended after the single outcome run; `outputs/runs/rezoning/estimates.json`, `estimates.csv`)
**Matching.** Of 1,946 primary treated lots, 1,931 were matched (15 had zero lot area, were condos, or found no control
inside the caliper). Treated and matched-control lots have the same mean pre-period risk, 0.00201.

**Primary (neighborhood plans, intensive margin, 2016–2021).** Rates are permits per 1,000 lot-years.

| | Reference years (−4 to −2) | Post years (1 to 3) |
|---|---|---|
| Upzoned lots | 2.07 | 3.11 |
| Matched controls | 1.42 | 2.14 |

* **Hazard multiplier m = 0.99, 95% interval [0.45, 2.69].**
* Elasticity ε = −0.01 [−1.24, +1.53] per log point of FAR, with a mean Δlog FAR of 0.64.
* Carried to +25% FAR, the multiplier is 1.00 [0.76, 1.41].
* **The data are thin.** Treated lots had 12 permits in the reference years and 18 in the post years.
* **Simulator comparison.** The simulator's assumed range implies 1.04–1.17 at +25% FAR, entirely inside this interval. The
  study cannot tell those values apart from no response.

**Secondary**
| Specification | Multiplier | 95% interval |
|---|---|---|
| Units per lot (neighborhood, intensive) | 2.29 | [0.61, 10.4] |
| Pre-trend: e = −2 vs e = −4, −3 | 1.98 | [0.43, 12.2]; interval includes 1, **not flagged** |
| Neighborhood, extensive margin (housing newly allowed) | 30.8 | [6.5, —]; 0.45 → 9.2 per 1,000 |
| Site rezonings, intensive | 54.6 | [20.2, —]; 1.2 → 36.3 per 1,000 |
| Site rezonings, extensive | — | 0 → 43.6 per 1,000 |

"—" means some bootstrap draws had no reference-year events, so the ratio is undefined.

**Event-time profile** (each year against the reference years)
* e = −1: treated lots had no permits, against 3.4 per 1,000 for controls. This is consistent with owners waiting for the
  new zoning.
* e = 0: 0.85; e = 1: 0.73; e = 2: 0.68; e = 3: 1.62. Every interval includes 1.

**Sensitivities (hazard multiplier)**
| Variant | Multiplier | 95% interval |
|---|---|---|
| Drop calendar 2022 | 0.89 | [0.39, 2.49] |
| 10 controls per lot | 1.22 | [0.60, 2.97] |
| No matching | 1.55 | [0.74, 3.64] |
| e = −1 in reference | 1.79 | [0.85, 4.76] |
| Below-median FAR increase | 0.72 | [0.13, 3.39] |
| Above-median FAR increase | 1.13 | [0.42, 4.09] |

"Cohorts 2016–2023" equals the primary estimate: there were no neighborhood plans in 2022 or 2023.

**By plan**
* East New York alone: 2.11 [0.42, —]. East Harlem alone: 0.14 [0.00, 0.75], where upzoned lots' permits fell from 3.5 to
  0.5 per 1,000.
* Leaving out East New York gives 0.78; leaving out East Harlem gives 1.78 [0.58, 12.5]. The pooled estimate is an average
  of two neighborhoods that moved in opposite directions.

**What it means**
* Where housing was already allowed, these upzonings produced no detectable rise in how often lots got permits within
  three years. The interval is wide enough to include no effect and also a 2.7× rise.
* The units point estimate (2.3×) suggests the response came more through bigger projects than through more projects, but
  that interval also includes 1.
* Where housing was newly allowed, permits rose sharply. Site rezonings rose most, as expected from selection.

## Applying the rule, and one amendment (written after the results)
**Amendment, for a reason that does not depend on the result.** The simulator used one σ for both the FAR channel and the
construction-cost channel. Applied literally, the rule above would have carried an upzoning estimate into the cost-cut
scenario, which this study does not measure. The simulator now has a separate `far_sigma` for the FAR channel. When
`far_sigma` equals σ, every output is unchanged: checked against the saved runs, the largest difference is 2 × 10⁻¹² units.
The rule is applied to `far_sigma` only.

**Applied as pre-registered**
* The point estimate is at or below 1, so it maps to the 2.0 cap. **Default `far_sigma` = 2.0**, labeled *estimated*.
* The interval's lower end is below 1, so the range's upper end is 2.0. Its lower end, from the upper end of the interval
  (1.41 at +25% FAR), is 0.059. **Range [0.059, 2.0].**
* **`far_use_share`.** The point size elasticity (1.30) implies 1.34× project size at +25% FAR, above the 1.0 cap, so the
  value stays 1.0. Its interval is too wide to call it estimated, so the class stays *assumed*.
* **Simulator, citywide, 5 years, other parameters at defaults:**

  | `far_sigma` | Upzoning permits | Completions | Year-5 rent |
  |---|---|---|---|
  | 0.30 (previous, shared with cost) | +13,090 | +4,587 | −0.45% |
  | **2.0 (estimate)** | **+9,565** | **+3,277** | **−0.34%** |
  | 0.059 (interval end) | +38,089 | +14,418 | −1.37% |

  The cost-cut scenario is unchanged: +8,054 / +3,048 / −0.28%.
* At `far_sigma` = 2.0, almost all of the upzoning gain comes from larger projects on lots that would have been permitted
  anyway: the assumed 100% use of added FAR. The study's units multiplier is consistent with that, but cannot confirm it.
