"""Institutional project-alternatives pilot (phase 2, section 7; registry R4).

Question: does document-derived information about a site's feasible project alternatives add useful information beyond
structured parcel data and pipeline records?

    python -m nychwm.institutions rules      # shared rule records (one per rule/document/vintage), verbatim excerpts
    python -m nychwm.institutions cases      # ~40 cases, dated alternatives, review queue, reliability metrics
    python -m nychwm.institutions bunching   # 485-x / MIH size-threshold diagnostic (hypothesis test, not a design)
    python -m nychwm.institutions compare    # 3-way common-sample predictive comparison (class E)

Method of extraction: in-session Claude (Claude Code fork, model claude-opus-5-5); no paid API. Every excerpt is located by
regex in the cached source text and copied verbatim (whitespace collapsed). No human or legal expert has reviewed any
record; the review queue is the hand-off. Missing legal or ownership information stays missing.
"""
from __future__ import annotations

import html
import json
import re
import sys
import time

import geopandas as gpd
import numpy as np
import pandas as pd
from pyproj import Transformer

from .coy import (POST_AFF, POST_QRS, POST_STD, PRE_MIH, PRE_STD, equivalents)
from .paths import OUTPUTS, PROCESSED, RAW

OUT = OUTPUTS / "phase2" / "institutions"
OUT.mkdir(parents=True, exist_ok=True)
ZRT = OUTPUTS / "phase2" / "coy" / "zr_text"
METHOD = ("in-session Claude extraction (Claude Code fork; model claude-opus-5-5 as reported by the session); no paid API; "
          "excerpt located by regex in the cached document and copied verbatim, whitespace collapsed")
GSF_PER_UNIT = 1000.0   # same convention as the simulator (assumed)
ZR_URL = {"zr_2024_10_02": "https://zoningresolution.planning.nyc.gov/sites/default/files/2024-10/All%20Articles_ZR_2Oct2024-compressed.pdf",
          "zr_2025_03_21": "https://zoningresolution.planning.nyc.gov/sites/default/files/2025-03/All%20Articles%20ZR_21Mar2025_compressed.pdf"}
HPD_485X_URL = "https://www.nyc.gov/site/hpd/services-and-information/tax-incentives-485-x.page"
HPD_IH_URL = "https://www.nyc.gov/site/hpd/services-and-information/inclusionary-housing.page"
COY = pd.Timestamp("2024-12-05")

# ------------------------------------------------------------------------------------------------------- documents
_cache: dict = {}


def _doc(name: str) -> str:
    if name in _cache:
        return _cache[name]
    if name.startswith("zr_"):
        t = (ZRT / f"{name}.txt").read_text()
    else:
        p = next(x for x in (RAW / name).iterdir() if not x.name.startswith("."))
        t = p.read_text(errors="ignore")
        t = re.sub(r"(?s)<script.*?</script>|<style.*?</style>", " ", t)
        t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    _cache[name] = re.sub(r"\s+", " ", t)
    return _cache[name]


def excerpt(name: str, pattern: str, n: int = 300) -> tuple[str | None, str | None]:
    t = _doc(name)
    m = re.search(pattern, t)
    if not m:
        return None, None
    pages = re.findall(r"\[\[PAGE (\d+)\]\]", t[: m.start()])
    return t[m.start(): m.start() + n].strip(), (f"PDF p.{pages[-1]}" if pages else "web page")


RULES = [
    # id, document, applicable_from, applicable_to, section, regex, structured value, units, conditions, confidence, unresolved
    ("ZR_PRE_23153_QH_FAR", "zr_2024_10_02", "2017-09-07", "2024-12-04", "ZR 23-153",
     r"MAXIMUM LOT COVERAGE AND FLOOR AREA RATIO FOR QUALITY HOUSING BUILDINGS", "see coy.PRE_STD (R6-R10)", "FAR",
     "interior/through lots; narrow-street values used; wide-street footnote values not applied", "high",
     "wide-street location not measured"),
    ("ZR_PRE_23141_LOWDENSITY", "zr_2024_10_02", "2016-03-22", "2024-12-04", "ZR 23-141/23-142",
     r"23-142 - ", "see coy.PRE_STD (R1-R5, incl. 20% attic allowance)", "FAR",
     "attic allowance as-of-right under sloping roofs", "medium", "attic allowance applied as an upper bound"),
    ("ZR_PRE_23154B_IH", "zr_2024_10_02", "2016-03-22", "2024-12-04", "ZR 23-154(b)",
     r"\(b\) #Inclusionary Housing designated areas#", "base/max FAR table (R6B 2.0/2.2 ... R10 9.0/12.0)", "FAR",
     "1.25 sq ft bonus per sq ft of low-income floor area; Appendix F areas only", "high",
     "Appendix F designated-area geography not mapped"),
    ("ZR_PRE_23154D_MIH_FAR", "zr_2024_10_02", "2016-03-22", "2024-12-04", "ZR 23-154(d)(2)",
     r"\(2\) Maximum #floor area ratio# and maximum #lot coverage#", "see coy.PRE_MIH", "FAR",
     "applies in mapped MIH areas", "high", "R7-2 in Brooklyn CD5 before 2016-04-20 uses 23-154(b)"),
    ("ZR_PRE_MIH_OPTIONS", "zr_2024_10_02", "2016-03-22", "2024-12-04", "ZR 23-154(d)(3)",
     r"For #MIH developments# utilizing Option 1", "Option 1 25% @60% AMI; Option 2 30% @80%; Deep 20% @40%; Workforce 30% @115%",
     "share of residential floor area", "option set per MIH area (Appendix F)", "high", "none"),
    ("ZR_PRE_1501_CONVERSION", "zr_2024_10_02", "2011-02-02", "2024-12-04", "ZR 15-01",
     r"In Manhattan Community Districts 1, 2, 3, 4, 5 and 6, Brooklyn Community Districts 1, 2, 6 and 8",
     "buildings erected before 1961-12-15 in listed CDs (pre-1977 south of Murray St)", "date",
     "Article I Ch.5 relaxed bulk rules for conversions", "high", "south-of-Murray-St boundary approximated by MN CD1"),
    ("ZR_POST_2321_LOWDENSITY", "zr_2025_03_21", "2024-12-05", None, "ZR 23-21",
     r"23-21 - Floor Area Regulations for R1 Through R5", "see coy.POST_STD / POST_QRS", "FAR",
     "standard vs qualifying residential sites", "medium", "merged table cells read as one value (phase-1 notes)"),
    ("ZR_POST_2322_HIGHDENSITY", "zr_2025_03_21", "2024-12-05", None, "ZR 23-22",
     r"23-22 - Floor Area Regulations for R6 Through R12", "see coy.POST_STD / POST_AFF", "FAR",
     "standard vs qualifying affordable/senior housing", "high", "R8 8.64 wide-street UAP value not applied"),
    ("ZR_POST_QRS_DEF", "zr_2025_03_21", "2024-12-05", None, "ZR 12-10 'qualifying residential site'",
     r"A “qualifying residential site” is a #zoning lot#", "R1-R5 (not R1/R2): lot >=5,000 sf, in GTZ, wide street or short block "
     "dimension; or GTZ + community-facility building; etc.", "criteria", "town-center paragraph (b) needs frontage continuity",
     "high", "wide-street frontage and frontage continuity not measured"),
    ("ZR_POST_QRS_AFFORDABLE", "zr_2025_03_21", "2024-12-05", None, "ZR 12-10 (closing paragraph)",
     r"where the permitted #residential# #floor area# on the #zoning lot# exceeds 50,000 square feet",
     "floor area above FAR/1.2 affordable at 80% AMI weighted average when permitted residential floor area > 50,000 sf",
     "share", "AQRS restrictive declaration", "high", "none"),
    ("ZR_POST_UAP_DEF", "zr_2025_03_21", "2024-12-05", None, "ZR 27-111 'UAP development'",
     r"A “UAP development” \(“Universal Affordability Preference development”\)",
     "FAR above standard only by the amount of affordable housing provided; outside MIH areas", "share",
     "60% AMI average per HPD UAP description", "high", "UAP offsite option areas not mapped"),
    ("ZR_POST_QAH_DEF", "zr_2025_03_21", "2024-12-05", None, "ZR 12-10 'qualifying affordable housing'",
     r"“Qualifying affordable housing” shall include any of the following", "MIH developments, UAP developments, "
     "buildings under an affordable housing regulatory agreement", "definition", "", "high", "none"),
    ("ZR_POST_1501_CONVERSION", "zr_2025_03_21", "2024-12-05", None, "ZR 15-01",
     r"#Conversions# in #buildings# or portions thereof, existing on December 31, 1990",
     "buildings existing on 1990-12-31, any district permitting residences", "date", "", "high", "hotels keep pre-2024 rules"),
    ("ZR_POST_ADU_DEF", "zr_2025_03_21", "2024-12-05", None, "ZR 12-10 'ancillary dwelling unit'",
     r"An “ancillary dwelling unit” is an additional #dwelling unit#", "one ADU <= 800 sf per 1-2 family residence",
     "units", "flood-zone and historic-district limits", "high", "DEP flood maps not used"),
    ("ZR_POST_INNER_TZ", "zr_2025_03_21", "2024-12-05", None, "ZR 12-10 'Transit Zone, Inner'",
     r"within the boundaries of APPENDIX I of this Resolution that includes the following Community Districts",
     "no residential parking required", "geography", "official GIS: NYC Open Data 6ztr-wgff", "high", "none"),
    ("ZR_POST_OUTER_TZ", "zr_2025_03_21", "2024-12-05", None, "ZR 12-10 'Transit Zone, Outer'",
     r"The “Outer Transit Zone” is the area", "reduced parking", "geography", "official GIS: NYC Open Data 6ztr-wgff",
     "high", "numeric parking ratios by district not computed"),
    ("ZR_POST_27132_VESTING", "zr_2025_03_21", "2024-12-05", None, "ZR 27-132",
     r"27-132 - Affordable housing plans approved prior to December 5, 2024", "pre-reform affordable plans may proceed",
     "date", "", "medium", "11-30s vesting interplay not extracted"),
    ("HPD_485X_ADOPTED", "hpd_485x_page", "2024-04-20", None, "HPD 485-x page",
     r"Real Property Tax Law Section 485-x was adopted on April 20, 2024", "law adopted 2024-04-20; HPD rules 2024-12-16",
     "date", "", "high", "statute text itself not retrieved (nysenate.gov returned HTTP 403)"),
    ("HPD_485X_WINDOW", "hpd_485x_page", "2024-04-20", None, "HPD 485-x page",
     r"Eligible Multiple Dwellings that commence construction after June 15, 2022, and on or before June 15, 2034",
     "commencement 2022-06-16..2034-06-15; completion by 2038-06-15", "dates", "retroactive to 2022-06-15 commencements",
     "high", "commencement-date definition (statute) not read"),
    ("HPD_485X_OPTION_A", "hpd_485x_page", "2024-04-20", None, "HPD 485-x page",
     r"Option A: Large Rental Projects", ">=100 units: 35-yr benefit, 25% affordable @80% AMI avg; >=150 units in Zones A/B: "
     "40-yr, 25% @60% AMI", "units/share", "rental", "high", "none"),
    ("HPD_485X_ZONE_A", "hpd_485x_page", "2024-04-20", None, "HPD 485-x page", r"\"Zone A\" includes any tax lot",
     "Manhattan south of 96th St; NTAs BK0101-BK0104, QN0201", "geography", "", "high", "Manhattan 96th St line approximated by CDs"),
    ("HPD_485X_ZONE_B", "hpd_485x_page", "2024-04-20", None, "HPD 485-x page", r"\"Zone B\" includes any tax lot",
     "NTAs BK0201-BK0204, BK0601, BK0602, BK0801, QN0105, QN0102", "geography", "", "high", "none"),
    ("HPD_485X_OPTION_B", "hpd_485x_page", "2024-04-20", None, "HPD 485-x page", r"Option B: Modest Rental Projects",
     "6-99 units: 35-yr benefit, 20% affordable @80% AMI avg", "units/share", "rental", "high", "none"),
    ("HPD_485X_OPTION_C", "hpd_485x_page", "2024-04-20", None, "HPD 485-x page", r"Option C: Small Rental Projects",
     "6-10 units, outside Manhattan, zoning lot <=12,500 sf residential floor area: 10-yr, half rent stabilized", "units",
     "rental", "high", "none"),
    ("HPD_485X_OPTION_D", "hpd_485x_page", "2024-04-20", None, "HPD 485-x page", r"Option D: Homeownership Projects",
     ">=6 units, AV <= $89/sf, outside Manhattan: 20-yr", "units", "homeownership", "high", "none"),
    ("HPD_485X_WAGE_100", "hpd_485x_page", "2024-04-20", None, "HPD 485-x page",
     r"Construction Work on Eligible Sites with at least 100 units", ">=100 units: $40/hr minimum construction wage; >=150 in "
     "Zone A $72.45 or 65% of prevailing; Zone B $63 or 60%", "$/hr", "PLA/CBA exemptions", "high", "none"),
    ("HPD_485X_BSE_WAGE", "hpd_485x_page", "2024-04-20", None, "HPD 485-x page", r"The Building Service Employees prevailing wage",
     "building service prevailing wage unless < 30 units or fully affordable", "units", "", "high", "none"),
    ("HPD_MIH_THRESHOLD", "hpd_inclusionary_page", "2016-03-22", None, "HPD Inclusionary Housing page",
     r"Developments, enlargements or conversions that do not exceed either 10 units or 12,500 square feet",
     "MIH exempt at <=10 units and <=12,500 sf; fund payment option 10-25 units", "units", "", "high", "none"),
    ("HPD_UAP", "hpd_inclusionary_page", "2024-12-05", None, "HPD Inclusionary Housing page",
     r"Universal Affordability Preference \(UAP\) Universal Affordability Preference , enacted on December 5, 2024",
     "R6+ outside MIH: >=20% more housing if added homes affordable at 60% AMI average", "share", "", "high", "none"),
]


def rules() -> pd.DataFrame:
    rows = []
    for (rid, doc, a, b, sec, pat, val, units, cond, conf, unres) in RULES:
        ex, where = excerpt(doc, pat)
        url = ZR_URL.get(doc) or (HPD_485X_URL if doc == "hpd_485x_page" else HPD_IH_URL)
        rows.append(dict(rule_id=rid, document=doc, source_url=url, section=sec, location=where, applicable_from=a,
                         applicable_to=b, excerpt=ex, value=val, units=units, conditions=cond, method=METHOD,
                         confidence=conf if ex else "unverified", unresolved_exceptions=unres,
                         excerpt_found=ex is not None, expert_reviewed=False))
    rows.append(dict(rule_id="NYS_RPTL_485X_STATUTE", document="nysenate_rptl_485x",
                     source_url="https://www.nysenate.gov/legislation/laws/RPT/485-X", section="RPTL 485-x", location=None,
                     applicable_from="2024-04-20", applicable_to=None, excerpt=None, value=None, units=None, conditions=None,
                     method="retrieval attempted 2026-12-08; HTTP 403 (automated access refused); not retried by other means",
                     confidence="unavailable", unresolved_exceptions="statutory definitions (commencement, eligible site) unread",
                     excerpt_found=False, expert_reviewed=False))
    r = pd.DataFrame(rows)
    r.to_csv(OUT / "rule_records.csv", index=False)
    print(r[["rule_id", "location", "excerpt_found", "confidence"]].to_string())
    return r


# ------------------------------------------------------------------------------------------------------- cases
TO_FT = Transformer.from_crs(4326, 2263, always_xy=True)


def _hdb():
    h = pd.read_parquet(PROCESSED / "hdb_26q2_project.parquet")
    h = h[h.job_type == "New Building"].copy()
    h["bbl"] = pd.to_numeric(h.bbl, errors="coerce")
    x, y = TO_FT.transform(h.longitude.fillna(0).values, h.latitude.fillna(0).values)
    h["x_ft"], h["y_ft"] = np.where(h.latitude.notna(), x, np.nan), np.where(h.latitude.notna(), y, np.nan)
    return h


def select_cases() -> pd.DataFrame:
    """Case groups: (1) the 14 Brooklyn 2024 projects >=100 units (holdout panel labels), (2) large 2025 projects elsewhere,
    (3) 485-x-era filings near the 100/150-unit thresholds, (4) ex-ante large underbuilt sites with no 2024 permit."""
    cols = ["bbl", "boro", "cd", "y", "y_units", "lotarea", "zonedist1", "r_level", "far_util", "unused_res_sqft", "condo",
            "has_spdist", "x_ft", "y_ft", "geoid20", "eligible"]
    h24 = pd.read_parquet(PROCESSED / "panel_h2024.parquet", columns=cols)
    g1 = h24[(h24.y == 1) & (h24.y_units >= 100) & (h24.boro.astype(str) == "3")].assign(group="brooklyn_2024_large", origin="2024-01-01")
    p25 = pd.read_parquet(PROCESSED / "panel_full.parquet", columns=cols + ["origin"])
    p25 = p25[(p25.origin == 2025) & (p25.y == 1) & (p25.y_units >= 100)]
    g2 = pd.concat([p25[p25.boro.astype(str) == b].nlargest(n, "y_units") for b, n in [("1", 2), ("2", 3), ("3", 2), ("4", 3), ("5", 1)]])
    g2 = g2.drop(columns="origin").assign(group="large_2025", origin="2025-01-01")
    h24x = pd.read_parquet(PROCESSED / "panel_h2024.parquet", columns=["bbl", "landuse", "ownertype"])
    h24 = h24.merge(h24x, on="bbl", how="left")
    # private (ownertype blank/P), not open space / institutional / transport-utility land use, not a mega-lot (parks, campuses)
    nd = h24[(h24.y == 0) & h24.eligible & h24.lotarea.between(20000, 300000) & (h24.r_level >= 6) & (h24.far_util < 0.3)
             & ~h24.condo.astype(bool) & ~h24.has_spdist.astype(bool) & h24.ownertype.fillna("P").isin(["P"])
             & ~h24.landuse.astype(str).str.lstrip("0").isin(["7", "8", "9"])]
    g4 = pd.concat([nd[nd.boro.astype(str) == b].nlargest(n, "unused_res_sqft") for b, n in [("1", 1), ("2", 2), ("3", 2), ("4", 2), ("5", 1)]])
    g4 = g4.assign(group="nondeveloper_2024", origin="2024-01-01")
    hd = _hdb()
    th = hd[(hd.datefiled >= "2024-04-20") & hd.bbl.notna()].copy()
    th["blk"] = th.bbl.astype("int64").astype(str).str[:6]
    th = th.sort_values("datefiled").drop_duplicates("blk")
    th = pd.concat([th[th.classaprop.between(95, 99)].drop_duplicates("boro").head(2), th[th.classaprop.between(100, 105)].head(1),
                    th[th.classaprop.between(145, 149)].head(2), th[th.classaprop.between(150, 155)].head(1)])
    g3 = pd.DataFrame(dict(bbl=th.bbl.astype("int64").astype(str), boro=th.boro.astype(str), group="threshold_485x",
                           origin=th.datefiled.dt.year.astype(str) + "-01-01", x_ft=th.x_ft, y_ft=th.y_ft,
                           threshold_job=th.job_number.astype(str), threshold_units=th.classaprop))
    c = pd.concat([g1, g2, g3, g4], ignore_index=True)
    c["bbl"] = c.bbl.astype(str).str.replace(r"\.0$", "", regex=True)
    c.insert(0, "case_id", [f"C{i + 1:02d}" for i in range(len(c))])
    return c


VINTAGE_AT = {"2024-01-01": "23v3", "2025-01-01": "24v4", "2026-01-01": "24v4"}


def _state(c: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for orig, g in c.groupby("origin"):
        v = VINTAGE_AT[orig]
        p = pd.read_parquet(PROCESSED / f"pluto_{v}.parquet",
                            columns=["bbl", "block", "cd", "zonedist1", "zonedist2", "spdist1", "lotarea", "bldgarea", "comarea",
                                     "unitsres", "yearbuilt", "bldgclass", "residfar", "xcoord", "ycoord", "boro"])
        p["bbl"] = pd.to_numeric(p.bbl, errors="coerce").astype("Int64").astype(str)
        o = pd.read_parquet(PROCESSED / f"pluto_{v}_owners.parquet")
        o["bbl"] = pd.to_numeric(o.bbl, errors="coerce").astype("Int64").astype(str)
        p = p.merge(o[["bbl", "owner_norm"]], on="bbl", how="left")
        s = g[["case_id", "bbl"]].merge(p, on="bbl", how="left")
        # documented common ownership on the same block (contiguity NOT verified)
        blk = p.assign(bkey=p.bbl.str[:6])
        s["bkey"] = s.bbl.str[:6]
        asm = []
        for _, r in s.iterrows():
            if pd.isna(r.owner_norm) or not isinstance(r.owner_norm, str) or len(r.owner_norm) < 4:
                asm.append((np.nan, np.nan, ""))
                continue
            same = blk[(blk.bkey == r.bkey) & (blk.owner_norm == r.owner_norm) & (blk.bbl != r.bbl)]
            asm.append((len(same), float(same.lotarea.sum()), ";".join(same.bbl.head(20))))
        s[["asm_other_lots", "asm_other_area", "asm_other_bbls"]] = pd.DataFrame(asm, index=s.index)
        s["state_vintage"] = v
        rows.append(s)
    return pd.concat(rows, ignore_index=True)


def _mih_at(c: pd.DataFrame) -> pd.Series:
    m = gpd.read_file(RAW / "mih_areas" / "m79g-k9r4.geojson").to_crs(2263)
    m["adopted"] = pd.to_datetime(m.date_adopte, errors="coerce")
    ok = c.xcoord.notna() & (c.xcoord > 0)
    pts = gpd.GeoDataFrame(c[ok][["case_id", "origin"]], geometry=gpd.points_from_xy(c.loc[ok, "xcoord"], c.loc[ok, "ycoord"]), crs=2263)
    j = gpd.sjoin(pts, m[["adopted", "mih_option", "project_nam", "geometry"]], predicate="within")
    j = j[j.adopted < pd.to_datetime(j.origin)]
    j = j.sort_values("adopted").drop_duplicates("case_id", keep="last").set_index("case_id")
    return j[["mih_option", "project_nam", "adopted"]]


def _nta(c: pd.DataFrame) -> pd.Series:
    n = gpd.read_file(RAW / "dcp_nta2020" / "9nt8-h7nd.geojson").to_crs(2263)
    ok = c.xcoord.notna() & (c.xcoord > 0)
    pts = gpd.GeoDataFrame(c[ok][["case_id"]], geometry=gpd.points_from_xy(c.loc[ok, "xcoord"], c.loc[ok, "ycoord"]), crs=2263)
    j = gpd.sjoin(pts, n[["nta2020", "geometry"]], predicate="within").drop_duplicates("case_id").set_index("case_id")
    return j.nta2020


ZONE_A_NTA = {"BK0101", "BK0102", "BK0103", "BK0104", "QN0201"}
ZONE_B_NTA = {"BK0201", "BK0202", "BK0203", "BK0204", "BK0601", "BK0602", "BK0801", "QN0105", "QN0102"}


def _zone485(nta, boro, cd):
    if isinstance(nta, str) and nta in ZONE_A_NTA:
        return "A", "high"
    if str(boro) == "1" and str(cd).startswith(("101", "102", "103", "104", "105", "106", "108")):
        return "A", "medium (Manhattan CD wholly south of 96th St)"
    if str(boro) == "1" and str(cd).startswith("107"):
        return "A_or_none", "unresolved (CD 107 straddles 96th St)"
    if isinstance(nta, str) and nta in ZONE_B_NTA:
        return "B", "high"
    return "none", "high" if isinstance(nta, str) else "unknown"


def _realized(c: pd.DataFrame, hd: pd.DataFrame) -> pd.DataFrame:
    """Post-origin outcome (learned later; NOT available at origin): NB jobs within 250 ft, filed or permitted after origin."""
    out = []
    for _, r in c.iterrows():
        if pd.isna(r.xcoord):
            out.append(dict(case_id=r.case_id))
            continue
        d = np.hypot(hd.x_ft - r.xcoord, hd.y_ft - r.ycoord)
        o = pd.Timestamp(r.origin)
        j = hd[(d <= 250) & ((hd.datepermit >= o) | (hd.datefiled >= o)) & (hd.datepermit.isna() | (hd.datepermit < o + pd.DateOffset(years=2)))]
        j = j[(j.bbl.astype("Int64").astype(str) == r.bbl) | (d[j.index] <= 120)]
        out.append(dict(case_id=r.case_id, realized_jobs=";".join(j.job_number.astype(str)), realized_units_max_job=float(j.classaprop.max()) if len(j) else 0.0,
                        realized_units_sum=float(j.classaprop.sum()) if len(j) else 0.0, realized_first_permit=j.datepermit.min(),
                        realized_hpd_field=";".join(j.hpdaffrdbl.dropna().astype(str).unique()), realized_ownership=";".join(j.ownership.dropna().unique()[:2])))
    return pd.DataFrame(out)


def cases():
    t0 = time.time()
    rr = rules() if not (OUT / "rule_records.csv").exists() else pd.read_csv(OUT / "rule_records.csv")
    c = select_cases()
    s = _state(c)
    c = c.drop(columns=[k for k in ["cd", "zonedist1", "lotarea", "boro"] if k in c]).merge(s, on=["case_id", "bbl"], how="left")
    mih = _mih_at(c)
    nta = _nta(c)
    hd = _hdb()
    real = _realized(c, hd)
    c = c.merge(real, on="case_id", how="left")
    lab = c.group.isin(["brooklyn_2024_large", "large_2025"])
    c["realized_units"] = np.where(lab, c.y_units, np.where(c.group.eq("threshold_485x"), c.threshold_units, c.realized_units_max_job))
    c["realized_source"] = np.where(lab, "panel label y_units (NB units permitted in the origin year)",
                                    np.where(c.group.eq("threshold_485x"), "the selected NB filing (classaprop)",
                                             "NB jobs within 120-250 ft of the lot centroid, filed/permitted within 2 years after origin"))
    eq_pre, eq_post = equivalents("pre"), equivalents("post")
    alts, queue = [], []
    for _, r in c.iterrows():
        post = pd.Timestamp(r.origin) >= COY
        z = str(r.zonedist1).upper().strip() if isinstance(r.zonedist1, str) else None
        unsupported = []
        if z is None:
            unsupported.append("no origin-vintage lot record (BBL not in state vintage)")
        if isinstance(r.spdist1, str):
            unsupported.append(f"special purpose district {r.spdist1}")
        if isinstance(r.zonedist2, str):
            unsupported.append("split zoning lot")
        rd = None
        if z:
            rd = z if z.startswith("R") else (eq_post if post else eq_pre).get(z)
            if "/" in z:
                unsupported.append("paired M/R mixed-use district")
                rd = None
        std_tab, aff_tab = (POST_STD, POST_AFF) if post else (PRE_STD, PRE_MIH)
        far_std = std_tab.get(rd) if rd else None
        in_mih = r.case_id in mih.index
        la = float(r.lotarea) if pd.notna(r.lotarea) else np.nan
        base = dict(case_id=r.case_id, origin=r.origin, regime="post_CoY" if post else "pre_CoY", res_district=rd)
        regime_rule = "ZR_POST_2322_HIGHDENSITY" if post else "ZR_PRE_23153_QH_FAR"
        if rd and rd[:2] in ("R1", "R2", "R3", "R4") or (rd and rd.startswith("R5")):
            regime_rule = "ZR_POST_2321_LOWDENSITY" if post else "ZR_PRE_23141_LOWDENSITY"
        # A0 wait
        alts.append(dict(**base, alternative="A0_wait_no_build", feasible=True, max_res_sqft=0.0, est_units=0.0, affordable_share=0.0,
                         approvals="none", rule_ids="", uncertain_conditions="", confidence="high"))
        # A1 as-of-right on the existing lot
        if far_std is not None and np.isfinite(la) and not unsupported:
            sq = far_std * la
            alts.append(dict(**base, alternative="A1_as_of_right_existing_lot", feasible=True, max_res_sqft=sq,
                             est_units=sq / GSF_PER_UNIT, affordable_share=np.nan if in_mih else 0.0,
                             approvals="as-of-right (DOB)" + ("; MIH applies (mandatory)" if in_mih else ""),
                             rule_ids=regime_rule, uncertain_conditions="narrow-street value; existing building demolished",
                             confidence="medium"))
        else:
            alts.append(dict(**base, alternative="A1_as_of_right_existing_lot", feasible=pd.NA, max_res_sqft=np.nan, est_units=np.nan,
                             affordable_share=np.nan, approvals="unknown", rule_ids=regime_rule,
                             uncertain_conditions="; ".join(unsupported) or "district rule not tabulated", confidence="unsupported"))
        # A2 documented common-ownership assemblage (same block, same owner name; contiguity not verified)
        if far_std is not None and pd.notna(r.asm_other_lots) and r.asm_other_lots > 0 and not unsupported:
            sq = far_std * (la + r.asm_other_area)
            alts.append(dict(**base, alternative="A2_common_owner_block_assemblage", feasible=True, max_res_sqft=sq,
                             est_units=sq / GSF_PER_UNIT, affordable_share=np.nan if in_mih else 0.0,
                             approvals="zoning lot merger (as-of-right if contiguous and same district)",
                             rule_ids=regime_rule + ";PLUTO owner field",
                             uncertain_conditions=f"{int(r.asm_other_lots)} same-owner lots on block ({r.asm_other_bbls}); contiguity and "
                                                  "zoning-district match unverified", confidence="low"))
        else:
            alts.append(dict(**base, alternative="A2_common_owner_block_assemblage", feasible=pd.NA, max_res_sqft=np.nan, est_units=np.nan,
                             affordable_share=np.nan, approvals="", rule_ids="PLUTO owner field",
                             uncertain_conditions="no same-owner lot on block in origin PLUTO (absence of evidence, not proof)",
                             confidence="missing"))
        # A3 affordability-linked density
        if rd and not unsupported and np.isfinite(la):
            if in_mih:
                f = aff_tab.get(rd) if post else PRE_MIH.get(rd)
                share, rid, appr = np.nan, ("ZR_POST_2322_HIGHDENSITY;ZR_POST_QAH_DEF" if post else "ZR_PRE_23154D_MIH_FAR;ZR_PRE_MIH_OPTIONS"), \
                    f"MIH area ({mih.loc[r.case_id, 'project_nam']}, {mih.loc[r.case_id, 'mih_option']}): 20-30% of residential floor area"
            elif post and rd in POST_AFF:
                f = POST_AFF[rd]
                share, rid, appr = (f - POST_STD[rd]) / f, "ZR_POST_UAP_DEF;ZR_POST_2322_HIGHDENSITY;HPD_UAP", "UAP: restrictive declaration, HPD permit notice"
            elif post and rd in POST_QRS:
                f = POST_QRS[rd]
                share, rid, appr = np.nan, "ZR_POST_QRS_DEF;ZR_POST_QRS_AFFORDABLE", "qualifying residential site (eligibility unverified)"
            elif not post and rd == "R10":
                f, share, rid, appr = 12.0, (12 - 10) / 12 * (1 / 1.25), "ZR_PRE_23154B_IH", "R10 inclusionary bonus"
            else:
                f, share, rid, appr = None, np.nan, "ZR_PRE_23154B_IH", "pre-reform VIH only in Appendix F areas (unmapped)"
            if f:
                sq = f * la
                alts.append(dict(**base, alternative="A3_affordability_linked_density", feasible=True, max_res_sqft=sq, est_units=sq / GSF_PER_UNIT,
                                 affordable_share=share, approvals=appr, rule_ids=rid,
                                 uncertain_conditions="MIH option/share by area; wide-street values not applied", confidence="medium"))
            else:
                alts.append(dict(**base, alternative="A3_affordability_linked_density", feasible=pd.NA, max_res_sqft=np.nan, est_units=np.nan,
                                 affordable_share=np.nan, approvals=appr, rule_ids=rid, uncertain_conditions="not determinable from mapped data",
                                 confidence="missing"))
        # A4 conversion of an existing non-residential building
        yb = r.yearbuilt if pd.notna(r.yearbuilt) and r.yearbuilt > 1700 else np.nan
        nonres = float(r.comarea) if pd.notna(r.comarea) else 0.0
        if nonres > 0 and np.isfinite(yb):
            if post:
                ok, rid = yb <= 1990, "ZR_POST_1501_CONVERSION"
            else:
                ok, rid = (str(r.cd)[:3] in {"101", "102", "103", "104", "105", "106", "301", "302", "306", "308", "401", "402"}) and yb < 1961, "ZR_PRE_1501_CONVERSION"
            alts.append(dict(**base, alternative="A4_conversion", feasible=bool(ok), max_res_sqft=nonres if ok else 0.0,
                             est_units=nonres / GSF_PER_UNIT if ok else 0.0, affordable_share=np.nan if in_mih else 0.0,
                             approvals="Article I Ch.5 (as-of-right where eligible)", rule_ids=rid,
                             uncertain_conditions="PLUTO commercial area as convertible floor area; building condition unknown",
                             confidence="medium"))
        # tax program at origin (scale from realized project if any, else from A1)
        zone, zconf = _zone485(nta.get(r.case_id), r.boro, r.cd)
        scale = r.realized_units if pd.notna(r.realized_units) and r.realized_units > 0 else np.nan
        in_force = pd.Timestamp(r.origin) >= pd.Timestamp("2024-04-20")
        alts.append(dict(**base, alternative="T_485x_option_at_scale", feasible=pd.NA,
                         max_res_sqft=np.nan, est_units=scale, affordable_share=(0.25 if scale >= 100 else 0.20) if np.isfinite(scale) else np.nan,
                         approvals=("485-x in force at origin" if in_force else "485-x NOT in force at origin (adopted 2024-04-20; "
                                    "retroactive for commencements after 2022-06-15)") + f"; zone {zone} ({zconf}); tenure unknown",
                         rule_ids="HPD_485X_ADOPTED;HPD_485X_WINDOW;HPD_485X_OPTION_A;HPD_485X_OPTION_B;HPD_485X_ZONE_A;HPD_485X_ZONE_B",
                         uncertain_conditions="eligibility needs tenure, commencement date and registration (WS1 registrations); "
                                              "scale is the realized size, learned after origin", confidence="low"))
        for a in alts[-6:]:
            if a["case_id"] == r.case_id and a["confidence"] in ("low", "medium", "unsupported", "missing"):
                queue.append(dict(case_id=r.case_id, alternative=a["alternative"], rule_ids=a["rule_ids"], issue=a["uncertain_conditions"],
                                  model_confidence=a["confidence"], reviewer=None, review_date=None, reviewer_decision=None,
                                  reviewer_notes=None))
    A = pd.DataFrame(alts)
    Q = pd.DataFrame(queue).drop_duplicates(["case_id", "alternative"])
    c["mih_area_at_origin"] = c.case_id.isin(mih.index)
    c["nta2020"] = c.case_id.map(nta)
    c["info_after_origin_cols"] = "realized_*"
    c.to_csv(OUT / "cases.csv", index=False)
    A.to_csv(OUT / "alternatives.csv", index=False)
    Q.to_csv(OUT / "expert_review_queue.csv", index=False)
    met = metrics(c, A, Q, time.time() - t0)
    (OUT / "pilot_metrics.json").write_text(json.dumps(met, indent=2, default=str))
    print(json.dumps(met, indent=2, default=str))


def metrics(c, A, Q, secs) -> dict:
    feas = A[A.alternative.isin(["A1_as_of_right_existing_lot", "A2_common_owner_block_assemblage", "A3_affordability_linked_density"])]   # new-building alternatives only
    mx = feas.groupby("case_id").est_units.max()
    dev = c[c.realized_units > 0].set_index("case_id")
    cmp = pd.DataFrame({"group": dev.group, "realized": dev.realized_units, "max_alt_units": mx.reindex(dev.index)})
    cmp["a1_units"] = feas[feas.alternative == "A1_as_of_right_existing_lot"].set_index("case_id").est_units.reindex(cmp.index)
    cmp["within_feasible_x1.2"] = np.where(cmp.max_alt_units.notna(), cmp.realized <= 1.2 * cmp.max_alt_units, np.nan)
    cmp["exceeds_single_lot_as_of_right"] = np.where(cmp.a1_units.notna(), cmp.realized > 1.2 * cmp.a1_units, np.nan)
    cmp.to_csv(OUT / "realized_vs_feasible.csv")
    a1 = feas[feas.alternative == "A1_as_of_right_existing_lot"].merge(c[["case_id", "residfar", "lotarea"]], on="case_id")
    a1 = a1[a1.max_res_sqft.notna() & a1.residfar.notna() & (a1.lotarea > 0)]
    a1["rule_far"] = (a1.max_res_sqft / a1.lotarea).round(3)
    far_rule = a1.rule_far
    rr = pd.read_csv(OUT / "rule_records.csv")
    return dict(
        cases=int(len(c)), by_group=c.group.value_counts().to_dict(),
        alternatives=int(len(A)), alternatives_by_confidence=A.confidence.value_counts().to_dict(),
        coverage_a1_computed=float(A[A.alternative == "A1_as_of_right_existing_lot"].est_units.notna().mean()),
        coverage_a3_computed=float(A[A.alternative == "A3_affordability_linked_density"].est_units.notna().mean()) if (A.alternative == "A3_affordability_linked_density").any() else None,
        shared_rule_records=int(len(rr)), rule_excerpts_found=int(rr.excerpt_found.sum()),
        structured_crosscheck_a1_far_vs_pluto_residfar_agree=float((np.abs(far_rule - a1.residfar.to_numpy()) <= 0.005).mean()) if len(a1) else None,
        structured_crosscheck_n=int(len(a1)),
        developed_cases=int(len(cmp)), developed_cases_with_computed_alternative=int(cmp.max_alt_units.notna().sum()),
        realized_within_max_feasible_x1_2=float(np.nanmean(cmp["within_feasible_x1.2"].astype(float))) if cmp.max_alt_units.notna().any() else None,
        realized_exceeds_single_lot_as_of_right=float(np.nanmean(cmp.exceeds_single_lot_as_of_right.astype(float))) if cmp.a1_units.notna().any() else None,
        a1_vs_pluto_disagreements=a1.assign(rule_far=far_rule)[np.abs(far_rule - a1.residfar.to_numpy()) > 0.005]
            .groupby(["res_district", "residfar", "rule_far"]).size().reset_index().rename(columns={0: "n"}).to_dict("records"),
        review_queue_items=int(len(Q)), expert_reviewed=0,
        compute_seconds=round(secs, 1), api_cost_usd=0.0,
        labor_note="Rule reading, case design and code: one in-session agent run on 2026-12-08 (about 1.5 hours of agent time "
                   "for the pilot including the City of Yes rule reading it reuses). No human time; no expert time.",
        reliability_note="The PLUTO cross-check compares two independent derivations of base FAR; agreement is not legal validation.")


# ------------------------------------------------------------------------------------------------------- 485-x bunching
def bunching():
    """Diagnostic hypothesis: if 485-x size thresholds (100 and 150 units; also 6, 10/11 and 30) shape project design, NB
    filings after 2024-04-20 should show more mass just below (or at) thresholds than before. Projects choose size, so this
    is not a regression-discontinuity design; it only tests for excess mass. Filing date used; tenure unknown."""
    from scipy.stats import binomtest, fisher_exact
    hd = _hdb()
    hd = hd[hd.classaprop.notna() & (hd.classaprop >= 1) & hd.datefiled.notna()]
    hd = hd.sort_values("datefiled").drop_duplicates(["bbl", "classaprop"])   # repeat filings of the same building
    pre = hd[(hd.datefiled >= "2019-01-01") & (hd.datefiled < "2022-06-16")]
    gap = hd[(hd.datefiled >= "2022-06-16") & (hd.datefiled < "2024-04-20")]
    post = hd[(hd.datefiled >= "2024-04-20") & (hd.datefiled <= "2026-06-30")]
    rows = []
    for thr, w in [(100, 5), (150, 5), (100, 10), (150, 10), (6, 1), (11, 1), (30, 3)]:
        for name, d in [("pre_421a_2019-2022", pre), ("gap_2022-2024", gap), ("post_485x_2024-2026", post)]:
            below = int(d.classaprop.between(thr - w, thr - 1).sum())
            above = int(d.classaprop.between(thr, thr + w - 1).sum())
            rows.append(dict(threshold=thr, window=w, period=name, below=below, above=above,
                             share_below=below / (below + above) if below + above else np.nan,
                             p_binom_vs_half=binomtest(below, below + above, 0.5).pvalue if below + above else np.nan))
    r = pd.DataFrame(rows)
    tests = []
    for (thr, w), g in r.groupby(["threshold", "window"]):
        a = g[g.period == "post_485x_2024-2026"].iloc[0]
        b = g[g.period == "pre_421a_2019-2022"].iloc[0]
        if min(a.below + a.above, b.below + b.above) > 0:
            orr, p = fisher_exact([[a.below, a.above], [b.below, b.above]])
            tests.append(dict(threshold=thr, window=w, post_below=a.below, post_above=a.above, pre_below=b.below, pre_above=b.above,
                              odds_ratio_post_vs_pre=orr, fisher_p=p))
    t = pd.DataFrame(tests)
    hist = []
    for name, d in [("pre_421a_2019-2022", pre), ("gap_2022-2024", gap), ("post_485x_2024-2026", post)]:
        for k in list(range(85, 116)) + list(range(140, 161)):
            x = d[d.classaprop == k]
            hist.append(dict(period=name, units=k, filings=len(x), distinct_lots=x.bbl.nunique(),
                             distinct_blocks=x.bbl.astype("Int64").astype(str).str[:6].nunique()))
    pd.DataFrame(hist).to_csv(OUT / "bunching_histogram.csv", index=False)
    r.to_csv(OUT / "bunching_counts.csv", index=False)
    t.to_csv(OUT / "bunching_tests.csv", index=False)
    print(r.to_string())
    print(t.to_string())


# ------------------------------------------------------------------------------------------------------- R4 comparison
ALT = ["alt_far_std", "alt_far_aff", "alt_cap_std_sqft", "alt_cap_aff_sqft", "alt_asm_cap_aff_sqft", "alt_mih_area",
       "alt_conv_eligible", "alt_conv_sqft"]


def alt_features(p: pd.DataFrame) -> pd.DataFrame:
    """Rule-derived (document) feasible-alternative features for every lot-origin, from the shared rule tables of the regime
    in force at the origin (pre-reform tables for 2020-2024 origins: the phase-1 section-hash check shows identical FAR
    tokens 2019-2024; post-reform tables for 2025). MIH areas: those adopted before the origin."""
    eq_pre, eq_post = equivalents("pre"), equivalents("post")
    mih = gpd.read_file(RAW / "mih_areas" / "m79g-k9r4.geojson").to_crs(2263)
    mih["adopted"] = pd.to_datetime(mih.date_adopte, errors="coerce")
    out = []
    for o, g in p.groupby("origin"):
        post = o >= 2025
        z = g.zonedist1.astype(str).str.upper().str.strip()
        rd = z.where(z.str.startswith("R"), z.map(eq_post if post else eq_pre))
        std = rd.map(POST_STD if post else PRE_STD).astype(float)
        od = pd.Timestamp(f"{o}-01-01")
        ok = g.x_ft.notna()
        pts = gpd.GeoDataFrame(g[ok][["bbl"]], geometry=gpd.points_from_xy(g.loc[ok, "x_ft"], g.loc[ok, "y_ft"]), crs=2263)
        j = gpd.sjoin(pts, mih[mih.adopted < od][["geometry"]], predicate="within")
        in_mih = pd.Series(False, index=g.index)
        in_mih[j.index.unique()] = True
        aff_m = rd.map(POST_AFF if post else PRE_MIH).astype(float)
        if post:
            aff = np.where(in_mih, aff_m, np.where(aff_m.notna(), aff_m, std))
        else:
            aff = np.where(in_mih, aff_m, np.where(rd.eq("R10"), 12.0, std))
        aff = pd.Series(aff, index=g.index).astype(float)
        la, ba = g.lotarea.where(g.lotarea > 0), g.bldgarea.fillna(0)
        yb = g.bldg_age.rsub(o)
        conv = (g.comarea.fillna(0) > 0) & ((yb <= 1990) if post else ((yb < 1961) & g.cd.astype(str).str[:3].isin(
            ["101", "102", "103", "104", "105", "106", "301", "302", "306", "308", "401", "402"])))
        out.append(pd.DataFrame(dict(origin=o, bbl=g.bbl, alt_far_std=std, alt_far_aff=aff,
                                     alt_cap_std_sqft=(std * la - ba).clip(lower=0), alt_cap_aff_sqft=(aff * la - ba).clip(lower=0),
                                     alt_asm_cap_aff_sqft=(aff * (la + g.asm_owner_block_area.fillna(0))).where(std.notna()),
                                     alt_mih_area=in_mih.astype(float), alt_conv_eligible=conv.astype(float),
                                     alt_conv_sqft=g.comarea.fillna(0).where(conv, 0.0)), index=g.index))
    return pd.concat(out)


def compare():
    import nychwm.models as MM
    import nychwm.sizefix as SF
    from . import metrics as M
    from .assemblage import attach
    from .benchmark import SEED, load
    from .sizefix import SizeModel, poisson_dev
    orig_fl = MM.feature_lists

    def fl(fs):
        num, bol, cat = orig_fl(fs)
        if "alt" in fs.split("+"):
            num = num + ALT
        return num, bol, cat
    MM.feature_lists = fl          # runtime only; models.py is not edited
    SF.feature_lists = fl
    MM.SKEW |= {"alt_cap_std_sqft", "alt_cap_aff_sqft", "alt_asm_cap_aff_sqft", "alt_conv_sqft"}
    fz = json.loads((OUTPUTS / "runs" / "benchmark_full" / "frozen_choices.json").read_text())["choices"]["M2"]
    panel = attach(load("full"))
    af = alt_features(panel)
    panel = pd.concat([panel, af[ALT]], axis=1)
    specs = {"R1_structured": "base+asm", "R2_plus_pipeline": "base+asm+pipeline", "R3_plus_alternatives": "base+asm+pipeline+alt"}
    res, boots = [], []
    for fit_o, ev_o in [((2020, 2021), 2023), ((2020, 2021, 2023), 2025)]:
        tr = panel[panel.origin.isin(fit_o)]
        ev = panel[panel.origin == ev_o].reset_index(drop=True)
        preds = {}
        for k, fs in specs.items():
            m = MM.GBHurdle(fs, fz, SEED, k).fit(tr)
            s = SizeModel("S4", SEED, fs).fit(tr)
            p, u = m.predict(ev)[0], s.predict(ev)
            preds[k] = (p, u)
            sc = M.scores(ev, p, u)
            e = ev.y.to_numpy() == 1
            bk = ev.boro.astype(str).to_numpy() == "3"
            res.append(dict(fit=str(fit_o), eval_origin=ev_o, spec=k, feature_set=fs, logloss=sc["logloss"], avg_precision=sc["avg_precision"],
                            top_decile_event_capture=sc["top_decile_event_capture"], units_ratio_city=sc["units_pred"] / sc["units_obs"],
                            units_ratio_brooklyn=float((p * u)[bk].sum() / ev.y_units.to_numpy()[bk].sum()),
                            size_poisson_dev=poisson_dev(ev.y_units.to_numpy()[e], u[e])))
            print(res[-1], flush=True)
        b = M.cluster_bootstrap(ev, preds, [("R2_plus_pipeline", "R1_structured"), ("R3_plus_alternatives", "R2_plus_pipeline"),
                                            ("R3_plus_alternatives", "R1_structured")], reps=500, seed=SEED)
        boots.append(b.assign(eval_origin=ev_o))
    pd.DataFrame(res).to_csv(OUT / "r4_scores.csv", index=False)
    B = pd.concat(boots)
    B.to_csv(OUT / "r4_bootstrap.csv", index=False)
    print(pd.DataFrame(res).to_string())
    print(B[B.metric.isin(["logloss", "avg_precision"])].to_string())
    MM.feature_lists = orig_fl


if __name__ == "__main__":
    {"rules": rules, "cases": cases, "bunching": bunching, "compare": compare}[sys.argv[1]]()
