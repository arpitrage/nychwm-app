# Research memo: NYC Housing World Model, phase 2 (2026-12-08)

**Bottom line.** The release has four parts:
* a permit model with a sealed-test record;
* a project and pipeline layer;
* lot-level City of Yes exposure;
* a household location model on the real MTA transit graph.

All four now run inside one annual engine with exact accounting, a 2027 forecast frozen before its window opens, and
a public scenario explorer that is tested locally and not yet deployed. What the data support: **where** building
happens, and **why** the model misses **how much** (the filed pipeline). What they do not support: **how strongly**
supply responds to capacity or cost. Scenario magnitudes therefore span two orders of magnitude, and only signs and
rankings should be read from them.

## Five findings

1. **The quantity miss comes from the pipeline, not from missing lot features.** In 2024–2025, 71–85% of permitted
   units were already filed at the origin. Brooklyn's 2024 shortfall was 15 large jobs, 13 of them filed before the
   origin and 13 HPD-financed. Adding pipeline status lifts average precision about 4× but over-shoots totals, partly
   because it uses sizes from after the origin. Class E.
2. **The ACS coding fix changes levels, not ranking.** Under contract v1.1, M2 and M2a give the same 2025 city ratio
   (0.66). The earlier "assemblage raises the level" reading was an artifact. Class E.
3. **The rezoning estimate behind σ_FAR is not informative.** The pooled 0.99 [0.45, 2.69] averages East New York
   (2.11) and East Harlem (0.14). Plan-level inference cannot reject anything. Per land area, upzoned neighborhoods
   added units through project size (+258 units per 100 acres per year). Class E.
4. **City of Yes is mainly an affordability-linked reform by capacity.** On 85.1% of lots that are supported, it added
   1.46B sf through UAP/MIH and 391M sf unrestricted. The latter is concentrated in Queens and Staten Island. The exposure
   is frozen; the causal test is reserved for 2027–2029. So far, exposed lots show no differential rise: 1.42× vs 1.54×
   for unexposed (E, descriptive). Separately, 485-x's 100-unit threshold produced sharp bunching: 90 filings at exactly
   99 units.
5. **The demand side passes one benchmark and fails another.** On Take the Q Train, the direction and gradient match.
   On the remote-work replay it fails: the model predicts a donut and the data show the opposite gradient. Remote-work
   scenarios are mechanism illustrations only.

## What the engine says (signs and rankings only)

Over 2027–2036:
* a −10% construction cost and the City of Yes UAP envelope each add about 10–11k permitted units under default
  assumptions;
* +25% capacity on supported lots adds about 7k;
* Second Ave Phase 2 adds only tens of units through supply;
* one fewer office day lowers central costs and permits;
* the remote × upzoning interaction is −14% of the sum of the two standalone effects.

Across the assumption grid, the capacity scenario ranges from +0.4k to +59k units.

## What would change these conclusions

* The **2027 forecast** (R10) and the **City of Yes R6** evaluation (2027–2029 permits) are the first untouched tests.
* A **dated pipeline archive** of monthly snapshots would remove the size information leaking from later releases in
  the pipeline evaluation.
* A **regional demand-growth path** and a **rent-regulation split** are the largest missing pieces on the demand side.

## Decision

See `docs/phase2/go_no_go.md`.
