"""Tract housing scenario model (assumption-dependent; NOT a validated causal model).

State per 2020 tract j: housing stock, rental stock, renter households, rent index, occupancy.
Parcels i carry a baseline annual permit hazard p_i and expected project size u_i from the predictive model.

Annual cycle t = 1..T:
  permits_i,t   = p_i * M_j,t(profitability) * survival_i,t-1          (each parcel develops at most once)
  units_i,t     = permits_i,t * u_i * size_multiplier_i
  losses_i,t    = permits_i,t * existing_units_i                         (demolition precedes new building)
  completions_j,t = pipeline_j,t + sum_k units_j,t-k * lag_k             (permits never enter stock immediately)
  stock_j,t     = stock_j,t-1 + completions_j,t - losses_j,t
  rental_j,t    = rental_j,t-1 + phi * completions_j,t - rental_share_j * losses_j,t
  rents: nested-logit demand with an outside option; market-clearing rents by exact inversion; actual rents
         close a share `rent_adjust_speed` of the gap each year; occupancy = min(1, demand(actual rents)/supply)
Profitability multiplier: M = G(rho_t) / G(rho_0), G = logistic((rho - center)/sigma); the FAR channel uses its own
  dispersion far_sigma (estimated from past upzonings, docs/rezoning_event_study_protocol.md),
  rho = log(revenue per gsf) - log(total cost per gsf); revenue moves with the tract rent index;
  cost = (1-theta)*construction + theta*land/FAR-scaling.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .paths import OUTPUTS, PROCESSED


@dataclass
class Params:
    gsf_per_unit: float = 1000.0
    new_unit_rental_share: float = 0.8
    land_cost_share: float = 0.25
    feasibility_sigma: float = 0.30
    far_sigma: float | None = None       # FAR channel's dispersion; None = feasibility_sigma (the pre-2026-12-08 model)
    far_use_share: float = 1.0
    demand_alpha: float = 1.0
    nest_lambda: float = 0.7
    outside_share: float = 0.2
    demand_growth: float = 0.005
    rent_adjust_speed: float = 0.5
    rent_feedback_on_permits: bool = True
    delivery: str = "base"
    years: int = 5


@dataclass
class Intervention:
    name: str = "baseline"
    far_multiplier: float = 1.0          # applied to exposed parcels only
    cost_multiplier: float = 1.0         # construction (non-land) cost
    exposed: np.ndarray | None = None    # bool mask over parcels


class Inputs:
    """Loads the precomputed inputs written by `scenarios.prepare()` (no training, no downloads)."""

    def __init__(self):
        self.parcels = pd.read_parquet(PROCESSED / "sim_parcels.parquet")
        self.tracts = pd.read_parquet(PROCESSED / "sim_tracts.parquet").set_index("geoid20")
        self.pipeline = pd.read_parquet(PROCESSED / "sim_pipeline.parquet")
        self.lag = json.loads((OUTPUTS / "audits" / "completion_lag_distribution.json").read_text())
        tidx = {g: k for k, g in enumerate(self.tracts.index)}
        self.ptract = self.parcels["geoid20"].map(tidx).fillna(-1).astype(int).to_numpy()
        keep = self.ptract >= 0
        self.parcels = self.parcels[keep].reset_index(drop=True)
        self.ptract = self.ptract[keep]
        self.J = len(self.tracts)


def lag_vector(lag: dict, delivery: str, horizon: int = 10) -> np.ndarray:
    h = np.zeros(horizon + 1)
    for k, v in lag["by_year"].items():
        k = int(k)
        if k <= horizon:
            h[k] = v
    if delivery == "slow":
        h = np.concatenate([[0.0], h[:-1]])
    return h  # h[k] = share of permitted units completing k years after the permit year


def pipeline_completions(inp: Inputs, P: Params, T: int) -> np.ndarray:
    """Expected completions from projects permitted before the start, conditional on not yet completed."""
    h = lag_vector(inp.lag, P.delivery, 20)
    F = np.cumsum(h)
    out = np.zeros((T, inp.J))
    tidx = {g: k for k, g in enumerate(inp.tracts.index)}
    pl = inp.pipeline[inp.pipeline["geoid20"].isin(tidx)]
    for age, g in pl.groupby("age_years"):
        a = int(age)
        denom = max(1e-9, 1 - F[min(a, len(F) - 1)])
        js = g["geoid20"].map(tidx).to_numpy()
        u = g["classaprop"].to_numpy(float)
        for t in range(T):
            k = a + t + 1
            if k < len(h):
                np.add.at(out[t], js, u * h[k] / denom)
    return out


def _nested_shares(V, lam):
    m = (V / lam).max()
    e = np.exp(V / lam - m)
    D = e.sum()
    within = e / D
    logD = np.log(D) + m
    nest = 1.0 / (1.0 + np.exp(-lam * logD))
    return within * nest, nest


def _invert(target_shares, lam):
    """Exact nested-logit inversion: mean utilities that reproduce target tract shares (sum < 1)."""
    s_nest = target_shares.sum()
    within = target_shares / s_nest
    logD = np.log(s_nest / (1 - s_nest)) / lam
    return lam * (np.log(within) + logD)


def simulate(inp: Inputs, P: Params, iv: Intervention) -> dict:
    T, J = P.years, inp.J
    par, tr = inp.parcels, inp.tracts
    p0 = par["p"].to_numpy(float)
    u0 = par["u"].to_numpy(float)
    # existing units are demolished only on small-building lots; large multi-building campuses get infill (assumed)
    small = (par["numbldgs"].fillna(0).to_numpy(float) <= 2) & (par["unitsres"].fillna(0).to_numpy(float) <= 20)
    exist = np.where(small, par["unitsres"].fillna(0).to_numpy(float), 0.0)
    cap_sqft = par["cap_sqft"].to_numpy(float)
    exposed = np.zeros(len(par), bool) if iv.exposed is None else iv.exposed
    farm = np.where(exposed, iv.far_multiplier, 1.0)
    # measured capacity vs scenario capacity (feasible set): only exposed supported parcels change
    base_far_sqft = par["residfar"].fillna(0).to_numpy(float) * par["lotarea"].fillna(0).to_numpy(float)
    cap_scn = np.clip(base_far_sqft * farm - par["bldgarea"].fillna(0).to_numpy(float), 0, None)
    # project size: added FAR used by projects that proceed
    size_mult = 1.0 + P.far_use_share * (farm - 1.0)
    # total cost per gsf relative to baseline: land spread over more floor area; construction cost shock
    theta = P.land_cost_share
    cost_rel = (1 - theta) * iv.cost_multiplier + theta / farm
    # tract profitability (relative): log rent - log cost; center = median tract
    lr0 = np.log(tr["rent0"].to_numpy(float))
    center = np.median(lr0)
    G = lambda x: 1.0 / (1.0 + np.exp(-(x - center) / P.feasibility_sigma))
    sf = P.far_sigma if P.far_sigma is not None else P.feasibility_sigma
    Gf = lambda x: 1.0 / (1.0 + np.exp(-(x - center) / sf))
    G0_t = G(lr0)
    # split the cost ratio into a construction-cost part and a FAR (land per buildable foot) part; with
    # far_sigma == feasibility_sigma the product below equals G(rho - log cost_rel) / G0 exactly
    c_cost = (1 - theta) * iv.cost_multiplier + theta
    log_far = np.log(cost_rel / c_cost)
    h = lag_vector(inp.lag, P.delivery, 20)
    pipe = pipeline_completions(inp, P, T)

    # demand calibration (baseline year 0)
    S0 = tr["rental_stock0"].to_numpy(float)
    occ0 = tr["occ0"].to_numpy(float)
    H0 = S0 * occ0
    N0 = H0.sum() / (1 - P.outside_share)
    V0 = _invert(H0 / N0, P.nest_lambda)
    delta = V0 + P.demand_alpha * lr0

    stock = tr["stock0"].to_numpy(float).copy()
    rental = S0.copy()
    surv = np.ones(len(par))
    lr = lr0.copy()
    units_hist = []
    rec = {k: np.zeros((T, J)) for k in ["permits_units", "permits_projects", "completions", "losses", "stock",
                                        "rental_stock", "rent_index", "occupancy", "households", "rent_eq_resid"]}
    diag = []
    for t in range(T):
        rho = lr if P.rent_feedback_on_permits else lr0
        x = rho[inp.ptract] - np.log(c_cost)
        Mt = G(x) / G0_t[inp.ptract] * (Gf(x - log_far) / Gf(x))
        pt = np.clip(p0 * Mt, 0, 1) * surv
        surv = surv - pt
        units = pt * u0 * size_mult
        units_hist.append(np.bincount(inp.ptract, units, J))
        rec["permits_units"][t] = units_hist[-1]
        rec["permits_projects"][t] = np.bincount(inp.ptract, pt, J)
        rec["losses"][t] = np.bincount(inp.ptract, pt * exist, J)
        comp = pipe[t].copy()
        for k in range(1, t + 1):
            comp += units_hist[t - k] * h[k]
        rec["completions"][t] = comp
        stock = stock + comp - rec["losses"][t]
        rental = np.maximum(rental + P.new_unit_rental_share * comp - tr["rental_share"].to_numpy(float) * rec["losses"][t], 1.0)
        # market-clearing rents at natural occupancy, then partial adjustment
        N = N0 * (1 + P.demand_growth) ** (t + 1)
        target = np.clip(rental * occ0 / N, 1e-12, None)
        if target.sum() >= 1:
            raise RuntimeError("target shares exceed potential demand; increase outside share")
        Vstar = _invert(target, P.nest_lambda)
        lr_star = (delta - Vstar) / P.demand_alpha
        lr = lr + P.rent_adjust_speed * (lr_star - lr)
        sh, _ = _nested_shares(delta - P.demand_alpha * lr, P.nest_lambda)
        demand = N * sh
        occ = np.minimum(1.0, demand / np.maximum(rental, 1e-9))
        sh_star, _ = _nested_shares(delta - P.demand_alpha * lr_star, P.nest_lambda)
        resid = N * sh_star - rental * occ0
        rec["stock"][t], rec["rental_stock"][t] = stock, rental
        rec["rent_index"][t] = np.exp(lr - lr0)
        rec["occupancy"][t], rec["households"][t] = occ, np.minimum(demand, rental)
        rec["rent_eq_resid"][t] = resid
        diag.append(dict(year=t + 1, max_abs_clearing_residual=float(np.abs(resid).max()),
                         max_rel_clearing_residual=float(np.abs(resid / np.maximum(rental * occ0, 1)).max()),
                         min_stock=float(stock.min()), min_rental=float(rental.min()),
                         max_parcel_cum_prob=float((1 - surv).max()), min_survival=float(surv.min())))
    return dict(rec=rec, diag=diag, exposed=exposed, cap_base=np.clip(base_far_sqft - par["bldgarea"].fillna(0).to_numpy(float), 0, None),
                cap_scn=cap_scn, cap_sqft=cap_sqft)


def summarize(inp: Inputs, out: dict, name: str) -> pd.DataFrame:
    rec = out["rec"]
    T = rec["stock"].shape[0]
    w = inp.tracts["rental_stock0"].to_numpy(float)
    rows = []
    for t in range(T):
        rs = rec["rental_stock"][t]
        rows.append(dict(scenario=name, year=t + 1,
                         permits_units=rec["permits_units"][t].sum(), permits_projects=rec["permits_projects"][t].sum(),
                         completions=rec["completions"][t].sum(), losses=rec["losses"][t].sum(),
                         stock=rec["stock"][t].sum(), rental_stock=rs.sum(),
                         rent_index_wavg=float(np.average(rec["rent_index"][t], weights=w)),
                         occupancy_wavg=float(np.average(rec["occupancy"][t], weights=rs)),
                         exposed_parcels=int(out["exposed"].sum()),
                         capacity_base_units=out["cap_base"].sum() / 1000.0, capacity_scn_units=out["cap_scn"].sum() / 1000.0))
    return pd.DataFrame(rows)
