# Transport network and tract household demand (WS3, built 2026-12-08)

Code: `src/nychwm/transport.py`, `src/nychwm/demand.py`. Config: `config/phase2_transport.yaml`, `config/phase2_demand.yaml`,
sources: `config/phase2_sources_transport.yaml`. Outputs: `outputs/phase2/transport/`, `outputs/phase2/demand/`,
`outputs/phase2/benchmarks/ws3_*`. Tests: `tests/test_transport_demand.py` (5, all pass).

```bash
uv run python -m nychwm.transport feed            # parse 7 GTFS feeds (27 s)
uv run python -m nychwm.transport zones           # tract points + 78 NYC workplace zones
uv run python -m nychwm.transport build           # base, sas2, g_freq, pre_sas1 (~30 s each) + summary files
uv run python -m nychwm.demand acs 2024 2023 2019 # extra ACS tables from the official summary files
uv run python -m nychwm.demand build base         # inputs + calibration + app tables (~20 s)
uv run python -m nychwm.demand build r2019        # replay vintage
uv run python -m nychwm.demand r7                 # Take the Q Train comparison
uv run python -m nychwm.demand r8                 # remote-work replay
uv run pytest -q tests/test_transport_demand.py
```

## 1. Data (all fetched, cached, hashed, and logged in `data/acquisition_log.jsonl`)
| Source | Version / date | Use |
|---|---|---|
| MTA regular subway GTFS (`gtfs_subway.zip`; link read from mta.info/developers) | feed_version `20261028-fall-2026-pick-with-long-term-supplements`, valid 2026-11-01 → 2027-05-15 | subway + Staten Island Railway |
| MTA bus GTFS, 6 feeds (bx, b, m, q, si, busco) | feed_version 20261009/20261012, valid 2026-10-12 → 2027-01-02 | all MTA buses incl. express |
| Service date used | Wednesday 2026-12-02, AM peak 07:00–09:00 | headways and run times |
| LODES8 NY OD main + aux, NJ aux, CT aux, JT01 (primary jobs), 2023 | Last-Modified 2025-12-03 | workplace weights, in-commuter pool, commute calibration |
| LODES8 2019 (NY main + aux, NJ aux) | Last-Modified 2023-03-31 | R8 replay |
| LODES8 NY crosswalk (block internal points) | Last-Modified 2026-10-14 | tract residence/job points |
| ACS 5-year tables B19001, B08202, B08301, C24010, B08303, B07003 | 2020–24 (released 2025-12-11), 2019–23, 2015–19 | groups, checks, mobility |
| Census 2020↔2010 tract relationship file | — | 2015–19 values moved to 2020 tracts (land-area shares) |
| Take the Q Train, Lincoln Institute WP20AG1 (June 2020) | sha256 2f457f3d… | R7 published quantities (NBER w26789 PDF returned HTTP 504) |
| MTA fares page (read in browser) | 2026-12-08: "$3 for most riders"; express bus $7.25 | fare |

LODES counts jobs at residence/workplace blocks. It does not measure attendance or commuting frequency. Current GTFS is not
evidence of historical service.

## 2. Transport graph
* **Frequency-based weekday AM peak.** Nodes are route-direction-stop. In-vehicle time on each edge is the median scheduled run time over peak
  trips. Boarding costs the expected wait, min(headway/2, 15 min), where headway = 120 min ÷ departures in 07:00–09:00. Transfers
  come from GTFS `transfers.txt` plus walking links between stations/stops within 250 m. Walking is 80 m/min with a 1.3 detour
  factor (assumed). The Staten Island Ferry is a manual link (25 min, 15-min headway; assumed from NYC DOT service and not re-verified).
* **Size (base).** 13,963 stations/stops; 21,400 route-stop nodes; 741,571 edges.
* **Tract points.** Each 2020 tract has a residence point and a job point: the LODES block internal points, weighted by resident
  primary jobs and by workplace jobs respectively. These are not true population-weighted centroids. Points connect to stops
  within a 1 km crow-fly radius, and 2,320 of 2,327 tracts have walk access. Pure walking is allowed up to 3 km.
* **Fallback.** Pairs with no path within 180 min (0.6% of tract pairs) get an assumed other-mode time: 12 km/h straight line
  plus 10 min.
* **Workplace zones.** There are 78 NYC zones: Manhattan CD 101–108 is split into 24 job-weighted k-means clusters, and the other
  community districts are kept whole, with zones under 1,000 jobs merged. Seven outside-NYC zones (NJ Hudson, other NJ, Nassau,
  Suffolk, Westchester, CT, other NY) take the transit time to the best gateway station plus assumed onward minutes and fares
  (config).
* **Zone times and fares.** A zone's time is the job-weighted mean over its tracts. The fare is a flat $3 one way, $0 for
  walk-only pairs. Express-bus premiums and the OMNY weekly cap are ignored.
* **Sanity checks (minutes to the Midtown cluster):**

  | Origin | Minutes |
  |---|---|
  | Upper West Side | 26 |
  | Jackson Heights | 34 |
  | Flushing | 40 |
  | Park Slope | 43 |
  | Jamaica | 50 |
  | Riverdale | 63 |
  | St George (via ferry) | 66 |
  | Canarsie | 68 |
  | Rockaway | 85 |
  | Tottenville | 101 |

  LODES flows on this matrix give a mean commute of 52–56 min, against 44 min self-reported in the ACS. The matrix is
  transit/walk only and goes to zone centroids, while LODES includes drivers.

**Networks** (`network_summary.json`, `scenario_accessibility.csv`). Every scenario rebuilds the graph and recomputes all routes.
| Name | Status | Change | Pairs changed | Max minutes saved | Resident-weighted Δ jobs within 45 min |
|---|---|---|---|---|---|
| `base` | observed | fall-2026 network | — | — | (mean 1.38 M) |
| `sas2` | real proposal, gaps labeled as assumptions | Q extended from 96 St to 106 St, 116 St, 125 St/Lexington (transfer to 4/5/6). Station coordinates interpolated on the 2 Av grid; run times 1.8/1.8/2.5 min; Q headway; opening year 2032 assumed | 2.3% | 9.5 | +1,790 |
| `g_freq` | hypothetical service change | G peak headway set to 5 min | 12.1% | 1.5 | +4,129 |
| `pre_sas1` | reconstruction, benchmark R7 only | Q service at Lexington Av/63, 72, 86, 96 St (2 Av) removed; Q ends at 57 St–7 Av; pre-2017 Q service to Astoria not restored | 3.8% | −12.2 (lost) | −3,022 |

A uniform or tract-specific travel-time multiplier (`time_multiplier` in `demand.py`) is a **sensitivity**, not transit
modeling.

## 3. Household demand model
**Closure.** The model uses dwelling-equivalent housing services: all occupied dwellings clear against all households. The
price is a tract **housing-cost index** (log, 0 at baseline). It is not rents, and not what regulated tenants or owners pay.
Jobs, wages and workplaces are fixed.

**Groups (9).** Three household income bands (< $50k, $50–125k, ≥ $125k; ACS B19001) × {nonworking, onsite worker,
remote-capable worker}.
* Nonworking households come from ACS B08202 (27.3%).
* Remote-capable is an occupation proxy: the ACS C24010 share in management, business, science and arts (46.8%). It is not a
  measure of actual remote work.
* **Imputation (labeled):** within each tract, income, work status and occupation are treated as independent, because the joint
  distribution is not observed.
* Households per tract = 2026 DCP stock × (1 − ACS vacant share), with each household counted once. Total: 3.46 M.
* Outside pool, 1.40 M in total:
  * NYC-workplace in-commuter households, from LODES JT01 2023 jobs held by non-NYC residents, scaled to households;
  * an assumed pool for out-of-city workplaces (half the potential mass);
  * an assumed 10% pool for nonworkers.
* Workplace weights w[g,z] come from LODES earnings segments mapped to income bands (labeled imputation). Nonworkers use a
  zero-cost HOME zone.

**Utility.**
* `weekly_cost = office_days × wph × (2·VOT·minutes/60 + round-trip fare)`, where wph = 1.59 workers per working household
  (ACS) and VOT = 50% of the hourly wage (assumed).
* `V = A[i,g] − α·log_cost[i] − γ[g]·weekly_cost/weekly_income`, with probabilities normalized over all tracts plus the outside
  option for each workplace zone.
* The outside option carries its own assumed commute: 75 min and $8 one way to NYC jobs; 30 min and $0 to outside jobs. Office-day
  changes therefore also move the outside option. In an earlier version without this term, fewer office days pulled households
  *into* the city. That version was rejected before any results were used.

**Calibration (initialization, not identification).**
* A[i,g] reproduces the imputed households by tract and group (max relative error 7e-12).
* Vout[z,g] reproduces the LODES outside-resident share of each zone's jobs.
* γ by band (low 19.0, mid 23.7, high 18.3) matches the LODES mean commute of NYC-resident workers on the model's own matrix.
* α = 2.0 is **assumed** (range 1–4), not cited or estimated. Because the baseline is r = 0, the calibration is invariant to α,
  so α can be varied without refitting.
* Base office days: onsite 5 (assumed); remote-capable 3.0 (assumed). As a check, the ACS-implied value 5 × (1 − WFH share /
  remote-capable share) is 3.2 for 2020–24.

**Two closures.**
* `solve_static` is the long-run equilibrium: occupied stock is fixed at stock × (1 − v0), and every household can relocate.
* `step` is a one-year transition. Incumbents (1 − mobility) stay put; movers (annual mobility 9.8%, the ACS persons rate, plus
  households forced out by demolition) re-choose among tracts and the outside option. Short-run occupancy responds to price:
  occupied = stock × (1 − v0) × exp(η·log_cost), with η = 0.5 assumed (range 0–2, cap 99.5% of stock).
* **Why the vacancy response is needed.** With η = 0, a +1% stock change moves the mover-market price −21% (+0.1% → −2%),
  because ~10% of households must absorb all new units. With η = 0.5, +1% stock gives −1.8% and vacancy rises from 9.4% to
  10.3%. The static closure gives −1.9%.
* The lead's engine uses `solve_static` each year as its default ("static long-run closure, recomputed annually"); `step` is
  experimental.
* **Property of `step` (exact, not a bug).** When a shock is purely on the demand side and tract stocks do not change, the
  first-year mover price equals the new static price. The mover pool is a proportional sample of the potential population, and
  static tract totals are fixed by stock. Composition still adjusts gradually.

**Numerics and timing.**
* Clearing iterates in log cost: r += (log D − log S)/(α + supply slope). Tolerance 1e-10 (max relative residual); converges in
  50–120 iterations.
* A static solve takes 0.03–0.07 s and a step 0.01–0.1 s; ten steps take about 1 s. `DemandModel.load()` takes 0.3 s
  (npz/json only). Peak memory in a process that loads all four networks is 242 MB (up to 8 cost kernels cached, 14 MB each).
* Households are conserved across city + outside to 1e-9 in every test.

**Demand-side scenario responses (static, fixed 2026 stock; `outputs/phase2/demand/scenario_checks.json`).**
| Scenario | Stock-weighted mean Δ log cost | Range across tracts | Where |
|---|---|---|---|
| SAS Phase 2 | +0.04% | −0.02% … +5.8% | East Harlem tracts near the new stations |
| G every 5 min | +0.06% | −0.02% … +2.0% | Bed-Stuy/Williamsburg/Greenpoint along the G |
| Remote-capable office days 3 → 2 | −4.0% | −12.5% … +6.8% | rises in far Queens/Staten Island; falls in central tracts |
| Remote-capable office days 3 → 4 | +2.9% | −7.1% … +12.0% | rises in Manhattan |
| Sensitivity: Bronx travel times × 0.9 | +1.6% | −0.6% … +13.5% | Bronx |

With fixed stock, total NYC households are fixed, so the outside total does not change. Its composition does: under 3 → 2 days,
remote-capable households move out (+35k outside) and onsite households move in.

## 4. Benchmarks
### R7: Take the Q Train (Second Avenue Subway Phase 1, opened 2017-01-01)
This is an external comparison with **known** published results. It is not an untouched test, and the paper's numbers were
never used for calibration. Network pair: `pre_sas1` → `base`, with fixed stock. Treated areas are tract-level approximations:
T1 is the 2nd Ave corridor between 1st and 3rd Ave from 63rd to 96th St (12 tracts); T2 is within 0.3 mi crow-fly of the new
stations (18 tracts). Controls are the rest of the UES (24 tracts).
| Quantity (treated − control) | Model | Published (WP20AG1) |
|---|---|---|
| Commute time, residents | −0.64 min (T1), −0.63 (T2) | −193 s = −3.2 min (T1); −160 to −251 s other definitions; −14 min for subway users |
| Job-weighted travel time, network only | −0.95 min (T1), −0.71 (T2) | — |
| Jobs within 45 min | +8,006 (T1) | — |
| Housing-cost index (static) | +0.77% at α = 2; +1.55% at α = 1; +0.39% at α = 4 | asking rents +0.69% (post-2017) / +1.8% (post-2013, incl. anticipation) |
| Prices | not modeled | +10.2% (8.4–9.9% other definitions; 2–6% with building FE / repeat sales) |

**Manhattan gradient** (Δ log cost / Δ minutes by distance to the new stations):
| Distance | Δ log cost | Δ minutes |
|---|---|---|
| 0–0.3 mi | +2.1% | −1.9 |
| 0.3–0.6 mi | +1.1% | −1.1 |
| 0.6–1 mi | +0.2% | −0.1 |
| >1 mi | ≈0 | ≈0 |

**Reading.**
* The direction and spatial concentration match.
* The model's commute gain is about one-fifth of the measured one. Reasons: the model has no crowding relief on the 4/5/6 (the
  paper finds gains in the control area too), it uses zone-average destinations, and its peak-only frequency approximation
  treats walking to Lexington Ave as a close substitute.
* The cost-index effect is of the same order as the post-opening rent effect at α = 2. But α is assumed and the effect scales as
  ~1/α, so magnitude agreement is **not evidence** for the model.
* The price effect is capitalization (rents plus discount rates; the paper attributes about half to the price-rent ratio). It
  is not comparable to a cost index.
* The radial-distance benchmark listed in the registry was **not run**: any radial premium needs an assumed or fitted
  magnitude.

### R8: remote-work conditional replay, 2019 → 2023
This is a sensitivity exercise, not identification: the pandemic is not an isolated remote-work shock.
* **Starting state.** Demand vintage `r2019`: ACS 2015–19 moved to 2020 tracts, LODES 2019, mid-2019 stock, and the 2026
  network as a stand-in (limitation).
* **Supplied paths.**
  * Remote-capable office days 4.49 → 3.36. These come from ACS WFH shares of 4.3% → 15.0%, with all WFH attributed to the proxy
    group as full days.
  * DCP stock +105,538 units.
* **Held fixed:** jobs/workplaces (LODES 2019) and incomes.
* **Not modeled:** pandemic out-migration, immigration, rates, amenities, employment relocation, regulation, household formation.

| Variant | Spearman(pred Δ cost, obs Δ log median rent) | Pred slope per km from Midtown | Obs slope | Spearman Δ high-income share |
|---|---|---|---|---|
| office days + stock (static) | −0.057 (n = 2,186) | +0.26%/km | −1.15%/km | +0.011 |
| office days only | −0.046 | +0.29%/km | −1.15%/km | +0.018 |
| stock only | −0.070 | −0.03%/km | −1.15%/km | −0.069 |
| 4 annual steps | −0.056 | +0.09%/km | −1.15%/km | +0.008 |

**Result: failure.**
* The model's remote-work mechanism predicts a "donut": costs rise with distance from Midtown. Observed ACS median gross rent
  growth from 2015–19 to 2019–23 *falls* with distance, and the tract-level rank correlation is about zero or slightly negative.
* The model predicts +94k NYC households (stock-driven); the ACS shows +156k on the same tracts.
* **Caveats.** The ACS windows overlap in 2019 and are smoothed. Median gross rent includes regulated units and reflects the
  2022–23 rebound. Split 2010 tracts are approximated by land area. The observed outcome is not the model's cost index.
* The test does not support the remote-work channel as specified.

## 5. Limitations
* Peak-hour expected times only. There is no crowding, reliability, or within-hour schedule coordination; bus run times are
  scheduled, not observed.
* There is no commuter rail inside NYC (LIRR/Metro-North stations in Queens and the Bronx are not in the graph) and no NYC Ferry.
  Outside zones use assumed onward times.
* Groups use a within-tract independence imputation and an occupation proxy for remote capability. Office days are assumed for
  2026.
* α, VOT, the outside commute, the outside pools and η are assumptions. Only γ and the fixed effects are calibrated. No response
  elasticity is identified here.
* The housing-cost index is a dwelling-equivalent price, not market rent; no rental/owner segmentation.
