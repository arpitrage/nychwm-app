# Locked forecasts and their scoring protocol (written 2026-12-08, before either forecast was issued)

Two forecasts are issued by `python -m nychwm.forecast freeze <id>` and are never overwritten (`make forecast-freeze`).
A revised forecast gets a new id and keeps its predecessor. `python -m nychwm.forecast verify` re-hashes every file.

| | R9_2026 (confirmation, pre-registered in phase 1) | R10_2027 (new forecast) |
|---|---|---|
| Forecast origin / window | 2026-01-01; permits in calendar 2026 | 2027-01-01; permits in calendar 2027 |
| Issued | 2026-12-08, **after** the window started. This is a retrospectively assembled January-2026 information set, not a forecast issued in January. Labels for 2026 are not yet published (latest Housing DB, 26q2, ends 2026-06-30, and its 2026 rows are not used anywhere in fitting or features). | 2026-12, **before** the window starts: a genuine forecast (class F) |
| Information set | PLUTO 25v3 (2025-10-27); ACS 2019–23; Housing DB 25q2 (2025-09-22) for job history and active pipeline; apportionments before 2026-01-01 | PLUTO 26v3 (Oct 2026); ACS 2020–24; Housing DB 26q2.1 for history and pipeline |
| Fit | 2020+2021+2023 (pre-registered base); recalibration on 2024 | 2020, 2021, 2023, 2024, 2025 |
| Models | M0, M2, M2a; S4, S4a; C2/C3 recalibration of M2a+S4 | M0, M2, **M2a + S4 (primary)** |
| Labels when mature | Housing DB 27q2 or later | Housing DB 28q2 or later |

**Deviations recorded now.** Fitting labels come from Housing DB 26q2.1, as in contract v1.0; for R9 they include revisions published
after 2026-01-01 to windows that closed earlier. ACS median year built uses contract v1.1 coding in fitting and prediction.
R10 cannot see NB permits issued between 2026-07-01 and 2026-12-31: those lots stay in the risk set, so 2027 events on them would
be second projects and are expected to be rare.

**Scoring (when labels mature).** Labels follow contract v1.0 (first NB permit, Class A proposed ≥ 1, deduplicated, linked to the
origin-vintage lot; inactive/withdrawn permits retained).
* R9: the phase-1 pre-registered rules (`docs/assemblage_protocol.md`, `docs/recalibration_protocol.md`): M2a − M2 log-loss
  interval below 0; city and borough unit ratios within ±15%, and against each borough's chance band; Brooklyn closer to 1 than
  the uncalibrated model; S4a − S4 deviance interval below 0; C2 vs U on Brooklyn's ratio and log loss (upper end < +0.00005).
* R10: log loss vs M0 and M2 (paired CD-cluster bootstrap, 500 reps); city and borough units against the frozen 5–95% intervals
  in `summary.json`. Interval coverage is reported as is: the intervals combine Bernoulli lot events with a borough-year shock
  whose spread comes from three already-opened years (2023–2025), and they omit within-event project-size dispersion.
