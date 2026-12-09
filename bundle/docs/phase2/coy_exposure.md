# City of Yes for Housing Opportunity: lot-level exposure and the R6 protocol

Workstream 2, phase 2. Code: `src/nychwm/coy.py` (`build`, `retro`). Outputs: `outputs/phase2/coy/`.
Registry entry: R6 (`docs/phase2/evaluation_registry.md`).

## What City of Yes changed

City of Yes was adopted on 2024-12-05. It did not raise FAR uniformly, and exposure cannot be read off the change between
successive PLUTO `residfar` fields. The rules below are the ones exposure is built from. Each is cited to the cached Zoning
Resolution text: `zr_2024_10_02` before the reform and `zr_2025_03_21` after it, with PDF page markers in
`outputs/phase2/coy/zr_text/`. Every rule is also listed in `outputs/phase2/coy/rule_table.csv` and
`outputs/phase2/institutions/rule_records.csv`.

| Channel | Pre-reform rule | Post-reform rule | How it is measured |
|---|---|---|---|
| Unrestricted residential FAR | 23-141/142 (R1–R5, attic allowance) and 23-153 (Quality Housing, R6–R10) | 23-21 and 23-22, standard column | District table at narrow-street values. MIH areas use the mandatory maximum on both sides. |
| Affordability-linked FAR | MIH (23-154(d)) in mapped MIH areas. VIH only in Appendix F areas (unmapped), except R10 at 12.0 | UAP outside MIH areas (27-111 definition). MIH keeps the mandatory maximum | `cap_post_uap_sqft`. Affordable share = (aff − std)/aff, because UAP floor area may exceed the standard only by the affordable floor area. Left missing in MIH areas, where it depends on the option. |
| Qualifying residential sites (R1–R5) | none | 12-10 (a)(1) ≥5,000 sf in the GTZ with wide-street or short-dimension frontage, not R1/R2; (a)(2) GTZ plus a community-facility building; (a)(3) outside the GTZ, ≥5,000 sf plus a community-facility building | Corner lots (PLUTO lottype 3) stand in for short-dimension frontage. A non-corner lot that is ≥5,000 sf and in the GTZ is `unknown_wide_street`. Above 50,000 sf of permitted floor area, the floor area beyond FAR/1.2 goes to the affordable channel (closing paragraph of 12-10). |
| Town centers (12-10 (b)) | none | C1/C2/C4 frontage-continuity test | `town_center_candidate` only. `town_center_eligible` is missing because frontage continuity is not measured. |
| Parking | Appendix I transit zone | Manhattan Core/LIC; Inner TZ = none required; Outer TZ = reduced; Special 25-241; beyond the GTZ | Official layers: NYC Open Data 6ztr-wgff, vhqf-adkz and dpnc-b2hd. They agree with PLUTO 26v3 `trnstzone` on 99.99% of 854,051 lots. Numeric ratios by district are not computed. |
| ADUs | none | One ADU of ≤800 sf per one- or two-family residence. Backyard ADUs restricted in historic districts and, beyond the GTZ, in R1-2A/R2A/R3A | Building class A*/B*. Flood-zone limits are not measured. |
| Conversions | 15-01: MN CDs 1–6, BK CDs 1, 2, 6, 8, QN CDs 1, 2; buildings before 1961-12-15 (MN CD1 south of Murray St, before 1977) | Buildings existing on 1990-12-31, citywide where residences are allowed | yearbuilt and commercial floor area. The Murray Street line is approximated by CD 1. |
| Vesting | permits/filings before 2024-12-05 still open at adoption | — | `vest_permit` and `vest_filed` from the HDB 26Q2 project file. |

## Coverage (`coverage.json`)

* **Supported lots:** 858,641 lots in PLUTO 24v4 (released 2024-12-23, the physical state frozen at adoption). Of these,
  **730,714 (85.1%) are supported**, covering 61.6% of lot area. Residences are permitted on 707,348 of them.
* **Unsupported lots** (`unsupported_cases.csv`), by reason:

  | Reason | Lots |
  |---|---|
  | Special purpose district | 105,668 |
  | Split zoning lot | 15,453 |
  | Non-zoning code | 2,813 |
  | Pre-reform rule not tabulated | 2,461 |
  | No location | 1,221 |
  | Lot area missing | 256 |
  | MIH maximum not tabulated | 52 |
  | Paired M/R district | 3 |

* **Unsupported lots are never imputed.** All capacity fields are missing, and each lot carries a `coverage_note`. A test
  enforces this.
* **Known label quirk.** Unsupported lots get `qrs_status = "not_low_density"` whatever their district. Consumers must
  filter on `supported` first. This was not changed after the freeze.

## Exposure by channel (supported lots, PLUTO 24v4 state)

| Channel | Lots | Size |
|---|---|---|
| Unrestricted capacity gain | 441,004 (loss on 753) | +391.4M sf ≈ 391k units at 1,000 sf/unit |
| UAP/MIH capacity gain | 608,664 | +1.46B sf; mean affordable share 0.294 |
| Qualifying residential site | 7,368 eligible; 13,391 unknown (wide street); 24,852 town-center candidates | |
| Parking | reduced 347,843; remain (beyond GTZ) 335,627; eliminated 108,168; Special 25-241 33,625; none before or after 30,917 | |
| ADU | 487,060 eligible; 75,975 unknown; 84,373 backyard-restricted | |
| Conversion | 80,803 eligible, of which 60,771 newly eligible | |
| Vesting | 15,454 lots with permits and 17,707 with filings open at adoption | |
| MIH confound | 5,937 lots in MIH areas before CoY; 3,412 in MIH areas adopted after CoY | |

Added floor area by borough (unrestricted / UAP-or-MIH):

| Borough | Unrestricted | UAP-or-MIH |
|---|---|---|
| Manhattan | 0.49M sf | 172.6M sf |
| Bronx | 38.8M sf | 343.9M sf |
| Brooklyn | 78.5M sf | 472.0M sf |
| Queens | 211.5M sf | 396.8M sf |
| Staten Island | 61.8M sf | 74.6M sf |

Most of the citywide gain sits in the affordability-linked channel. The unrestricted gain is concentrated in low-density
Queens and Staten Island.

## Interface for the engine

`outputs/phase2/coy/coy_exposure_lots.parquet` has one row per BBL with:
* bbl, geoid20, boro and zonedist1;
* `supported` and the capacity fields `cap_pre_sqft`, `cap_post_unrestricted_sqft` and `cap_post_uap_sqft`;
* `uap_affordable_share` and `parking_change`;
* the eligibility flags `adu_eligible`, `tod_eligible`, `town_center_eligible` and `conversion_eligible`;
* `coverage_note`, plus the extra columns documented in `coy.py`.

Capacities are residential floor area net of existing building area, floored at 0.

## Freeze

`exposure_freeze.json` records the frozen exposure file and the rule table:
* sha256 of the exposure file: `6334b520…fb3e`;
* sha256 of the rule table: `adfacda6…f8c4a`;
* the build finished at 16:07:18 on 2026-12-08, before any permit outcome was read (16:07:29, by `retro`). A test checks
  both the order and the hash.

## R6 protocol

* **Retrospective (class E).** Permits from 2025-01-01 to 2026-06-30 are already observed. Writing this protocol now does not
  make them prospective. Any comparison on them is descriptive.
* **Reserved (class U).** NB permits issued from 2027-01-01 to 2029-12-31, scored against the frozen exposure above:
  * **Primary contrast:** unrestricted-capacity-gain lots vs supported lots with no gain, within borough × pre-reform zoning
    family. The outcome is the permit hazard and units per 1,000 sf of lot area.
  * **Secondary contrasts:** QRS eligible, Inner vs Outer TZ parking, newly eligible conversions, UAP-gain-only lots.
  * Lots with vesting permits or filings are excluded from the primary contrast and reported separately.
* **Confounds that must be stated with any result:**
  1. **The 421-a lapse.** 421-a expired for projects commencing after 2022-06-15, which depressed the 2023–2024 pre-window.
  2. **The 485-x start.** 485-x was adopted 2024-04-20, and its size thresholds bunch projects just under 100 units
     (`docs/phase2/institutional_pilot.md`).
  3. **Anticipation.** The text was certified and public through 2024, so owners could time filings around adoption.
  4. **Concurrent MIH rezonings.** 3,412 lots are in MIH areas adopted after CoY.
  5. **Interest rates and construction costs.**
  6. **Assemblage.** Outcomes are linked to the origin BBL, so merged-lot projects are undercounted on their component lots.
* **Not identified.** No size threshold, including the 5,000 sf QRS minimum, is treated as an exogenous regression
  discontinuity. Lot size is chosen through assemblage and subdivision.

## Retrospective descriptive look (class E, not causal; `retro_units_rate_ratio.csv`)

Units permitted per million sf of lot area per year. Post = 2024-12-05 to 2026-06-30; pre = 2023-07-01 to 2024-12-04.

| Group | Pre | Post | Post/pre |
|---|---|---|---|
| All supported | 2.55 | 3.86 | 1.51 |
| Unrestricted gain | 1.00 | 1.42 | 1.42 |
| No unrestricted gain | 5.24 | 8.09 | 1.54 |
| UAP/MIH gain only | 6.46 | 10.62 | 1.64 |
| QRS eligible | 0.107 | 1.73 | 16.1 (3 → 18 events) |
| QRS unknown (wide street) | 0.46 | 1.36 | 2.94 |
| Inner TZ (parking eliminated) | 4.01 | 5.15 | 1.28 |
| Outer TZ (parking reduced) | 4.11 | 6.84 | 1.67 |
| Beyond GTZ | 0.91 | 0.76 | 0.83 |
| Conversion newly eligible | 1.19 | 4.39 | 3.67 |
| MIH area (pre-reform) | 113 | 212 | 1.88 |

How to read this:
* **Citywide recovery.** Activity rose about 1.5× everywhere, consistent with recovery from the 421-a gap and the 485-x
  start.
* **No differential gain.** Lots with an unrestricted capacity gain did not rise faster than lots without one (1.42 vs 1.54).
* **Small counts.** The large ratios for QRS sites and newly eligible conversions rest on small counts: 18 QRS events
  post-reform.
* **None of this is an effect estimate.** The 2027–2029 window is the test.

## Limitations

* **Unmeasured geography.** Wide-street frontage, flood maps, Appendix F IH designated areas, frontage continuity, and the
  QRS Outer-TZ distance-to-station refinement are not measured. Where one of these matters, the narrow-street value or a
  missing value is used.
* **Special districts.** These hold 105,668 lots, including Downtown Brooklyn, Long Island City, the MX districts and
  Hudson Yards. They are unsupported: their own rules override the base tables and were not extracted.
* **Statute not retrieved.** The 485-x statute itself (RPTL §485-x, nysenate.gov) returned HTTP 403 to automated access and
  was not retried by other means. The rules here come from HPD's program page.
