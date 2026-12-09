# Data availability report

Retrieval date: 2026-12-07, except the rezoning event-study files (2026-12-08). Every file below was actually downloaded, hashed (sha256) and cached under
`data/raw/<source_id>/`; per-file URL, HTTP status, bytes, hash and Last-Modified are in `data_manifest.csv`
(83 rows, all `ok`; 10 added for the 2024 holdout: PLUTO 23v3 and the ACS 2018–22 tables; 20 added on 2026-12-08 for the rezoning event study) and `data/acquisition_log.jsonl`. Raw downloads total 3.9 GB and processed data 1.4 GB. Neither is
bundled with the outputs: `make data` rebuilds both from the URLs.

## What was used, for what, and how its date was established

| Source | Releases retrieved | Role | Publication evidence (before which origin) |
|---|---|---|---|
| PLUTO (DCP BYTES) | 19v2, 20v8, 22v3, 24v4 | lot/zoning features at origins 2020, 2021, 2023, 2025 | readme "November 2019", readme "December 2020", HTTP Last-Modified 2022-11-21, 2024-12-23. All before their Jan-1 origins. |
| PLUTO | 26v3 (Oct 2026 data) | scenario initial state only | current release |
| Housing Database, project level, inactive included | 26q2.1 | outcome labels (first NB permits) | Last-Modified 2026-09-30; data cover jobs through 2026-06-30, so the 2025 window had matured six months earlier |
| Housing Database full release | 20q2, 20q4, 22q2, 24q2, 26q2 | as-of pipeline features (20q2/22q2/24q2), label-revision audit (20q4/22q2/24q2), official tract aggregates for reconciliation (26q2) | Last-Modified 2020-12-13, 2021-04-01, 2022-12-01, 2024-12-24, 2026-11-04 |
| ACS 5-year summary files (Census FTP) | 2014–18, 2015–19 (2010 tracts); 2017–21, 2019–23, 2020–24 (2020 tracts) | neighborhood features; rents, renter shares and occupancy for the simulator | official release dates 2019-12-19, 2020-12-10, 2022-12-08, 2024-12-12, 2025-12-11 (`census.py`) |
| Zoning Resolution full-text PDFs | 2019-12-23, 2020-12-21, 2021-11-29, 2024-10-02, 2025-03-21, 2026-09-21 | AI rule extraction (institutions) | document date is in the file name and the archive listing. The HTTP Last-Modified on the 2019–2021 files is 2024-03-10, a server re-upload, so it is not used as evidence |
| TIGER cartographic boundaries | cb_2024_36_tract_500k | 2020-tract geometry for maps | Census 2024 release |
| **Rezoning event study (2026-12-08)** | | | |
| Mandatory Inclusionary Housing areas (NYC Open Data m79g-k9r4) | rows updated 2026-11-05; 291 areas adopted 2016-04-20 to 2026-09-24 | rezoning treatment: areas and adoption dates | adoption date per area; used only for timing, not as a feature |
| Zoning Application Portal projects (hgx4-8ukb) | rows updated 2026-11-05 | applicant type (DCP / other public / private) per MIH project | joined on project id; 2% of MIH areas unmatched |
| PLUTO archive (DCP BYTES) | 14v2, 15v1, 16v1, 16v2, 17v1, 18v1, 18v2.1, 21v3 | zoning before and after each rezoning; lot state at each stack origin | dates from the bundled readme or data dictionary: December 2014, June 2015, March 2016, October 2016, December 2017, June 2018, March 2019, September 2021. The archive's HTTP Last-Modified (October 2023) is a re-upload and is not used. 15v1 and 17v1 store empty fields as blanks, now read as missing |
| ACS 5-year summary files | 2009–13, 2010–14, 2011–15, 2012–16, 2013–17 (2010 tracts) | tract features for the pre-period risk score | HTTP Last-Modified 2014-11-21, 2015-11-19, 2016-12-02, 2017-11-22, 2018-11-16, each before the January 1 origin where it is used |

## Restrictions and failures (recorded, not worked around silently)

* **Census API: blocked.** Keyless requests to `api.census.gov` redirect to `missing_key.html`, and no key was configured.
  The same published estimates came from the official summary files instead. Missing input: a Census API key, which is optional.
* **ZR archive 2022 to May 2024: restricted.** The DCP archive listing returns the same first and last 10 entries
  for every `page=` value. Snapshots between 2021-11-29 and 2024-06 could not be reached, and no snapshot exists between
  2024-10-02 and 2025-03-21. Consequence: origin 2023 uses the 2021-11-29 text. The FAR sections were unchanged
  across 2019, 2020 and 2021 (`outputs/zoning/reuse_check.csv`), so the 2019-12-23 extraction is reused for 2020, 2021 and 2023.
* **City of Yes for Housing Opportunity** (adopted 2024-12-05) is in neither PLUTO 24v4 nor the 2024-10-02 text.
  The 2025 test therefore runs under pre-City of Yes rules. Post-City of Yes text is used only as a labeled sensitivity.
* **Historical label vintages: restricted.** The labels are a *reconstructed historical benchmark* from 26q2.1, not
  the outcomes as recorded at the time. The revision audit (`outputs/audits/label_revision.csv`) compares the same windows
  in earlier releases. Event counts barely move (959 vs 960 in 2020; 1,013 vs 1,022 in 2021; 897 vs 894 in 2023).
  Units move by up to 6% (20,590 vs 21,849 in 2020), and 119–267 jobs per window change BBL between releases.
* **Housing Database ↔ DCP official totals:** project-level net completions reproduce DCP's published tract
  totals exactly for 2010–2025 (`reconciliation_official_tract_totals.csv`, e.g. 43,654 in 2025).
* **Coverage of parcel linking:** in the panel, 91–98% of event units link to an origin-vintage lot by exact BBL or the later-vintage
  APPBBL, and 2–6% by same-block nearest centroid. Unmatched units are 1.9% (306) in 2023 and 0% in the other origins
  (`outputs/audits/linking_summary_full.csv`).
* **Not used:** DOB NOW / BIS permit feeds, ZoLa or special-district maps, MapPLUTO geometry, sales or rent listings,
  NYCHA, 421-a/485-x and other affordable-program data. None was needed for v1, and none was attempted.

## Is coverage adequate for this MVP?

For the **permit-event forecast**, yes. All four origins have point-in-time parcel and neighborhood state, the labels
have matured and reconcile with DCP's official totals, and linking loses under 2% of units. For **unit quantities** it is
weaker: revisions move window totals by up to 6%, and the 50+ unit projects that dominate totals are rare (91 in the
test window). For **institutions**, coverage is partial. Only base residential FAR and commercial-to-residential
equivalences were extracted; special districts, inclusionary designations, height limits and parking are not covered.
For **rents**, coverage is weak: ACS medians describe the existing stock, including regulated units, not asking rents.
