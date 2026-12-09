# WS3 decisions (transport + demand), 2026-12-08

| # | Decision | Reason |
|---|---|---|
| 1 | GTFS URLs taken from mta.info/developers, read in a browser because the page returns 403 to plain HTTP clients. Subway regular GTFS plus all 6 MTA bus feeds; the supplemented feed was not used. | Regular weekday service is the right baseline; supplements carry short-term changes. |
| 2 | Service date Wednesday 2026-12-02, AM peak 07:00–09:00; frequency-based graph with wait = min(headway/2, 15 min). | Lies inside every feed's calendar; frequency-based routing is the stated acceptable approximation. |
| 3 | LODES8 JT01 (primary jobs) 2023 for the base year rather than 2024 (released 2026-10). | One job per worker suits a household model. 2023 sits closest to the ACS 2020–24 window; 2024 was released weeks ago. |
| 4 | Tract points = LODES block internal points weighted by resident jobs (origins) and by workplace jobs (destinations). | No population-weighted centroid file was fetched; worker weights are the relevant mass for commuting. Labeled. |
| 5 | Workplace zones: 24 job-weighted clusters for Manhattan CD 101–108 and community districts elsewhere, giving 78 NYC zones, plus 7 outside zones with assumed onward times. | Matches the "coarse destinations, finer CBD" design and keeps solves fast (I × Z = 2,231 × 86). |
| 6 | Fare is a flat $3 (verified on mta.info 2026-12-08); express-bus premium and the OMNY cap are ignored. | Path-specific fares are not tracked in shortest-path search. |
| 7 | SI Ferry added as a manual link with assumed 25 min / 15-min headway. | It is not in MTA GTFS, and the DOT feed URL tried returned 403; without it St George → FiDi would be badly wrong. |
| 8 | Graph-change scenario = SAS Phase 2, with interpolated station coordinates, assumed run times and an assumed 2032 opening; IBX not built. | SAS2 endpoints and connections are well defined. IBX station coordinates could not be verified in the time available. |
| 9 | Service scenario = G at 5-min peak headway (hypothetical). | A named line with a frequency change, as the spec asks. |
| 10 | `pre_sas1` = current GTFS minus Q service at B08/Q03/Q04/Q05. | Reconstruction for R7 only; historical GTFS not used. Labeled. |
| 11 | Dwelling-equivalent closure with a housing-cost index. | Rental and owner segments cannot be measured consistently with regulated units; the spec's default. |
| 12 | Groups imputed by within-tract independence; remote capability proxied by the ACS MBSA occupation share. | The joint distribution is not observed in the tract tables; PUMS was not fetched. Labeled. |
| 13 | Outside option gets an assumed commute cost (75 min / $8 to NYC jobs). | Without it, fewer office days pulled households into the city, because only city residents' commute costs fell. That contradicts the mechanism being modeled. Changed before any benchmark was run. |
| 14 | γ calibrated by band to the LODES mean commute on the model's own matrix; α = 2.0 assumed; VOT = 50% of wage assumed. | Calibration is initialization only. No external elasticity was verified in-session, so none is labeled cited. |
| 15 | Short-run vacancy response in `step` (η = 0.5 assumed). | The lead reported a −19% price for +1% stock under fixed occupancy, which made the dynamic path unusable. Households are still conserved. `solve_static` is unchanged and is the engine default. |
| 16 | R7 uses the Lincoln Institute version (WP20AG1) because the NBER PDF returned 504. Published quantities are recorded, never used for calibration; α is varied 1–4 to show magnitude dependence. | Evidence-class discipline: known results, external comparison. |
| 17 | R8 office days are ACS-implied: 5 × (1 − WFH share / remote-capable share). | A supplied path from data rather than a fit; the approximation is labeled. |
| 18 | The registry's radial-distance benchmark for R7 was not run. | It would need an assumed or fitted premium; reporting it would add nothing honest. |
