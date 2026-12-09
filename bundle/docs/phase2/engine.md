# Integrated engine (src/nychwm/engine.py)

One annual transition drives every scenario: transit, remote work, zoning and construction cost enter the same equations.
Code: `engine.py` (transition, checks, scenario set), `interventions.py` (schema and validation), `demand.py` (WS3: location
choice and housing-cost index), pipeline tables from WS1, City of Yes exposure from WS2.

## State
| Object | Content | Source |
|---|---|---|
| Tracts | 2,231 2020 census tracts with housing stock and households | demand model (WS3) |
| Stock | dwellings, mid-2026 (DCP: 2020 census units + net completions through 2026H1) | DCP Housing Database 26q2 tract file |
| Households | 9 groups (3 income bands × nonworking / onsite / remote-capable) in tracts or outside NYC | ACS households; LODES workplace weights |
| Sites | 0.83M eligible tax lots with a baseline annual permit hazard p and expected project size u | frozen 2027 forecast (M2a + S4, fit 2020–2025, PLUTO 26v3) |
| Locked sites | lots that already carry a filed or permitted project | WS1 inventory (2026-06-30) |
| Inherited pipeline | expected completions by tract and year from projects filed or permitted before mid-2026 | WS1 life tables (censoring, delayed entry, lapse) |
| New cohorts | permits issued from 2027 on, delivered with the WS1 delivery schedule | WS1 |

## Annual transition (year t = 2027 …)
1. **Delivery.** Completions = inherited pipeline deliveries + earlier new cohorts × delivery schedule. Demolition losses were
   booked once, when the replacing project was permitted (small lots: ≤ 2 buildings and ≤ 20 units; larger lots are infill).
2. **Interventions in force** (start year, linear phase-in, duration): capacity multiplier on targeted sites, use eligibility,
   construction-cost multiplier, office days by group, transit configuration, travel-time sensitivity.
3. **Households and the housing-cost index.** Default closure: the static long-run location equilibrium is re-solved each year
   given that year's stock, office days and network (households fully re-sort). The experimental dynamic closure uses
   `DemandModel.step` (incumbents fixed except annual movers and households displaced by demolition). Its mover-market price moves
   roughly ten times the long-run index for a given stock change, because only movers absorb new units at a fixed occupancy. It is
   therefore not the default. The index is the price of dwelling-equivalent housing services relative to the 2026 baseline. It is
   not rents paid by regulated tenants, and not sale prices.
4. **Project choice.** On the surviving (not yet developed, not locked) site pool:
   `p_it = p_i · G(x_it)/G(x_i0) · Gf(x_it − log_far_it)/Gf(x_it)`, where `x = log revenue − log cost`. Revenue moves with the
   tract's index (myopic expectation, 1:1 normalization, no dollar profitability). Construction cost enters its own channel. Capacity
   enters only through the FAR channel (σ_FAR, weakly identified) and through project size `u·(1 + far_use_share·(farm − 1))`,
   with an optional delay. Newly allowed housing on supported manufacturing lots uses the phase-1 extensive-margin multiplier
   (30.8, weak). Probability mass is depleted every year, so no site develops twice. The baseline hazard comes from a predictive
   model and is not perturbed through its zoning features: policy responses enter only through the explicit multipliers above.
5. **Admission.** New permits become a pipeline cohort; stock, site survival and households carry forward.

## Checks run on every scenario
Demand convergence and relative residual (< 1e-8); household conservation across NYC and the outside option; non-negative stock;
stock identity (stock_T = stock_0 + completions − losses); site probability mass (initial = events + remaining survival); no
site developed twice; new-cohort deliveries never exceed permitted units; zero-shock identity (zero-magnitude interventions
reproduce the baseline exactly). Engine tests on a labeled synthetic fixture: `tests/test_engine.py`.

## Mechanism decomposition
Permitted-unit change = m₀·ΔP + P₀·Δm + ΔP·Δm, summed over sites and years, where P is the year's event mass and m the project
size. Completion changes are reported separately, because they arrive with delivery lags.

## What it is not
Jobs, wages and workplace locations are fixed. Office demand, local spending and productivity effects of remote work are not
modeled. Announced transit is not capitalized before opening. Rent regulation and tenure are not separated, and there is no
welfare accounting. Canceled pipeline projects do not return their sites to the eligible pool within the horizon. Years beyond 5
extrapolate 12-month hazard models.

## Results of the standard scenario set (2026-12-08, `python -m nychwm.engine run`)

The run uses the frozen R10 hazards (M2a + S4), the WS1 pipeline (167,076 inherited units at mid-2026) and the WS3
demand model (static closure, base network). The City of Yes exposure comes from WS2. 6,882 parcels that already
carry a pipeline project are locked out of new permits. Ten scenarios take 112 s in total (0.7 s each after
loading), with a peak RSS of 3.5 GB. **Every scenario passes every check**, and zero shock reproduces the baseline
exactly (`checks.json`).

**Baseline, 2027–2036.**
* 86,978 permitted units: 12.1k in 2027, falling to 6.8k in 2036.
* 203,418 completions: 138,688 from the inherited pipeline and 64,730 from new cohorts.
* 5,497 demolition losses.
* Stock +167.8k, households in NYC +151.3k.
* The weighted cost index falls 9.6% by 2036.

The baseline is not a forecast of costs. The demand side holds the regional household total fixed: households move
between NYC and outside, but there is no regional population or income growth. Adding about 168k units with no
demand growth therefore lowers costs, and lower costs lower feasibility, which is part of why the baseline permit
path declines. The other part is that each parcel can develop only once, so survival mass depletes. Read scenarios
as **differences from the baseline**, not as levels. Years 6–10 (2032–2036) extrapolate 12-month hazard models and
are flagged `extrapolated` in `annual_city.csv`.

**Ten-year changes vs baseline** (`totals_vs_baseline.csv`):

| Scenario | Permitted units | Completions | Stock 2036 | Cost index 2036 | NYC households 2036 |
|---|---|---|---|---|---|
| +25% capacity on supported R lots (`upzone25`) | +6,811 | +5,110 | +5,067 | −0.25% | +4,708 |
| City of Yes UAP envelope as measured (`coy_uap`) | +10,541 | +7,879 | +7,835 | −0.39% | +7,288 |
| −10% construction cost (`cost10`) | +10,831 | +8,281 | +7,622 | −0.38% | +7,141 |
| One fewer office day, remote-capable (`remote_minus1`) | −4,396 | −3,333 | −3,171 | −3.4% | −2,925 |
| Second Ave Phase 2 from 2032, assumed (`transit`) | +36 | +17 | +16 | +0.03% | +15 |
| G every 5 min from 2027, hypothetical (`service`) | +80 | +62 | +58 | +0.05% | +54 |
| transit + upzone25 | +6,850 | +5,129 | +5,085 | −0.22% | +4,725 |
| remote_minus1 + upzone25 | +2,081 | +1,521 | +1,641 | −3.7% | +1,546 |

**Interactions** (joint change minus the sum of the two standalone changes, `interactions.csv`):
* Transit × upzoning: +3 permitted units, negligible.
* Remote work × upzoning: **−334 permitted units, −14% of the sum of the standalone changes.** Lower
  central-city housing costs reduce the profitability of the added capacity. The interaction runs entirely through
  the event channel (−22 to −37 units a year in the decomposition). The size channel adds none, because the size
  multiplier does not depend on rents.

**Decomposition** (`decomposition.csv`). For upzone25, 89% of the first-year change in permitted units is the size
channel (more units per project): 860 of 963. The event channel (more projects) is 91, and their interaction 11. For
cost and remote work, everything goes through the event channel by construction. City of Yes UAP behaves like a
larger, uneven upzoning (1,304 size vs 117 event in 2027).

**What the numbers are worth.** `sensitivity.csv` varies far_use_share, σ_FAR, FAR delay, feasibility σ and the
delivery schedule over the grid. Ten-year permitted units for upzone25 range from **+382 to +58,889** (median
+9,740). For cost10 they range from +5,626 to +19,909. The capacity response is therefore **not identified**. Its
sign is robust, but its magnitude is set by far_use_share (assumed) and σ_FAR (weakly calibrated to a
rezoning estimate whose 95% interval spans 0.45–2.69). The transit and service effects are small at every setting.
New stations reach the supply side only through tract cost changes, and the cost changes are local (≤ +5.8% in East
Harlem for SAS2, from WS3). Remote-work magnitudes inherit the failed R8 replay: the model's remote-work channel has
the wrong spatial sign against 2019→2023 rent changes, so `remote_minus1` should be read as a mechanism illustration.

**R11 (engine vs a conventional spatial benchmark): not attempted.** No conventional comparison model was built in
this release. The registry row remains open.
