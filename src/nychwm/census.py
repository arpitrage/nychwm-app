"""ACS 5-year tract data from the Census Bureau's official summary files.

The Census Data API now redirects keyless requests to missing_key.html (observed 2026-12-07), and no
key is configured, so we use the official FTP summary files instead (same estimates).

Release dates (public) are recorded so features respect publication lags:
  2014-2018 ACS5 -> released 2019-12-19 (2010 tracts)  : usable at origin 2020-01-01
  2015-2019 ACS5 -> released 2020-12-10 (2010 tracts)  : usable at origin 2021-01-01
  2017-2021 ACS5 -> released 2022-12-08 (2020 tracts)  : usable at origin 2023-01-01
  2019-2023 ACS5 -> released 2024-12-12 (2020 tracts)  : usable at origin 2025-01-01
  2020-2024 ACS5 -> released 2025-12 (2020 tracts)     : scenario initialization only
ACS rents are period estimates of contract/gross rent for the existing occupied rental stock,
NOT annual asking rents; dollars are in the final survey year's dollars.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json

import pandas as pd
import requests

from .paths import MANIFEST_JSONL, PROCESSED, RAW

COUNTIES = {"061": "1", "005": "2", "047": "3", "081": "4", "085": "5"}
VARS = {
    "B01003_001E": "pop",
    "B25001_001E": "hu_total",
    "B25002_002E": "hu_occupied",
    "B25002_003E": "hu_vacant",
    "B25003_002E": "occ_owner",
    "B25003_003E": "occ_renter",
    "B25004_002E": "vac_for_rent",
    "B25004_003E": "vac_rented_not_occ",
    "B25064_001E": "med_gross_rent",
    "B25064_001M": "med_gross_rent_moe",
    "B19013_001E": "med_hh_income",
    "B19013_001M": "med_hh_income_moe",
    "B25077_001E": "med_home_value",
    "B25035_001E": "med_year_built",
}
RELEASES = {  # end year -> (published date, tract vintage)
    2018: ("2019-12-19", 2010),
    2019: ("2020-12-10", 2010),
    2021: ("2022-12-08", 2020),
    2022: ("2023-12-07", 2020),  # holdout origin 2024 only (Census 2022 release schedule)
    2023: ("2024-12-12", 2020),
    2024: ("2025-12-11", 2020),
}


TABLE_LINES = {  # (table, line) -> name ; estimate unless noted
    ("B01003", 1): "pop", ("B25001", 1): "hu_total", ("B25002", 2): "hu_occupied", ("B25002", 3): "hu_vacant",
    ("B25003", 2): "occ_owner", ("B25003", 3): "occ_renter", ("B25004", 2): "vac_for_rent",
    ("B25004", 3): "vac_rented_not_occ", ("B25064", 1): "med_gross_rent", ("B19013", 1): "med_hh_income",
    ("B25077", 1): "med_home_value", ("B25035", 1): "med_year_built",
}
MOE_LINES = {("B25064", 1): "med_gross_rent_moe", ("B19013", 1): "med_hh_income_moe"}
SF = "https://www2.census.gov/programs-surveys/acs/summary_file"


def _get(url: str, dest) -> None:
    """Download once to the raw cache and log the access result."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        return
    r = requests.get(url, timeout=600, stream=True)
    rec = {"source_id": f"acs5_sf:{dest.name}", "url": url, "http_status": r.status_code,
           "retrieved_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "last_modified": r.headers.get("Last-Modified")}
    if r.status_code != 200:
        rec.update(access_result="failed")
        open(MANIFEST_JSONL, "a").write(json.dumps(rec) + "\n")
        raise RuntimeError(rec)
    h = hashlib.sha256()
    tmp = dest.with_suffix(dest.suffix + ".part")
    with open(tmp, "wb") as f:
        for ch in r.iter_content(1 << 20):
            f.write(ch); h.update(ch)
    tmp.rename(dest)
    rec.update(access_result="ok", bytes=dest.stat().st_size, sha256=h.hexdigest())
    open(MANIFEST_JSONL, "a").write(json.dumps(rec) + "\n")


def _table_based(year: int) -> pd.DataFrame:
    """2021+ releases: table-based summary file (pipe-delimited, all US geographies)."""
    out = None
    for table in sorted({t for t, _ in TABLE_LINES}):
        dest = RAW / "acs5" / str(year) / f"acsdt5y{year}-{table.lower()}.dat"
        _get(f"{SF}/{year}/table-based-SF/data/5YRData/acsdt5y{year}-{table.lower()}.dat", dest)
        d = pd.read_csv(dest, sep="|", dtype=str)
        d = d[d["GEO_ID"].str.startswith("1400000US36") & d["GEO_ID"].str[11:14].isin(list(COUNTIES))]
        cols = {"GEO_ID": "geo"}
        for (t, ln), nm in TABLE_LINES.items():
            if t == table:
                cols[f"{t}_E{ln:03d}"] = nm
        for (t, ln), nm in MOE_LINES.items():
            if t == table:
                cols[f"{t}_M{ln:03d}"] = nm
        d = d[list(cols)].rename(columns=cols)
        out = d if out is None else out.merge(d, on="geo", how="outer")
    out["geoid"] = out["geo"].str[9:]
    return out.drop(columns="geo")


def _sequence_based(year: int) -> pd.DataFrame:
    """2018/2019 releases: sequence-based state summary file (tracts & block groups only)."""
    import io, zipfile
    zdest = RAW / "acs5" / str(year) / "NewYork_Tracts_Block_Groups_Only.zip"
    _get(f"{SF}/{year}/data/5_year_by_state/NewYork_Tracts_Block_Groups_Only.zip", zdest)
    ldest = RAW / "acs5" / str(year) / "ACS_5yr_Seq_Table_Number_Lookup.txt"
    _get(f"{SF}/{year}/documentation/user_tools/ACS_5yr_Seq_Table_Number_Lookup.txt", ldest)
    lk = pd.read_csv(ldest, dtype=str, encoding="latin-1")
    lk.columns = [c.strip() for c in lk.columns]
    tcol, scol, lcol, pcol = "Table ID", "Sequence Number", "Line Number", "Start Position"
    need = {}
    items = [(t, ln, nm, False) for (t, ln), nm in TABLE_LINES.items()] + \
            [(t, ln, nm, True) for (t, ln), nm in MOE_LINES.items()]
    for t, ln, nm, moe in items:
        rows = lk[lk[tcol] == t]
        seq = int(rows[scol].iloc[0])
        start = int(rows[pcol].dropna().iloc[0])
        lines = rows[pd.to_numeric(rows[lcol], errors="coerce").notna()]
        lines = lines[pd.to_numeric(lines[lcol], errors="coerce") == lines[lcol].astype(float).apply(int)]
        order = [int(float(x)) for x in lines[lcol]]
        col_idx = start - 1 + order.index(ln)  # 0-based column in the sequence file
        need[nm] = (seq, col_idx, moe)
    z = zipfile.ZipFile(zdest)
    geo_name = [n for n in z.namelist() if n.lower().startswith(f"g{year}5ny") and n.lower().endswith(".csv")][0]
    geo = pd.read_csv(z.open(geo_name), header=None, dtype=str, encoding="latin-1")
    geo = geo[[2, 4, 48]].rename(columns={2: "sumlev", 4: "logrecno", 48: "geoid_full"})
    geo = geo[geo["sumlev"] == "140"]
    out = geo.copy()
    for nm, (seq, ci, is_moe) in need.items():
        pref = "m" if is_moe else "e"
        fn = f"{pref}{year}5ny{seq:04d}000.txt"
        d = pd.read_csv(z.open(fn), header=None, dtype=str, encoding="latin-1")
        d = d[[5, ci]].rename(columns={5: "logrecno", ci: nm})
        out = out.merge(d, on="logrecno", how="left")
    out["geoid"] = out["geoid_full"].str[7:]
    out = out[out["geoid"].str[2:5].isin(list(COUNTIES))]
    return out.drop(columns=["sumlev", "logrecno", "geoid_full"])


def fetch_year(year: int) -> pd.DataFrame:
    df = _sequence_based(year) if year < 2021 else _table_based(year)
    names = list(TABLE_LINES.values()) + list(MOE_LINES.values())
    for v in names:
        df[v] = pd.to_numeric(df[v], errors="coerce")
        df.loc[df[v] < -1e5, v] = pd.NA  # Census jam values (-666666666 etc.) -> missing
    df["acs_end_year"] = year
    df["acs_published"] = RELEASES[year][0]
    df["tract_vintage"] = RELEASES[year][1]
    return df[["geoid", "acs_end_year", "acs_published", "tract_vintage"] + names]


def main() -> None:
    allf = [fetch_year(y) for y in RELEASES]
    df = pd.concat(allf, ignore_index=True)
    df.to_parquet(PROCESSED / "acs5_tracts.parquet", index=False)
    print(df.groupby("acs_end_year").agg(n=("geoid", "size"), hu=("hu_total", "sum"), rent_na=("med_gross_rent", lambda s: s.isna().mean())))


if __name__ == "__main__":
    main()
