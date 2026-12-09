"""Audit of the phase-1 rezoning event study (registry R5; evidence class E: re-analysis of outcomes already read once).

Reads the frozen phase-1 artifacts in outputs/runs/rezoning/ (never writes there) and re-derives lot-year outcomes with the
phase-1 functions, so every number here can be traced to the same linking and the same matching rule.

    python -m nychwm.rezoning_audit run
Outputs: outputs/phase2/rezoning_audit/
"""
from __future__ import annotations

import itertools
import json
import sys

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy import stats

from . import rezoning as rz
from .paths import OUTPUTS, PROCESSED, RAW

OUT = OUTPUTS / "phase2" / "rezoning_audit"
OUT.mkdir(parents=True, exist_ok=True)
RUN = OUTPUTS / "runs" / "rezoning"
E = rz.E
REF, POST = rz.REF, rz.POST


def primary(d):
    return d[(d.kind == "neighborhood") & (d.margin == "intensive") & d.cohort.isin(rz.PRIMARY_COHORTS)]


# ------------------------------------------------------------------------------------------------ 1. reproduce
def reproduce() -> dict:
    d = pd.read_parquet(RUN / "contributions_K5.parquet")
    r = rz.estimate_one(primary(d))
    frozen = json.loads((RUN / "estimates.json").read_text())["primary"]
    return dict(reproduced_multiplier=r["multiplier"], frozen_multiplier=frozen["multiplier"],
                identical=bool(abs(r["multiplier"] - frozen["multiplier"]) < 1e-12), lo95=r["lo95"], hi95=r["hi95"])


# ------------------------------------------------------------------------------------------------ 2. timing
def timing() -> pd.DataFrame:
    acts = pd.read_csv(RUN / "actions.csv")
    zap = pd.read_csv(next(p for p in (RAW / "zap_projects").iterdir() if p.suffix == ".csv"), dtype=str)
    a = acts[(acts.kind == "neighborhood")].copy()
    a["project_id"] = a.action.str.split("|").str[0]
    a = a.merge(zap[["project_id", "project_name", "noticed_date", "certified_referred", "approval_date", "completed_date"]]
                .drop_duplicates("project_id"), on="project_id", how="left")
    a["adopted"] = pd.to_datetime(a.adopted)
    for c in ["noticed_date", "certified_referred", "completed_date"]:
        a[c] = pd.to_datetime(a[c], errors="coerce").dt.tz_localize(None)
    a["cert_event_year"] = a.certified_referred.dt.year - a.cohort
    a["months_cert_to_adoption"] = (a.adopted - a.certified_referred).dt.days / 30.44
    a["ref_years"] = a.cohort.map(lambda c: f"{c - 4}-{c - 2}")
    a["ref_years_after_certification"] = [sum(1 for e in REF if (c + e) >= cy) if pd.notna(cy) else np.nan
                                         for c, cy in zip(a.cohort, a.certified_referred.dt.year)]
    a["post_years_capped_2024"] = a.cohort.map(lambda c: sum(1 for e in POST if c + e <= rz.LAST_OUTCOME_YEAR))
    cols = ["project_nam", "action", "cohort", "adopted", "acres", "noticed_date", "certified_referred",
            "cert_event_year", "months_cert_to_adoption", "ref_years", "ref_years_after_certification", "post_years_capped_2024"]
    return a[cols].sort_values("adopted")


# ------------------------------------------------------------------------------------------------ 3. anticipation
def anticipation(d) -> dict:
    P = primary(d)
    n = len(P)
    ctrl_rate = np.nanmean(P[[f"cy{e}" for e in REF]].to_numpy())          # control events per lot-year, ref window
    tr_ref = np.nanmean(P[[f"ty{e}" for e in REF]].to_numpy())
    obs_m1 = float(np.nansum(P["ty-1"]))
    lam_t = tr_ref * n
    lam_c = float(np.nanmean(P["cy-1"])) * n
    prof = {e: dict(treated_per_1000=1000 * float(np.nanmean(P[f"ty{e}"])), control_per_1000=1000 * float(np.nanmean(P[f"cy{e}"])),
                    treated_events=float(np.nansum(P[f"ty{e}"]))) for e in E}
    return dict(n_lots=n, treated_events_e_minus1=obs_m1, expected_at_treated_ref_rate=lam_t,
                p_zero_if_treated_ref_rate=float(np.exp(-lam_t)), expected_at_control_e_minus1_rate=lam_c,
                p_zero_if_control_rate=float(np.exp(-lam_c)), control_ref_rate_per_1000=1000 * ctrl_rate,
                event_profile=prof,
                reading=(f"Zero treated permits in e=-1 against {lam_t:.1f} expected at the treated reference rate (probability "
                         f"{np.exp(-lam_t):.3f} under no change): modest evidence of a pre-adoption dip, i.e. waiting for the new "
                         "rules (a form of anticipation). It says nothing about pre-trends: e=-2 is above the reference mean, and "
                         "the e=-2 vs e=-4,-3 contrast (1.98 [0.43, 12.2]) is uninformative. Pre-trends are not ruled out, and "
                         "the reference window may itself include anticipation responses to announcements before certification."))


# ------------------------------------------------------------------------------------------------ 4. nuisance-model leakage
def leakage() -> dict:
    """The risk score (matching feature) is the M2 recipe fit on contract origins 2020 and 2021, whose labels are permits in
    2020 and 2021 - inside the post windows of the 2017-2019 cohorts and partly the 2016 cohort's. Count how much of that
    training signal comes from lots that are themselves treated, and from lots in any MIH area."""
    full = pd.read_parquet(PROCESSED / "panel_full.parquet", columns=["bbl", "origin", "y", "x_ft", "y_ft", "eligible"])
    tr = full[full.origin.isin([2020, 2021]) & full.eligible]
    cand = pd.read_parquet(RUN / "treated_candidates.parquet")
    up = cand[cand.upzoned]
    prim_bbl = set(primary(pd.read_parquet(RUN / "contributions_K5.parquet")).bbl)
    mih = gpd.read_file(RAW / "mih_areas" / "m79g-k9r4.geojson").to_crs(2263)
    ok = tr.x_ft.notna()
    pts = gpd.GeoDataFrame(tr[ok], geometry=gpd.points_from_xy(tr.loc[ok, "x_ft"], tr.loc[ok, "y_ft"]), crs=2263)
    j = gpd.sjoin(pts[["geometry"]], mih[["geometry"]], how="left", predicate="within")
    in_mih = j[~j.index.duplicated()]["index_right"].notna().reindex(tr.index).fillna(False)
    ev = tr.y == 1
    return dict(training_rows=int(len(tr)), training_events=int(ev.sum()),
                events_on_primary_treated_lots=int((ev & tr.bbl.isin(prim_bbl)).sum()),
                events_on_any_upzoned_candidate=int((ev & tr.bbl.isin(set(up.bbl))).sum()),
                events_inside_any_mih_area=int((ev & in_mih).sum()),
                share_events_inside_mih=float((ev & in_mih).sum() / ev.sum()),
                reading=("The nuisance (risk) model was trained on outcomes dated after most adoptions. Features are origin-dated, "
                         "so no treated lot's own post-period outcome enters its own score directly, but the score function "
                         "partly learned from post-rezoning permits in rezoned areas. The direction of any bias is toward "
                         "higher scores for lots that resemble rezoned lots, i.e. matched controls drawn from higher-risk lots, "
                         "which biases the multiplier toward 1 or below. A pre-period-only nuisance fit was not possible "
                         "with phase-1 labels (the earliest contract origin is 2020)."))


# ------------------------------------------------------------------------------------------------ 5. rebuild outcomes with ids
def rebuild(K=5, caliper_sd=0.25):
    """Same matching rule as rezoning.build_contributions, but keeps control ids, lot areas and a not-yet-treated pool."""
    from sklearn.neighbors import NearestNeighbors
    risk_all = pd.read_parquet(RUN / "stack_risk.parquet")
    cand = pd.read_parquet(RUN / "treated_candidates.parquet")
    up = cand[cand.upzoned]
    pool = set(pd.read_parquet(RUN / "control_pool.parquet")["bbl"])
    acts = rz.actions()
    _, nb = rz._jobs()
    T, C, NYT = [], [], []
    for c in rz.PRIMARY_COHORTS:
        lots = risk_all[risk_all.cohort == c].reset_index(drop=True)
        ok = (lots.lotarea.fillna(0) > 0) & ~lots.condo.fillna(False) & lots.risk.notna()
        ymat, umat, _ = rz._lot_year_outcomes(c, lots, nb)
        lots["lr"] = np.log(lots.risk.clip(1e-6, 1 - 1e-6) / (1 - lots.risk.clip(1e-6, 1 - 1e-6)))
        sd = lots.loc[ok, "lr"].std()
        tr = up[up.cohort == c].drop_duplicates("bbl").set_index("bbl")
        is_t = lots.bbl.isin(tr.index) & ok
        is_c = lots.bbl.isin(pool) & ok & ~lots.bbl.isin(cand.bbl)
        lots["cell"] = lots.boro.astype(str) + "|" + lots.zone_family.astype(str)
        # not-yet-treated: inside an MIH action adopted >= c+4 (untreated through e=3), never in an earlier action
        later = acts[acts.cohort >= c + 4]
        pts = gpd.GeoDataFrame(lots[["bbl"]], geometry=gpd.points_from_xy(lots.x_ft, lots.y_ft), crs=2263)
        hit = gpd.sjoin(pts, later[["action", "kind", "geometry"]], predicate="within")
        hit = hit[~hit.index.duplicated()]
        nyt_mask = pd.Series(False, index=lots.index)
        nyt_mask[hit.index] = True
        nyt_mask &= ok & ~lots.bbl.isin(cand[cand.cohort <= c + 3].bbl)
        for cell, ti in lots[is_t].groupby("cell"):
            ci = lots[is_c & (lots.cell == cell)]
            if len(ci) < K:
                continue
            nn = NearestNeighbors(n_neighbors=K).fit(ci[["lr"]].to_numpy())
            dd, ix = nn.kneighbors(ti[["lr"]].to_numpy())
            for j, (i, r) in enumerate(ti.iterrows()):
                if (dd[j] <= caliper_sd * sd).sum() < K:
                    continue
                t = tr.loc[r.bbl]
                T.append(dict(cohort=c, bbl=r.bbl, block=str(r.bbl)[:6], project=t.project, action=t.action, kind=t.kind,
                              margin=t.margin, dlogfar=t.dlogfar, lotarea=r.lotarea, cell=cell, lr=r.lr,
                              **{f"y{e}": ymat[i, k] for k, e in enumerate(E)}, **{f"u{e}": umat[i, k] for k, e in enumerate(E)}))
                for ci_i in ci.index.to_numpy()[ix[j]]:
                    C.append(dict(cohort=c, treated_bbl=r.bbl, bbl=lots.at[ci_i, "bbl"], lotarea=lots.at[ci_i, "lotarea"],
                                  weight=1.0 / K, **{f"y{e}": ymat[ci_i, k] for k, e in enumerate(E)},
                                  **{f"u{e}": umat[ci_i, k] for k, e in enumerate(E)}))
        for i in lots.index[nyt_mask]:
            NYT.append(dict(cohort=c, bbl=lots.at[i, "bbl"], lotarea=lots.at[i, "lotarea"], cell=lots.at[i, "cell"], lr=lots.at[i, "lr"],
                            later_action=hit.at[i, "action"], later_kind=hit.at[i, "kind"],
                            **{f"y{e}": ymat[i, k] for k, e in enumerate(E)}, **{f"u{e}": umat[i, k] for k, e in enumerate(E)}))
        print(f"cohort {c}: treated {sum(1 for t in T if t['cohort'] == c)}, not-yet-treated {int(nyt_mask.sum())}", flush=True)
    T, C, NYT = pd.DataFrame(T), pd.DataFrame(C), pd.DataFrame(NYT)
    for c in rz.PRIMARY_COHORTS:
        for e in E:
            if c + e > rz.LAST_OUTCOME_YEAR:
                for df in (T, C, NYT):
                    df.loc[df.cohort == c, [f"y{e}", f"u{e}"]] = np.nan
    T.to_parquet(OUT / "treated_lots.parquet", index=False)
    C.to_parquet(OUT / "matched_controls.parquet", index=False)
    NYT.to_parquet(OUT / "not_yet_treated_pool.parquet", index=False)
    return T, C, NYT


# ------------------------------------------------------------------------------------------------ 6. estimators
def _window(df, var, win):
    return df[[f"{var}{e}" for e in win]].mean(axis=1)


def ratio_from_lots(T, Cw, var="y"):
    """Ratio-in-ratios with control rows weighted (weight column); returns multiplier and level difference per 1000 lot-yrs."""
    t_ref, t_post = _window(T, var, REF).sum(), _window(T, var, POST).sum()
    c_ref = (_window(Cw, var, REF) * Cw.weight).sum()
    c_post = (_window(Cw, var, POST) * Cw.weight).sum()
    with np.errstate(divide="ignore", invalid="ignore"):
        m = (t_post / t_ref) / (c_post / c_ref)
    return m, t_ref, t_post, c_ref, c_post


def plan_inference(d) -> dict:
    P = primary(d)
    rows = []
    for pr, g in P.groupby("project"):
        r = rz.estimate_one(g, reps=500)
        rows.append(dict(project=pr, lots=len(g), blocks=r["blocks"], treated_events_ref=float(np.nansum(g[[f"ty{e}" for e in REF]].to_numpy())),
                         treated_events_post=float(np.nansum(g[[f"ty{e}" for e in POST]].to_numpy())), multiplier=r["multiplier"],
                         lo95=r["lo95"], hi95=r["hi95"], loo=rz.estimate_one(P[P.project != pr], reps=500)["multiplier"]))
    t = pd.DataFrame(rows)
    fin = t[np.isfinite(t.multiplier) & (t.multiplier > 0)]
    lr = np.log(fin.multiplier.to_numpy())
    # sign-flip randomization over plans (exact; H0: plan-level log effects symmetric around 0)
    k = len(lr)
    flips = np.array(list(itertools.product([-1, 1], repeat=k)))
    dist = (flips * lr).mean(axis=1)
    p_two = float(np.mean(np.abs(dist) >= abs(lr.mean()) - 1e-12))
    return dict(table=t, plans_total=int(len(t)), plans_with_finite_positive_ratio=k,
                plan_weighted_geomean=float(np.exp(lr.mean())) if k else np.nan,
                signflip_p_two_sided=p_two, signflip_min_attainable_p=float(2 / 2 ** k) if k else np.nan,
                plans_with_any_treated_event=int(((t.treated_events_ref + t.treated_events_post) > 0).sum()))


def cohort_estimates(d) -> pd.DataFrame:
    P = primary(d)
    rows = []
    for c, g in P.groupby("cohort"):
        r = rz.estimate_one(g, reps=500)
        rows.append(dict(cohort=c, lots=len(g), plans=g.project.nunique(), multiplier=r["multiplier"], lo95=r["lo95"], hi95=r["hi95"],
                         t_ref=r["t_ref"], t_post=r["t_post"], c_ref=r["c_ref"], c_post=r["c_post"]))
    return pd.DataFrame(rows)


def not_yet_treated(T, NYT, K=5) -> dict:
    """Stacked comparison against lots in areas rezoned >= 4 years later (same selection process, not yet treated)."""
    from sklearn.neighbors import NearestNeighbors
    Tp = T[(T.kind == "neighborhood") & (T.margin == "intensive")]
    rows = []
    for (c, cell), ti in Tp.groupby(["cohort", "cell"]):
        ci = NYT[(NYT.cohort == c) & (NYT.cell == cell)]
        if len(ci) == 0:
            continue
        k = min(K, len(ci))
        nn = NearestNeighbors(n_neighbors=k).fit(ci[["lr"]].to_numpy())
        _, ix = nn.kneighbors(ti[["lr"]].to_numpy())
        for j in range(len(ti)):
            sel = ci.iloc[ix[j]]
            rows.append(sel.assign(weight=1.0 / k, treated_bbl=ti.bbl.iat[j]))
    if not rows:
        return dict(available=False)
    Cw = pd.concat(rows, ignore_index=True)
    Tm = Tp[Tp.bbl.isin(Cw.treated_bbl)]
    m, t_ref, t_post, c_ref, c_post = ratio_from_lots(Tm, Cw)
    mu, *_ = ratio_from_lots(Tm, Cw, "u")
    # block bootstrap over treated blocks
    rng = np.random.default_rng(0)
    blocks = Tm.block.unique()
    per_t = Tm.assign(tr=_window(Tm, "y", REF), tp=_window(Tm, "y", POST)).groupby("block")[["tr", "tp"]].sum()
    cwb = Cw.merge(Tm[["bbl", "block"]].rename(columns={"bbl": "treated_bbl"}), on="treated_bbl")
    per_c = cwb.assign(cr=_window(cwb, "y", REF) * cwb.weight, cp=_window(cwb, "y", POST) * cwb.weight).groupby("block")[["cr", "cp"]].sum()
    S = per_t.join(per_c).fillna(0).to_numpy()
    W = rng.multinomial(len(S), np.ones(len(S)) / len(S), size=500)
    B = W @ S
    with np.errstate(divide="ignore", invalid="ignore"):
        mb = (B[:, 1] / B[:, 0]) / (B[:, 3] / B[:, 2])
    lo, hi = np.nanpercentile(mb[np.isfinite(mb)], [2.5, 97.5]) if np.isfinite(mb).any() else (np.nan, np.nan)
    return dict(available=True, treated_lots=int(len(Tm)), nyt_control_lots=int(Cw.bbl.nunique()),
                nyt_later_actions=int(Cw.later_action.nunique()), multiplier=float(m), lo95=float(lo), hi95=float(hi),
                units_multiplier=float(mu), share_boot_undefined=float(np.mean(~np.isfinite(mb))),
                t_ref_per_1000=1000 * t_ref / len(Tm), t_post_per_1000=1000 * t_post / len(Tm),
                c_ref_per_1000=1000 * c_ref / len(Tm), c_post_per_1000=1000 * c_post / len(Tm))


def per_area(T, C) -> pd.DataFrame:
    """Cumulative events and units per origin-date land area, all lots (developers and nondevelopers), separately for
    housing newly allowed (extensive) and added density on already-residential lots (intensive)."""
    rows = []
    for (kind, margin), g in T.groupby(["kind", "margin"]):
        cw = C[C.treated_bbl.isin(g.bbl)]
        acres_t = g.lotarea.sum() / 43560
        acres_c = (cw.lotarea * cw.weight).sum() / 43560
        for var in ["y", "u"]:
            tref = g[[f"{var}{e}" for e in REF]].sum().sum()
            tpost = g[[f"{var}{e}" for e in POST]].sum().sum()
            cref = (cw[[f"{var}{e}" for e in REF]].mul(cw.weight, axis=0)).sum().sum()
            cpost = (cw[[f"{var}{e}" for e in POST]].mul(cw.weight, axis=0)).sum().sum()
            nref = g[[f"{var}{e}" for e in REF]].notna().sum().sum() / len(g)       # lot-years per lot observed
            npost = g[[f"{var}{e}" for e in POST]].notna().sum().sum() / len(g)
            rows.append(dict(kind=kind, margin=margin, outcome={"y": "events", "u": "units"}[var], lots=len(g),
                             treated_acres=acres_t, control_acres_weighted=acres_c,
                             treated_ref_per_100ac_yr=100 * tref / acres_t / nref, treated_post_per_100ac_yr=100 * tpost / acres_t / max(npost, 1e-9),
                             control_ref_per_100ac_yr=100 * cref / acres_c / nref, control_post_per_100ac_yr=100 * cpost / acres_c / max(npost, 1e-9),
                             treated_cum_post_total=tpost, control_cum_post_total_scaled_to_treated_area=cpost * acres_t / acres_c if acres_c else np.nan))
    r = pd.DataFrame(rows)
    r["did_post_minus_ref_per_100ac_yr"] = (r.treated_post_per_100ac_yr - r.treated_ref_per_100ac_yr) - (r.control_post_per_100ac_yr - r.control_ref_per_100ac_yr)
    return r


def run():
    res = {"reproduce": reproduce()}
    print(res["reproduce"], flush=True)
    d = pd.read_parquet(RUN / "contributions_K5.parquet")
    tm = timing()
    tm.to_csv(OUT / "timing_vs_certification.csv", index=False)
    res["anticipation"] = anticipation(d)
    res["leakage"] = leakage()
    print(res["leakage"], flush=True)
    pi = plan_inference(d)
    pi["table"].to_csv(OUT / "plan_level.csv", index=False)
    res["plans"] = {k: v for k, v in pi.items() if k != "table"}
    ce = cohort_estimates(d)
    ce.to_csv(OUT / "cohort_level.csv", index=False)
    w = ce[np.isfinite(ce.multiplier) & (ce.multiplier > 0)]
    res["cohort_equal_weight_geomean"] = float(np.exp(np.log(w.multiplier).mean()))
    if (OUT / "treated_lots.parquet").exists():
        T, C, NYT = (pd.read_parquet(OUT / f) for f in ["treated_lots.parquet", "matched_controls.parquet", "not_yet_treated_pool.parquet"])
    else:
        T, C, NYT = rebuild()
    Tp = T[(T.kind == "neighborhood") & (T.margin == "intensive")]
    m, *_ = ratio_from_lots(Tp, C[C.treated_bbl.isin(Tp.bbl)])
    res["rebuild_check_primary_multiplier"] = float(m)
    res["not_yet_treated"] = not_yet_treated(T, NYT)
    pa = per_area(T, C)
    pa.to_csv(OUT / "per_area_cumulative.csv", index=False)
    res["sigma_far_mapping"] = sigma_mapping()
    (OUT / "audit_summary.json").write_text(json.dumps(res, indent=2, default=float))
    print(json.dumps(res, indent=2, default=float))
    print(tm.to_string())
    print(pi["table"].to_string())
    print(ce.to_string())
    print(pa.to_string())


def sigma_mapping() -> dict:
    est = json.loads((RUN / "estimates.json").read_text())
    return dict(
        estimand="permit-hazard multiplier, years 1-3 vs -4..-2, intensive-margin lots in DCP neighborhood plans 2016-2021",
        treatment_population="1,931 lots in 6 plans; East New York (1,041) and East Harlem (660) are 88%",
        mean_dlogfar=est["mean_dlogfar"], log_elasticity=est["elasticity"],
        mapping=("elasticity = log(m)/mean dlogFAR; multiplier at +25% FAR = exp(elasticity*log 1.25); sigma solves "
                 "M(1.25; sigma) = 2*logistic(a/sigma), a = -log(0.75 + 0.25/1.25), evaluated at the median tract"),
        imposed_bounds=[0.05, 2.0], point_maps_to="2.0 (cap: point multiplier < 1)", upper_ci_maps_to=est["implied_sigma"]["from_hi"],
        excluded_responses=["project size given a permit (units multiplier 2.29 [0.61, 10.4] not used)",
                            "extensive margin (newly allowed housing)", "owner-requested site rezonings",
                            "timing shifts / anticipation before adoption", "spillovers to nearby lots",
                            "delivery/completion"],
        status="weakly identified calibration of one simulator parameter for this treatment population; not a universal elasticity")


if __name__ == "__main__":
    {"run": run, "rebuild": rebuild}[sys.argv[1]]()
