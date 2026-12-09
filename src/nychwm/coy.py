"""City of Yes for Housing Opportunity (adopted 2024-12-05): lot-level legal exposure by channel.

Design (docs/phase2/coy_exposure.md):
  * The physical state is frozen at PLUTO 24v4 (lots, buildings, uses; released 2024-12-23, describing the pre-reform
    stock). The SAME lots get pre-reform rules (ZR snapshot 2024-10-02) and post-reform rules (ZR snapshot 2025-03-21).
  * Exposure is computed from rule tables read from the ZR text (citations in RULES below and in rule_table.csv), never
    from successive PLUTO FAR fields.
  * Channels are kept separate: unrestricted capacity, UAP / qualifying-affordable capacity and its obligation, R1-R5
    qualifying residential sites (TOD / town centers), parking (transit zones), ancillary dwelling units, conversions
    (Article I Chapter 5 building-age threshold) and vesting.
  * Wide-street location, flood maps, street-frontage continuity and Appendix F (Inclusionary Housing designated areas) are
    not measured; every rule that depends on them uses the conservative (narrow-street / no-bonus) value or stays
    unknown (NA). Unsupported lots are flagged and never imputed.

    python -m nychwm.coy build     # exposure file + coverage + unsupported table
    python -m nychwm.coy retro     # retrospective descriptive look (class E; not causal)
"""
from __future__ import annotations

import json
import sys

import geopandas as gpd
import numpy as np
import pandas as pd

from .paths import OUTPUTS, PROCESSED, RAW

OUT = OUTPUTS / "phase2" / "coy"
OUT.mkdir(parents=True, exist_ok=True)
ADOPTED = pd.Timestamp("2024-12-05")
COUNTY = {"1": "061", "2": "005", "3": "047", "4": "081", "5": "085"}

PRE_SRC = "ZR 2024-10-02 (zr_2024_10_02)"
POST_SRC = "ZR 2025-03-21 (zr_2025_03_21)"
# ---------------------------------------------------------------------------------------------------------- rule tables
# Pre-reform standard residential FAR. R1-R5: ZR 23-141 table + 23-142 attic allowance (as-of-right +20% under a sloping
# roof; City of Yes folded it into the new table values), from the phase-1 cited extraction B_zr_2024_10_02. R6-R10: ZR
# 23-153 Quality Housing table, PDF pp.221-222, interior/through lots, beyond 100 ft of a wide street, outside the
# Manhattan Core (the narrow-street value).
PRE_STD = {
    "R1-1": 0.5, "R1-2": 0.5, "R1-2A": 0.5, "R2": 0.5, "R2A": 0.5, "R2X": 1.02,
    "R3-1": 0.6, "R3-2": 0.6, "R3A": 0.6, "R3X": 0.6, "R4": 0.9, "R4-1": 0.9, "R4A": 0.9, "R4B": 0.9,
    "R5": 1.25, "R5A": 1.1, "R5B": 1.35, "R5D": 2.0,
    "R6": 2.2, "R6A": 3.0, "R6B": 2.0, "R7-1": 3.44, "R7-2": 3.44, "R7A": 4.0, "R7B": 3.0, "R7D": 4.2, "R7X": 5.0,
    "R8": 6.02, "R8A": 6.02, "R8X": 6.02, "R8B": 4.0, "R9": 7.52, "R9A": 7.52, "R9D": 9.0, "R9X": 9.0, "R10": 10.0,
}
# Pre-reform maximum FAR in Mandatory Inclusionary Housing areas: ZR 23-154(d)(2), which applies the 23-154(b) maximum
# (PDF pp.223-224; narrow-street row for R6) except the listed overrides (R6-1 3.6; R7-1/R7-2 4.6; R7-3/R7X 6.0; R9-1 9.0).
# R6 is 3.6 in MIH Program Areas in Bronx CD 9 and Queens CD 14 (23-154(d)(2)(i)); R7-2 in Brooklyn CD 5 mapped on or before
# 2016-04-20 follows 23-154(b) (3.6 narrow). Districts absent from both tables (R7B, R8A, R8B, R8X, R10A, R10X) -> unknown.
PRE_MIH = {"R6B": 2.2, "R6": 2.42, "R6A": 3.6, "R6-1": 3.6, "R7-1": 4.6, "R7-2": 4.6, "R7A": 4.6, "R7-3": 6.0,
           "R7X": 6.0, "R7D": 5.6, "R8": 7.2, "R9": 8.0, "R9A": 8.5, "R9D": 10.0, "R9X": 9.7, "R9-1": 9.0, "R10": 12.0}
# Outside MIH areas before the reform, affordable bonuses existed only in Inclusionary Housing designated areas (Appendix F,
# not mapped here) and in R10 (23-154(a): 10.0 -> 12.0). The pre-reform affordable max outside MIH is therefore recorded only
# for R10; elsewhere the standard FAR is used and the Appendix F omission is flagged (it understates pre capacity there).
PRE_AFF_OUTSIDE_MIH = {"R10": 12.0}
# Post-reform: ZR 23-21 (R1-R5: standard / qualifying residential sites) and 23-22 (R6-R12: standard / qualifying affordable
# or senior housing), from the phase-1 cited extraction C_zr_2025_03_21 (narrow-street values; R8 qualifying 7.20, the
# 8.64 wide-street UAP value is not used).
POST_STD = {
    "R1-1": 0.75, "R1-2": 0.75, "R1-2A": 0.75, "R2": 0.75, "R2A": 0.75, "R2X": 1.0,
    "R3-1": 0.75, "R3-2": 0.75, "R3A": 0.75, "R3X": 0.75, "R4": 1.0, "R4-1": 1.0, "R4A": 1.0, "R4B": 1.0,
    "R5": 1.5, "R5A": 1.5, "R5B": 1.5, "R5D": 2.0,
    "R6": 2.2, "R6-1": 3.0, "R6-2": 2.5, "R6A": 3.0, "R6B": 2.0, "R6D": 2.5, "R7-1": 3.44, "R7-2": 3.44, "R7-3": 5.0,
    "R7A": 4.0, "R7B": 3.0, "R7D": 4.66, "R7X": 5.0, "R8": 6.02, "R8A": 6.02, "R8B": 4.0, "R8X": 6.02,
    "R9": 7.52, "R9-1": 9.0, "R9A": 7.52, "R9D": 9.0, "R9X": 9.0, "R10": 10.0, "R10A": 10.0, "R10X": 10.0,
    "R11": 12.0, "R12": 15.0,
}
POST_QRS = {"R1-1": 1.0, "R1-2": 1.0, "R1-2A": 1.0, "R2": 1.0, "R2A": 1.0, "R2X": 1.0, "R3-1": 1.0, "R3-2": 1.0,
            "R3A": 1.0, "R3X": 1.0, "R4": 1.5, "R4-1": 1.5, "R4A": 1.5, "R4B": 1.5, "R5": 2.0, "R5A": 2.0, "R5B": 2.0,
            "R5D": 2.0}
POST_AFF = {"R6": 3.9, "R6-1": 3.9, "R6-2": 3.0, "R6A": 3.9, "R6B": 2.4, "R6D": 3.0, "R7-1": 5.01, "R7-2": 5.01,
            "R7-3": 6.0, "R7A": 5.01, "R7B": 3.9, "R7D": 5.6, "R7X": 6.0, "R8": 7.2, "R8A": 7.2, "R8B": 4.8, "R8X": 7.2,
            "R9": 9.02, "R9-1": 10.8, "R9A": 9.02, "R9D": 10.8, "R9X": 10.8, "R10": 12.0, "R10A": 12.0, "R10X": 12.0,
            "R11": 15.0, "R12": 18.0}
# Commercial-district residential equivalents: ZR 34-112 (pre: extraction B; post: extraction C). C1-1..C2-5 mapped as
# districts are context-dependent after the reform (34-111: R5 on qualifying sites in the GTZ, else R3-2) -> unsupported.
EQUIV_CONTEXT = {"C1-1", "C1-2", "C1-3", "C1-4", "C1-5", "C2-1", "C2-2", "C2-3", "C2-4", "C2-5"}
# Community-facility building classes (PLUTO BldgClass): education W, health I, religious M, asylums/homes N, cultural/
# assembly P (part), government Y. Used only as evidence for ZR 12-10 qualifying-residential-site paragraphs (a)(2)/(a)(3).
CF_CLASS = ("W", "I", "M", "N", "Y")
INNER_LISTED_CD = {"301", "302", "303", "306", "307", "308", "109", "110", "111", "401", "402", "403", "404", "108"}
# Article I Chapter 5 (conversions). Pre (15-01 as of 2/2/2011): Manhattan CDs 1-6, Brooklyn CDs 1, 2, 6, 8, Queens CDs 1, 2,
# buildings erected before 1961-12-15 (and pre-1977 south of Murray St in MN CD 1, approximated as all of MN CD 1, flagged).
# Post (15-01 as of 12/5/2024): buildings existing on 1990-12-31, in any district where residences are allowed.
CONV_PRE_CD = {"101", "102", "103", "104", "105", "106", "301", "302", "306", "308", "401", "402"}


def nb(x) -> np.ndarray:
    """Boolean numpy array with missing -> False."""
    return np.asarray(pd.Series(np.asarray(x, dtype=object)).fillna(False).astype(bool), dtype=bool)


def _norm_zone(s: pd.Series) -> pd.Series:
    return s.astype("string").str.upper().str.strip()


def equivalents(regime: str) -> dict:
    f = {"pre": "B_zr_2024_10_02", "post": "C_zr_2025_03_21"}[regime]
    d = pd.read_json(OUTPUTS / "zoning" / "extractions" / f"{f}.jsonl", lines=True, dtype=False)
    e = d[d.rule_name == "residential_equivalent_district"].drop_duplicates("district_scope", keep="last")
    return dict(zip(e.district_scope, e.value))


def rule_table() -> pd.DataFrame:
    rows = []
    for name, tab, src, sec in [("pre_std", PRE_STD, PRE_SRC, "23-141/23-142 (extraction B); 23-153 pp.221-222"),
                                ("pre_mih_max", PRE_MIH, PRE_SRC, "23-154(b) pp.223-224; 23-154(d)(2) p.226"),
                                ("pre_aff_outside_mih", PRE_AFF_OUTSIDE_MIH, PRE_SRC, "23-154(a) p.222-223"),
                                ("post_std", POST_STD, POST_SRC, "23-21, 23-22 (extraction C)"),
                                ("post_qrs", POST_QRS, POST_SRC, "23-21 qualifying residential sites (extraction C); 12-10 definition"),
                                ("post_qualifying_affordable", POST_AFF, POST_SRC, "23-22 (extraction C); 12-10 'qualifying affordable housing'")]:
        for k, v in tab.items():
            rows.append(dict(table=name, district=k, far=v, source=src, section=sec))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------------------------------------- inputs
def _points(df: pd.DataFrame) -> gpd.GeoDataFrame:
    ok = df.xcoord.notna() & (df.xcoord > 0)
    return gpd.GeoDataFrame(df[ok], geometry=gpd.points_from_xy(df.loc[ok, "xcoord"], df.loc[ok, "ycoord"]), crs=2263)


def _join(pts: gpd.GeoDataFrame, path, col: str | None, name: str) -> pd.Series:
    g = gpd.read_file(path).to_crs(2263)
    if col is None:
        g["_v"] = True
        col = "_v"
    j = gpd.sjoin(pts[["geometry"]], g[[col, "geometry"]], how="left", predicate="within")
    j = j[~j.index.duplicated()]
    return j[col].rename(name)


def load_lots() -> pd.DataFrame:
    cols = ["bbl", "boro", "cd", "bct2020", "zonedist1", "zonedist2", "overlay1", "overlay2", "spdist1", "histdist",
            "landmark", "bldgclass", "landuse", "lotarea", "bldgarea", "comarea", "resarea", "numbldgs", "unitsres",
            "unitstotal", "lottype", "yearbuilt", "xcoord", "ycoord", "condono", "lot"]
    p = pd.read_parquet(PROCESSED / "pluto_24v4.parquet", columns=cols)
    p = p[p.bbl.notna()].drop_duplicates("bbl").reset_index(drop=True)
    p["boro"] = p.boro.astype(str)
    bct = p.bct2020.dropna().astype("int64").astype(str)
    p["geoid20"] = pd.Series(pd.NA, index=p.index, dtype="string")
    p.loc[bct.index, "geoid20"] = "36" + bct.str[0].map(COUNTY) + bct.str[1:].str.zfill(6)
    p["cd"] = p.cd.astype("Int64").astype("string")
    for c in ["zonedist1", "zonedist2", "overlay1", "overlay2", "spdist1"]:
        p[c] = _norm_zone(p[c])
    pts = _points(p)
    p["tz_post"] = _join(pts, RAW / "dcp_transit_zones_2025" / "6ztr-wgff.geojson", "transtzone", "tz_post")
    p["gtz_qs"] = _join(pts, RAW / "dcp_greater_transit_zone_2025" / "vhqf-adkz.geojson", None, "gtz_qs").reindex(p.index).fillna(False).astype(bool)
    p["appendix_i"] = _join(pts, RAW / "dcp_appendix_i_transit_zones" / "dpnc-b2hd.geojson", None, "appendix_i").reindex(p.index).fillna(False).astype(bool)
    mih = gpd.read_file(RAW / "mih_areas" / "m79g-k9r4.geojson").to_crs(2263)
    mih["adopted"] = pd.to_datetime(mih["date_adopte"], errors="coerce")
    for nm, sel in [("mih_pre", mih.adopted <= ADOPTED), ("mih_after", mih.adopted > ADOPTED)]:
        g = mih[sel][["geometry"]].copy()
        g["_v"] = True
        j = gpd.sjoin(pts[["geometry"]], g, how="left", predicate="within")
        p[nm] = j[~j.index.duplicated()]["_v"].reindex(p.index).fillna(False).astype(bool)
    p["located"] = p.index.isin(pts.index)
    return p


def vesting_lots() -> pd.DataFrame:
    """Lots with a residential NB/alteration job permitted or filed before adoption and not complete by then (ZR 11-30s:
    work under a permit issued before an amendment may continue/vest; 27-132 pre-2024 affordable housing plans)."""
    h = pd.read_parquet(PROCESSED / "hdb_26q2_project.parquet",
                        columns=["job_number", "job_type", "bbl", "datefiled", "datepermit", "datecomplt", "job_status", "classaprop"])
    h = h[h.job_type.isin(["New Building", "Alteration"]) & h.bbl.notna()]
    open_at = h.datecomplt.isna() | (h.datecomplt > ADOPTED)
    permitted = (h.datepermit <= ADOPTED) & open_at
    filed_only = (h.datefiled <= ADOPTED) & (h.datepermit.isna() | (h.datepermit > ADOPTED)) & open_at
    out = pd.DataFrame({"bbl": pd.to_numeric(h.bbl, errors="coerce"), "vest_permit": permitted, "vest_filed": filed_only}).dropna(subset=["bbl"])
    out["bbl"] = out.bbl.astype("int64")
    return out.groupby("bbl")[["vest_permit", "vest_filed"]].any().reset_index()


# ---------------------------------------------------------------------------------------------------------- exposure
def compute(p: pd.DataFrame) -> pd.DataFrame:
    eq_pre, eq_post = equivalents("pre"), equivalents("post")
    z = p.zonedist1.fillna("")
    fam = z.str[0]
    notes = pd.Series([[] for _ in range(len(p))], index=p.index)

    def add(mask, msg):
        for i in p.index[mask]:
            notes.at[i].append(msg)

    r_pre = pd.Series(pd.NA, index=p.index, dtype="string")
    r_post = pd.Series(pd.NA, index=p.index, dtype="string")
    isr = fam.eq("R")
    r_pre[isr], r_post[isr] = z[isr], z[isr]
    isc = fam.eq("C") & ~z.isin(EQUIV_CONTEXT)
    r_pre[isc] = z[isc].map(eq_pre)
    r_post[isc] = z[isc].map(eq_post)
    no_res = fam.eq("M") | z.str.match(r"^C[78]")
    # ---- support flags (never imputed)
    unsup = pd.Series(False, index=p.index)
    reasons = {
        "no_location": ~p.located,
        "special_purpose_district": p.spdist1.notna(),
        "mixed_use_paired_district": z.str.contains("/", regex=False),
        "split_zoning_lot": p.zonedist2.notna(),
        "non_zoning_code": ~fam.isin(["R", "C", "M"]),
        "context_dependent_commercial_equivalent": z.isin(EQUIV_CONTEXT),
        "lot_area_missing": ~(p.lotarea > 0),
    }
    for k, m in reasons.items():
        m = m.fillna(True) if hasattr(m, "fillna") else m
        add(m & ~unsup, k)
        unsup |= m
    res_ok = ~no_res & ~unsup
    miss_pre = res_ok & ~r_pre.fillna("").isin(PRE_STD.keys())
    add(miss_pre, "pre_rule_not_tabulated")
    miss_post = res_ok & ~r_post.fillna("").isin(POST_STD.keys())
    add(miss_post & ~miss_pre, "post_rule_not_tabulated")
    mih = nb(p.mih_pre)
    miss_mih = res_ok & mih & ~(r_pre.fillna("").isin(PRE_MIH.keys()) & r_post.fillna("").isin(POST_AFF.keys()))
    add(miss_mih & ~miss_pre & ~miss_post, "mih_max_not_tabulated")
    unsup |= miss_pre | miss_post | miss_mih
    supported = ~unsup

    la = p.lotarea.fillna(0).to_numpy(float)
    ba = p.bldgarea.fillna(0).to_numpy(float)
    far_pre_std = r_pre.map(PRE_STD).astype(float).to_numpy()
    far_post_std = r_post.map(POST_STD).astype(float).to_numpy()
    far_pre_mih = r_pre.map(PRE_MIH).astype(float).to_numpy()
    far_post_aff = r_post.map(POST_AFF).astype(float).to_numpy()
    far_post_qrs = r_post.map(POST_QRS).astype(float).to_numpy()
    cdv = p.cd.fillna("").to_numpy(object)
    # MIH R6 in Bronx CD 9 / Queens CD 14 -> 3.6; R7-2 in Brooklyn CD 5 mapped before 2016-04-20 -> 3.6 (not resolved
    # by mapping date here: flagged)
    far_pre_mih = np.where((r_pre.fillna("").to_numpy(object) == "R6") & np.isin(cdv, ["209", "414"]), 3.6, far_pre_mih)
    bk5 = mih & (r_pre.fillna("").to_numpy(object) == "R7-2") & (cdv == "305")
    add(pd.Series(bk5, index=p.index), "bk_cd5_r7-2_mih_mapping_date_unresolved")
    nores = nb(no_res)
    # ---- qualifying residential sites (R1-R5; ZR 12-10)
    low = nb(r_post.fillna("").isin(POST_QRS.keys())) & ~nb(unsup)
    r12 = nb(r_post.fillna("").str.match(r"^R[12]"))
    in_gtz = nb(p.gtz_qs)
    corner = nb(p.lottype.astype("string").eq("3"))
    big = la >= 5000
    cf = nb(p.bldgclass.fillna("").str[0].isin(CF_CLASS))
    a1 = low & in_gtz & big & ~r12
    a2 = low & in_gtz & cf
    a3 = low & ~in_gtz & big & cf
    qrs_yes = a1 & corner | a2 | a3
    qrs_unknown = a1 & ~corner & ~qrs_yes          # wide-street frontage not measured
    ov = p.overlay1.fillna("").str.match(r"^C[12]") | p.overlay2.fillna("").str.match(r"^C[12]")
    town_cand = low & nb(ov) | (low & nb(fam.eq("C")))
    tod = pd.array(np.where(qrs_yes, True, False), dtype="boolean")
    tod[qrs_unknown & ~qrs_yes] = pd.NA
    town = pd.array(np.where(town_cand, pd.NA, False), dtype="boolean")
    # ---- effective FAR pre / post (MIH areas: the mandatory-affordable maximum on both sides)
    far_pre_eff = np.where(mih, far_pre_mih, far_pre_std)
    far_post_unres = np.where(mih, far_post_aff, far_post_std)
    # QRS FAR counts as unrestricted up to 50,000 sq ft of permitted residential floor area; above that, the floor area beyond
    # FAR/1.2 must be affordable (ZR 12-10, closing paragraph) -> reported in the affordable channel
    qrs_far = np.where(qrs_yes, far_post_qrs, np.nan)
    qrs_small = qrs_yes & (far_post_qrs * la <= 50000)
    far_post_unres = np.where(qrs_small, far_post_qrs, far_post_unres)
    far_post_unres = np.where(qrs_yes & ~qrs_small, far_post_qrs / 1.2, far_post_unres)
    far_post_uap = np.where(mih, far_post_aff, np.where(np.isnan(far_post_aff), far_post_unres, far_post_aff))
    far_post_uap = np.where(qrs_yes & ~qrs_small, far_post_qrs, far_post_uap)
    pre_aff_r10 = r_pre.map(PRE_AFF_OUTSIDE_MIH).astype(float).to_numpy()
    far_pre_aff_eff = np.where(~mih & ~np.isnan(pre_aff_r10), pre_aff_r10, far_pre_eff)
    for a in (far_pre_eff, far_post_unres, far_post_uap, far_pre_aff_eff):
        a[nores] = 0.0
    cap = lambda f: np.clip(f * la - ba, 0, None)
    out = pd.DataFrame({
        "bbl": pd.to_numeric(p.bbl, errors="coerce").astype("int64"), "geoid20": p.geoid20, "boro": p.boro, "cd": p.cd, "zonedist1": p.zonedist1,
        "supported": nb(supported), "residential_permitted": ~nores,
        "res_district_pre": r_pre, "res_district_post": r_post, "mih_area_pre": mih, "mih_area_adopted_after_coy": p.mih_after.to_numpy(),
        "lotarea": la, "bldgarea": ba,
        "far_pre_effective": far_pre_eff, "far_pre_affordable_max": far_pre_aff_eff,
        "far_post_unrestricted": far_post_unres, "far_post_uap_or_mih": far_post_uap,
        "cap_pre_sqft": cap(far_pre_eff), "cap_pre_affordable_sqft": cap(far_pre_aff_eff),
        "cap_post_unrestricted_sqft": cap(far_post_unres), "cap_post_uap_sqft": cap(far_post_uap),
        "qrs_status": np.select([qrs_yes, qrs_unknown, low], ["eligible", "unknown_wide_street", "not_eligible"], "not_low_density"),
        "qrs_far": qrs_far, "tod_eligible": tod, "town_center_candidate": town_cand, "town_center_eligible": town,
        "transit_zone_post": p.tz_post.astype("string"), "transit_zone_pre_appendix_i": p.appendix_i.to_numpy(),
        "in_greater_transit_zone_qs": in_gtz,
    })
    # UAP affordable obligation: share of the UAP/qualifying floor area that must be affordable (outside MIH areas);
    # MIH areas: option-dependent 20-30% of residential floor area under both texts -> missing (not imputed)
    with np.errstate(invalid="ignore", divide="ignore"):
        uap_share = np.where(~mih & (far_post_aff > far_post_std), (far_post_aff - far_post_std) / far_post_aff, np.nan)
    uap_share = np.where(qrs_yes & ~qrs_small, 1 - 1 / 1.2, uap_share)
    out["uap_affordable_share"] = uap_share
    # parking channel (category; numeric requirements by district not computed)
    tz = out.transit_zone_post.fillna("")
    out["parking_change"] = np.select(
        [tz.eq("Manhattan Core and Long Island City Parking Areas"), tz.eq("Inner Transit Zone"),
         tz.eq("Outer Transit Zone"), tz.eq("Special 25-241 Parking Provisions"), tz.eq("Beyond the Greater Transit Zone")],
        ["none_before_none_after", "requirements_eliminated", "requirements_reduced", "special_25-241_unchanged",
         "requirements_remain_beyond_gtz"], "unknown_location")
    # ADUs: lots with a one- or two-family residence (BldgClass A*/B*) where residences are permitted
    onetwo = nb(p.bldgclass.fillna("").str[0].isin(["A", "B"]))
    out["adu_eligible"] = pd.array(np.where(onetwo & ~nores & nb(supported), True, False), dtype="boolean")
    out.loc[onetwo & ~nb(supported), "adu_eligible"] = pd.NA
    hist = nb(p.histdist.notna())
    ld_contextual = nb(r_post.fillna("").isin(["R1-2A", "R2A", "R3A"]))
    out["adu_backyard_restricted"] = onetwo & (hist | (ld_contextual & ~in_gtz))
    # conversions (Article I Chapter 5 eligibility)
    yb = p.yearbuilt.where(p.yearbuilt > 1700).to_numpy(float)
    nonres_space = nb(p.comarea.fillna(0) > 0) | ~nb(p.bldgclass.fillna("").str[0].isin(["A", "B", "C", "D", "R", "S", "V"]))
    built = ba > 0
    post_conv = built & nonres_space & ~nores & (yb <= 1990)
    pre_conv = built & nonres_space & ~nores & np.isin(cdv, list(CONV_PRE_CD)) & ((yb < 1961) | ((cdv == "101") & (yb < 1977)))
    out["conversion_eligible"] = pd.array(np.where(np.isnan(yb) & built & nonres_space, pd.NA, post_conv), dtype="boolean")
    out["conversion_newly_eligible"] = post_conv & ~pre_conv
    out["conversion_pre_eligible"] = pre_conv
    # vesting
    v = vesting_lots()
    out = out.merge(v, on="bbl", how="left")
    out[["vest_permit", "vest_filed"]] = out[["vest_permit", "vest_filed"]].fillna(False)
    flags = notes.apply(lambda l: ";".join(l)).to_numpy()
    hi = ["R6", "R6A", "R6B", "R7-1", "R7-2", "R7A", "R7D", "R7X", "R8", "R8A", "R8X", "R9", "R9A", "R9D", "R9X"]
    e1 = np.where(out.mih_area_adopted_after_coy, "rezoned_to_MIH_after_coy(confound)", "")
    e2 = np.where(out.qrs_status.eq("unknown_wide_street"), "qrs_wide_street_unmeasured", "")
    e3 = np.where(~out.mih_area_pre & nb(out.res_district_pre.fillna("").isin(hi)), "appendix_F_IH_designated_area_unmapped", "")
    extra = [";".join(x for x in t if x) for t in zip(e1, e2, e3)]
    out["coverage_note"] = [";".join([a for a in (f, x) if a]) for f, x in zip(flags, extra)]
    # unsupported lots never carry capacity numbers
    capcols = ["far_pre_effective", "far_pre_affordable_max", "far_post_unrestricted", "far_post_uap_or_mih", "cap_pre_sqft",
               "cap_pre_affordable_sqft", "cap_post_unrestricted_sqft", "cap_post_uap_sqft", "uap_affordable_share", "qrs_far"]
    out.loc[~out.supported, capcols] = np.nan
    return out


def build():
    p = load_lots()
    e = compute(p)
    e.to_parquet(OUT / "coy_exposure_lots.parquet", index=False)
    rule_table().to_csv(OUT / "rule_table.csv", index=False)
    s = e.supported
    unsup = e[~s].assign(reason=e.loc[~s, "coverage_note"].str.split(";").str[0])
    ut = unsup.groupby("reason").agg(lots=("bbl", "size"), lot_area_sqft=("lotarea", "sum")).sort_values("lots", ascending=False)
    ut["share_of_lots"] = ut.lots / len(e)
    ut.to_csv(OUT / "unsupported_cases.csv")
    sup = e[s & e.residential_permitted]
    d_unres = sup.cap_post_unrestricted_sqft - sup.cap_pre_sqft
    d_uap = sup.cap_post_uap_sqft - sup.cap_pre_affordable_sqft
    cov = dict(
        lots=int(len(e)), supported_lots=int(s.sum()), supported_share=float(s.mean()),
        supported_lot_area_share=float(e.loc[s, "lotarea"].sum() / e.lotarea.sum()),
        residential_permitted_supported=int(len(sup)),
        unrestricted=dict(lots_gain=int((d_unres > 0).sum()), lots_loss=int((d_unres < 0).sum()),
                          added_sqft=float(d_unres.clip(lower=0).sum()), lost_sqft=float(-d_unres.clip(upper=0).sum()),
                          added_units_at_1000sf=float(d_unres.sum() / 1000)),
        uap_or_mih=dict(lots_gain=int((d_uap > 0).sum()), added_sqft=float(d_uap.clip(lower=0).sum()),
                        added_units_at_1000sf=float(d_uap.sum() / 1000),
                        mean_affordable_share=float(sup.uap_affordable_share.mean())),
        qrs=sup.qrs_status.value_counts().to_dict(),
        tod_eligible=int(sup.tod_eligible.fillna(False).sum()), tod_unknown=int(sup.tod_eligible.isna().sum()),
        town_center_candidates=int(sup.town_center_candidate.sum()),
        parking=e.parking_change.value_counts().to_dict(),
        adu_eligible=int(e.adu_eligible.fillna(False).sum()), adu_unknown=int(e.adu_eligible.isna().sum()),
        adu_backyard_restricted=int(e.adu_backyard_restricted.sum()),
        conversion_eligible=int(e.conversion_eligible.fillna(False).sum()),
        conversion_newly_eligible=int(e.conversion_newly_eligible.sum()),
        vest_permit_lots=int(e.vest_permit.sum()), vest_filed_lots=int(e.vest_filed.sum()),
        mih_pre_lots=int(e.mih_area_pre.sum()), mih_after_coy_lots=int(e.mih_area_adopted_after_coy.sum()),
        cross_check_tz_vs_pluto26v3=_tz_crosscheck(e),
        physical_state="PLUTO 24v4 (released 2024-12-23)", pre_rules=PRE_SRC, post_rules=POST_SRC,
    )
    (OUT / "coverage.json").write_text(json.dumps(cov, indent=2, default=str))
    by_boro = sup.assign(d_unres=d_unres, d_uap=d_uap).groupby("boro").agg(
        lots=("bbl", "size"), d_unres_sqft=("d_unres", "sum"), d_uap_sqft=("d_uap", "sum"),
        qrs_eligible=("qrs_status", lambda s: int((s == "eligible").sum())))
    by_boro.to_csv(OUT / "exposure_by_borough.csv")
    print(json.dumps(cov, indent=2, default=str))
    print(ut.to_string())
    print(by_boro.to_string())


def _tz_crosscheck(e: pd.DataFrame) -> dict:
    p = pd.read_parquet(PROCESSED / "pluto_26v3.parquet", columns=["bbl", "trnstzone"]).drop_duplicates("bbl")
    p["bbl"] = pd.to_numeric(p.bbl, errors="coerce").astype("Int64")
    m = e[["bbl", "transit_zone_post"]].merge(p, on="bbl")
    m = m[m.trnstzone.notna() & m.transit_zone_post.notna()]
    return dict(lots_compared=int(len(m)), agreement=float((m.trnstzone == m.transit_zone_post).mean()))


# ---------------------------------------------------------------------------------------------------------- retro look
def retro():
    """Descriptive, class E: new-building permits (events, proposed units) per million sq ft of origin lot area, before vs
    after adoption, by exposure channel. NOT a causal estimate (citywide before/after; 485-x and the 421-a lapse coincide;
    anticipation from 2022-2024 public review; post-reform MIH rezonings)."""
    e = pd.read_parquet(OUT / "coy_exposure_lots.parquet")
    h = pd.read_parquet(PROCESSED / "hdb_26q2_project.parquet",
                        columns=["job_number", "job_type", "bbl", "datepermit", "classaprop", "job_status"])
    nb = h[(h.job_type == "New Building") & (h.classaprop.fillna(0) >= 1) & h.datepermit.notna() & h.bbl.notna()].copy()
    nb["bbl"] = pd.to_numeric(nb.bbl, errors="coerce")
    nb = nb.dropna(subset=["bbl"]).astype({"bbl": "int64"})
    windows = {"pre_2023H1_2024H2": ("2023-07-01", "2024-12-04"), "post_2024-12-05_2026H1": ("2024-12-05", "2026-06-30")}
    s = e[e.supported & e.residential_permitted].copy()
    d_unres = s.cap_post_unrestricted_sqft - s.cap_pre_sqft
    d_uap = s.cap_post_uap_sqft - s.cap_pre_affordable_sqft
    groups = {
        "unrestricted_capacity_gain": d_unres > 0,
        "no_unrestricted_gain": d_unres <= 0,
        "uap_or_mih_gain_only": (d_uap > 0) & (d_unres <= 0),
        "qrs_eligible": s.qrs_status.eq("eligible"),
        "qrs_unknown_wide_street": s.qrs_status.eq("unknown_wide_street"),
        "parking_eliminated_inner_tz": s.parking_change.eq("requirements_eliminated"),
        "parking_reduced_outer_tz": s.parking_change.eq("requirements_reduced"),
        "parking_remain_beyond_gtz": s.parking_change.eq("requirements_remain_beyond_gtz"),
        "conversion_newly_eligible": s.conversion_newly_eligible,
        "mih_area_pre": s.mih_area_pre,
        "all_supported": pd.Series(True, index=s.index),
    }
    rows = []
    for wname, (a, b) in windows.items():
        w = nb[(nb.datepermit >= a) & (nb.datepermit <= b)]
        yrs = (pd.Timestamp(b) - pd.Timestamp(a)).days / 365.25
        ev = w.groupby("bbl").agg(events=("job_number", "size"), units=("classaprop", "sum"))
        for g, m in groups.items():
            lots = s[m.to_numpy()]
            j = lots[["bbl", "lotarea"]].merge(ev, on="bbl", how="left").fillna({"events": 0, "units": 0})
            area_m = lots.lotarea.sum() / 1e6
            rows.append(dict(window=wname, years=round(yrs, 2), group=g, lots=len(lots), lot_area_msf=area_m,
                             events=int(j.events.sum()), units=float(j.units.sum()),
                             events_per_msf_yr=j.events.sum() / area_m / yrs if area_m else np.nan,
                             units_per_msf_yr=j.units.sum() / area_m / yrs if area_m else np.nan,
                             events_per_1000_lots_yr=1000 * j.events.sum() / max(len(lots), 1) / yrs))
    r = pd.DataFrame(rows)
    piv = r.pivot(index="group", columns="window", values="units_per_msf_yr")
    piv["post_over_pre"] = piv.iloc[:, 0] / piv.iloc[:, 1] if piv.columns[0].startswith("post") else piv.iloc[:, 1] / piv.iloc[:, 0]
    r.to_csv(OUT / "retro_descriptive.csv", index=False)
    piv.to_csv(OUT / "retro_units_rate_ratio.csv")
    print(r.to_string())
    print(piv.to_string())


if __name__ == "__main__":
    {"build": build, "retro": retro}[sys.argv[1]]()
