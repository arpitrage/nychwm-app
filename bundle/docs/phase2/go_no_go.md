# Go / no-go, phase 2 (2026-12-08)

This page supersedes the phase-1 page (`docs/go_no_go.md`) where they differ. Each decision cites its evidence class:
A is a sealed single opening, E is exploratory, U is reserved, F is a frozen forecast.

| Component | Decision | Evidence | What would change it |
|---|---|---|---|
| **Permit-event ranking (M2a)** | **GO** | A: 2025 and 2024 sealed windows. E: M2a gain repeats on both. Unchanged under ACS contract v1.1 | R10 (2027, F) log loss vs M0/M1 interval including 0, or top-decile capture < 80% |
| **Unit totals from the parcel model alone** | **NO-GO** | A: 0.54 (2025) and 0.82 (2024); Brooklyn 0.53–0.56. E: 0.66 for both models under v1.1 | — (structural: the miss is the filed pipeline) |
| **Pipeline-informed quantity model (P1)** | **NO-GO for adoption; GO as diagnostic** | E: AP ×4 (0.056 → 0.248) but totals 1.72 / 1.43; sizes from after the origin for 64% of 2024 open filings | Rebuild with dated pipeline snapshots and score on 2027 (R10 window, scored as E unless frozen first) |
| **Pipeline delivery layer (life table)** | **GO** in the engine, labeled backtested | E (R3): beats phase-1 at 1–2 years; persistence wins at 1 year; filed-stage deliveries are an upper bound | Score inherited deliveries vs 2027 completions |
| **City of Yes exposure** | **GO** as frozen measurement | Rule computation on 85.1% supported lots; hash frozen before outcomes | R6 (U): 2027–2029 permits, primary contrast fixed in `coy_exposure.md` |
| **Rezoning-based σ_FAR** | **DOWNGRADE to "weakly calibrated"** | E: two plans of opposite sign decide it; plan-level p = 0.75 | R6 dose-response on City of Yes |
| **Document-derived project alternatives** | **NO-GO for prediction; GO for case documentation** | E (R4): no reliable gain over structured data plus pipeline; 37 cases; no expert review | Expert review of the queue and a larger case set |
| **Transit graph** | **GO** | Real GTFS; R7 direction and gradient match | — |
| **Household location model: transit channel** | **GO as a sandbox** | R7 (E) direction match; α assumed | Estimate α from rent capitalization data |
| **Household location model: remote-work channel** | **NO-GO for quantitative claims** | R8 (E) fails: wrong spatial sign, ρ = −0.06 | A replay that matches the 2019→2023 gradient, with jobs and amenities updated |
| **Integrated engine** | **GO as a scenario tool; NO-GO for point estimates** | All checks pass. Signs and rankings robust; magnitudes span +0.4k to +59k for +25% capacity | Identify far_use_share and σ_FAR (R6), estimate the cost channel, add regional demand growth |
| **R10 2027 forecast** | **Issued (F)** | Frozen 2026-12-08T21:31:02Z; hashes verified | Score per `forecast_protocol.md` when HDB 28q2 is released |
| **Public app** | **GO to deploy once a destination is authorized** | Local production test passed (health, all tabs, share-link round trip); bundle hashed and scanned | Owner picks a host (`deploy/README.md`) |
| **Paper** | **Working draft** | `paper/paper.md`; claims bounded by `evidence_to_claim.md` | External review; R10 and R6 results |

**Top three next actions.**
1. Archive dated monthly pipeline snapshots from now on. This is cheap, and it removes the leak of later information into every
   future pipeline evaluation.
2. Score R10 when its labels mature, and pre-specify the R6 City of Yes dose-response analysis code now, before 2027 permits
   arrive.
3. Replace the assumed demand-side parameters with estimates:
   * α from rent capitalization;
   * a regional household-growth path;
   * a remote-work channel that passes R8.

   Until then, remote-work outputs stay illustrative.
