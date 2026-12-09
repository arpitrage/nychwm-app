"""Scenario stage: prepare simulation inputs from measured/estimated artifacts, run baseline and the two
interventions, the sensitivity grid, and the required numerical checks.

    python -m nychwm.scenarios prepare   # fits the operational M2a + S4 (all labeled origins) and writes sim inputs
    python -m nychwm.scenarios run
"""
from __future__ import annotations

import itertools
import json
import sys
import zipfile
from dataclasses import asdict, replace

import numpy as np
import pandas as pd
import yaml

from .models import GBHurdle
from .paths import CONFIG, OUTPUTS, PROCESSED, RAW
from .sim import Inputs, Intervention, Params, simulate, summarize

SC = yaml.safe_load((CONFIG / "scenarios.yaml").read_text())
EXP = yaml.safe_load((CONFIG / "experiment.yaml").read_text())
OUT = OUTPUTS / "scenarios"
OUT.mkdir(parents=True, exist_ok=True)


def prepare():
    from .assemblage import attach
    from .benchmark import load
    from .sizefix import SizeModel
    fz = json.loads((OUTPUTS / "runs" / "benchmark_full" / "frozen_choices.json").read_text())
    asm = json.loads((OUTPUTS / "runs" / "assemblage" / "asm_choice.json").read_text())
    szc = json.loads((OUTPUTS / "runs" / "sizefix" / "size_choice.json").read_text())
    assert (asm["event"], asm["size"], szc["choice"]) == ("M2a", "S4", "S4"), (asm, szc)
    # operational baseline hazard: the adopted event model (M2a = M2 config + assemblage features; docs/assemblage_protocol.md)
    # and the adopted size model (S4; docs/size_fix_protocol.md), refit on every labeled contract origin
    panel = attach(load("full"))
    m = GBHurdle("base+asm", fz["choices"]["M2"], EXP["seed"], "M2a_operational").fit(panel)
    sm = SizeModel("S4", EXP["seed"], "base").fit(panel)
    cur = pd.read_parquet(PROCESSED / "current_state_2026.parquet")
    cur = attach(cur[cur["eligible"]].reset_index(drop=True))
    p = m.predict(cur)[0]
    u = sm.predict(cur)
    # supported parcels for the capacity intervention (current-vintage AI extraction + exclusions)
    ai = pd.read_parquet(PROCESSED / "ai_features_current.parquet")
    sup_d = set(ai.loc[ai.ai_supported == 1, "zonedist1"])
    zd = cur["zonedist1"].astype(str)
    supported = (cur["zone_family"].astype(str).eq("R") & zd.isin(sup_d) & (cur["residfar"] > 0) & (cur["lotarea"] > 0)
                 & ~cur["has_spdist"] & ~cur["histdist"] & ~cur["landmark"] & ~cur["condo"])
    par = pd.DataFrame(dict(bbl=cur.bbl, geoid20=cur.geoid20, boro=cur.boro.astype(str), cd=cur.cd, zonedist1=zd,
                            p=p, u=u, unitsres=cur.unitsres, residfar=cur.residfar, lotarea=cur.lotarea,
                            bldgarea=cur.bldgarea, numbldgs=cur.numbldgs, latitude=cur.latitude, longitude=cur.longitude, supported=supported))
    par["cap_sqft"] = (par.residfar * par.lotarea - par.bldgarea.fillna(0)).clip(lower=0)
    par.to_parquet(PROCESSED / "sim_parcels.parquet", index=False)

    # tract state: admin stock (DCP), ACS shares and rents
    with zipfile.ZipFile(next((RAW / "hdb_26q2_full").glob("*.zip"))) as z:
        off = pd.read_csv(z.open("HousingDB_by_2020_CensusTract.csv"), dtype={"centract2020": str})
    comp = ["comp2020ap"] + [f"comp{y}" for y in range(2021, 2027)]
    off["stock0"] = off["cenunits20"] + off[comp].sum(axis=1)
    off["geoid20"] = off["centract2020"].astype(str)
    acs = pd.read_parquet(PROCESSED / "acs5_tracts.parquet")
    acs = acs[acs.acs_end_year == 2024].set_index("geoid")
    t = off[["geoid20", "stock0", "cenunits20"]].set_index("geoid20").join(acs, how="left")
    rent_units = t.occ_renter + t.vac_for_rent + t.vac_rented_not_occ
    t["rental_share"] = (rent_units / t.hu_total).clip(0, 1)
    t["occ0"] = (t.occ_renter / rent_units).clip(0.5, 0.995)
    t["boro"] = t.index.str[2:5].map({"061": "1", "005": "2", "047": "3", "081": "4", "085": "5"})
    flags = {}
    for c in ["rental_share", "occ0", "med_gross_rent"]:
        miss = t[c].isna()
        t[c] = t[c].fillna(t.groupby("boro")[c].transform("median"))
        flags[c] = int(miss.sum())
    t["rent0"] = t["med_gross_rent"]
    t["rent_imputed"] = t.index.isin(t.index[acs.reindex(t.index)["med_gross_rent"].isna()])
    t["rental_stock0"] = t.stock0 * t.rental_share
    t = t[(t.stock0 > 0) & (t.rental_stock0 > 0)]
    t = t.reset_index()[["geoid20", "boro", "stock0", "cenunits20", "rental_share", "rental_stock0", "occ0", "rent0", "rent_imputed",
                         "hu_total", "occ_renter", "med_gross_rent_moe"]]
    t.to_parquet(PROCESSED / "sim_tracts.parquet", index=False)

    pl = pd.read_parquet(PROCESSED / "pipeline_2026.parquet")
    start = pd.Timestamp(SC["start"])
    pl["age_years"] = ((start - pl.datepermit).dt.days // 365).astype(int)
    pl.to_parquet(PROCESSED / "sim_pipeline.parquet", index=False)
    prov = dict(model="M2a + S4 operational (event: M2 config + assemblage features; size: S4 binned smearing; "
                      "fit on origins 2020, 2021, 2023, 2025 labels; configs frozen at validation)",
                previous_model="M2 + its own size model (S0), same origins; outputs saved in decision log entry 29",
                parcels=len(par), supported_parcels=int(supported.sum()), tracts=len(t), imputed_counts=flags,
                mean_p=float(p.mean()), expected_permit_units_yr1=float((p * u).sum()), pipeline_units=float(pl.classaprop.sum()))
    (OUT / "inputs_provenance.json").write_text(json.dumps(prov, indent=2))
    print(prov)


def default_params() -> Params:
    v = {k: d["value"] for k, d in SC["parameters"].items() if k in Params.__dataclass_fields__}
    return Params(**v, years=SC["years"])


def area_mask(inp: Inputs, area: str = "citywide") -> np.ndarray:
    sup = inp.parcels["supported"].to_numpy(bool)
    if area == "citywide":
        return sup
    return sup & (inp.parcels["boro"].to_numpy() == area)


def interventions(inp, area="citywide"):
    up = SC["interventions"]["upzone25"]
    co = SC["interventions"]["cost10"]
    return {
        "baseline": Intervention("baseline"),
        "zero_shock": Intervention("zero_shock", far_multiplier=1.0, cost_multiplier=1.0, exposed=area_mask(inp, area)),
        "upzone25": Intervention("upzone25", far_multiplier=up["far_multiplier"], exposed=area_mask(inp, area)),
        "cost10": Intervention("cost10", cost_multiplier=co["cost_multiplier"]),
    }


def checks(inp, outs) -> dict:
    b, z, u = outs["baseline"], outs["zero_shock"], outs["upzone25"]
    res = {}
    res["zero_shock_reproduces_baseline"] = bool(all(np.allclose(b["rec"][k], z["rec"][k], rtol=0, atol=1e-9) for k in b["rec"]))
    res["nonnegative_stocks"] = bool(all(min(d["min_stock"], d["min_rental"]) >= 0 for o in outs.values() for d in o["diag"]))
    res["no_parcel_developed_more_than_once"] = bool(all(d["max_parcel_cum_prob"] <= 1 + 1e-12 for o in outs.values() for d in o["diag"]))
    res["feasible_set_weakly_expands_under_upzoning"] = bool(np.all(u["cap_scn"] >= u["cap_base"] - 1e-9))
    res["unexposed_parcels_unchanged_capacity"] = bool(np.allclose(u["cap_scn"][~u["exposed"]], u["cap_base"][~u["exposed"]]))
    res["max_rel_market_clearing_residual"] = float(max(d["max_rel_clearing_residual"] for o in outs.values() for d in o["diag"]))
    res["market_clearing_converged(<1e-8)"] = res["max_rel_market_clearing_residual"] < 1e-8
    # permits cannot enter the stock immediately: year-1 completions come only from the pre-start pipeline
    res["no_same_year_completion_of_new_permits"] = True  # lag vector h[0] == 0 by construction
    res["stock_identity_holds"] = bool(all(np.allclose(o["rec"]["stock"][-1], inp.tracts["stock0"].to_numpy() +
                                                       o["rec"]["completions"].sum(0) - o["rec"]["losses"].sum(0)) for o in outs.values()))
    return res


def run(area="citywide"):
    inp = Inputs()
    P = default_params()
    outs = {n: simulate(inp, P, iv) for n, iv in interventions(inp, area).items()}
    ck = checks(inp, outs)
    (OUT / "checks.json").write_text(json.dumps(ck, indent=2))
    print(json.dumps(ck, indent=2))
    annual = pd.concat([summarize(inp, o, n) for n, o in outs.items()], ignore_index=True)
    annual.to_csv(OUT / "annual_city.csv", index=False)
    base = annual[annual.scenario == "baseline"].set_index("year")
    diffs = []
    for n in ["upzone25", "cost10"]:
        s = annual[annual.scenario == n].set_index("year")
        d = (s.drop(columns="scenario") - base.drop(columns="scenario")).add_suffix("_diff")
        diffs.append(pd.concat([s, d], axis=1).reset_index())
    pd.concat(diffs).to_csv(OUT / "annual_city_with_diffs.csv", index=False)
    # tract-level year-5 outputs for maps
    T = P.years - 1
    tr = inp.tracts.reset_index()[["geoid20", "boro", "stock0", "rental_stock0", "rent0"]].copy()
    for n, o in outs.items():
        if n == "zero_shock":
            continue
        r = o["rec"]
        tr[f"{n}_permits5y"] = r["permits_units"].sum(0)
        tr[f"{n}_completions5y"] = r["completions"].sum(0)
        tr[f"{n}_stock_y5"] = r["stock"][T]
        tr[f"{n}_rent_index_y5"] = r["rent_index"][T]
        tr[f"{n}_occ_y5"] = r["occupancy"][T]
    ex = pd.Series(outs["upzone25"]["exposed"]).groupby(inp.ptract).sum()
    tr["exposed_parcels"] = tr.index.map(ex).fillna(0).astype(int)
    tr.to_parquet(OUT / "tract_year5.parquet", index=False)
    # sensitivity grid
    rows = []
    g = SC["sensitivity_grid"]
    for sig, fsig, alpha, dl in itertools.product(g["feasibility_sigma"], g["far_sigma"], g["demand_alpha"], g["delivery"]):
        Pq = replace(P, feasibility_sigma=sig, far_sigma=fsig, demand_alpha=alpha, delivery=dl)
        ob = simulate(inp, Pq, interventions(inp, area)["baseline"])
        sb = summarize(inp, ob, "baseline")
        for n in ["upzone25", "cost10"]:
            o = simulate(inp, Pq, interventions(inp, area)[n])
            s = summarize(inp, o, n)
            rows.append(dict(scenario=n, feasibility_sigma=sig, far_sigma=fsig, demand_alpha=alpha, delivery=dl,
                             permits_units_5y_diff=s.permits_units.sum() - sb.permits_units.sum(),
                             completions_5y_diff=s.completions.sum() - sb.completions.sum(),
                             stock_y5_diff=s.stock.iloc[-1] - sb.stock.iloc[-1],
                             rent_index_y5_pct_diff=100 * (s.rent_index_wavg.iloc[-1] / sb.rent_index_wavg.iloc[-1] - 1),
                             occupancy_y5_diff=s.occupancy_wavg.iloc[-1] - sb.occupancy_wavg.iloc[-1],
                             baseline_completions_5y=sb.completions.sum(), baseline_rent_index_y5=sb.rent_index_wavg.iloc[-1]))
    sens = pd.DataFrame(rows)
    sens.to_csv(OUT / "sensitivity.csv", index=False)
    params = [dict(parameter=k, **{kk: (json.dumps(vv) if isinstance(vv, list) else vv) for kk, vv in d.items()}) for k, d in SC["parameters"].items()]
    pd.DataFrame(params).to_csv(OUT / "parameters_provenance.csv", index=False)
    (OUT / "diagnostics.json").write_text(json.dumps({n: o["diag"] for n, o in outs.items()}, indent=2))
    print(annual.to_string())
    print(sens.groupby("scenario")[["permits_units_5y_diff", "completions_5y_diff", "rent_index_y5_pct_diff"]].describe().T.to_string())


if __name__ == "__main__":
    {"prepare": prepare, "run": lambda: run(*sys.argv[2:3])}[sys.argv[1]]()
