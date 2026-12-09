"""Ingest cached raw files into typed Parquet.

* PLUTO vintages -> data/processed/pluto_<v>.parquet (one row per tax lot as published in that vintage)
* Housing Database releases -> data/processed/hdb_<release>.parquet (one row per DOB job)
Raw zips are never modified. BBLs are normalized to 10-digit strings; original fields are retained.
"""
from __future__ import annotations

import io
import json
import sys
import zipfile

import numpy as np
import pandas as pd

from .paths import PROCESSED, RAW

BORO_LETTER = {"MN": "1", "BX": "2", "BK": "3", "QN": "4", "SI": "5"}
BORO_FIPS = {"1": "061", "2": "005", "3": "047", "4": "081", "5": "085"}

PLUTO_KEEP = [
    "borough", "block", "lot", "bbl", "cd", "ct2010", "tract2010", "bct2020", "council", "zipcode",
    "zonedist1", "zonedist2", "zonedist3", "zonedist4", "overlay1", "overlay2", "spdist1", "spdist2", "spdist3",
    "ltdheight", "splitzone", "bldgclass", "landuse", "ownertype", "lotarea", "bldgarea", "comarea", "resarea",
    "numbldgs", "numfloors", "unitsres", "unitstotal", "lotfront", "lotdepth", "irrlotcode", "lottype",
    "assessland", "assesstot", "exempttot", "yearbuilt", "yearalter1", "yearalter2", "histdist", "landmark",
    "builtfar", "residfar", "commfar", "facilfar", "condono", "appbbl", "appdate", "xcoord", "ycoord",
    "latitude", "longitude", "edesignum", "version", "affresfar", "trnstzone", "mih_opt1", "mih_opt2",
    "mih_opt3", "mih_opt4", "plutomapid",
]
NUMERIC = ["lotarea", "bldgarea", "comarea", "resarea", "numbldgs", "numfloors", "unitsres", "unitstotal",
           "lotfront", "lotdepth", "assessland", "assesstot", "exempttot", "yearbuilt", "yearalter1", "yearalter2",
           "builtfar", "residfar", "commfar", "facilfar", "xcoord", "ycoord", "latitude", "longitude", "affresfar"]


def norm_bbl(boro, block, lot) -> pd.Series:
    b = pd.Series(boro).astype(str).str.strip().map(lambda x: BORO_LETTER.get(x, x))
    blk = pd.to_numeric(pd.Series(block), errors="coerce")
    lt = pd.to_numeric(pd.Series(lot), errors="coerce")
    ok = b.isin(list("12345")) & blk.between(1, 99999) & lt.between(1, 9999)
    out = b + blk.fillna(0).astype(int).astype(str).str.zfill(5) + lt.fillna(0).astype(int).astype(str).str.zfill(4)
    return out.where(ok, None)


def norm_bbl_str(s: pd.Series) -> pd.Series:
    """Normalize a BBL-like field (int, float-string, '1000010010.0') to 10 digits; invalid -> None."""
    x = pd.Series(s).astype(str).str.strip().str.replace(r"\.0+$", "", regex=True)
    x = x.where(x.str.fullmatch(r"\d{10}"), None)
    ok = x.notna() & x.str[0].isin(list("12345")) & (x.str[1:6] != "00000") & (x.str[6:] != "0000")
    return x.where(ok, None)


def _read_zip_csv(zpath, member_pattern: str, **kw) -> pd.DataFrame:
    with zipfile.ZipFile(zpath) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".csv") and member_pattern.lower() in n.lower()]
        allcsv = [n for n in z.namelist() if n.lower().endswith(".csv")]
        if len(names) != 1 and member_pattern == "pluto" and len(allcsv) == 5:  # pre-2018v2 archives: one csv per borough
            parts = []
            for n in sorted(allcsv):
                with z.open(n) as f:
                    parts.append(pd.read_csv(io.TextIOWrapper(f, encoding="latin-1"), dtype=str, low_memory=False, **kw))
            return pd.concat(parts, ignore_index=True), "+".join(n.split("/")[-1] for n in sorted(allcsv))
        if len(names) != 1:
            raise ValueError(f"{zpath}: expected one csv matching {member_pattern}, got {names}")
        with z.open(names[0]) as f:
            return pd.read_csv(io.TextIOWrapper(f, encoding="latin-1"), dtype=str, low_memory=False, **kw), names[0]


def ingest_pluto(v: str) -> pd.DataFrame:
    out = PROCESSED / f"pluto_{v}.parquet"
    if out.exists():
        return pd.read_parquet(out)
    zpath = next((RAW / f"pluto_{v}").glob("*.zip"))
    df, member = _read_zip_csv(zpath, "pluto", usecols=lambda c: c.lower() in PLUTO_KEEP)
    df.columns = [c.lower() for c in df.columns]
    df = df.mask(df.apply(lambda col: col.str.fullmatch(r"\s*")).fillna(False))  # 15v1/17v1 write empty fields as blanks
    for c in PLUTO_KEEP:
        if c not in df.columns:
            df[c] = None
    df["boro"] = df["borough"].str.strip().map(lambda x: BORO_LETTER.get(x, x))
    df["bbl_orig"] = df["bbl"]
    df["bbl"] = norm_bbl(df["boro"], df["block"], df["lot"])
    df["appbbl"] = norm_bbl_str(df["appbbl"])
    for c in NUMERIC:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    if df["latitude"].isna().all():  # 19v2 has only State Plane (EPSG:2263) coordinates
        from pyproj import Transformer
        t = Transformer.from_crs(2263, 4326, always_xy=True)
        m = df["xcoord"].notna() & df["ycoord"].notna() & (df["xcoord"] > 0)
        lon, lat = t.transform(df.loc[m, "xcoord"].values, df.loc[m, "ycoord"].values)
        df.loc[m, "longitude"], df.loc[m, "latitude"] = lon, lat
        df["latlon_source"] = np.where(m, "derived_from_xycoord_epsg2263", None)
    else:
        df["latlon_source"] = np.where(df["latitude"].notna(), "pluto_latitude_longitude", None)
    # 2010 tract GEOID (for ACS vintages on 2010 geography)
    ct = df["ct2010"].astype(str).str.strip()
    ct6 = ct.str.split(".").map(lambda p: (p[0].zfill(4) + (p[1].ljust(2, "0") if len(p) > 1 else "00"))
                                 if isinstance(p, list) and p[0] not in ("", "nan", "None") else None)
    df["geoid10"] = np.where(ct6.notna(), "36" + df["boro"].map(BORO_FIPS).fillna("") + ct6.fillna(""), None)
    if df["bct2020"].notna().any():
        b = df["bct2020"].astype(str).str.replace(r"\.0+$", "", regex=True)
        df["geoid20_pluto"] = np.where(b.str.fullmatch(r"\d{7}"), "36" + b.str[0].map(BORO_FIPS).fillna("") + b.str[1:], None)
    else:
        df["geoid20_pluto"] = None
    df["pluto_version"] = v
    df["source_member"] = member
    dups = df["bbl"].duplicated(keep=False) & df["bbl"].notna()
    df["dup_bbl_in_vintage"] = dups
    df.to_parquet(out, index=False)
    return df


HDB_KEEP = ["Job_Number", "Job_Type", "ResidFlag", "NonresFlag", "Job_Status", "CompltYear", "PermitYear",
            "ClassAInit", "ClassAProp", "ClassANet", "HPDAffrdbl", "UnitsCO", "Units_CO", "Boro", "BIN", "BBL",
            "Occ_Init", "Occ_Prop", "Bldg_Class", "Job_Desc", "DateFiled", "DatePermit", "DateLstUpd", "DateComplt",
            "ZoningDst1", "ZoningDst2", "ZoningDst3", "SpeclDst1", "SpeclDst2", "Landmark", "FloorsInit",
            "FloorsProp", "Enlargemnt", "Ownership", "BCT2020", "BCT2010", "Latitude", "Longitude", "GeomSource",
            "DCPEdited", "Version", "Job_Inactive", "HPD_id", "HPD_jobrelate"]


def ingest_hdb(source_id: str, member: str) -> pd.DataFrame:
    rel = source_id.replace("hdb_", "")
    out = PROCESSED / f"hdb_{rel}.parquet"
    if out.exists():
        return pd.read_parquet(out)
    zpath = next((RAW / source_id).glob("*.zip"))
    df, mem = _read_zip_csv(zpath, member)
    keep = [c for c in df.columns if c in HDB_KEEP or c.lower() == "job_inactive"]
    df = df[keep].copy()
    if "UnitsCO" in df.columns and "Units_CO" not in df.columns:
        df = df.rename(columns={"UnitsCO": "Units_CO"})
    df.columns = [c.lower() for c in df.columns]
    df["bbl_orig"] = df["bbl"]
    df["bbl"] = norm_bbl_str(df["bbl"])
    for c in ["classainit", "classaprop", "classanet", "hpdaffrdbl", "units_co", "floorsinit", "floorsprop",
              "latitude", "longitude"]:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    for c in ["datefiled", "datepermit", "datelstupd", "datecomplt"]:
        df[c] = pd.to_datetime(df[c], errors="coerce")
    df["hdb_release"] = rel
    df["source_member"] = mem
    df.to_parquet(out, index=False)
    return df


PLUTO_VINTAGES = ["19v2", "20v8", "22v3", "23v3", "24v4", "26v3"]  # 23v3: holdout 2024 only
FORECAST_VINTAGES = ["25v3"]  # phase 2: locked 2026-01-01 confirmation forecast only
EVENT_STUDY_VINTAGES = ["14v2", "15v1", "16v1", "16v2", "17v1", "18v1", "18v2_1", "21v3"]  # rezoning event study only
HDB_RELEASES = {  # source id -> csv member to read (project-level, inactive included where provided)
    "hdb_26q2_project": "HousingDB_post2010_inactive_included",
    "hdb_20q2_full": "housingdb.csv",
    "hdb_20q4_full": "HousingDB_post2010",
    "hdb_22q2_full": "HousingDB_post2010",
    "hdb_24q2_full": "HousingDB_post2010_inactive_included",
    "hdb_25q2_full": "HousingDB_post2010_inactive_included",  # phase 2: information set of 2026-01-01
}


def main(which: list[str] | None = None) -> None:
    summary = {}
    for v in PLUTO_VINTAGES + EVENT_STUDY_VINTAGES + FORECAST_VINTAGES:
        if which and f"pluto_{v}" not in which:
            continue
        d = ingest_pluto(v)
        summary[f"pluto_{v}"] = dict(rows=len(d), bbl_null=int(d.bbl.isna().sum()), dup_bbl=int(d.dup_bbl_in_vintage.sum()),
                                     latlon_null=int(d.latitude.isna().sum()))
        print(f"pluto_{v}", summary[f"pluto_{v}"], flush=True)
    for sid, mem in HDB_RELEASES.items():
        if which and sid not in which:
            continue
        d = ingest_hdb(sid, mem)
        summary[sid] = dict(rows=len(d), job_dupes=int(d.job_number.duplicated().sum()), bbl_null=int(d.bbl.isna().sum()))
        print(sid, summary[sid], flush=True)
    (PROCESSED / "ingest_summary.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:] or None)
