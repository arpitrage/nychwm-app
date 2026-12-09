"""Integrated annual engine: inherited pipeline -> interventions -> household location & housing-cost index -> project
choice -> new pipeline cohorts. One engine for transit, remote-work, zoning and construction-cost scenarios.

    python -m nychwm.engine prepare      # offline: supply inputs from the frozen R10_2027 forecast + PLUTO 26v3 + pipeline
    python -m nychwm.engine run          # baseline, standalone and joint scenarios, checks, sensitivity -> outputs/phase2/engine/

Annual transition, year t = start_year .. start_year + years - 1 (docs/phase2/engine.md):
 1. Delivery: inherited pipeline (dated inventory, stage/age life tables) and earlier new cohorts (delivery schedule) add
    completed units; demolition losses were applied once, when the replacing project was permitted.
 2. Interventions in force in year t (schema: interventions.py) set capacity, use eligibility, construction cost, office days
    and the transit configuration / travel-time sensitivity.
 3. Demand (demand.DemandModel.step): incumbents stay except annual movers and households displaced by demolition; mobile
    households choose tracts or the outside option; the housing-cost index clears occupied stock. Housing-cost INDEX of
    dwelling-equivalent housing services, not rents paid.
 4. Project choice on the surviving site pool: baseline hazard p_i (M2a, frozen R10 fit) x response multiplier.
    Response: R_i = G(x_i)/G(x_i0) * Gf(x_i - log_far_i)/Gf(x_i), x = log revenue - log cost (phase-1 form), with revenue
    moving with the tract's housing-cost index (myopic expectation, normalized; no dollar profitability); construction cost
    in its own channel; capacity changes via a separate, weakly identified FAR channel (far_sigma) and an explicit size
    realization share (far_use_share) with an optional delay. Event mass is depleted (each site develops at most once).
 5. New permits enter the pipeline as a cohort; site state, stock and households carry to t+1.
Deterministic: probability mass, pipeline units and households are conserved and checked every year.
"""
from __future__ import annotations

import json
import sys
import time
from dataclasses import asdict, dataclass, field, replace

import numpy as np
import yaml
import pandas as pd

from .interventions import Intervention, validate
from .paths import OUTPUTS, PROCESSED, ROOT

OUT = OUTPUTS / "phase2" / "engine"
try:
    OUT.mkdir(parents=True, exist_ok=True)
except OSError:  # read-only public bundle
    pass
PIPE = OUTPUTS / "phase2" / "pipeline"
COY = OUTPUTS / "phase2" / "coy"


# ----------------------------------------------------------------------------- parameters (with provenance classes)
@dataclass
class EngineParams:
    start_year: int = 2027
    years: int = 10
    feasibility_sigma: float = 0.30      # assumed: cost/revenue channel dispersion (log points)
    far_sigma: float = 2.0               # calibrated, weakly identified (rezoning study; interval maps to 0.059..2.0)
    far_use_share: float = 0.5           # assumed: share of added floor area realized by projects that proceed (0..1)
    far_delay_years: int = 0             # assumed: years before capacity changes affect projects
    land_cost_share: float = 0.25        # assumed
    extensive_multiplier: float = 30.8   # calibrated, weak: newly-allowed-housing permit multiplier (phase-1 event study)
    revenue_passthrough: float = 1.0     # assumed normalization: project revenue moves 1:1 with the tract cost index
    rent_feedback: bool = True           # myopic expectation: this year's solved index
    delivery: str = "base"               # base | slow (one-year later delivery of new cohorts)
    max_hazard: float = 0.5
    closure: str = "static"              # static = long-run location equilibrium re-solved each year; dynamic = demand.step

    def provenance(self) -> dict:
        return {
            "start_year": ("assumed", "first simulated calendar year; baseline hazards from the frozen 2027 forecast"),
            "years": ("assumed", "horizons beyond 5 years extrapolate 12-month hazard models"),
            "feasibility_sigma": ("assumed", "phase-1 value; no estimate of the cost/revenue response exists in this project"),
            "far_sigma": ("calibrated (weak)", "rezoning study multiplier 0.99 [0.45, 2.69] mapped to a +25% FAR response; not a universal elasticity"),
            "far_use_share": ("assumed", "no estimate; units-per-lot multiplier 2.29 [0.61, 10.4] too noisy; sensitivity 0, 0.5, 1"),
            "far_delay_years": ("assumed", "sensitivity 0, 2"),
            "land_cost_share": ("assumed", "phase-1 value"),
            "extensive_multiplier": ("calibrated (weak)", "newly allowed housing, phase-1 event study 30.8, lower bound 6.5, upper unbounded"),
            "revenue_passthrough": ("assumed", "normalization; no currency mapping from the index to project revenue"),
            "rent_feedback": ("assumed", "myopic expectations"),
            "delivery": ("estimated", "delivery schedule from the pipeline life tables (or phase-1 lag distribution if absent)"),
            "max_hazard": ("assumed", "numerical cap on annual site hazard"),
            "closure": ("assumed", "static long-run household closure recomputed each year (default); 'dynamic' = one-year "
                                   "transition with fixed incumbents, whose mover price moves ~10x the long-run index (experimental)"),
        }


# ----------------------------------------------------------------------------- supply inputs (offline)
def _supported_mask(df: pd.DataFrame, ai_districts: set) -> np.ndarray:
    zd = df["zonedist1"].astype(str).str.upper()
    fam = zd.str[0]
    return (fam.eq("R") & zd.isin(ai_districts) & (df["residfar"].fillna(0) > 0) & (df["lotarea"].fillna(0) > 0)
            & df["spdist1"].isna() & df["histdist"].isna() & df["landmark"].isna() & ~df["condo"]).to_numpy()


def prepare():
    """Supply inputs from frozen/produced artifacts only (no fitting here)."""
    pred = pd.read_parquet(OUTPUTS / "phase2" / "forecasts" / "R10_2027" / "predictions.parquet")
    pl = pd.read_parquet(PROCESSED / "pluto_26v3.parquet",
                         columns=["bbl", "lot", "residfar", "commfar", "bldgarea", "unitsres", "numbldgs", "spdist1",
                                  "histdist", "landmark", "ownertype", "landuse", "latitude", "longitude"]).drop_duplicates("bbl")
    par = pred.merge(pl, on="bbl", how="left")
    par["condo"] = par["lot"].astype(str).str.strip().str.zfill(4).str.startswith("75")
    ai = pd.read_parquet(PROCESSED / "ai_features_current.parquet")
    supported = _supported_mask(par, set(ai.loc[ai.ai_supported == 1, "zonedist1"].astype(str)))
    zd = par["zonedist1"].astype(str).str.upper()
    public = par["ownertype"].fillna("").str.strip().str.upper().isin(["C", "M", "O", "X"])
    nonres = (zd.str.startswith("M") & (par["lotarea"].fillna(0) > 0) & par["histdist"].isna() & par["landmark"].isna()
              & ~public & (par["unitsres"].fillna(0) == 0)).to_numpy()
    small = (par["numbldgs"].fillna(0) <= 2) & (par["unitsres"].fillna(0) <= 20)
    out = pd.DataFrame(dict(bbl=par.bbl, geoid20=par.geoid20.astype(str), boro=par.boro.astype(str), cd=par.cd,
                            zonedist1=zd, p=par.p_M2a.astype(float), u=par.u_S4.astype(float),
                            exist_units=np.where(small, par.unitsres.fillna(0), 0.0), residfar=par.residfar, lotarea=par.lotarea,
                            bldgarea=par.bldgarea, supported=supported, nonres_supported=nonres,
                            lat=par.latitude, lon=par.longitude))
    if (COY / "coy_exposure_lots.parquet").exists():
        cy = pd.read_parquet(COY / "coy_exposure_lots.parquet")
        keep = [c for c in ["bbl", "supported", "far_pre_effective", "far_post_unrestricted", "far_post_uap_or_mih",
                            "cap_pre_sqft", "cap_post_unrestricted_sqft", "cap_post_uap_sqft",
                            "uap_affordable_share", "tod_eligible", "town_center_eligible", "adu_eligible"] if c in cy]
        cy = cy[keep].rename(columns={"supported": "coy_supported"})
        cy["bbl"] = cy["bbl"].astype("int64").astype(str)   # WS2 stores BBL as int64; forecasts/PLUTO use 10-char str
        cy = cy.drop_duplicates("bbl")
        out = out.merge(cy, on="bbl", how="left")
    # lock sites that already carry a pipeline project (filed or permitted, WS1 inventory): they cannot also receive an
    # independent spontaneous permit; their delivery comes from the inherited pipeline. Canceled projects do not return
    # to eligibility within the horizon in this version (stated limitation).
    inv_files = sorted(PIPE.glob("inventory_2026*.parquet"))
    locked = np.zeros(len(out), bool)
    if inv_files:
        inv = pd.read_parquet(inv_files[-1])
        lb = set(b for bl in inv["bbls"] for b in (list(bl) if bl is not None else []))
        locked = out["bbl"].isin(lb).to_numpy()
    lock_info = dict(locked_parcels=int(locked.sum()), locked_expected_units_yr=float((out.p * out.u)[locked].sum()),
                     locked_expected_events_yr=float(out.p[locked].sum()))
    out = out[~locked].reset_index(drop=True)
    out.to_parquet(OUT / "supply_parcels.parquet", index=False)
    prov = dict(lock=lock_info, source="outputs/phase2/forecasts/R10_2027 (M2a + S4, fit 2020-2025, origin 2027-01-01)", parcels=len(out),
                supported=int(supported.sum()), nonres_supported=int(nonres.sum()),
                coy_attached=bool((COY / "coy_exposure_lots.parquet").exists()),
                expected_permits_yr1=float(out.p.sum()), expected_units_yr1=float((out.p * out.u).sum()))
    prov["pipeline"] = build_pipeline_tables()["source"]
    # tract revenue LEVEL anchor for the profitability index (relative position only; no dollar profitability):
    # ACS 2020-24 median gross rent, borough median where missing (same as phase 1)
    st = pd.read_parquet(PROCESSED / "sim_tracts.parquet")[["geoid20", "rent0", "rent_imputed"]]
    st.to_parquet(OUT / "tract_levels.parquet", index=False)
    (OUT / "supply_provenance.json").write_text(json.dumps(prov, indent=2))
    print(prov)


HZ = 16          # delivery horizon (years after permit)
INH_YEARS = 14   # inherited deliveries tabulated for calendar 2027..2040


def build_pipeline_tables() -> dict:
    """Offline: inherited-pipeline deliveries by tract and calendar year + delivery schedule for new cohorts.
    WS1 files (outputs/phase2/pipeline/) when present, else the phase-1 pipeline_2026 + completion-lag fallback."""
    inv_files = sorted(PIPE.glob("inventory_2026*.parquet"))
    ws1 = bool(inv_files) and all((PIPE / f).exists() for f in ["delivery_schedule.json", "inherited_deliveries_2026.parquet"])
    h = np.zeros(HZ + 1)
    if ws1:
        ds = json.loads((PIPE / "delivery_schedule.json").read_text())
        for k, v in ds["share_completed_by_year"].items():
            if int(k) <= HZ:
                h[int(k)] = float(v)
        e = pd.read_parquet(PIPE / "inherited_deliveries_2026.parquet")
        e = e[(e["year"] >= 2027) & (e["year"] < 2027 + INH_YEARS)]
        inh = e.groupby(["geoid20", "year"], as_index=False)["expected_units"].sum()
        inv = pd.read_parquet(inv_files[-1])
        rem = (inv["units_proposed"].fillna(0) - inv.get("units_completed_to_date", 0)).clip(lower=0)
        meta = dict(gap_cohort=False, source=f"WS1: {inv_files[-1].name}, delivery_schedule.json, inherited_deliveries_2026.parquet",
                    inherited_units_remaining=float(rem.sum()), schedule_notes={k: v for k, v in ds.items() if k != "share_completed_by_year"})
    else:
        from .sim import lag_vector
        lag = json.loads((OUTPUTS / "audits" / "completion_lag_distribution.json").read_text())
        h = lag_vector(lag, "base", HZ)
        F = np.cumsum(h)
        pl = pd.read_parquet(PROCESSED / "pipeline_2026.parquet")
        age = ((pd.Timestamp("2027-01-01") - pl.datepermit).dt.days // 365).astype(int).to_numpy()
        rows = []
        for a, g, uu in zip(age, pl["geoid20"].astype(str), pl["classaprop"].to_numpy(float)):
            denom = max(1e-9, 1 - F[min(a, HZ)])
            for t in range(INH_YEARS):
                k = a + t + 1
                if k <= HZ and h[k] > 0:
                    rows.append((g, 2027 + t, uu * h[k] / denom))
        inh = pd.DataFrame(rows, columns=["geoid20", "year", "expected_units"]).groupby(["geoid20", "year"], as_index=False).sum()
        meta = dict(gap_cohort=True, source="phase-1 fallback: pipeline_2026 (26q2 NB permitted, not completed) + completion_lag_distribution",
                    inherited_units_remaining=float(pl.classaprop.sum()))
    inh.to_parquet(OUT / "pipeline_inherited.parquet", index=False)
    meta["h"] = h.tolist()
    (OUT / "pipeline_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


class Pipeline:
    """Runtime view of the offline pipeline tables (outputs/phase2/engine/pipeline_*), aligned to the demand tracts."""

    def __init__(self, tracts: list[str], years: int, delivery: str = "base"):
        meta = json.loads((OUT / "pipeline_meta.json").read_text())
        self.H = HZ
        self.h = np.asarray(meta["h"], float).copy()
        self.h[1] += self.h[0]   # same-year completions are booked in the year after permit (engine timing)
        self.h[0] = 0.0
        if delivery == "slow":
            self.h = np.concatenate([[0.0], self.h[:-1]])
        self.source = meta["source"]
        self.gap = bool(meta.get("gap_cohort", True))
        tidx = {g: k for k, g in enumerate(tracts)}
        inh = pd.read_parquet(OUT / "pipeline_inherited.parquet")
        j = inh["geoid20"].astype(str).map(tidx)
        self.unmatched_units = float(inh.loc[j.isna(), "expected_units"].sum())
        inh = inh[j.notna()]
        self.inherited = np.zeros((years, len(tracts)))
        t = inh["year"].to_numpy(int) - 2027
        ok = (t >= 0) & (t < years)
        np.add.at(self.inherited, (t[ok], j[j.notna()].astype(int).to_numpy()[ok]), inh["expected_units"].to_numpy(float)[ok])


class Supply:
    def __init__(self, tracts: list[str], par: pd.DataFrame | None = None):
        par = pd.read_parquet(OUT / "supply_parcels.parquet") if par is None else par
        tidx = {g: k for k, g in enumerate(tracts)}
        j = par["geoid20"].map(tidx)
        self.unmapped = dict(parcels=int(j.isna().sum()), expected_units=float((par.p * par.u)[j.isna()].sum()))
        par = par[j.notna()].reset_index(drop=True)
        self.par = par
        self.tract = j.dropna().astype(int).to_numpy()
        self.p0 = par["p"].to_numpy(float)
        self.u0 = par["u"].to_numpy(float)
        self.exist = par["exist_units"].to_numpy(float)
        self.boro = par["boro"].astype(str).to_numpy()
        self.cd = pd.to_numeric(par["cd"], errors="coerce").fillna(-1).astype(int).to_numpy()
        self.supported = par["supported"].to_numpy(bool)
        self.nonres = par["nonres_supported"].to_numpy(bool)
        self.has_coy = "cap_post_unrestricted_sqft" in par
        self.I = len(tracts)


def _geo_mask(geo: dict, boro, cd, tract_ids, tracts) -> np.ndarray:
    kind, vals = geo.get("kind", "citywide"), [str(v) for v in geo.get("values", [])]
    if kind == "citywide":
        return np.ones(len(boro), bool)
    if kind == "borough":
        return np.isin(boro, vals)
    if kind == "cd":
        return np.isin(cd.astype(str), vals)
    if kind == "tracts":
        sel = np.isin(np.asarray(tracts), vals)
        return sel[tract_ids]
    raise ValueError(kind)


# ----------------------------------------------------------------------------- engine
class Engine:
    def __init__(self, dm, P: EngineParams | None = None, supply: "Supply | None" = None, pipeline: "Pipeline | None" = None):
        self.dm = dm
        self.P = P or EngineParams()
        self.tracts = list(dm.tracts)
        self.S = supply or Supply(self.tracts)
        self.pipe = pipeline or Pipeline(self.tracts, self.P.years, self.P.delivery)
        G = len(dm.groups)
        self.G = G
        self.base_days = np.asarray(getattr(dm, "base_office_days", [g["office_days"] for g in dm.groups]), float)
        self.remote = np.array([bool(g.get("remote_capable")) for g in dm.groups])
        rent = getattr(dm, "rent_level", None)
        if rent is None and (OUT / "tract_levels.parquet").exists():
            lv = pd.read_parquet(OUT / "tract_levels.parquet").set_index("geoid20")["rent0"]
            rent = pd.Series(self.tracts).map(lv).fillna(lv.median()).to_numpy(float)
        if rent is None:   # no silent zero-rent fallback: it changes every scenario (found in public bundle 0.2.0)
            raise FileNotFoundError(f"tract rent levels missing: {OUT / 'tract_levels.parquet'} (and dm has no rent_level)")
        lr0 = np.log(np.asarray(rent, float))
        self.lr0 = lr0
        self.center = float(np.median(lr0))
        fips = {"061": "1", "005": "2", "047": "3", "081": "4", "085": "5"}
        self.tract_boro = np.array([fips.get(t[2:5], "0") for t in self.tracts])

    # ---- per-year intervention state
    def _state(self, ivs: list[Intervention], year: int) -> dict:
        S, P = self.S, self.P
        n = len(S.p0)
        st = dict(farm=np.ones(n), elig=np.zeros(n, bool), cost=1.0, days=self.base_days.copy(), network="base",
                  tmult=None, far_active=np.zeros(n, bool))
        for iv in ivs:
            a = iv.share_active(year)
            if iv.type in ("zoning_capacity", "use_eligibility"):
                a_far = iv.share_active(year - P.far_delay_years)
                geo = _geo_mask(iv.geography, S.boro, S.cd, S.tract, self.tracts)
                if iv.type == "zoning_capacity":
                    if iv.sites == "supported":
                        tgt = geo & S.supported
                        mult = np.full(n, 1.0 + float(iv.magnitude))
                    elif iv.sites in ("coy_unrestricted", "coy_uap", "coy_tod"):
                        if not S.has_coy:
                            raise ValueError("City of Yes exposure not available in this bundle")
                        # multiplier on the zoning ENVELOPE (allowed residential FAR), the same object `upzone25` scales.
                        # (cap_*_sqft are unused square feet; their ratio is not a FAR multiplier and is infinite where
                        # a lot is built out pre-reform.)
                        col = {"coy_unrestricted": "far_post_unrestricted", "coy_uap": "far_post_uap_or_mih",
                               "coy_tod": "far_post_unrestricted"}[iv.sites]
                        pre = S.par["far_pre_effective"].to_numpy(float)
                        post = S.par[col].to_numpy(float)
                        ok = S.par["coy_supported"].fillna(False).to_numpy(bool) & (pre > 0) & np.isfinite(post)
                        if iv.sites == "coy_tod":
                            ok &= S.par["tod_eligible"].fillna(False).to_numpy(bool)
                        tgt = geo & ok
                        with np.errstate(divide="ignore", invalid="ignore"):
                            mult = np.where(ok, post / np.where(pre > 0, pre, 1), 1.0)
                        mult = 1.0 + float(iv.magnitude) * (np.clip(mult, 1.0, 10.0) - 1.0)   # magnitude 1 = the legal change as measured;
                        # a reform never lowers the envelope in this engine (down-mapping is out of scope), cap 10x
                    else:
                        raise ValueError(iv.sites)
                    st["farm"] = np.where(tgt, st["farm"] * (1 + a_far * (mult - 1)), st["farm"])
                    st["far_active"] |= tgt & (a_far > 0)
                else:
                    st["elig"] |= geo & S.nonres & (a_far > 0) & (float(iv.magnitude) > 0)
            elif iv.type == "construction_cost":
                st["cost"] *= 1 + a * float(iv.magnitude)
            elif iv.type == "office_days":
                names = iv.groups
                sel = (np.array([g["name"] in names for g in self.dm.groups]) if names else self.remote)
                st["days"] = np.where(sel, np.clip(st["days"] + a * float(iv.magnitude), 0, 5), st["days"])
            elif iv.type == "transit_network":
                if a > 0:
                    st["network"] = iv.magnitude
            elif iv.type == "travel_time":
                if a > 0:
                    kind = iv.geography.get("kind", "citywide")
                    vals = [str(v) for v in iv.geography.get("values", [])]
                    if kind == "citywide":
                        geo_t = np.ones(self.S.I, bool)
                    elif kind == "borough":
                        geo_t = np.isin(self.tract_boro, vals)
                    elif kind == "tracts":
                        geo_t = np.isin(np.asarray(self.tracts), vals)
                    else:
                        raise ValueError("travel_time geography must be citywide, borough or tracts")
                    m = np.where(geo_t, 1 + a * (float(iv.magnitude) - 1), 1.0)
                    st["tmult"] = m if st["tmult"] is None else st["tmult"] * m
        return st

    def run(self, ivs: list[Intervention], name: str = "scenario", keep_parcel=False) -> dict:
        P, S, dm = self.P, self.S, self.dm
        errs = validate(ivs, dm.networks(), P.start_year, P.years)
        if errs:
            raise ValueError("; ".join(errs))
        T, I, G = P.years, S.I, self.G
        theta = P.land_cost_share
        Gc = lambda x: 1.0 / (1.0 + np.exp(-(x - self.center) / P.feasibility_sigma))
        Gf = lambda x: 1.0 / (1.0 + np.exp(-(x - self.center) / P.far_sigma))
        lr0p = self.lr0[S.tract]
        G0 = Gc(lr0p)
        # unobserved 2026H2 permits: half a year of baseline hazard, entering the pipeline mid-2026
        # unobserved 2026H2 permits (phase-1 fallback only; WS1's filed-stage transitions already carry them)
        gap_w = 0.5 if getattr(self.pipe, "gap", True) else 0.0
        surv = 1.0 - gap_w * self.p_base_clip()
        gap_cohort = np.bincount(S.tract, gap_w * self.p_base_clip() * S.u0, I)
        stock = np.asarray(dm.base_stock, float).copy()
        prev = dm.baseline()
        cohorts = [gap_cohort]      # cohort s permitted in year index s-1 (gap cohort = index 0 -> mid-2026)
        rec = {k: np.zeros((T, I)) for k in ["permits_units", "permits_events", "comp_inherited", "comp_new", "losses", "stock",
                                            "log_cost", "events_base_size", "units_size_effect"]}
        rec["hh"] = np.zeros((T, I, G))
        out_g = np.zeros((T, G))
        commute = np.zeros((T, G))
        diag = []
        parcel_P = np.zeros((T, len(S.p0))) if keep_parcel else None
        parcel_m = np.zeros((T, len(S.p0))) if keep_parcel else None
        for t in range(T):
            year = P.start_year + t
            st = self._state(ivs, year)
            # 1. deliveries (cohort index s delivers with lag k = t+1-s years; gap cohort is half a year older: lag t+1)
            comp_new = np.zeros(I)
            for s, c in enumerate(cohorts):
                k = t + 1 - s if s > 0 else t + 1
                if 0 <= k <= self.pipe.H:
                    comp_new += c * self.pipe.h[k]
            comp_inh = self.pipe.inherited[t]
            # 2-3. demand with current stock (losses from last year's permits already removed)
            if P.closure == "static":
                r = dm.solve_static(stock + comp_inh + comp_new, st["days"], st["network"], time_multiplier=st["tmult"])
            else:
                r = dm.step(prev, stock + comp_inh + comp_new, st["days"], st["network"], dm.mobility,
                            np.zeros((I, G)) if t == 0 else forced, time_multiplier=st["tmult"])
            if not r["converged"]:
                raise RuntimeError(f"{name}: demand solve did not converge in {year} (residual {r['max_rel_residual']:.2e})")
            stock = stock + comp_inh + comp_new
            prev = r
            # 4. project choice
            rho = lr0p + (P.revenue_passthrough * r["log_cost"][S.tract] if P.rent_feedback else 0.0)
            c_cost = (1 - theta) * st["cost"] + theta
            cost_rel = (1 - theta) * st["cost"] + theta / st["farm"]
            log_far = np.log(cost_rel / c_cost)
            x = rho - np.log(c_cost)
            M = Gc(x) / G0 * (Gf(x - log_far) / Gf(x))
            p = self.p_base_clip() * M
            p = np.where(st["elig"], self.p_base_clip() * P.extensive_multiplier, p)
            p = np.clip(p, 0, P.max_hazard)
            ev = p * surv
            surv = surv - ev
            size_mult = np.where(st["farm"] >= 1, 1.0 + P.far_use_share * (st["farm"] - 1.0), st["farm"])
            m = S.u0 * size_mult
            units = ev * m
            losses = np.bincount(S.tract, ev * S.exist, I)
            stock = stock - losses
            hh_tot = np.maximum(r["hh"].sum(1), 1e-9)
            occ_share = np.clip(losses / np.maximum(stock + losses, 1e-9), 0, 1)
            forced = r["hh"] * occ_share[:, None]
            cohorts.append(np.bincount(S.tract, units, I))
            rec["permits_units"][t] = cohorts[-1]
            rec["permits_events"][t] = np.bincount(S.tract, ev, I)
            rec["comp_inherited"][t], rec["comp_new"][t] = comp_inh, comp_new
            rec["losses"][t], rec["stock"][t], rec["log_cost"][t] = losses, stock, r["log_cost"]
            rec["hh"][t] = r["hh"]
            out_g[t], commute[t] = r["outside"], r.get("commute_minutes", np.full(G, np.nan))
            if keep_parcel:
                parcel_P[t], parcel_m[t] = ev, m
            diag.append(dict(year=year, converged=bool(r["converged"]), iterations=int(r["iterations"]),
                             max_rel_residual=float(r["max_rel_residual"]), min_stock=float(stock.min()),
                             min_survival=float(surv.min()), max_parcel_cum_prob=float((1 - surv).max()),
                             hh_conservation_err=float(np.abs(r["hh"].sum(0) + r["outside"] - dm.N).max()),
                             network=st["network"], cost_mult=float(st["cost"])))
        res = dict(name=name, rec=rec, outside=out_g, commute=commute, diag=diag, ivs=[iv.to_dict() for iv in ivs],
                   params=asdict(P), surv_end=surv, cohorts=cohorts, parcel_P=parcel_P, parcel_m=parcel_m,
                   pipeline_source=self.pipe.source, gap_cohort_units=float(gap_cohort.sum()))
        res["checks"] = self.checks(res)
        return res

    def p_base_clip(self):
        return np.clip(self.S.p0, 0, self.P.max_hazard)

    def checks(self, res) -> dict:
        d = res["diag"]
        rec = res["rec"]
        stock0 = np.asarray(self.dm.base_stock, float)
        ident = np.allclose(rec["stock"][-1], stock0 + rec["comp_inherited"].sum(0) + rec["comp_new"].sum(0) - rec["losses"].sum(0))
        perm_total = rec["permits_units"].sum() + res["gap_cohort_units"]
        delivered = rec["comp_new"].sum()
        return dict(all_converged=all(x["converged"] for x in d), max_rel_residual=max(x["max_rel_residual"] for x in d),
                    nonnegative_stock=min(x["min_stock"] for x in d) >= 0, survival_mass_ok=min(x["min_survival"] for x in d) >= -1e-12,
                    no_site_developed_twice=max(x["max_parcel_cum_prob"] for x in d) <= 1 + 1e-12,
                    household_conservation_err=max(x["hh_conservation_err"] for x in d),
                    stock_identity=bool(ident), new_cohort_units_delivered_not_above_permitted=bool(delivered <= perm_total + 1e-6))


def summarize(res: dict, dm) -> pd.DataFrame:
    rec = res["rec"]
    T = rec["stock"].shape[0]
    rows = []
    w = np.asarray(dm.base_stock, float)
    for t in range(T):
        hh = rec["hh"][t]
        row = dict(scenario=res["name"], year=res["params"]["start_year"] + t,
                   permit_events=rec["permits_events"][t].sum(), permitted_units=rec["permits_units"][t].sum(),
                   completions_inherited=rec["comp_inherited"][t].sum(), completions_new=rec["comp_new"][t].sum(),
                   completions=rec["comp_inherited"][t].sum() + rec["comp_new"][t].sum(), demolition_losses=rec["losses"][t].sum(),
                   stock=rec["stock"][t].sum(), cost_index_wavg=float(np.average(np.exp(rec["log_cost"][t]), weights=w)),
                   nyc_households=hh.sum(), outside_households=res["outside"][t].sum(),
                   extrapolated=t >= 5)
        for g, gd in enumerate(dm.groups):
            row[f"nyc_hh_{gd['name']}"] = hh[:, g].sum()
            row[f"commute_min_{gd['name']}"] = res["commute"][t, g]
        rows.append(row)
    return pd.DataFrame(rows)


def decompose(base: dict, scn: dict) -> pd.DataFrame:
    """Permitted-unit change = m0*dP + P0*dm + dP*dm by year (parcel level; needs keep_parcel=True), plus delivery."""
    rows = []
    for t in range(base["parcel_P"].shape[0]):
        P0, m0 = base["parcel_P"][t], base["parcel_m"][t]
        P1, m1 = scn["parcel_P"][t], scn["parcel_m"][t]
        dP, dm_ = P1 - P0, m1 - m0
        rows.append(dict(year=base["params"]["start_year"] + t, event_effect=float((m0 * dP).sum()), size_effect=float((P0 * dm_).sum()),
                         interaction=float((dP * dm_).sum()), total=float((P1 * m1 - P0 * m0).sum()),
                         completions_change=float((scn["rec"]["comp_new"][t] - base["rec"]["comp_new"][t]).sum()
                                                  + (scn["rec"]["comp_inherited"][t] - base["rec"]["comp_inherited"][t]).sum())))
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------- scenario set
def standard_scenarios(dm, P: EngineParams) -> dict[str, list[Intervention]]:
    y0 = P.start_year
    nets = [n for n in dm.networks() if n not in ("base", "pre_sas1")]   # pre_sas1 is a benchmark reconstruction, not a proposal
    tcfg = yaml.safe_load((ROOT / "config" / "phase2_transport.yaml").read_text()).get("networks", {}) \
        if (ROOT / "config" / "phase2_transport.yaml").exists() else {}
    graph = "sas2" if "sas2" in nets else next((n for n in nets if tcfg.get(n, {}).get("opening_year")), None)
    service = "g_freq" if "g_freq" in nets else None
    sc = {
        "baseline": [],
        "zero_shock": [Intervention("zoning_capacity", 0.0, start_year=y0), Intervention("construction_cost", 0.0, start_year=y0),
                       Intervention("office_days", 0.0, start_year=y0), Intervention("travel_time", 1.0, start_year=y0)],
        "upzone25": [Intervention("zoning_capacity", 0.25, start_year=y0, provenance="hypothetical +25% capacity on supported R lots")],
        "cost10": [Intervention("construction_cost", -0.10, start_year=y0, provenance="hypothetical -10% construction cost")],
        "remote_minus1": [Intervention("office_days", -1.0, start_year=y0, provenance="remote-capable workers: one fewer office day per week")],
    }
    if graph:
        open_year = tcfg.get(graph, {}).get("opening_year", y0 + 3)   # sas2: 2032, assumed (config/phase2_transport.yaml)
        open_year = int(min(max(open_year, y0), y0 + P.years - 1))
        sc["transit"] = [Intervention("transit_network", graph, start_year=open_year, provenance=f"{graph} (see transport docs)")]
        sc["transit+upzone25"] = sc["transit"] + sc["upzone25"]
    if service:
        sc["service"] = [Intervention("transit_network", service, start_year=y0, provenance=f"{service} (see transport docs)")]
    sc["remote_minus1+upzone25"] = sc["remote_minus1"] + sc["upzone25"]
    if Supply(list(dm.tracts)).has_coy:
        sc["coy_uap"] = [Intervention("zoning_capacity", 1.0, sites="coy_uap", start_year=y0,
                                      provenance="City of Yes UAP capacity as measured (WS2 exposure), applied from 2027")]
    return sc


def run_all():
    from .demand import DemandModel
    dm = DemandModel.load()
    P = EngineParams()
    eng = Engine(dm, P)
    t0 = time.time()
    scs = standard_scenarios(dm, P)
    res = {n: eng.run(iv, n, keep_parcel=True) for n, iv in scs.items()}
    timing = (time.time() - t0) / len(scs)
    annual = pd.concat([summarize(r, dm) for r in res.values()], ignore_index=True)
    annual.to_csv(OUT / "annual_city.csv", index=False)
    b = res["baseline"]
    ck = {n: r["checks"] for n, r in res.items()}
    ck["zero_shock_reproduces_baseline"] = bool(all(np.allclose(res["zero_shock"]["rec"][k], b["rec"][k], atol=1e-8, rtol=0) for k in b["rec"]))
    (OUT / "checks.json").write_text(json.dumps(ck, indent=2, default=float))
    dec = pd.concat([decompose(b, r).assign(scenario=n) for n, r in res.items() if n not in ("baseline", "zero_shock")])
    dec.to_csv(OUT / "decomposition.csv", index=False)
    # interactions: joint - baseline vs sum of standalone - baseline (end-of-horizon totals)
    tot = annual.groupby("scenario").agg(permitted_units=("permitted_units", "sum"), completions=("completions", "sum"),
                                         stock_end=("stock", "last"), cost_index_end=("cost_index_wavg", "last"),
                                         nyc_households_end=("nyc_households", "last"))
    d = tot - tot.loc["baseline"]
    rows = []
    for joint in [k for k in res if "+" in k]:
        parts = joint.split("+")
        if all(p in d.index for p in parts):
            for col in d.columns:
                rows.append(dict(joint=joint, outcome=col, joint_change=d.loc[joint, col],
                                 sum_of_standalone=sum(d.loc[p, col] for p in parts),
                                 interaction=d.loc[joint, col] - sum(d.loc[p, col] for p in parts)))
    pd.DataFrame(rows).to_csv(OUT / "interactions.csv", index=False)
    d.to_csv(OUT / "totals_vs_baseline.csv")
    # tract outputs (end of horizon and year 5)
    T = P.years
    tr = pd.DataFrame({"geoid20": dm.tracts, "base_stock": dm.base_stock})
    for n, r in res.items():
        if n == "zero_shock":
            continue
        for lab, t in [("y5", 4), ("end", T - 1)]:
            tr[f"{n}_stock_{lab}"] = r["rec"]["stock"][t]
            tr[f"{n}_cost_{lab}"] = np.exp(r["rec"]["log_cost"][t])
            tr[f"{n}_hh_{lab}"] = r["rec"]["hh"][t].sum(1)
        tr[f"{n}_permits_total"] = r["rec"]["permits_units"].sum(0)
        tr[f"{n}_completions_total"] = r["rec"]["comp_new"].sum(0) + r["rec"]["comp_inherited"].sum(0)
    tr.to_parquet(OUT / "tract_outputs.parquet", index=False)
    meta = dict(seconds_per_scenario=round(timing, 2), pipeline_source=b["pipeline_source"], supply_unmapped=eng.S.unmapped,
                params=asdict(P), provenance=P.provenance(), scenarios={n: [iv.to_dict() for iv in v] for n, v in scs.items()})
    (OUT / "run_meta.json").write_text(json.dumps(meta, indent=2, default=str))
    sensitivity(eng, dm, scs)
    print(json.dumps(ck, indent=1, default=float)[:2500])
    print(d.round(3).to_string())
    print(pd.read_csv(OUT / "interactions.csv").round(3).to_string())


def sensitivity(eng: Engine, dm, scs):
    """Parameter sensitivity (not statistical uncertainty): zoning realization and FAR response, cost dispersion, delivery."""
    grid = dict(far_use_share=[0.0, 0.5, 1.0], far_sigma=[0.059, 0.30, 2.0], far_delay_years=[0, 2],
                feasibility_sigma=[0.15, 0.30, 0.60], delivery=["base", "slow"])
    base_P = eng.P
    rows = []
    import itertools
    for fus, fs, dly, sig, dl in itertools.product(*grid.values()):
        if (fs != 2.0 and dly != 0) or (dl != "base" and fus != 0.5):
            continue  # keep the grid modest: delay only at the calibrated far_sigma; delivery only at the central realization
        P = replace(base_P, far_use_share=fus, far_sigma=fs, far_delay_years=dly, feasibility_sigma=sig, delivery=dl)
        e = Engine(dm, P)
        rb = summarize(e.run([], "baseline"), dm)
        for n in ["upzone25", "cost10"]:
            rs = summarize(e.run(scs[n], n), dm)
            rows.append(dict(scenario=n, far_use_share=fus, far_sigma=fs, far_delay_years=dly, feasibility_sigma=sig, delivery=dl,
                             permitted_units_diff=rs.permitted_units.sum() - rb.permitted_units.sum(),
                             completions_diff=rs.completions.sum() - rb.completions.sum(),
                             stock_end_diff=rs.stock.iloc[-1] - rb.stock.iloc[-1],
                             cost_index_end_pct=100 * (rs.cost_index_wavg.iloc[-1] / rb.cost_index_wavg.iloc[-1] - 1)))
    pd.DataFrame(rows).to_csv(OUT / "sensitivity.csv", index=False)


if __name__ == "__main__":
    {"prepare": prepare, "run": run_all}[sys.argv[1]]()
