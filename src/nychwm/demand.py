"""Tract household location demand with an outside option (WS3; docs/phase2/transport_demand.md).

Closure: dwelling-equivalent housing services. All occupied dwellings clear against all households; the price is a
tract housing-cost INDEX (log, 0 at baseline), not rents paid by regulated tenants or owners.

Households g (income band x {nonworking, onsite worker, remote-capable worker}), potential mass N[g] = NYC households
(ACS, scaled to the DCP stock) + an outside pool (NYC-workplace in-commuter households from LODES; assumed pools for
nonworkers and for out-of-city workplaces). Workplace weights w[g,z] sum to one; nonworking groups use a zero-cost 'HOME'
zone. For residence i, workplace z, group g:

    weekly_cost[i,z,g] = office_days[g] * wph * (2 * VOT[g] * minutes[i,z]/60 + round_trip_fare[i,z])
    V[i,z,g] = A[i,g] - alpha * log_cost[i] - gamma[g] * weekly_cost[i,z,g] / weekly_income[g]
    P[i|z,g] = exp(V) / (sum_k exp(V[k,z,g]) + exp(Vout[z,g]))
    D[i]     = sum_g N[g] sum_z w[g,z] P[i|z,g]

A (I x G) and Vout (Z x G) are calibrated so the baseline reproduces observed tract households by group and observed
outside shares by workplace zone (initialization, not identification). gamma[band] is calibrated so the model's mean
commute time of NYC-resident workers matches the LODES origin-destination mean on the same travel-time matrix. alpha,
office days, VOT and the outside pools are assumptions (config/phase2_demand.yaml).

    python -m nychwm.demand acs                 # fetch extra ACS tables (summary files; cached + logged)
    python -m nychwm.demand build [vintage]     # precompute + calibrate -> outputs/phase2/demand/<vintage>/
"""
from __future__ import annotations

import json
import sys
import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from .paths import CONFIG, OUTPUTS, PROCESSED, RAW

DC = yaml.safe_load((CONFIG / "phase2_demand.yaml").read_text())
OUT = OUTPUTS / "phase2" / "demand"
TOUT = OUTPUTS / "phase2" / "transport"
NYC = {"36005", "36047", "36061", "36081", "36085"}
TABLES = {"B19001": list(range(1, 18)), "B08202": [1, 2, 3, 4, 5], "B08301": [1, 10, 21], "C24010": [1, 3, 39],
          "B08303": list(range(1, 14)), "B07003": [1, 4]}
SF = "https://www2.census.gov/programs-surveys/acs/summary_file"


# ----------------------------------------------------------------------------- ACS tables
def acs_tables(year: int) -> pd.DataFrame:
    from .census import _get
    cache = OUT / f"acs_ws3_{year}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    if year >= 2021:
        out = None
        for t, lines in TABLES.items():
            dest = RAW / "acs5_ws3" / str(year) / f"acsdt5y{year}-{t.lower()}.dat"
            _get(f"{SF}/{year}/table-based-SF/data/5YRData/acsdt5y{year}-{t.lower()}.dat", dest)
            d = pd.read_csv(dest, sep="|", dtype=str)
            d = d[d.GEO_ID.str.startswith("1400000US36") & d.GEO_ID.str[9:14].isin(NYC)]
            cols = {"GEO_ID": "geo", **{f"{t}_E{l:03d}": f"{t}_{l:03d}" for l in lines}}
            d = d[list(cols)].rename(columns=cols)
            out = d if out is None else out.merge(d, on="geo", how="outer")
        out["geoid"] = out.geo.str[9:]
        out = out.drop(columns="geo")
    else:  # sequence-based state file already cached by phase 1 (2010 tracts)
        zdest = RAW / "acs5" / str(year) / "NewYork_Tracts_Block_Groups_Only.zip"
        lk = pd.read_csv(RAW / "acs5" / str(year) / "ACS_5yr_Seq_Table_Number_Lookup.txt", dtype=str, encoding="latin-1")
        lk.columns = [c.strip() for c in lk.columns]
        z = zipfile.ZipFile(zdest)
        geo_name = [n for n in z.namelist() if n.lower().startswith(f"g{year}5ny") and n.lower().endswith(".csv")][0]
        geo = pd.read_csv(z.open(geo_name), header=None, dtype=str, encoding="latin-1")
        geo = geo[[2, 4, 48]].rename(columns={2: "sumlev", 4: "logrecno", 48: "gf"})
        out = geo[geo.sumlev == "140"].copy()
        seqcache = {}
        for t, lines in TABLES.items():
            rows = lk[lk["Table ID"] == t]
            seq = int(rows["Sequence Number"].iloc[0])
            start = int(rows["Start Position"].dropna().iloc[0])
            ln = rows[pd.to_numeric(rows["Line Number"], errors="coerce").notna()]
            order = [int(float(x)) for x in ln["Line Number"] if float(x) == int(float(x))]
            fn = f"e{year}5ny{seq:04d}000.txt"
            if fn not in seqcache:
                seqcache[fn] = pd.read_csv(z.open(fn), header=None, dtype=str, encoding="latin-1")
            d = seqcache[fn]
            for l in lines:
                ci = start - 1 + order.index(l)
                out = out.merge(d[[5, ci]].rename(columns={5: "logrecno", ci: f"{t}_{l:03d}"}), on="logrecno", how="left")
        out["geoid"] = out.gf.str[7:]
        out = out.drop(columns=["sumlev", "logrecno", "gf"])
        out = out[out.geoid.str[:5].isin(NYC)]
    for c in out.columns:
        if c != "geoid":
            out[c] = pd.to_numeric(out[c], errors="coerce")
            out.loc[out[c] < -1e5, c] = np.nan
    out["acs_end_year"] = year
    OUT.mkdir(parents=True, exist_ok=True)
    out.to_parquet(cache, index=False)
    return out


def tract10_to_20(df: pd.DataFrame, value_cols: list[str]) -> pd.DataFrame:
    """2010 -> 2020 tracts by land-area share of each 2010 tract (Census relationship file; labeled approximation)."""
    rel = pd.read_csv(RAW / "census_rel_tract20_tract10" / "tab20_tract20_tract10_natl.txt", sep="|", dtype=str)
    rel = rel[rel.GEOID_TRACT_10.str[:5].isin(NYC)]
    for c in ["AREALAND_PART", "AREALAND_TRACT_10"]:
        rel[c] = pd.to_numeric(rel[c])
    rel["w"] = rel.AREALAND_PART / rel.AREALAND_TRACT_10.where(rel.AREALAND_TRACT_10 > 0)
    rel["w"] = rel.w.fillna(1.0 / rel.groupby("GEOID_TRACT_10").GEOID_TRACT_10.transform("size"))
    m = rel[["GEOID_TRACT_10", "GEOID_TRACT_20", "w"]].merge(df, left_on="GEOID_TRACT_10", right_on="geoid")
    for c in value_cols:
        m[c] = m[c] * m.w
    return m.groupby("GEOID_TRACT_20")[value_cols].sum(min_count=1).rename_axis("geoid").reset_index()


# ----------------------------------------------------------------------------- inputs
def _stock(vintage: str) -> pd.Series:
    with zipfile.ZipFile(next((RAW / "hdb_26q2_full").glob("*.zip"))) as z:
        off = pd.read_csv(z.open("HousingDB_by_2020_CensusTract.csv"), dtype={"centract2020": str})
    off = off.set_index("centract2020")
    if vintage == "base":
        s = off.cenunits20 + off.comp2020ap + off[[f"comp{y}" for y in range(2021, 2027)]].sum(1)
    elif vintage == "r2019":
        s = off.cenunits20 - (off.comp2020 - off.comp2020ap) - off.comp2019 / 2
    elif vintage == "r2023":
        s = off.cenunits20 + off.comp2020ap + off.comp2021 + off.comp2022 + off.comp2023 / 2
    return s.clip(lower=0).rename("stock")


def _lodes(year: int) -> pd.DataFrame:
    cols = ["w_geocode", "h_geocode", "S000", "SE01", "SE02", "SE03"]
    parts = []
    for f, sid in [("ny_od_main", "lodes8_ny_od_main_jt01"), ("ny_od_aux", "lodes8_ny_od_aux_jt01"),
                   ("nj_od_aux", "lodes8_nj_od_aux_jt01"), ("ct_od_aux", "lodes8_ct_od_aux_jt01")]:
        p = RAW / f"{sid}_{year}" / f"{f}_JT01_{year}.csv.gz"
        if not p.exists():
            continue
        d = pd.read_csv(p, dtype={"w_geocode": str, "h_geocode": str}, usecols=cols)
        h_nyc, w_nyc = d.h_geocode.str[:5].isin(NYC), d.w_geocode.str[:5].isin(NYC)
        d = d[h_nyc | w_nyc]
        if f != "ny_od_main" and f != "ny_od_aux":
            d = d[d.h_geocode.str[:5].isin(NYC)]       # NYC residents working in NJ/CT
        parts.append(d)
    od = pd.concat(parts, ignore_index=True)
    od["h_tract"], od["w_tract"] = od.h_geocode.str[:11], od.w_geocode.str[:11]
    return od


def _outside_zone(w_geocode: pd.Series) -> pd.Series:
    st, co = w_geocode.str[:2], w_geocode.str[:5]
    z = np.select([co == "34017", st == "34", co == "36059", co == "36103", co == "36119", st == "09"],
                  ["NJ_HUDSON", "NJ_OTHER", "NASSAU", "SUFFOLK", "WESTCHESTER", "CT_OTHER"], "NY_OTHER")
    return pd.Series(z, index=w_geocode.index)


def build_inputs(vintage: str = "base", network: str = "base") -> dict:
    V = DC["vintages"][vintage]
    acs = acs_tables(V["acs_end_year"])
    pts = pd.read_parquet(TOUT / "tract_points.parquet")
    tt = np.load(TOUT / f"tt_{network}.npz", allow_pickle=True)
    zones = list(tt["zones"]) + ["HOME"]
    tt_tracts = list(tt["tracts"])
    a = acs.copy()
    if V["acs_end_year"] < 2020:
        a = tract10_to_20(a, [c for c in a.columns if c[:1] in "BC"])
        hu = pd.read_parquet(PROCESSED / "acs5_tracts.parquet")
        hu = hu[hu.acs_end_year == V["acs_end_year"]][["geoid", "hu_total", "hu_vacant"]]
        hu = tract10_to_20(hu, ["hu_total", "hu_vacant"])
    else:
        hu = pd.read_parquet(PROCESSED / "acs5_tracts.parquet")
        hu = hu[hu.acs_end_year == V["acs_end_year"]][["geoid", "hu_total", "hu_vacant"]]
    a = a.merge(hu, on="geoid", how="left").set_index("geoid")
    stock = _stock(vintage if vintage != "r2023" else "r2023")
    t = pd.DataFrame(index=pd.Index(tt_tracts, name="geoid"))
    t = t.join(a).join(stock)
    hh_acs = t.B19001_001
    keep = (t.stock > 0) & (hh_acs > 0)
    t = t[keep].copy()
    I = len(t)
    # vacancy: ACS vacant share (observed), clipped; occupied target = stock * (1 - vacancy)
    vac = (t.hu_vacant / t.hu_total).clip(*DC["vacancy_clip"]).fillna(t.hu_vacant.sum() / t.hu_total.sum())
    occ_target = t.stock * (1 - vac)
    # group composition (labeled imputation: independence of income, work status and occupation within tract)
    inc = DC["income_bands"]
    band_cols = {b: [f"B19001_{l:03d}" for l in range(v["lines"][0], v["lines"][1] + 1)] for b, v in inc.items()}
    inc_sh = pd.DataFrame({b: t[c].sum(1) for b, c in band_cols.items()})
    inc_sh = inc_sh.div(inc_sh.sum(1), axis=0).fillna(1 / 3)
    nw = (t.B08202_002 / t.B08202_001).fillna(0.3).clip(0, 1)
    rc = ((t.C24010_003 + t.C24010_039) / t.C24010_001).fillna(0.4).clip(0, 1)
    arr = {k: dict(v) for k, v in DC["arrangements"].items()}
    if V.get("remote_office_days") == "acs_implied":
        wfh = t.B08301_021.sum() / t.B08301_001.sum()
        rcs = (t.C24010_003 + t.C24010_039).sum() / t.C24010_001.sum()
        arr["remote"]["office_days"] = float(5 * (1 - wfh / rcs))
    groups, Hobs = [], []
    for b in inc:
        for k, spec in arr.items():
            sh = nw if k == "nonworking" else (1 - nw) * ((1 - rc) if k == "onsite" else rc)
            groups.append(dict(name=f"{b}_{k}", band=b, arrangement=k, worker=spec["worker"],
                               remote_capable=spec["remote_capable"], office_days=float(spec["office_days"])))
            Hobs.append((occ_target * inc_sh[b] * sh).to_numpy())
    Hobs = np.stack(Hobs, 1)                         # I x G, sums to occ_target by construction
    G = len(groups)
    # income levels (band means from bin midpoints, citywide; top bin assumed)
    mids = {**{l: m for l, m in zip(range(2, 17), [5e3, 12.5e3, 17.5e3, 22.5e3, 27.5e3, 32.5e3, 37.5e3, 42.5e3, 47.5e3,
                                                     55e3, 67.5e3, 87.5e3, 112.5e3, 137.5e3, 175e3])}, 17: DC["top_bin_mean"]}
    band_income = {}
    for b, v in inc.items():
        ls = range(v["lines"][0], v["lines"][1] + 1)
        cnt = np.array([t[f"B19001_{l:03d}"].sum() for l in ls])
        band_income[b] = float((cnt * np.array([mids[l] for l in ls])).sum() / cnt.sum())
    # workers per working household (citywide; labeled)
    h1, h2, h3 = t.B08202_003.sum(), t.B08202_004.sum(), t.B08202_005.sum()
    wph = float((h1 + 2 * h2 + DC["workers_per_3plus"] * h3) / (h1 + h2 + h3))
    # LODES workplace weights and outside pools by band
    od = _lodes(V["lodes_year"])
    tz = pts.set_index("geoid20").zone
    od["zone"] = od.w_tract.map(tz)
    od.loc[~od.w_tract.str[:5].isin(NYC), "zone"] = _outside_zone(od.loc[~od.w_tract.str[:5].isin(NYC), "w_geocode"])
    od["h_nyc"] = od.h_tract.str[:5].isin(NYC)
    emap = DC["earnings_map"]
    Zw = len(zones)
    zpos = {z: k for k, z in enumerate(zones)}
    W = np.zeros((G, Zw))
    out_share = np.zeros((G, Zw))
    pool_out = np.zeros(G)
    obs_flow = {}
    nyc_hh = Hobs.sum(0)
    for b in inc:
        jobs = sum(od[s] * wgt for s, wgt in emap[b].items())
        res = od.assign(j=jobs)[od.h_nyc].groupby("zone").j.sum()
        inn = od.assign(j=jobs)[~od.h_nyc].groupby("zone").j.sum()
        res_v = np.array([res.get(z, 0.0) for z in zones])
        inn_v = np.array([inn.get(z, 0.0) for z in zones])
        is_out = np.array([z in DC_OUTSIDE() for z in zones])
        inn_v = np.where(is_out, res_v * DC["outside_zone_outside_share"] / (1 - DC["outside_zone_outside_share"]), inn_v)
        idx_w = [k for k, g in enumerate(groups) if g["band"] == b and g["worker"]]
        W_nyc = nyc_hh[idx_w].sum()
        r_b = W_nyc / (res_v.sum() / wph)            # LODES jobs -> ACS working households scale
        tot_v = res_v + inn_v
        for k in idx_w:
            W[k] = tot_v / tot_v.sum()
            out_share[k] = np.where(tot_v > 0, inn_v / np.maximum(tot_v, 1e-9), 0)
            pool_out[k] = nyc_hh[k] * (inn_v.sum() / res_v.sum())
        # observed OD for gamma calibration: NYC-resident flows by residence tract x zone
        f = od.assign(j=jobs)[od.h_nyc].groupby(["h_tract", "zone"]).j.sum()
        obs_flow[b] = f
    so_nw = DC["nonworking_outside_share"]
    for k, g in enumerate(groups):
        if not g["worker"]:
            W[k, zpos["HOME"]] = 1.0
            out_share[k, zpos["HOME"]] = so_nw
            pool_out[k] = nyc_hh[k] * so_nw / (1 - so_nw)
    N = nyc_hh + pool_out
    time_m = np.zeros((I, Zw), np.float64)
    fare = np.zeros((I, Zw), np.float64)
    pos = [tt_tracts.index(g) for g in t.index]
    time_m[:, :-1] = tt["time"][pos]
    fare[:, :-1] = tt["fare"][pos]
    # mobility (observed persons rate, citywide)
    mob = float(1 - t.B07003_004.sum() / t.B07003_001.sum())
    # observed mean commute time on our matrix, by band (NYC residents; LODES flows)
    tpos = {g: i for i, g in enumerate(t.index)}
    obs_mean = {}
    for b, f in obs_flow.items():
        f = f.reset_index()
        f = f[f.h_tract.isin(tpos) & f.zone.isin(zpos)]
        ii, zz = f.h_tract.map(tpos).to_numpy(), f.zone.map(zpos).to_numpy()
        obs_mean[b] = float((f.j.to_numpy() * time_m[ii, zz]).sum() / f.j.sum())
    # ACS check: mean reported commute minutes (B08303 bins) for comparison only
    bins_mid = np.array([2.5, 7, 12, 17, 22, 27, 32, 37, 42, 52, 74.5, 100])
    acs_t = np.array([t[f"B08303_{l:03d}"].sum() for l in range(2, 14)])
    acs_mean = float((acs_t * bins_mid).sum() / acs_t.sum())
    meta = dict(vintage=vintage, network=network, I=I, G=G, Z=Zw, wph=wph, band_income=band_income,
                nyc_households=float(nyc_hh.sum()), outside_pool=float(pool_out.sum()), mobility=mob,
                lodes_mean_commute_min_by_band=obs_mean, acs_mean_commute_min_reported=acs_mean,
                wfh_share_acs=float(t.B08301_021.sum() / t.B08301_001.sum()),
                transit_share_acs=float(t.B08301_010.sum() / t.B08301_001.sum()),
                remote_capable_share_proxy=float(((t.C24010_003 + t.C24010_039).sum() / t.C24010_001.sum())),
                nonworking_hh_share=float(t.B08202_002.sum() / t.B08202_001.sum()))
    return dict(tracts=list(t.index), zones=zones, groups=groups, N=N, W=W, out_share=out_share, Hobs=Hobs,
                stock=t.stock.to_numpy(float), vacancy=vac.to_numpy(float), time=time_m, fare=fare,
                band_income=band_income, wph=wph, mobility=np.full(G, mob), meta=meta, obs_mean=obs_mean)


def DC_OUTSIDE():
    return set(yaml.safe_load((CONFIG / "phase2_transport.yaml").read_text())["outside_zones"])


# ----------------------------------------------------------------------------- model core
def _weekly_cost(time_m, fare, groups, office_days, wph, band_income, time_multiplier=None):
    """weekly commute dollars [G, I, Z] (0 for nonworkers)."""
    tm = time_m if time_multiplier is None else time_m * np.asarray(time_multiplier, float).reshape(-1, 1)
    out = np.zeros((len(groups), *time_m.shape))
    for k, g in enumerate(groups):
        if not g["worker"]:
            continue
        hourly = band_income[g["band"]] / DC["hours_per_year"] / wph
        vot = DC["vot_share_of_wage"] * hourly
        out[k] = office_days[k] * wph * (2 * vot * tm / 60.0 + 2 * fare)
    return out


def _outside_cost(zones, groups, office_days, wph, band_income):
    """weekly commute dollars of the outside option [G, Z] (assumed outside commute times; 0 for nonworkers)."""
    oc = DC["outside_commute"]
    outz = DC_OUTSIDE()
    t = np.array([0.0 if z == "HOME" else (oc["outside_workplace_minutes"] if z in outz else oc["nyc_workplace_minutes"]) for z in zones])
    f = np.array([0.0 if z == "HOME" else (oc["outside_workplace_fare_one_way"] if z in outz else oc["nyc_workplace_fare_one_way"]) for z in zones])
    out = np.zeros((len(groups), len(zones)))
    for k, g in enumerate(groups):
        if g["worker"]:
            vot = DC["vot_share_of_wage"] * band_income[g["band"]] / DC["hours_per_year"] / wph
            out[k] = office_days[k] * wph * (2 * vot * t / 60.0 + 2 * f)
    return out


def _kernel(cost, gamma, groups, band_income):
    K = np.empty_like(cost)
    for k, g in enumerate(groups):
        K[k] = np.exp(-gamma[k] * cost[k] / (band_income[g["band"]] / 52.0))
    return K


class DemandModel:
    """Precomputed tract demand system. load() reads arrays only: no downloads, no fitting."""

    def __init__(self, d: dict):
        self.tracts = list(d["tracts"])
        self.zones = list(d["zones"])
        self.groups = list(d["groups"])
        self.N = np.asarray(d["N"], float)
        self.w = np.asarray(d["W"], float)
        self.A = np.asarray(d["A"], float)
        self.Vout = np.asarray(d["Vout"], float)
        self.gamma = np.asarray(d["gamma"], float)
        self.alpha = float(d["alpha"])
        self.base_stock = np.asarray(d["stock"], float)
        self.vacancy = np.asarray(d["vacancy"], float)
        self.mobility = np.asarray(d["mobility"], float)
        self.band_income = dict(d["band_income"])
        self.wph = float(d["wph"])
        self.base_office_days = np.array([g["office_days"] for g in self.groups])
        self.vintage = d.get("vintage", "base")
        self.meta = d.get("meta", {})
        self._tt = {}
        self._K = {}
        self._base = None

    # ---- io
    @classmethod
    def load(cls, vintage: str = "base") -> "DemandModel":
        p = OUT / vintage
        arr = np.load(p / "arrays.npz", allow_pickle=False)
        js = json.loads((p / "model.json").read_text())
        d = {k: arr[k] for k in arr.files}
        d.update(js)
        return cls(d)

    def networks(self) -> list[str]:
        return sorted(p.stem[3:] for p in TOUT.glob("tt_*.npz"))

    def costs(self, network: str = "base", time_multiplier=None) -> dict:
        if network not in self._tt:
            tt = np.load(TOUT / f"tt_{network}.npz", allow_pickle=True)
            pos = {g: i for i, g in enumerate(tt["tracts"])}
            ix = [pos[g] for g in self.tracts]
            I, Z = len(self.tracts), len(self.zones)
            tm = np.zeros((I, Z)); fr = np.zeros((I, Z))
            tm[:, :-1] = tt["time"][ix]
            fr[:, :-1] = tt["fare"][ix]
            self._tt[network] = (tm, fr, tt["access45"][ix])
        tm, fr, _ = self._tt[network]
        if time_multiplier is not None:
            tm = tm * np.asarray(time_multiplier, float).reshape(-1, 1)
        return dict(time=tm, fare=fr)

    def access45(self, network: str = "base") -> np.ndarray:
        self.costs(network)
        return self._tt[network][2]

    def _K_cost(self, office_days, network, time_multiplier):
        od = np.asarray(office_days, float)
        key = (network, tuple(np.round(od, 9)), None if time_multiplier is None else
               hash(np.asarray(time_multiplier, float).tobytes()))
        if key not in self._K:
            c = self.costs(network, time_multiplier)
            cost = _weekly_cost(c["time"], c["fare"], self.groups, od, self.wph, self.band_income)
            K = _kernel(cost, self.gamma, self.groups, self.band_income)
            co = _outside_cost(self.zones, self.groups, od, self.wph, self.band_income)
            Ko = _kernel(co[:, None, :], self.gamma, self.groups, self.band_income)[:, 0, :].T   # Z x G
            if len(self._K) > 8:
                self._K.clear()
            self._K[key] = (K, Ko, cost, c["time"])
        return self._K[key]

    # ---- demand evaluation
    def _demand(self, r, K, mass):
        """r: log cost [I]; K = (K [G,I,Z], Ko [Z,G]); mass [G] households choosing. Returns D [I,G], outside [G], den [G,Z]."""
        K, Ko = K
        E = np.exp(self.A - self.alpha * r[:, None])               # I x G
        O = np.exp(self.Vout) * Ko                                 # Z x G
        D = np.empty_like(E)
        outside = np.empty(len(self.groups))
        dens = []
        for k in range(len(self.groups)):
            den = K[k].T @ E[:, k] + O[:, k]                       # Z
            q = mass[k] * self.w[k] / den                          # Z
            D[:, k] = E[:, k] * (K[k] @ q)
            outside[k] = (q * O[:, k]).sum()
            dens.append(den)
        return D, outside, np.array(dens)

    def _clear(self, target, K, mass, r0=None, supply=None):
        """Find log cost r with sum_g D(r) = target(r). target is fixed, or supply(r) -> (target, d log target / d r)."""
        tol, mx = DC["solver"]["tol"], DC["solver"]["max_iter"] * (4 if supply is not None else 1)
        r = np.zeros(len(self.tracts)) if r0 is None else r0.copy()
        for it in range(1, mx + 1):
            if supply is None:
                tgt, slope = np.maximum(target, 1e-9), 0.0
            else:
                tgt, slope = supply(r)
                tgt = np.maximum(tgt, 1e-9)
            D, out, den = self._demand(r, K, mass)
            Dt = D.sum(1)
            resid = (Dt - tgt) / np.maximum(tgt, 1.0)
            err = float(np.abs(resid).max())
            if err < tol:
                break
            r = r + (np.log(np.maximum(Dt, 1e-300)) - np.log(tgt)) / (self.alpha + slope)
        return r, D, out, den, it, err

    def _access(self, K, cost, time_m, den):
        """Residence-conditional workplace distribution -> mean minutes and weekly cost by tract and group."""
        G = len(self.groups)
        mins = np.zeros((len(self.tracts), G))
        wcost = np.zeros((len(self.tracts), G))
        for k, g in enumerate(self.groups):
            if not g["worker"]:
                continue
            q = K[k] * (self.w[k] / den[k])[None, :]               # I x Z (unnormalized P(z|i))
            q = q / q.sum(1, keepdims=True)
            mins[:, k] = (q * time_m).sum(1)
            wcost[:, k] = (q * cost[k]).sum(1)
        return mins, wcost

    def _pack(self, r, hh, outside, it, err, K, cost, time_m, den):
        mins, wcost = self._access(K, cost, time_m, den)
        cm = np.array([np.average(mins[:, k], weights=hh[:, k] + 1e-12) if g["worker"] else 0.0
                       for k, g in enumerate(self.groups)])
        return dict(log_cost=r, hh=hh, outside=outside, converged=bool(err < DC["solver"]["tol"] * 10),
                    iterations=int(it), max_rel_residual=float(err), commute_minutes=cm,
                    weekly_commute_cost=wcost, tract_commute_minutes=mins)

    # ---- public API
    def baseline(self) -> dict:
        if self._base is None:
            self._base = self.solve_static(self.base_stock, self.base_office_days, "base")
            # the calibrated baseline is exactly r = 0
            self._base["log_cost"] = np.zeros(len(self.tracts))
        return {k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in self._base.items()}

    def solve_static(self, stock, office_days, network="base", time_multiplier=None) -> dict:
        K, Ko, cost, tm = self._K_cost(office_days, network, time_multiplier)
        target = np.asarray(stock, float) * (1 - self.vacancy)
        r, D, out, den, it, err = self._clear(target, (K, Ko), self.N)
        return self._pack(r, D, out, it, err, K, cost, tm, den)

    def step(self, prev: dict, stock, office_days, network="base", mobility=None, forced_movers=None,
             time_multiplier=None, vacancy_elasticity=None) -> dict:
        """One-year transition: incumbents stay; movers (annual mobility + forced) re-choose among tracts and outside.
        The mover market clears against dwellings not held by incumbents. Short-run occupancy responds to the cost index,
        occupied = stock * (1 - v0) * exp(eta * log_cost) (capped at 99.5% of stock), so part of a stock change is absorbed
        by vacancy (eta = vacancy_elasticity, assumed; 0 = fixed occupancy). Households are conserved per group."""
        eta = DC["vacancy_elasticity"] if vacancy_elasticity is None else float(vacancy_elasticity)
        m = self.mobility if mobility is None else np.asarray(mobility, float)
        hh0, out0 = prev["hh"], prev["outside"]
        F = np.zeros_like(hh0) if forced_movers is None else np.minimum(np.asarray(forced_movers, float), (1 - m) * hh0)
        inc = (1 - m) * hh0 - F
        movers = m * (hh0.sum(0) + out0) + F.sum(0)
        out_inc = (1 - m) * out0
        K, Ko, cost, tm = self._K_cost(office_days, network, time_multiplier)
        stock = np.asarray(stock, float)
        held = inc.sum(1)

        def supply(r):
            occ = np.minimum(stock * (1 - self.vacancy) * np.exp(eta * r), 0.995 * stock)
            capped = occ >= 0.995 * stock - 1e-9
            tgt = occ - held
            sl = np.where(capped, 0.0, eta * occ / np.maximum(tgt, 1e-9))
            return tgt, np.minimum(sl, 50.0)
        r, Dm, outm, den, it, err = self._clear(None, (K, Ko), movers, r0=prev.get("log_cost"), supply=supply)
        hh = inc + Dm
        res = self._pack(r, hh, out_inc + outm, it, err, K, cost, tm, den)
        occ = hh.sum(1)
        res["occupied"] = occ
        res["vacancy_rate"] = 1 - occ / np.maximum(stock, 1e-9)
        res["tracts_short_of_incumbents"] = int((supply(r)[0] < 1e-6).sum())
        res["movers"] = movers
        res["vacancy_elasticity"] = eta
        return res


# ----------------------------------------------------------------------------- calibration
def calibrate(inp: dict, network: str = "base", verbose: bool = True) -> dict:
    groups, G = inp["groups"], len(inp["groups"])
    I, Z = inp["time"].shape
    od = np.array([g["office_days"] for g in groups])
    cost = _weekly_cost(inp["time"], inp["fare"], groups, od, inp["wph"], inp["band_income"])
    Hobs, N, W, so = inp["Hobs"], inp["N"], inp["W"], inp["out_share"]
    out_target = N[None, :] * W.T * so.T                        # Z x G households living outside by workplace zone
    co = _outside_cost(inp["zones"], groups, od, inp["wph"], inp["band_income"])
    zero_w = W.T <= 0

    def fit_A(gamma, A=None, Vout=None, iters=3000):
        K = _kernel(cost, gamma, groups, inp["band_income"])
        Ko = _kernel(co[:, None, :], gamma, groups, inp["band_income"])[:, 0, :].T
        A = np.log(np.maximum(Hobs, 1e-9)) if A is None else A
        Vout = np.zeros((Z, G)) if Vout is None else Vout
        for it in range(iters):
            err = 0.0
            for k in range(G):
                E = np.exp(A[:, k])
                O = np.exp(Vout[:, k]) * Ko[:, k]
                den = K[k].T @ E + O
                q = N[k] * W[k] / den
                D = E * (K[k] @ q)
                outz = q * O
                A[:, k] += np.log(np.maximum(Hobs[:, k], 1e-12)) - np.log(np.maximum(D, 1e-300))
                ok = (~zero_w[:, k]) & (out_target[:, k] > 0)
                Vout[ok, k] += np.log(out_target[ok, k]) - np.log(np.maximum(outz[ok], 1e-300))
                Vout[~ok, k] = -50.0
                err = max(err, float(np.abs((D - Hobs[:, k]) / np.maximum(Hobs[:, k], 1.0)).max()),
                          float(np.abs((outz[ok] - out_target[ok, k]) / np.maximum(out_target[ok, k], 1.0)).max(initial=0)))
            if err < 1e-11:
                break
        return A, Vout, (K, Ko), err, it

    def model_mean(gamma_b, b, A, Vout):
        gam = np.array([gamma_b if g["band"] == b else 0.0 for g in groups])
        A2, V2, (K, Ko), err, _ = fit_A(np.where(gam > 0, gam, gamma_cur), A.copy(), Vout.copy(), iters=400)
        num = den_ = 0.0
        for k, g in enumerate(groups):
            if g["band"] != b or not g["worker"]:
                continue
            E = np.exp(A2[:, k]); O = np.exp(V2[:, k]) * Ko[:, k]
            den = K[k].T @ E + O
            flow = E[:, None] * K[k] * (N[k] * W[k] / den)[None, :]    # I x Z NYC-resident households
            num += (flow * inp["time"]).sum(); den_ += flow.sum()
        return num / den_, A2, V2

    gamma_cur = np.array([20.0 if g["worker"] else 0.0 for g in groups])
    A, Vout, K, err, it = fit_A(gamma_cur)
    gam_band = {}
    t0 = time.time()
    for b in DC["income_bands"]:
        target = inp["obs_mean"][b]
        lo, hi = np.log(0.5), np.log(400.0)
        for _ in range(22):
            mid = (lo + hi) / 2
            mm, A_b, V_b = model_mean(np.exp(mid), b, A, Vout)
            if mm > target:
                lo = mid      # too long -> more decay
            else:
                hi = mid
        gam_band[b] = float(np.exp((lo + hi) / 2))
        gamma_cur = np.array([gam_band.get(g["band"], gamma_cur[k]) if g["worker"] else 0.0 for k, g in enumerate(groups)])
        if verbose:
            print(f"gamma[{b}] = {gam_band[b]:.3f}  target {target:.2f} min  model {mm:.2f}", flush=True)
    A, Vout, K, err, it = fit_A(gamma_cur, A, Vout, iters=20000)
    if verbose:
        print(f"final calibration max rel error {err:.2e} after {it + 1} sweeps; {time.time() - t0:.0f}s", flush=True)
    return dict(A=A, Vout=Vout, gamma=gamma_cur, gamma_band=gam_band, calib_err=err)


def build(vintage: str = "base", network: str = "base") -> None:
    inp = build_inputs(vintage, network)
    cal = calibrate(inp, network)
    p = OUT / vintage
    p.mkdir(parents=True, exist_ok=True)
    np.savez(p / "arrays.npz", N=inp["N"], W=inp["W"], A=cal["A"], Vout=cal["Vout"], gamma=cal["gamma"],
             stock=inp["stock"], vacancy=inp["vacancy"], mobility=inp["mobility"], Hobs=inp["Hobs"], out_share=inp["out_share"])
    meta = dict(inp["meta"], gamma_band=cal["gamma_band"], calibration_max_rel_error=cal["calib_err"], alpha=DC["alpha"])
    js = dict(tracts=inp["tracts"], zones=inp["zones"], groups=inp["groups"], alpha=DC["alpha"], band_income=inp["band_income"],
              wph=inp["wph"], vintage=vintage, meta=meta)
    (p / "model.json").write_text(json.dumps(js))
    # verification: baseline reproduces calibration targets; timings
    dm = DemandModel.load(vintage)
    t0 = time.time(); b = dm.solve_static(dm.base_stock, dm.base_office_days, network); ts = time.time() - t0
    t0 = time.time(); s = dm.step(dm.baseline(), dm.base_stock, dm.base_office_days, network, dm.mobility, None); tstep = time.time() - t0
    meta.update(static_solve_seconds=round(ts, 3), step_seconds=round(tstep, 3), static_iterations=b["iterations"],
                static_max_abs_log_cost=float(np.abs(b["log_cost"]).max()), static_resid=b["max_rel_residual"],
                hh_fit_max_rel_error=float(np.abs(b["hh"] - inp["Hobs"]).max() / 1.0),
                step_zero_shock_max_abs_log_cost=float(np.abs(s["log_cost"]).max()),
                commute_minutes_base=dict(zip([g["name"] for g in dm.groups], map(float, b["commute_minutes"]))))
    js["meta"] = meta
    (p / "model.json").write_text(json.dumps(js))
    pd.DataFrame(inp["groups"]).assign(N=inp["N"], nyc_households=inp["Hobs"].sum(0), outside_pool=inp["N"] - inp["Hobs"].sum(0),
                                       gamma=cal["gamma"]).to_csv(p / "groups.csv", index=False)
    print(json.dumps({k: v for k, v in meta.items() if k != "commute_minutes_base"}, indent=1, default=float))


def write_tables(vintage: str = "base") -> None:
    """App-facing tables: groups.csv, calibration.json, parameters.csv (outputs/phase2/demand/)."""
    dm = DemandModel.load(vintage)
    js = json.loads((OUT / vintage / "model.json").read_text())
    meta = js["meta"]
    arr = np.load(OUT / vintage / "arrays.npz")
    g = pd.DataFrame(dm.groups)
    g["potential_households_N"] = dm.N
    g["nyc_households_base"] = arr["Hobs"].sum(0)
    g["outside_pool"] = dm.N - g.nyc_households_base
    g["gamma"] = dm.gamma
    g["annual_income_band_mean"] = [dm.band_income[b] for b in g.band]
    g["commute_minutes_base"] = [meta["commute_minutes_base"][n] for n in g.name]
    g["mobility"] = dm.mobility
    g.to_csv(OUT / "groups.csv", index=False)
    cal = {k: meta[k] for k in ["vintage", "I", "G", "Z", "nyc_households", "outside_pool", "gamma_band",
                                "lodes_mean_commute_min_by_band", "acs_mean_commute_min_reported", "calibration_max_rel_error",
                                "static_solve_seconds", "step_seconds", "static_resid", "step_zero_shock_max_abs_log_cost",
                                "wfh_share_acs", "transit_share_acs", "remote_capable_share_proxy", "nonworking_hh_share", "mobility", "wph"]}
    cal["what_is_calibrated"] = ("A[i,g] reproduces imputed ACS households by tract and group exactly; Vout[z,g] reproduces the LODES "
                                 "share of each workplace zone's jobs held by non-NYC residents (assumed shares for out-of-city zones and "
                                 "nonworkers); gamma[band] matches the LODES mean commute time of NYC-resident workers on the model's own "
                                 "travel-time matrix. This is initialization: it does not identify any response elasticity.")
    cal["gap_note"] = ("LODES-on-matrix mean commute (52-56 min) exceeds the ACS self-reported mean (44 min): the matrix is transit/walk "
                       "only, measured to job-weighted zone centroids, and LODES includes drivers. gamma is calibrated on the matrix.")
    (OUT / "calibration.json").write_text(json.dumps(cal, indent=2, default=float))
    rows = [
        ("alpha", DC["alpha"], "[1.0, 4.0]", "assumed", "coefficient on log housing-cost index in location utility; NOT cited or estimated"),
        ("gamma_low/mid/high", json.dumps({k: round(v, 3) for k, v in meta["gamma_band"].items()}), "", "calibrated",
         "matches LODES mean commute minutes on the model matrix (initialization, not identification)"),
        ("A[i,g], Vout[z,g]", "arrays", "", "calibrated", "exact fit to baseline tract households by group and outside shares"),
        ("office_days onsite", 5.0, "", "assumed", "all workdays on site"),
        ("office_days remote-capable (2026)", 3.0, "[2.0, 4.5]", "assumed", "hybrid average; ACS WFH does not identify hybrid days"),
        ("remote-capable share", round(meta["remote_capable_share_proxy"], 3), "", "observed proxy",
         "ACS C24010 management/business/science/arts share of employed residents; occupation proxy, not actual remote work"),
        ("group composition", "independence within tract", "", "imputed", "income x work status x occupation joint not observed"),
        ("workers per working household", round(meta["wph"], 3), "", "observed (ACS B08202) + assumed 3.3 for 3+", "scales commute cost"),
        ("VOT share of wage", DC["vot_share_of_wage"], "", "assumed", "conventional; not re-verified in this session"),
        ("band incomes", json.dumps({k: round(v) for k, v in dm.band_income.items()}), "", "observed (ACS B19001 bins) + assumed top-bin mean $350k", ""),
        ("transit fare one way", 3.00, "", "observed", "mta.info/fares-tolls, 2026-12-08; flat, OMNY cap ignored"),
        ("outside commute (to NYC jobs)", "75 min, $8 one way", "", "assumed", "enters the outside option"),
        ("outside commute (to outside jobs)", "30 min, $0", "", "assumed", ""),
        ("nonworking outside share", DC["nonworking_outside_share"], "", "assumed", "potential pool for nonworkers"),
        ("out-of-city workplace outside share", DC["outside_zone_outside_share"], "", "assumed", ""),
        ("in-commuter pool", round(meta["outside_pool"]), "", "observed (LODES 2023 JT01) scaled to ACS households", ""),
        ("vacancy v0", "tract ACS vacant share, clipped [0.02,0.35]", "", "observed", "occupied target = stock x (1 - v0)"),
        ("mobility", round(meta["mobility"], 4), "", "observed (ACS B07003 persons) applied to households", "step() only"),
        ("vacancy_elasticity", DC["vacancy_elasticity"], "[0, 2]", "assumed", "step() only: short-run occupancy response"),
        ("earnings map", "SE01+SE02->low; SE02/SE03->mid; SE03->high", "", "imputed", "LODES earnings segments to household income bands"),
    ]
    pd.DataFrame(rows, columns=["parameter", "value", "range", "class", "note"]).to_csv(OUT / "parameters.csv", index=False)
    print("wrote groups.csv, calibration.json, parameters.csv")


# ----------------------------------------------------------------------------- benchmarks (registry R7, R8)
BOUT = OUTPUTS / "phase2" / "benchmarks"


def _local_xy(lat, lon, lat0=40.7784, lon0=-73.9518):
    x = (np.asarray(lon) - lon0) * np.cos(np.radians(lat0)) * 111_320.0
    y = (np.asarray(lat) - lat0) * 110_540.0
    th = np.radians(29.0)                                     # Manhattan street grid rotation (approx.)
    u = x * np.cos(th) - y * np.sin(th)                        # across avenues (east positive)
    v = x * np.sin(th) + y * np.cos(th)                        # along avenues (north positive)
    return u, v


def bench_r7() -> dict:
    """Take the Q Train (SAS Phase 1). Reconstructed pre-2017 network vs current, fixed stock. External, known results:
    never used for calibration. Compares accessibility first, then the housing-cost index."""
    dm = DemandModel.load("base")
    pts = pd.read_parquet(TOUT / "tract_points.parquet").set_index("geoid20").loc[dm.tracts]
    stops = pd.read_parquet(TOUT / "gtfs_stops.parquet")
    new = stops[(stops.feed == "subway") & stops.stop_id.isin(["Q03", "Q04", "Q05"])][["stop_lat", "stop_lon"]].astype(float)
    lat, lon = pts.res_lat.to_numpy(), pts.res_lon.to_numpy()
    d_new = np.min([np.hypot(*(np.array(_local_xy(lat, lon)) - np.array(_local_xy(a, b))[:, None]))
                    for a, b in new.to_numpy()], axis=0)
    u, v = _local_xy(lat, lon)
    u2, _ = _local_xy(new.stop_lat.to_numpy(), new.stop_lon.to_numpy())
    u2 = u2.mean()
    _, v63 = _local_xy(40.764629, -73.966113)                  # Lexington Av/63 St
    _, v96 = _local_xy(40.784318, -73.947152)                  # 96 St (2 Av)
    ues = (pts.cd.to_numpy() == 108) & (v >= v63 - 100) & (v <= v96 + 100)
    corridor = ues & (np.abs(u - u2) <= 255)                   # 1st-3rd Ave (T1 approx.)
    near = ues & (d_new <= 483)                                # <= 0.3 mi crow-fly of a new station (T2 approx.)
    control = ues & ~corridor & (u - u2 >= -1100) & (u - u2 <= 700)
    stock, od = dm.base_stock, dm.base_office_days
    out = {}
    for alpha in [1.0, 2.0, 4.0]:
        dm.alpha = alpha
        pre = dm.solve_static(stock, od, "pre_sas1")
        post = dm.solve_static(stock, od, "base")
        one = dm.step(pre, stock, od, "base")                  # first year after opening, movers only, vacancy response
        res = {}
        for tname, T in [("T1_corridor", corridor), ("T2_within_0.3mi", near)]:
            w = stock
            dd = lambda x: float(np.average(x[T], weights=w[T]) - np.average(x[control], weights=w[control]))
            wk = [k for k, g in enumerate(dm.groups) if g["worker"]]
            cm = lambda s: (s["tract_commute_minutes"][:, wk] * s["hh"][:, wk]).sum(1) / s["hh"][:, wk].sum(1)
            res[tname] = dict(n_treated_tracts=int(T.sum()), n_control_tracts=int(control.sum()),
                              did_commute_minutes_static=dd(cm(post) - cm(pre)),
                              did_log_cost_static=dd(post["log_cost"] - pre["log_cost"]),
                              did_log_cost_first_year=dd(one["log_cost"] - pre["log_cost"]),
                              static_converged=bool(post["converged"] and pre["converged"]))
        out[f"alpha={alpha}"] = res
    dm.alpha = DC["alpha"]
    acc = pd.read_csv(TOUT / "scenario_accessibility.csv", dtype={"geoid20": str})
    a_pre = acc[acc.network == "pre_sas1"].set_index("geoid20").loc[dm.tracts]
    a_b = acc[acc.network == "base"].set_index("geoid20").loc[dm.tracts]
    dmin = a_b.mean_minutes_to_jobs.to_numpy() - a_pre.mean_minutes_to_jobs.to_numpy()
    dacc = a_b.access45.to_numpy() - a_pre.access45.to_numpy()
    acc_res = {t: dict(did_minutes_to_jobweighted_destinations=float(dmin[T].mean() - dmin[control].mean()),
                       did_jobs_within_45min=float(dacc[T].mean() - dacc[control].mean()))
               for t, T in [("T1_corridor", corridor), ("T2_within_0.3mi", near)]}
    # distance gradient across Manhattan (alpha = 2.0)
    pre = dm.solve_static(stock, od, "pre_sas1")
    mh = pts.index.str[:5] == "36061"
    bins = [0, 483, 966, 1609, 3219, 1e9]
    lab = ["0-0.3mi", "0.3-0.6mi", "0.6-1mi", "1-2mi", ">2mi"]
    cut = pd.cut(d_new, bins, labels=lab)
    grad = pd.DataFrame(dict(bin=cut[mh], dlogc=(0 - pre["log_cost"])[mh], dmin=dmin[mh])).groupby("bin", observed=True).agg(
        tracts=("dlogc", "size"), mean_dlog_cost=("dlogc", "mean"), mean_dminutes=("dmin", "mean")).reset_index()
    published = dict(source="Gupta, Van Nieuwerburgh, Kontokosta, 'Take the Q Train', Lincoln Institute WP20AG1 (June 2020), "
                            "data/raw/take_q_train_lincoln_wp/gupta_wp20ag1.pdf",
                     commute_seconds_T1=-193, commute_seconds_range_alt_definitions=[-251, -160], pre_mean_commute_min_treated=43.6,
                     subway_users_commute_seconds=-850, asking_rent_post2013=0.018, asking_rent_post2017=0.0069,
                     price_benchmark=0.102, price_alt_definitions=[0.084, 0.099], price_building_fe_repeat_sales=[0.02, 0.06],
                     treatment="T1: parcels between 1st and 3rd Ave (2nd Ave corridor); T2: within 0.3 mi walking of the 3 new stations; "
                               "control: rest of the UES (Madison, Lexington, York corridors)")
    summary = dict(registry_id="R7", evidence_class="E (external comparison with known published results; not an untouched test)",
                   network_pair="pre_sas1 (reconstruction from fall-2026 GTFS) -> base", stock="fixed (2026 DCP stock)",
                   published=published, model=out, accessibility=acc_res, manhattan_gradient=grad.to_dict("records"),
                   caveats=["Housing-cost index is a dwelling-equivalent price index for all occupied dwellings, not asking rents or "
                            "transaction prices; the paper's price effect is capitalization (rents and discount rates) and is not comparable.",
                            "alpha (log-cost coefficient) is assumed; the cost response scales roughly with 1/alpha, so magnitudes are "
                            "assumption-driven. Only the sign/gradient and the accessibility change test the transport chain.",
                            "Treatment areas are tract-level approximations of the paper's parcel-level definitions (residence points, "
                            "grid-rotated coordinates; crow-fly 0.3 mi).",
                            "The model has no crowding relief on the 4/5/6 (the paper finds Subway x Post effects in the control area too), "
                            "no anticipation, no construction disruption, and the pre network is a reconstruction from current GTFS.",
                            "Demand parameters were calibrated to 2020-24 ACS/LODES with SAS1 open; the counterfactual removes it."])
    BOUT.mkdir(parents=True, exist_ok=True)
    (BOUT / "ws3_r7_take_the_q_train.json").write_text(json.dumps(summary, indent=2, default=float))
    print(json.dumps(dict(model=out["alpha=2.0"], accessibility=acc_res), indent=1, default=float))
    print(grad.to_string())
    return summary


def bench_r8() -> dict:
    """Remote-work conditional replay 2019 -> 2023 (fixed jobs, supplied office-day and stock paths)."""
    dm = DemandModel.load("r2019")
    a23 = acs_tables(2023).set_index("geoid")
    wfh23 = a23.B08301_021.sum() / a23.B08301_001.sum()
    rc23 = (a23.C24010_003 + a23.C24010_039).sum() / a23.C24010_001.sum()
    od19 = dm.base_office_days.copy()
    od23 = od19.copy()
    rem = [k for k, g in enumerate(dm.groups) if g["remote_capable"]]
    od23[rem] = 5 * (1 - wfh23 / rc23)
    s19 = _stock("r2019").reindex(dm.tracts).to_numpy(float)
    s23 = _stock("r2023").reindex(dm.tracts).to_numpy(float)
    base = dm.baseline()
    variants = {
        "office_days_and_stock": dm.solve_static(s23, od23, "base"),
        "office_days_only": dm.solve_static(s19, od23, "base"),
        "stock_only": dm.solve_static(s23, od19, "base"),
    }
    prev = base
    for y in range(1, 5):
        f = y / 4
        prev = dm.step(prev, s19 + f * (s23 - s19), od19 + f * (od23 - od19), "base")
    variants["dynamic_4_steps"] = prev
    # observed
    acs = pd.read_parquet(PROCESSED / "acs5_tracts.parquet")
    r19 = tract10_to_20(acs[acs.acs_end_year == 2019][["geoid", "med_gross_rent"]].dropna()
                        .assign(med_gross_rent=lambda d: np.log(d.med_gross_rent)), ["med_gross_rent"])
    # area-weighted log-median rent is an approximation for split tracts; tracts fully inside one 2010 tract are exact
    rel_w = pd.read_csv(RAW / "census_rel_tract20_tract10" / "tab20_tract20_tract10_natl.txt", sep="|", dtype=str)
    rel_w = rel_w[rel_w.GEOID_TRACT_20.str[:5].isin(NYC)]
    n10 = rel_w.groupby("GEOID_TRACT_20").size()
    r19 = r19.set_index("geoid").med_gross_rent
    r23 = np.log(acs[acs.acs_end_year == 2023].set_index("geoid").med_gross_rent)
    a19 = tract10_to_20(acs_tables(2019), [f"B19001_{l:03d}" for l in range(1, 18)]).set_index("geoid")
    hi = lambda a: a[[f"B19001_{l:03d}" for l in (15, 16, 17)]].sum(1) / a.B19001_001
    obs = pd.DataFrame(index=pd.Index(dm.tracts, name="geoid20"))
    obs["dlog_rent_obs"] = r23.reindex(obs.index) - r19.reindex(obs.index)
    obs["dlog_hh_obs"] = np.log(a23.B19001_001.reindex(obs.index)) - np.log(a19.B19001_001.reindex(obs.index))
    obs["d_high_share_obs"] = hi(a23).reindex(obs.index) - hi(a19).reindex(obs.index)
    obs["single_2010_tract"] = (n10.reindex(obs.index) == 1).to_numpy()
    pts = pd.read_parquet(TOUT / "tract_points.parquet").set_index("geoid20").loc[dm.tracts]
    gc = np.array([40.7527, -73.9772])
    obs["km_to_midtown"] = np.hypot((pts.res_lat - gc[0]) * 110.54, (pts.res_lon - gc[1]) * 84.3).to_numpy()
    hband = [k for k, g in enumerate(dm.groups) if g["band"] == "high"]
    rows, preds = [], {}
    for name, s in variants.items():
        p = pd.DataFrame(index=obs.index)
        p["dlog_cost_pred"] = s["log_cost"]
        p["dlog_hh_pred"] = np.log(s["hh"].sum(1)) - np.log(base["hh"].sum(1))
        p["d_high_share_pred"] = s["hh"][:, hband].sum(1) / s["hh"].sum(1) - base["hh"][:, hband].sum(1) / base["hh"].sum(1)
        preds[name] = p
        m = obs.join(p)
        def sp(a, b, mask=None):
            d = m if mask is None else m[mask]
            d = d[[a, b]].dropna()
            return float(d[a].rank().corr(d[b].rank())), int(len(d))
        def slope(col, d=m):
            d = d[[col, "km_to_midtown"]].dropna()
            return float(np.polyfit(d.km_to_midtown, d[col] - d[col].mean(), 1)[0])
        rc_all, n_all = sp("dlog_cost_pred", "dlog_rent_obs")
        rc_one, n_one = sp("dlog_cost_pred", "dlog_rent_obs", m.single_2010_tract)
        rh, nh = sp("d_high_share_pred", "d_high_share_obs")
        rows.append(dict(variant=name, converged=bool(s["converged"]), spearman_cost_vs_rent=rc_all, n=n_all,
                         spearman_cost_vs_rent_unsplit_tracts=rc_one, n_unsplit=n_one,
                         spearman_high_income_share=rh, n_high=nh,
                         slope_pred_dlog_cost_per_km=slope("dlog_cost_pred"), slope_obs_dlog_rent_per_km=slope("dlog_rent_obs"),
                         slope_pred_d_high_share_per_km=slope("d_high_share_pred"), slope_obs_d_high_share_per_km=slope("d_high_share_obs"),
                         nyc_households_change_pred=float(s["hh"].sum() - base["hh"].sum()),
                         outside_change_pred=float(s["outside"].sum() - base["outside"].sum())))
    tab = pd.DataFrame(rows)
    nyc_hh_obs = float(a23.B19001_001.reindex(dm.tracts).sum() - a19.B19001_001.reindex(dm.tracts).sum())
    supplied = dict(office_days_remote_2019=float(od19[rem[0]]), office_days_remote_2023=float(od23[rem[0]]),
                    acs_wfh_share_2015_19=float(dm.meta["wfh_share_acs"]), acs_wfh_share_2019_23=float(wfh23),
                    stock_change=float(s23.sum() - s19.sum()),
                    jobs_and_workplaces="fixed at LODES 2019 (not updated)", incomes="fixed at ACS 2015-19 band means",
                    not_modeled=["pandemic mortality/out-migration", "immigration", "interest rates", "amenity shocks",
                                 "employment relocation", "income growth", "rent regulation", "household formation"])
    summary = dict(registry_id="R8", evidence_class="E (conditional replay / sensitivity; pandemic is not an isolated remote-work shock)",
                   supplied_paths=supplied, results=tab.to_dict("records"), observed_nyc_households_change_acs=nyc_hh_obs,
                   caveats=["ACS 5-year windows 2015-19 and 2019-23 overlap in 2019 and are smoothed period estimates.",
                            "2015-19 tract values are moved to 2020 tracts by land-area share; split tracts are approximate.",
                            "Observed outcome is ACS median gross rent of occupied rental units (incl. regulated), not a housing-cost index.",
                            "Office days: all ACS work-from-home attributed to the remote-capable proxy group as full days at home."])
    BOUT.mkdir(parents=True, exist_ok=True)
    (BOUT / "ws3_r8_remote_work_replay.json").write_text(json.dumps(summary, indent=2, default=float))
    obs.join(preds["office_days_and_stock"]).reset_index().to_csv(BOUT / "ws3_r8_tract_predictions.csv", index=False)
    print(json.dumps(supplied, indent=1, default=float))
    print(tab.T.to_string())
    print("observed NYC households change (ACS, same tracts):", nyc_hh_obs)
    return summary


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "acs":
        for y in (sys.argv[2:] or ["2024", "2023", "2019"]):
            d = acs_tables(int(y)); print(y, d.shape)
    elif cmd == "build":
        build(*(sys.argv[2:3] or ["base"]))
        if (sys.argv[2:3] or ["base"])[0] == "base":
            write_tables("base")
    elif cmd == "r7":
        bench_r7()
    elif cmd == "r8":
        bench_r8()
    elif cmd == "tables":
        write_tables(*(sys.argv[2:3] or ["base"]))
