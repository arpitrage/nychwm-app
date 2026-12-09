# WS1 decisions (project identity, pipeline, supply diagnosis)

Dated 2026-12-08. Each entry gives the decision, the reason, and what it rules out. The phase-1 decision log is not edited.

1. **Job number is the record key; projects are unions of jobs.** A BBL that changes between releases (mergers,
   condo lots) never creates a new job or project. Only two edges merge jobs: the same HPD project id, and NB jobs on
   the same BBL filed within 365 days. Ownership, adjacency, apportionment, foundation jobs and registrations are
   lineage evidence only. *Why:* none of these proves shared development rights, and merging on them would hide the
   assemblage process we want to measure. *Tested:* phased/multi-lot dedup and changed-BBL tests.
2. **Phase-1 labels are not changed.** The audit shows the NB DatePermit dates site work in BIS (often an FO/EQ permit)
   but dates the NB permit after a separate foundation job in DOB NOW. This is an era inconsistency. Any relabelling
   (e.g. a commencement-date label) is a protocol decision for phase 2, not a WS1 one. Archived results stand.
3. **Registrations are diagnosis only.** The 421-a LOI (public 2024-10-16) and 485-x registrations (public 2025-05-23,
   rows appended every six months) became public after the 2024 origin. They are never used as predictors for windows
   that start before their publication. Absence from the LOI list is not treated as ineligibility.
4. **Statute recorded as blocked.** nysenate.gov returned 403 to the scripted fetch. It was not retried with a disguised
   client. Program rules come from HPD's pages.
5. **Waterfall: sequential, two orders, overlaps published.** Categories overlap heavily, especially institutional with
   visible pipeline, so no single attribution is authoritative. The primary order puts linkage first because it is
   mechanical (the model scored the parent lot). The visible-first order is reported alongside. The conclusion drawn
   holds under both orders: already-visible pipeline dominates. "Institutional ≈ 0" is not read as evidence that subsidy
   or tax status is irrelevant.
6. **Life tables: period tables over a 5-year window with exact censoring and delayed entry; estimation from
   2010-01-01.** *Why:* the database keeps old jobs only if they were completed (left truncation by outcome). A 5-year
   window balances recency (DOB NOW era, post-2022 cohort) against exposure in the 100+ band.
7. **Completion = first CO.** This matches DCP's official series. Units completing after a job's first CO are not
   tracked; phased projects are tracked job by job.
8. **Filed-stage hazards kept, but flagged.** The filed lapse hazard is understated because abandoned applications that
   were never withdrawn remain "filed". Inherited deliveries are reported split by stage so the engine can discount the
   filed part.
9. **Interface timing.** `share_completed_by_year` is unconditional (shares of a new permitted cohort) with k = calendar
   years after the permit year. `inherited_deliveries_2026` covers 2026-H2 onward, and the engine's year 1 is 2027.
10. **R1: two new specifications only.** P1 replaces the event model with the filed-stage life table on lots with open
    filings and adds open filings on non-eligible lots. B is a simple pipeline benchmark. Sizes are the proposed units
    known at the origin (the latest release before the origin), falling back to 26q2.1 sizes (flagged). Hazards are
    estimated with data before the origin only. Class E: the 2024 and 2025 windows are opened.
11. **Aggregate uncertainty is not Bernoulli-only.** Intervals add a community-district lognormal shock (σ estimated by
    method of moments on 2023 out-of-sample CD errors, net of Bernoulli variance) and a city shock (σ = s.d. of the
    annual log change in NB permitted units, 2011–2021). The independent-site interval is reported next to it for
    comparison.
12. **R2 portfolios fixed before scoring** (`config/phase2_projects.yaml`): CAP, ASM and PIPE rules with no fitted
    parameters. All sites in a portfolio are scored, including those that never develop.
13. **Column renamed:** `zap_approved_5y_before_permit` became `zap_approved_6y_before_permit`, because the coded window
    is 6 years. The audit was re-run after the rename.
14. **R1 outcome recorded as found, not tuned.** P1 over-predicts aggregate units 1.4–1.7×. Its 2024 conditional-size
    deviance is infinite (zero predicted size where e12 = 0). Neither was fixed after seeing the 2024 and 2025 results,
    because a further revision would be a third specification on opened windows. The CD shock σ came out as 0 and the
    city σ as 0.60; both are reported as estimated.
