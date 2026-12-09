"""Rezoning event study: permit hazards on upzoned lots vs matched never-rezoned lots.
Protocol: docs/rezoning_event_study_protocol.md (written after the treatment build, before any outcome was read).

    python -m nychwm.rezoning treatment   # rezoning actions, treated lots, control pool (no outcomes)
    python -m nychwm.rezoning risk        # pre-period M2-recipe risk score for every stack (no outcomes)
    python -m nychwm.rezoning estimate    # outcomes, matching, estimates, bootstrap (run once)
"""
from __future__ import annotations

import json
import sys

import geopandas as gpd
import numpy as np
import pandas as pd

from .paths import OUTPUTS, PROCESSED, RAW

OUT = OUTPUTS / "runs" / "rezoning"
# vintage -> month its data became public (readme / data dictionary date; 19v2+ as in sources.yaml)
VINTAGE_DATE = {"14v2": "2014-12", "15v1": "2015-06", "16v1": "2016-03", "16v2": "2016-10", "17v1": "2017-12",
                "18v1": "2018-06", "18v2_1": "2019-03", "19v2": "2019-11", "20v8": "2020-12", "21v3": "2021-09",
                "22v3": "2022-11", "23v3": "2023-10", "24v4": "2024-12"}
VINTAGES = list(VINTAGE_DATE)
COHORTS = list(range(2016, 2024))        # adoption years built; primary analysis uses 2016-2021 (see protocol)
PRIMARY_COHORTS = list(range(2016, 2022))
LAST_OUTCOME_YEAR = 2024                 # City of Yes adopted 2024-12-05; 2025+ permits excluded
# ACS 5-year end year usable at each stack origin (summary file HTTP Last-Modified before the origin)
ACS_AT_ORIGIN = {2015: 2013, 2016: 2014, 2017: 2015, 2018: 2016, 2019: 2017, 2020: 2018, 2021: 2019, 2022: 2019}
NEIGHBORHOOD_MIN_ACRES = 20.0
BUFFER_FT = 1000.0


def _vdate(v):
    return pd.Timestamp(VINTAGE_DATE[v] + "-01") + pd.offsets.MonthEnd(0)


def origin_vintage(origin: pd.Timestamp) -> str:
    """Latest vintage whose data month ended before the origin."""
    return [v for v in VINTAGES if _vdate(v) < origin][-1]


def post_vintage(adopted: pd.Timestamp) -> str:
    """First vintage at least two months after adoption (zoning fields updated)."""
    return [v for v in VINTAGES if _vdate(v) >= adopted + pd.DateOffset(months=2)][0]


def norm_zone(s: pd.Series) -> pd.Series:
    return s.fillna("NONE").astype(str).str.upper().str.replace(r"\s+", "", regex=True)


def load_vintage(v: str, cols=("bbl", "boro", "zonedist1", "spdist1", "residfar", "lotarea", "xcoord", "ycoord",
                                 "appbbl", "lot", "landuse", "unitsres", "bldgarea")) -> pd.DataFrame:
    d = pd.read_parquet(PROCESSED / f"pluto_{v}.parquet", columns=list(cols))
    d = d[d["bbl"].notna()].drop_duplicates("bbl").reset_index(drop=True)
    d["zone"] = norm_zone(d["zonedist1"])
    return d


def far_lookup() -> dict:
    """Residential FAR by zoning district from one vintage (23v3, pre-City of Yes): the most common ResidFAR among
    lots with that district, preferring lots outside special districts. One table for every vintage, so PLUTO's 19v2
    change in how ResidFAR is derived does not look like a rezoning."""
    d = load_vintage("23v3")
    d = d[d["residfar"].notna()]
    mode = lambda s: s.round(2).mode().iloc[0]
    out = d.groupby("zone")["residfar"].agg(mode).to_dict()
    out.update(d[d["spdist1"].isna()].groupby("zone")["residfar"].agg(mode).to_dict())
    return out


def actions() -> gpd.GeoDataFrame:
    m = gpd.read_file(RAW / "mih_areas" / "m79g-k9r4.geojson").to_crs(2263)
    m["adopted"] = pd.to_datetime(m["date_adopte"]).dt.tz_localize(None)
    m["cohort"] = m["adopted"].dt.year
    zap = pd.read_csv(next(p for p in (RAW / "zap_projects").iterdir() if p.suffix == ".csv"), dtype=str)
    m = m.merge(zap[["project_id", "applicant_type"]].drop_duplicates("project_id"), on="project_id", how="left")
    m["action"] = m["project_id"].fillna("NA") + "|" + m["adopted"].dt.strftime("%Y-%m-%d")
    g = m.dissolve(by="action", aggfunc={"project_nam": "first", "adopted": "first", "cohort": "first",
                                          "applicant_type": "first", "boro": "first"}).reset_index()
    g["acres"] = g.geometry.area / 43560
    g["kind"] = np.where((g["applicant_type"] == "DCP") | ((g["applicant_type"] == "Other Public Agency")
                                                           & (g["acres"] >= NEIGHBORHOOD_MIN_ACRES)),
                         "neighborhood", "site")
    return g


def treatment():
    OUT.mkdir(parents=True, exist_ok=True)
    acts = actions()
    lk = far_lookup()
    every = acts.union_all()
    rows = []
    for c in COHORTS:
        origin = pd.Timestamp(f"{c - 1}-01-01")
        v0 = origin_vintage(origin)
        lots = load_vintage(v0)
        ok = lots["xcoord"].notna() & (lots["xcoord"] > 0)
        pts = gpd.GeoDataFrame(lots[ok], geometry=gpd.points_from_xy(lots.loc[ok, "xcoord"], lots.loc[ok, "ycoord"]), crs=2263)
        a = acts[acts["cohort"] == c]
        hit = gpd.sjoin(pts, a[["action", "project_nam", "adopted", "kind", "acres", "geometry"]], predicate="within")
        hit = hit[~hit.index.duplicated()]
        for act, h in hit.groupby("action"):
            v1 = post_vintage(h["adopted"].iloc[0])
            post = load_vintage(v1, cols=("bbl", "zonedist1", "residfar", "appbbl"))
            pz = post.set_index("bbl")["zone"]
            # merged/renumbered lots: post lot whose apportionment parent is this lot
            app = post.dropna(subset=["appbbl"]).drop_duplicates("appbbl").set_index("appbbl")["zone"]
            z1 = h["bbl"].map(pz).fillna(h["bbl"].map(app))
            f0 = h["zone"].map(lk)
            f1 = z1.map(lk)
            rows.append(pd.DataFrame(dict(cohort=c, action=act, project=h["project_nam"], kind=h["kind"],
                                          adopted=h["adopted"], origin_vintage=v0, post_vintage=v1, bbl=h["bbl"],
                                          boro=h["boro"], zone0=h["zone"], zone1=z1, far0=f0, far1=f1,
                                          residfar0_pluto=h["residfar"], lotarea=h["lotarea"])))
    t = pd.concat(rows, ignore_index=True)
    t["zone_changed"] = t["zone1"].notna() & (t["zone0"] != t["zone1"])
    t["upzoned"] = t["zone_changed"] & (t["far1"] > t["far0"] + 1e-6)
    t["margin"] = np.where(t["far0"] > 0, "intensive", "extensive")
    t["dlogfar"] = np.where(t["far0"] > 0, np.log(t["far1"] / t["far0"]), np.nan)
    t.to_parquet(OUT / "treated_candidates.parquet", index=False)

    # never-rezoned control pool: zoning district identical in every vintage 14v2..23v3, outside and >1,000 ft
    # from every MIH area (any adoption date)
    zs = [load_vintage(v, cols=("bbl", "zonedist1")).set_index("bbl")["zone"].rename(v) for v in VINTAGES if v != "24v4"]
    Z = pd.concat(zs, axis=1, join="inner")
    stable = Z.nunique(axis=1).eq(1)
    base = load_vintage("23v3")
    base = base[base["bbl"].isin(stable[stable].index) & base["xcoord"].notna() & (base["xcoord"] > 0)]
    near = gpd.GeoSeries([every.buffer(BUFFER_FT)], crs=2263)
    bp = gpd.GeoDataFrame(base[["bbl"]], geometry=gpd.points_from_xy(base["xcoord"], base["ycoord"]), crs=2263)
    inside = bp.within(near.iloc[0])
    pool = base.loc[~inside.values, "bbl"]
    pd.DataFrame({"bbl": pool}).to_parquet(OUT / "control_pool.parquet", index=False)

    acts.drop(columns="geometry").to_csv(OUT / "actions.csv", index=False)
    s = t.groupby(["cohort", "kind"]).agg(actions=("action", "nunique"), lots_in_area=("bbl", "size"),
                                         upzoned=("upzoned", "sum"),
                                         intensive=("margin", lambda m: int(((m == "intensive") & t.loc[m.index, "upzoned"]).sum())),
                                         extensive=("margin", lambda m: int(((m == "extensive") & t.loc[m.index, "upzoned"]).sum())))
    up = t[t["upzoned"] & (t["margin"] == "intensive")]
    meta = dict(control_pool=int(len(pool)), stable_zone_lots=int(stable.sum()), lookup_zones=len(lk),
                zone1_missing=int(t["zone1"].isna().sum()),
                intensive_dlogfar=dict(mean=float(up["dlogfar"].mean()), median=float(up["dlogfar"].median()),
                                       p10=float(up["dlogfar"].quantile(.1)), p90=float(up["dlogfar"].quantile(.9))))
    (OUT / "treatment_meta.json").write_text(json.dumps(meta, indent=2))
    s.to_csv(OUT / "treatment_summary.csv")
    print(s.to_string())
    print(json.dumps(meta, indent=2))
    big = t[t.upzoned].groupby(["project", "cohort", "kind"]).agg(lots=("bbl", "size"), dlogfar=("dlogfar", "mean"),
                                                                  extensive=("margin", lambda m: (m == "extensive").mean()))
    print(big.sort_values("lots", ascending=False).head(20).round(2).to_string())


# ----------------------------------------------------------------------------- pre-period risk (no outcomes used)
CATS = ["landuse", "bldgclass1", "zonedist1", "zone_family", "ownertype", "lottype", "boro"]


def _jobs():
    from .panel import dedupe_nb, load_jobs, qualifying_nb
    jobs = load_jobs()
    nb, _ = dedupe_nb(qualifying_nb(jobs))
    return jobs, nb


def _later(v0):
    i = VINTAGES.index(v0)
    return {v: pd.read_parquet(PROCESSED / f"pluto_{v}.parquet", columns=["bbl", "appbbl"]) for v in VINTAGES[i + 1:] + ["26v3"]}


def risk():
    """M2 recipe (frozen config, base features) fit on contract training origins 2020+2021, scored on every stack's
    origin frame. The frame's own 12-month labels are dropped unread."""
    from .benchmark import SEED, load
    from .models import GBHurdle
    from .panel import origin_frame
    fz = json.loads((OUTPUTS / "runs" / "benchmark_full" / "frozen_choices.json").read_text())["choices"]
    full = load("full")
    m = GBHurdle("base", fz["M2"], SEED, "M2_risk").fit(full[full["origin"].isin([2020, 2021])])
    acs = pd.concat([pd.read_parquet(PROCESSED / "acs5_tracts.parquet"),
                     pd.read_parquet(PROCESSED / "acs5_tracts_eventstudy.parquet")], ignore_index=True)
    jobs, nb = _jobs()
    ref22 = pd.read_parquet(PROCESSED / "pluto_22v3.parquet", columns=["bbl", "geoid20_pluto"])
    frames = []
    for c in COHORTS:
        origin = pd.Timestamp(f"{c - 1}-01-01")
        v0 = origin_vintage(origin)
        vint_all = {v0: pd.read_parquet(PROCESSED / f"pluto_{v0}.parquet"), **_later(v0)}
        oc = {"date": str(origin.date()), "pluto": v0, "acs_end_year": ACS_AT_ORIGIN[c - 1], "hdb_asof": None}
        f, _ = origin_frame(c - 1, oc, nb=nb, jobs=jobs, acs=acs, ref22=ref22, vint_all=vint_all, order=list(vint_all))
        for col in CATS:
            f[col] = pd.Categorical(f[col], categories=full[col].cat.categories) if col in full else f[col]
        f["risk"] = m.predict(f)[0]
        keep = ["bbl", "boro", "zone_family", "lotarea", "condo", "x_ft", "y_ft", "geoid20", "risk"]
        frames.append(f[keep].assign(cohort=c, origin_vintage=v0))
        print(f"stack {c}: origin {origin.date()} vintage {v0} acs {ACS_AT_ORIGIN[c - 1]} lots {len(f):,} "
              f"mean risk {f['risk'].mean():.5f} acs missing {f['acs_med_rent'].isna().mean():.3f}", flush=True)
    pd.concat(frames, ignore_index=True).to_parquet(OUT / "stack_risk.parquet", index=False)


# ----------------------------------------------------------------------------- outcomes, matching, estimation
E = list(range(-4, 4))                 # event years kept
REF, ANT, POST = [-4, -3, -2], [-1], [1, 2, 3]
FAMILY = {"R": "R", "C": "C", "MX": "MX", "M": "M"}
REPS = 500


def _lot_year_outcomes(c, lots, jobs_nb):
    """Qualifying NB permits in calendar years c-4..min(c+3, 2024), linked to the stack-origin lots."""
    from .panel import Linker
    v0 = lots["origin_vintage"].iloc[0]
    later = list(_later(v0).values())
    base = pd.read_parquet(PROCESSED / f"pluto_{v0}.parquet", columns=["bbl", "xcoord", "ycoord"])
    base = base[base["bbl"].notna()].drop_duplicates("bbl").reset_index(drop=True)
    lk = Linker(base, later)
    y0, y1 = c - 4, min(c + 3, LAST_OUTCOME_YEAR)
    ev = jobs_nb[(jobs_nb["datepermit"].dt.year >= y0) & (jobs_nb["datepermit"].dt.year <= y1)].copy()
    ev = ev.join(lk.link(ev))
    ev = ev[ev["link_bbl"].notna()]
    ev["e"] = ev["datepermit"].dt.year - c
    g = ev.groupby(["link_bbl", "e"]).agg(units=("classaprop", "sum"))
    ymat = np.zeros((len(lots), len(E)))
    umat = np.zeros((len(lots), len(E)))
    pos = pd.Series(np.arange(len(lots)), index=lots["bbl"].values)
    pos = pos[~pos.index.duplicated()]
    for (b, e), r in g.iterrows():
        if b in pos.index and e in E:
            ymat[pos[b], E.index(e)] = 1.0
            umat[pos[b], E.index(e)] = r["units"]
    for k, e in enumerate(E):
        if c + e > LAST_OUTCOME_YEAR:
            ymat[:, k] = np.nan
            umat[:, k] = np.nan
    return ymat, umat, dict(cohort=c, linked_jobs=len(ev), link_methods=ev["link_method"].value_counts().to_dict())


def build_contributions(K=5, caliper_sd=0.25):
    from sklearn.neighbors import NearestNeighbors
    risk_all = pd.read_parquet(OUT / "stack_risk.parquet")
    cand = pd.read_parquet(OUT / "treated_candidates.parquet")
    cand = cand[cand["upzoned"]]
    pool = set(pd.read_parquet(OUT / "control_pool.parquet")["bbl"])
    _, nb = _jobs()
    rows, cells, audit = [], [], []
    for c in COHORTS:
        lots = risk_all[risk_all["cohort"] == c].reset_index(drop=True)
        ok = (lots["lotarea"].fillna(0) > 0) & ~lots["condo"].fillna(False) & lots["risk"].notna()
        ymat, umat, la = _lot_year_outcomes(c, lots, nb)
        lots["lr"] = np.log(lots["risk"].clip(1e-6, 1 - 1e-6) / (1 - lots["risk"].clip(1e-6, 1 - 1e-6)))
        sd = lots.loc[ok, "lr"].std()
        tr = cand[cand["cohort"] == c].drop_duplicates("bbl").set_index("bbl")
        is_t = lots["bbl"].isin(tr.index) & ok
        is_c = lots["bbl"].isin(pool) & ok & ~lots["bbl"].isin(cand["bbl"])
        lots["cell"] = lots["boro"].astype(str) + "|" + lots["zone_family"].astype(str)
        # no-matching sensitivity: cell means over the whole pool
        cm = pd.DataFrame(np.c_[ymat, umat][is_c.values], index=lots.loc[is_c, "cell"]).groupby(level=0).mean()
        dropped = 0
        for cell, ti in lots[is_t].groupby("cell"):
            ci = lots[is_c & (lots["cell"] == cell)]
            if len(ci) < K:
                dropped += len(ti)
                continue
            nn = NearestNeighbors(n_neighbors=K).fit(ci[["lr"]].to_numpy())
            d, ix = nn.kneighbors(ti[["lr"]].to_numpy())
            for j, (i, r) in enumerate(ti.iterrows()):
                use = d[j] <= caliper_sd * sd
                if use.sum() < K:
                    dropped += 1
                    continue
                cidx = ci.index.to_numpy()[ix[j]]
                t = tr.loc[r["bbl"]]
                rows.append(dict(cohort=c, bbl=r["bbl"], block=r["bbl"][:6], action=t["action"], project=t["project"],
                                 kind=t["kind"], margin=t["margin"], dlogfar=t["dlogfar"], risk=r["risk"],
                                 ctrl_risk=float(lots.loc[cidx, "risk"].mean()),
                                 **{f"ty{e}": ymat[i, k] for k, e in enumerate(E)},
                                 **{f"cy{e}": np.nanmean(ymat[cidx, k]) if c + e <= LAST_OUTCOME_YEAR else np.nan for k, e in enumerate(E)},
                                 **{f"tu{e}": umat[i, k] for k, e in enumerate(E)},
                                 **{f"cu{e}": np.nanmean(umat[cidx, k]) if c + e <= LAST_OUTCOME_YEAR else np.nan for k, e in enumerate(E)},
                                 **{f"ny{e}": cm.loc[cell, k] if c + e <= LAST_OUTCOME_YEAR else np.nan for k, e in enumerate(E)},
                                 **{f"nu{e}": cm.loc[cell, len(E) + k] if c + e <= LAST_OUTCOME_YEAR else np.nan for k, e in enumerate(E)}))
        audit.append(dict(**la, treated=int(is_t.sum()), controls_pool=int(is_c.sum()), dropped_no_match=dropped,
                          logit_risk_sd=float(sd)))
        print(audit[-1], flush=True)
    out = pd.DataFrame(rows)
    out.to_parquet(OUT / f"contributions_K{K}.parquet", index=False)
    pd.DataFrame(audit).to_csv(OUT / f"matching_audit_K{K}.csv", index=False)
    return out


def _agg(d, ref, post, prefix=("t", "c"), var="y", drop_years=()):
    """Per-row window means (events per lot-year) for treated and control; years in drop_years excluded."""
    out = {}
    for g in prefix:
        for nm, win in [("ref", ref), ("post", post)]:
            cols = [f"{g}{var}{e}" for e in win]
            x = d[cols].to_numpy(float).copy()
            for k, e in enumerate(win):
                x[(d["cohort"] + e).isin(drop_years).to_numpy(), k] = np.nan
            out[f"{g}_{nm}"] = np.nanmean(x, axis=1)
    return pd.DataFrame(out, index=d.index)


def _ratio(a):
    return (a["t_post"] / a["t_ref"]) / (a["c_post"] / a["c_ref"])


def estimate_one(d, ref=REF, post=POST, var="y", ctrl="c", drop_years=(), reps=REPS, seed=0):
    a = _agg(d, ref, post, ("t", ctrl), var, drop_years).rename(columns=lambda c: c.replace(f"{ctrl}_", "c_"))
    a["block"] = d["block"].values
    a = a.dropna()
    bs = a.groupby("block")[["t_ref", "t_post", "c_ref", "c_post"]].sum()
    point = bs.sum()
    m = _ratio(point)
    n = len(a)
    lvl = ((point["t_post"] - point["t_ref"]) - (point["c_post"] - point["c_ref"])) / n * 1000
    rng = np.random.default_rng(seed)
    W = rng.multinomial(len(bs), np.ones(len(bs)) / len(bs), size=reps)
    S = W @ bs.to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        mb = (S[:, 1] / S[:, 0]) / (S[:, 3] / S[:, 2])
    lo, hi = np.nanpercentile(mb, [2.5, 97.5])
    return dict(n_treated=n, blocks=len(bs), t_ref=point["t_ref"] / n * 1000, t_post=point["t_post"] / n * 1000,
                c_ref=point["c_ref"] / n * 1000, c_post=point["c_post"] / n * 1000, did_per_1000=lvl,
                multiplier=m, lo95=lo, hi95=hi, share_boot_undefined=float(np.mean(~np.isfinite(mb))))


def implied_sigma(mult25):
    """sigma with M(1.25; sigma) = mult25 at the median tract: M = 2 * logistic(a / sigma), a = -log(0.75 + 0.25/1.25)."""
    a = -np.log(0.75 + 0.25 / 1.25)
    if mult25 >= 2:
        return 0.05
    if mult25 <= 1:
        return 2.0
    x = np.log((mult25 / 2) / (1 - mult25 / 2))
    return float(np.clip(a / x, 0.05, 2.0))


def sim_multiplier(sigma, f=1.25):
    a = -np.log(0.75 + 0.25 / f)
    return 2.0 / (1.0 + np.exp(-a / sigma))


def estimate():
    if (OUT / "estimates.json").exists():
        raise SystemExit("estimates.json exists: the outcome step was already run once (protocol). Delete it deliberately to rerun.")
    d5 = build_contributions(5)
    d10 = build_contributions(10)
    prim = lambda d: d[(d.kind == "neighborhood") & (d.margin == "intensive") & d.cohort.isin(PRIMARY_COHORTS)]
    res = []
    def add(name, d, **kw):
        r = estimate_one(d, **kw)
        res.append(dict(spec=name, **{k: (list(v) if isinstance(v, (list, tuple)) else v) for k, v in kw.items()}, **r))
        print(f"{name:44s} n={r['n_treated']:5d} m={r['multiplier']:.2f} [{r['lo95']:.2f}, {r['hi95']:.2f}] "
              f"T {r['t_ref']:.1f}->{r['t_post']:.1f}  C {r['c_ref']:.1f}->{r['c_post']:.1f} per 1000", flush=True)
        return r
    P = prim(d5)
    p = add("primary: neighborhood intensive 2016-21", P)
    pu = add("units: neighborhood intensive", P, var="u")
    add("pretrend: e=-2 vs e=-4,-3", P, ref=[-4, -3], post=[-2])
    for e in E:
        if e not in REF:
            add(f"event e={e}", P, post=[e])
    add("sens: drop calendar 2022", P, drop_years=(2022,))
    add("sens: K=10", prim(d10))
    add("sens: no matching (cell means)", P, ctrl="n")
    add("sens: reference incl. e=-1", P, ref=REF + ANT)
    med = P["dlogfar"].median()
    add("dose: dlogFAR below median", P[P.dlogfar <= med])
    add("dose: dlogFAR above median", P[P.dlogfar > med])
    add("sens: cohorts 2016-2023", d5[(d5.kind == "neighborhood") & (d5.margin == "intensive")], post=[1, 2, 3])
    add("secondary: neighborhood extensive", d5[(d5.kind == "neighborhood") & (d5.margin == "extensive") & d5.cohort.isin(PRIMARY_COHORTS)])
    add("secondary: site intensive", d5[(d5.kind == "site") & (d5.margin == "intensive") & d5.cohort.isin(PRIMARY_COHORTS)])
    add("secondary: site extensive", d5[(d5.kind == "site") & (d5.margin == "extensive") & d5.cohort.isin(PRIMARY_COHORTS)])
    for pr in P["project"].unique():
        add(f"plan only: {pr}", P[P.project == pr])
        add(f"leave out: {pr}", P[P.project != pr])
    tab = pd.DataFrame(res)
    tab.to_csv(OUT / "estimates.csv", index=False)
    dl = float(P["dlogfar"].mean())
    eps = lambda m: np.log(m) / dl if m > 0 else -np.inf
    e_pt, e_lo, e_hi = eps(p["multiplier"]), eps(p["lo95"]), eps(p["hi95"])
    m25 = lambda e: float(np.exp(e * np.log(1.25)))
    sig = dict(point=implied_sigma(m25(e_pt)), from_hi=implied_sigma(m25(e_hi)),
               from_lo=implied_sigma(m25(e_lo)) if p["lo95"] > 1 else 2.0)
    size_eta = np.log(pu["multiplier"] / p["multiplier"]) / dl
    out = dict(primary=p, units=pu, mean_dlogfar=dl, elasticity=dict(point=e_pt, lo95=e_lo, hi95=e_hi),
               hazard_multiplier_at_plus25=dict(point=m25(e_pt), lo95=m25(e_lo) if np.isfinite(e_lo) else 0.0, hi95=m25(e_hi)),
               implied_sigma=sig, size_elasticity_point=float(size_eta),
               size_multiplier_at_plus25_point=float(np.exp(size_eta * np.log(1.25))),
               sim_multiplier_at_current_sigma=dict(s015=sim_multiplier(0.15), s030=sim_multiplier(0.30), s060=sim_multiplier(0.60)))
    (OUT / "estimates.json").write_text(json.dumps(out, indent=2, default=float))
    print(json.dumps(out, indent=2, default=float))


if __name__ == "__main__":
    {"treatment": treatment, "risk": risk, "estimate": estimate}[sys.argv[1]]()
