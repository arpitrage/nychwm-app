"""Origin-dated parcel panel.

Separate pipelines:
  * outcomes: qualifying NB permit events (deduplicated) linked to ORIGIN-VINTAGE lots
  * features: computed only from the PLUTO vintage / ACS release / Housing DB history available at origin
They are joined only after linking, per origin. Output: data/processed/panel_<tag>.parquet plus audits.
"""
from __future__ import annotations

import argparse
import json

import numpy as np
import pandas as pd
import yaml
from pyproj import Transformer
from sklearn.neighbors import KDTree

from .paths import CONFIG, OUTPUTS, PROCESSED

CFG = yaml.safe_load((CONFIG / "experiment.yaml").read_text())
TO_FT = Transformer.from_crs(4326, 2263, always_xy=True)
AUDIT = OUTPUTS / "audits"
AUDIT.mkdir(parents=True, exist_ok=True)


# ----------------------------------------------------------------------------- outcomes
def load_jobs(release: str = "26q2_project") -> pd.DataFrame:
    h = pd.read_parquet(PROCESSED / f"hdb_{release}.parquet")
    h = h[h["bbl"].notna() | h["latitude"].notna()].copy()
    x, y = TO_FT.transform(h["longitude"].fillna(0).values, h["latitude"].fillna(0).values)
    h["x_ft"] = np.where(h["latitude"].notna(), x, np.nan)
    h["y_ft"] = np.where(h["latitude"].notna(), y, np.nan)
    return h


def qualifying_nb(h: pd.DataFrame) -> pd.DataFrame:
    nb = h[(h["job_type"] == "New Building") & (h["classaprop"].fillna(0) >= CFG["event"]["min_classaprop"])].copy()
    return nb


def dedupe_nb(nb: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Drop duplicate filings of the same building (same BBL & BIN, similar units, permits within 365d)."""
    nb = nb.sort_values(["bbl", "bin", "datepermit", "job_number"]).copy()
    nb["dup_of"] = None
    keep_rows = []
    for (_, _), g in nb[nb["datepermit"].notna()].groupby(["bbl", "bin"], dropna=False):
        if len(g) == 1:
            continue
        kept = []
        for idx, r in g.iterrows():
            dup = None
            for k in kept:
                kr = nb.loc[k]
                tol = max(1.0, 0.05 * max(kr["classaprop"], r["classaprop"]))
                if abs(kr["classaprop"] - r["classaprop"]) <= tol and abs((r["datepermit"] - kr["datepermit"]).days) <= 365:
                    dup = kr["job_number"]
                    break
            if dup is None:
                kept.append(idx)
            else:
                nb.at[idx, "dup_of"] = dup
    dups = nb[nb["dup_of"].notna()]
    return nb[nb["dup_of"].isna()].copy(), dups


# ----------------------------------------------------------------------------- linking
class Linker:
    """Link a DOB job to a lot that existed in the origin-vintage PLUTO."""

    def __init__(self, lots: pd.DataFrame, later_vintages: list[pd.DataFrame]):
        self.lots = lots
        self.bbls = set(lots["bbl"].dropna())
        # apportionment map from later vintages: later bbl -> appbbl (original lot before apportionment/merger)
        app = pd.concat([v[["bbl", "appbbl"]] for v in later_vintages] or [pd.DataFrame(columns=["bbl", "appbbl"])],
                        ignore_index=True).dropna()
        app = app[app["bbl"] != app["appbbl"]].drop_duplicates("bbl", keep="first")
        self.app = dict(zip(app["bbl"], app["appbbl"]))
        xy = lots[["xcoord", "ycoord"]].to_numpy(dtype=float)
        self.ok = np.isfinite(xy).all(1) & (xy[:, 0] > 0)
        self.tree = KDTree(xy[self.ok])
        self.idx_map = np.flatnonzero(self.ok)
        self.block = (lots["bbl"].str[:6]).to_numpy()

    def link(self, jobs: pd.DataFrame) -> pd.DataFrame:
        sp = CFG["linking"]
        out = pd.DataFrame(index=jobs.index)
        out["link_bbl"] = None
        out["link_method"] = "unmatched"
        out["link_ambiguous"] = False
        exact = jobs["bbl"].isin(self.bbls)
        out.loc[exact, "link_bbl"] = jobs.loc[exact, "bbl"]
        out.loc[exact, "link_method"] = "exact_bbl"
        rest = ~exact
        appb = jobs.loc[rest, "bbl"].map(self.app)
        hit = appb.notna() & appb.isin(self.bbls)
        hi = appb[hit].index
        out.loc[hi, "link_bbl"] = appb[hit]
        out.loc[hi, "link_method"] = "apportionment_bbl"
        rest = out["link_method"] == "unmatched"
        cand = jobs.loc[rest & jobs["x_ft"].notna()]
        if len(cand):
            dist, ind = self.tree.query(cand[["x_ft", "y_ft"]].to_numpy(), k=10)
            for j, (i, d, ix) in enumerate(zip(cand.index, dist, ind)):
                rows = self.idx_map[ix]
                jb = str(cand.at[i, "bbl"])[:6] if cand.at[i, "bbl"] else None
                same = [(dd, rr) for dd, rr in zip(d, rows) if jb is None or self.block[rr] == jb]
                if not same or same[0][0] > sp["spatial_max_ft"]:
                    continue
                out.at[i, "link_bbl"] = self.lots.iloc[same[0][1]]["bbl"]
                out.at[i, "link_method"] = "spatial_nearest_same_block"
                out.at[i, "link_ambiguous"] = len(same) > 1 and (same[1][0] - same[0][0]) < sp["ambiguous_if_second_within_ft"]
        return out


# ----------------------------------------------------------------------------- features
def zone_family(z: pd.Series) -> pd.Series:
    z = z.fillna("").str.upper().str.strip()
    fam = np.select(
        [z.str.contains("/"), z.str.match(r"^R\d"), z.str.match(r"^C\d"), z.str.match(r"^M\d"), z.eq("PARK") | z.str.startswith("PARK"), z.eq("")],
        ["MX", "R", "C", "M", "PARK", "NONE"], "OTHER")
    return pd.Series(fam, index=z.index)


def r_level(z: pd.Series) -> pd.Series:
    """Numeric R-district level (R1..R10) for residence districts; NaN otherwise."""
    return pd.to_numeric(z.fillna("").str.upper().str.extract(r"^R(\d+)")[0], errors="coerce")


def lot_features(lots: pd.DataFrame, origin_year: int) -> pd.DataFrame:
    f = pd.DataFrame(index=lots.index)
    f["bbl"] = lots["bbl"]
    f["boro"] = lots["boro"]
    f["cd"] = pd.to_numeric(lots["cd"], errors="coerce")
    for c in ["lotarea", "bldgarea", "resarea", "comarea", "numbldgs", "numfloors", "unitsres", "unitstotal",
              "lotfront", "lotdepth", "builtfar", "residfar", "commfar", "facilfar", "assessland", "assesstot"]:
        f[c] = lots[c]
    yb = lots["yearbuilt"].where(lots["yearbuilt"] > 1700)
    f["bldg_age"] = origin_year - yb
    f["vacant_no_bldg"] = (lots["bldgarea"].fillna(0) <= 0) | (lots["numbldgs"].fillna(0) == 0)
    f["landuse"] = lots["landuse"].astype(str).str.zfill(2).where(lots["landuse"].notna(), "NA")
    f["bldgclass1"] = lots["bldgclass"].fillna("NA").str[:1]
    f["zonedist1"] = lots["zonedist1"].fillna("NONE").str.upper()
    f["zone_family"] = zone_family(lots["zonedist1"])
    f["r_level"] = r_level(lots["zonedist1"])
    f["has_overlay"] = lots["overlay1"].notna()
    f["has_spdist"] = lots["spdist1"].notna()
    f["has_ltdheight"] = lots["ltdheight"].notna()
    f["splitzone"] = lots["splitzone"].eq("Y")
    f["histdist"] = lots["histdist"].notna()
    f["landmark"] = lots["landmark"].notna()
    f["edesig"] = lots["edesignum"].notna()
    f["condo"] = lots["lot"].astype(str).str.strip().str.zfill(4).str.startswith("75")
    f["ownertype"] = lots["ownertype"].fillna("P")
    f["irregular"] = lots["irrlotcode"].eq("Y")
    f["lottype"] = lots["lottype"].fillna("NA").astype(str)
    la = lots["lotarea"].where(lots["lotarea"] > 0)
    f["res_capacity_sqft"] = lots["residfar"] * la
    f["unused_res_sqft"] = (lots["residfar"] * la - lots["bldgarea"].fillna(0)).clip(lower=0)
    f["far_gap"] = lots["residfar"] - lots["builtfar"]
    f["far_util"] = (lots["builtfar"] / lots["residfar"]).where(lots["residfar"] > 0)
    f["land_share"] = (lots["assessland"] / lots["assesstot"]).where(lots["assesstot"] > 0)
    f["assess_land_psf"] = lots["assessland"] / la
    f["units_per_kft"] = lots["unitsres"] / (la / 1000)
    f["x_ft"], f["y_ft"] = lots["xcoord"], lots["ycoord"]
    f["latitude"], f["longitude"] = lots["latitude"], lots["longitude"]
    f["geoid10"] = lots["geoid10"]
    return f


def history_features(f: pd.DataFrame, jobs_linked: pd.DataFrame, origin: pd.Timestamp) -> pd.DataFrame:
    """Prior local development: NB permits / units / demolitions in the lot's block and 2020 tract in the
    3 years before origin (event dates < origin). Lot-level own-job history is NOT included here."""
    w0 = origin - pd.DateOffset(years=3)
    nb = jobs_linked[(jobs_linked["job_type"] == "New Building") & (jobs_linked["classaprop"] >= 1)
                     & (jobs_linked["datepermit"] >= w0) & (jobs_linked["datepermit"] < origin)]
    dm = jobs_linked[(jobs_linked["job_type"] == "Demolition") & (jobs_linked["datepermit"] >= w0)
                     & (jobs_linked["datepermit"] < origin)]
    out = pd.DataFrame(index=f.index)
    blk = f["bbl"].str[:6]
    nb_blk = nb.assign(blk=nb["bbl"].str[:6]).groupby("blk").agg(n=("job_number", "size"), u=("classaprop", "sum"))
    out["blk_nb_permits_3y"] = blk.map(nb_blk["n"]).fillna(0)
    out["blk_nb_units_3y"] = blk.map(nb_blk["u"]).fillna(0)
    dm_blk = dm.assign(blk=dm["bbl"].str[:6]).groupby("blk").size()
    out["blk_demo_permits_3y"] = blk.map(dm_blk).fillna(0)
    tr = f["geoid20"]
    nb_tr = nb.groupby("geoid20").agg(n=("job_number", "size"), u=("classaprop", "sum"))
    out["tract_nb_permits_3y"] = tr.map(nb_tr["n"]).fillna(0)
    out["tract_nb_units_3y"] = tr.map(nb_tr["u"]).fillna(0)
    return out


def pipeline_features(f: pd.DataFrame, asof: pd.DataFrame | None, origin: pd.Timestamp, linker: Linker) -> pd.DataFrame:
    """Lot-level DOB pipeline known at origin (pipeline-informed variant only)."""
    out = pd.DataFrame(index=f.index, data={"pl_nb_filed_pending": 0.0, "pl_demo_recent": 0.0, "pl_alt_recent": 0.0})
    if asof is None:
        out[:] = np.nan
        return out
    a = asof[(asof["datefiled"] < origin)].copy()
    pend = a[(a["job_type"] == "New Building") & ((a["datepermit"].isna()) | (a["datepermit"] >= origin))
             & (a["datefiled"] >= origin - pd.DateOffset(years=3))]
    demo = a[(a["job_type"] == "Demolition") & (a["datefiled"] >= origin - pd.DateOffset(years=2))]
    for name, d in [("pl_nb_filed_pending", pend), ("pl_demo_recent", demo)]:
        if len(d):
            lk = linker.link(d)
            cnt = lk[lk["link_bbl"].notna()].groupby("link_bbl").size()
            out[name] = f["bbl"].map(cnt).fillna(0).values
    return out


def acs_features(f: pd.DataFrame, acs: pd.DataFrame, end_year: int) -> pd.DataFrame:
    a = acs[acs["acs_end_year"] == end_year].set_index("geoid")
    a = a.assign(
        acs_renter_share=a["occ_renter"] / a["hu_occupied"],
        acs_vacancy=a["hu_vacant"] / a["hu_total"],
        acs_rent_vac=a["vac_for_rent"] / (a["occ_renter"] + a["vac_for_rent"]),
        acs_med_rent=a["med_gross_rent"], acs_med_income=a["med_hh_income"],
        acs_med_value=a["med_home_value"], acs_med_year_built=a["med_year_built"], acs_hu=a["hu_total"],
    )
    key = f["geoid10"] if int(a["tract_vintage"].iloc[0]) == 2010 else f["geoid20"]
    cols = ["acs_renter_share", "acs_vacancy", "acs_rent_vac", "acs_med_rent", "acs_med_income", "acs_med_value",
            "acs_med_year_built", "acs_hu"]
    out = a[cols].reindex(key.values)
    out.index = f.index
    return out


# ----------------------------------------------------------------------------- tracts (2020)
def assign_geoid20(lots: pd.DataFrame, ref: pd.DataFrame) -> pd.Series:
    """2020 tract for each lot: own-vintage bct2020 if present; else the 22v3 code for the same BBL;
    else spatial join to Census 2020 tracts. Used for aggregation/clustering, not as an outcome."""
    g = lots["geoid20_pluto"].copy()
    m = g.isna()
    g[m] = lots.loc[m, "bbl"].map(ref.set_index("bbl")["geoid20_pluto"])
    m = g.isna() & lots["latitude"].notna()
    if m.any():
        import geopandas as gpd
        from .paths import RAW
        tr = gpd.read_file(next((RAW / "tiger_cb_2024_tract").glob("*.zip")))
        tr = tr[tr["COUNTYFP"].isin(["061", "005", "047", "081", "085"])][["GEOID", "geometry"]].to_crs(2263)
        pts = gpd.GeoDataFrame(index=lots.index[m], geometry=gpd.points_from_xy(lots.loc[m, "longitude"], lots.loc[m, "latitude"]), crs=4326).to_crs(2263)
        j = gpd.sjoin_nearest(pts, tr, how="left", max_distance=2000)
        j = j[~j.index.duplicated()]
        g[m] = j["GEOID"]
    return g


def origin_frame(oy, oc, *, nb, jobs, acs, ref22, vint_all, order, boros=None):
    """Features (origin information only) and labels (window events) for one origin. Shared by the contract
    build and the 2024 holdout build so both follow contract v1.0 identically."""
    origin = pd.Timestamp(oc["date"])
    end = origin + pd.DateOffset(months=CFG["horizon_months"])
    lots = vint_all[oc["pluto"]]
    lots = lots[lots["bbl"].notna()].reset_index(drop=True)
    if boros:
        lots = lots[lots["boro"].isin(boros)].reset_index(drop=True)
    lots["geoid20"] = assign_geoid20(lots, ref22).values
    later = [vint_all[v] for v in order[order.index(oc["pluto"]) + 1:]]
    linker = Linker(lots, later)

    # ---- outcome pipeline (window events)
    ev = nb[(nb["datepermit"] >= origin) & (nb["datepermit"] < end)].copy()
    lk = linker.link(ev)
    ev = ev.join(lk)
    ev["origin"] = oy
    ev_audit = ev[["origin", "job_number", "bbl", "boro", "classaprop", "job_status", "link_bbl",
                   "link_method", "link_ambiguous", "datepermit"]]
    evl = ev[ev["link_bbl"].notna()]
    lab = evl.groupby("link_bbl").agg(y_units=("classaprop", "sum"), y_projects=("job_number", "size"),
                                      y_ambiguous=("link_ambiguous", "max"))
    # ---- active pipeline at origin (excluded from principal risk set; tracked separately)
    pipe = nb[(nb["datepermit"] < origin) & (nb["datepermit"] >= origin - pd.DateOffset(years=5))
              & ~(nb["datecomplt"] < origin)]
    plk = linker.link(pipe)
    pipe = pipe.join(plk)
    pipe_bbls = set(pipe["link_bbl"].dropna())

    # ---- feature pipeline (origin information only)
    f = lot_features(lots, oy)
    f["geoid20"] = lots["geoid20"].values
    jl = jobs[(jobs["datepermit"] < origin)].copy()
    jl = jl.assign(geoid20=jl["bbl"].map(lots.set_index("bbl")["geoid20"]))
    f = f.join(history_features(f, jl, origin))
    f = f.join(acs_features(f, acs, oc["acs_end_year"]))
    asof = None
    if oc.get("hdb_asof"):
        src = {"20q2": "20q2_full", "22q2": "22q2_full", "24q2": "24q2_full"}[oc["hdb_asof"]]
        asof = load_jobs(src)
        if boros:
            asof = asof[asof["bbl"].str[:1].isin(boros)]
    f = f.join(pipeline_features(f, asof, origin, linker))
    f["origin"] = oy
    f["pluto_version"] = oc["pluto"]
    f["in_active_pipeline"] = f["bbl"].isin(pipe_bbls)
    f["eligible"] = (f["lotarea"].fillna(0) > CFG["risk_set"]["require_lotarea_gt"]) & ~f["in_active_pipeline"]
    f = f.join(lab, on="bbl")
    f["y"] = f["y_units"].notna().astype(int)
    f["y_units"] = f["y_units"].fillna(0.0)
    f["y_projects"] = f["y_projects"].fillna(0).astype(int)
    print(f"origin {oy}: lots={len(f):,} eligible={int(f.eligible.sum()):,} events(eligible)={int(f.loc[f.eligible,'y'].sum()):,} "
          f"units(eligible)={f.loc[f.eligible,'y_units'].sum():,.0f} window_jobs={len(ev):,} linked={ev.link_bbl.notna().mean():.3f}", flush=True)
    return f, ev_audit


# ----------------------------------------------------------------------------- build
def build(tag: str = "full", boros: list[str] | None = None) -> pd.DataFrame:
    out_path = PROCESSED / f"panel_{tag}.parquet"
    acs = pd.read_parquet(PROCESSED / "acs5_tracts.parquet")
    jobs = load_jobs()
    if boros:
        jobs = jobs[jobs["bbl"].str[:1].isin(boros) | jobs["boro"].astype(str).isin(boros)]
    nb_all = qualifying_nb(jobs)
    nb, dups = dedupe_nb(nb_all)
    dups.to_csv(AUDIT / f"nb_duplicates_{tag}.csv", index=False)
    ref22 = pd.read_parquet(PROCESSED / "pluto_22v3.parquet", columns=["bbl", "geoid20_pluto"])
    vint_all = {v: pd.read_parquet(PROCESSED / f"pluto_{v}.parquet") for v in ["19v2", "20v8", "22v3", "24v4", "26v3"]}
    order = list(vint_all)
    frames, link_audit = [], []
    for oy, oc in CFG["origins"].items():
        f, ev_audit = origin_frame(oy, oc, nb=nb, jobs=jobs, acs=acs, ref22=ref22, vint_all=vint_all, order=order, boros=boros)
        frames.append(f)
        link_audit.append(ev_audit)
    panel = pd.concat(frames, ignore_index=True)
    for c in ["landuse", "bldgclass1", "zonedist1", "zone_family", "ownertype", "lottype", "boro"]:
        panel[c] = panel[c].astype("category")
    panel.to_parquet(out_path, index=False)
    la = pd.concat(link_audit, ignore_index=True)
    la.to_csv(AUDIT / f"outcome_linking_{tag}.csv", index=False)
    summarize_audit(panel, la, dups, nb_all, tag)
    return panel


# 2024 holdout (docs/holdout_2024_protocol.md): an embargo year in contract v1.0, never scored. Same event, risk set,
# linking and labels as v1.0; features from sources dated before 2024-01-01. Writes panel_h2024 only; the frozen
# contract panel is not touched.
HOLDOUT_ORIGINS = {2024: {"date": "2024-01-01", "pluto": "23v3", "acs_end_year": 2022, "hdb_asof": None,
                          "zr": "zr_2021_11_29", "role": "holdout"}}


def build_holdout(tag: str = "h2024") -> pd.DataFrame:
    acs = pd.read_parquet(PROCESSED / "acs5_tracts.parquet")
    jobs = load_jobs()
    nb_all = qualifying_nb(jobs)
    nb, dups = dedupe_nb(nb_all)
    dups.to_csv(AUDIT / f"nb_duplicates_{tag}.csv", index=False)
    ref22 = pd.read_parquet(PROCESSED / "pluto_22v3.parquet", columns=["bbl", "geoid20_pluto"])
    order = ["23v3", "24v4", "26v3"]  # origin vintage, then later vintages for apportionment linking
    vint_all = {v: pd.read_parquet(PROCESSED / f"pluto_{v}.parquet") for v in order}
    frames, link_audit = [], []
    for oy, oc in HOLDOUT_ORIGINS.items():
        f, ev_audit = origin_frame(oy, oc, nb=nb, jobs=jobs, acs=acs, ref22=ref22, vint_all=vint_all, order=order)
        frames.append(f)
        link_audit.append(ev_audit)
    panel = pd.concat(frames, ignore_index=True)
    for c in ["landuse", "bldgclass1", "zonedist1", "zone_family", "ownertype", "lottype", "boro"]:
        panel[c] = panel[c].astype("category")
    panel.to_parquet(PROCESSED / f"panel_{tag}.parquet", index=False)
    la = pd.concat(link_audit, ignore_index=True)
    la.to_csv(AUDIT / f"outcome_linking_{tag}.csv", index=False)
    summarize_audit(panel, la, dups, nb_all, tag)
    return panel

def summarize_audit(panel, la, dups, nb_all, tag):
    rows = []
    for oy, g in la.groupby("origin"):
        tot_u = g["classaprop"].sum()
        for m, gg in g.groupby("link_method"):
            rows.append(dict(origin=oy, link_method=m, jobs=len(gg), units=gg["classaprop"].sum(),
                             share_jobs=len(gg) / len(g), share_units=gg["classaprop"].sum() / tot_u,
                             ambiguous=int(gg["link_ambiguous"].sum())))
    pd.DataFrame(rows).to_csv(AUDIT / f"linking_summary_{tag}.csv", index=False)
    by_boro = la.assign(unmatched=la["link_method"].eq("unmatched")).groupby(["origin", "boro"]).agg(
        jobs=("job_number", "size"), unmatched=("unmatched", "sum"), units=("classaprop", "sum"))
    by_boro.to_csv(AUDIT / f"linking_by_boro_{tag}.csv")
    # risk-set exclusion: events landing on lots in the active pipeline (excluded from principal sample)
    ex = panel.groupby("origin").apply(lambda g: pd.Series(dict(
        lots=len(g), eligible=int(g.eligible.sum()), excluded_pipeline=int(g.in_active_pipeline.sum()),
        excluded_zero_area=int((g.lotarea.fillna(0) <= 0).sum()),
        events_all_lots=int(g.y.sum()), events_eligible=int(g.loc[g.eligible, "y"].sum()),
        units_all_lots=float(g.y_units.sum()), units_eligible=float(g.loc[g.eligible, "y_units"].sum()),
        prevalence_eligible=float(g.loc[g.eligible, "y"].mean()))), include_groups=False)
    ex.to_csv(AUDIT / f"risk_set_{tag}.csv")
    # unit conservation through joins: source window units == linked + unmatched units
    cons = la.groupby("origin").agg(src_units=("classaprop", "sum"))
    cons["linked_units"] = la[la.link_bbl.notna()].groupby("origin")["classaprop"].sum()
    cons["panel_units_all_lots"] = panel.groupby("origin")["y_units"].sum()
    cons["conserved"] = np.isclose(cons["linked_units"], cons["panel_units_all_lots"])
    cons.to_csv(AUDIT / f"unit_conservation_{tag}.csv")
    meta = dict(tag=tag, nb_qualifying_jobs=len(nb_all), nb_duplicates_dropped=len(dups),
                dup_units_dropped=float(dups["classaprop"].sum()))
    (AUDIT / f"panel_meta_{tag}.json").write_text(json.dumps(meta, indent=2))
    print(pd.DataFrame(rows).to_string())
    print(ex.to_string())
    print(cons.to_string())
    print(meta)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="full")
    ap.add_argument("--boros", nargs="*")
    ap.add_argument("--holdout", action="store_true", help="build the 2024 holdout panel (panel_h2024)")
    a = ap.parse_args()
    build_holdout() if a.holdout else build(a.tag, a.boros)


# ----------------------------------------------------------------------------- current state (scenario init)
def build_current(asof: str = "2026-07-01", pluto: str = "26v3", acs_end_year: int = 2024) -> pd.DataFrame:
    """Parcel state for scenario initialization (no labels). PLUTO 26v3 (Oct 2026 data) is ~3 months after the
    Housing DB cutoff; this is an initialization snapshot, not a forecast evaluation."""
    origin = pd.Timestamp(asof)
    acs = pd.read_parquet(PROCESSED / "acs5_tracts.parquet")
    jobs = load_jobs()
    nb, _ = dedupe_nb(qualifying_nb(jobs))
    lots = pd.read_parquet(PROCESSED / f"pluto_{pluto}.parquet")
    lots = lots[lots["bbl"].notna()].reset_index(drop=True)
    ref22 = pd.read_parquet(PROCESSED / "pluto_22v3.parquet", columns=["bbl", "geoid20_pluto"])
    lots["geoid20"] = assign_geoid20(lots, ref22).values
    linker = Linker(lots, [])
    pipe = nb[(nb["datepermit"] < origin) & (nb["datepermit"] >= origin - pd.DateOffset(years=5)) & nb["datecomplt"].isna()
              & ~nb["job_status"].str.startswith("9")].copy()
    pipe = pipe.join(linker.link(pipe))
    f = lot_features(lots, origin.year)
    f["geoid20"] = lots["geoid20"].values
    jl = jobs[(jobs["datepermit"] < origin)].copy()
    jl = jl.assign(geoid20=jl["bbl"].map(lots.set_index("bbl")["geoid20"]))
    f = f.join(history_features(f, jl, origin))
    f = f.join(acs_features(f, acs, acs_end_year))
    f["pl_nb_filed_pending"] = np.nan
    f["pl_demo_recent"] = np.nan
    f["origin"] = 2026
    f["pluto_version"] = pluto
    f["in_active_pipeline"] = f["bbl"].isin(set(pipe["link_bbl"].dropna()))
    f["eligible"] = (f["lotarea"].fillna(0) > 0) & ~f["in_active_pipeline"]
    for c in ["landuse", "bldgclass1", "zonedist1", "zone_family", "ownertype", "lottype", "boro"]:
        f[c] = f[c].astype("category")
    f.to_parquet(PROCESSED / "current_state_2026.parquet", index=False)
    pipe["geoid20"] = pipe["link_bbl"].map(lots.set_index("bbl")["geoid20"])
    pipe[["job_number", "bbl", "link_bbl", "geoid20", "classaprop", "classainit", "datepermit", "job_status"]].to_parquet(
        PROCESSED / "pipeline_2026.parquet", index=False)
    print(f"current state: lots={len(f):,} eligible={int(f.eligible.sum()):,} pipeline jobs={len(pipe):,} units={pipe.classaprop.sum():,.0f}")
    return f
