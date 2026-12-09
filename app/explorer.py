"""Scenario explorer view: choose area/proposal -> set interventions and timing -> compare with baseline -> inspect
mechanisms and uncertainty -> export/share. Presentation only; all modeling lives in nychwm.engine / nychwm.demand.
No downloads, fitting or LLM calls happen here: the engine runs on the loaded model bundle when you press Run.
"""
from __future__ import annotations

import base64
import json
import time
from dataclasses import asdict, replace

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from nychwm.engine import Engine, EngineParams, decompose, summarize
from nychwm.interventions import Intervention, validate
from nychwm.paths import OUTPUTS, ROOT

LABELS = {"observed": "🟦 observed", "backtested": "🟩 backtested", "calibrated": "🟨 calibrated", "assumed": "🟧 assumed",
          "unavailable": "⬜ unavailable"}
BORO = {"1": "Manhattan", "2": "Bronx", "3": "Brooklyn", "4": "Queens", "5": "Staten Island"}
SCHEMA_VERSION = "nychwm-scenario/1"


@st.cache_resource(show_spinner="Loading the model bundle…")
def load_engine_base():
    from nychwm.demand import DemandModel
    dm = DemandModel.load()
    return dm


def get_engine(dm, P: EngineParams) -> Engine:
    key = json.dumps(asdict(P), sort_keys=True)
    cache = st.session_state.setdefault("_engines", {})
    if key not in cache:
        cache.clear()
        cache[key] = Engine(dm, P)
    return cache[key]


def run_cached(eng: Engine, ivs: list[Intervention], name: str) -> dict:
    key = json.dumps([asdict(eng.P), [iv.to_dict() for iv in ivs]], sort_keys=True, default=str)
    cache = st.session_state.setdefault("_runs", {})
    if key not in cache:
        if len(cache) > 12:
            cache.clear()
        t0 = time.time()
        r = eng.run(ivs, name, keep_parcel=True)
        r["seconds"] = time.time() - t0
        cache[key] = r
    return cache[key]


def config_to_dict(ivs, P, horizon, area_label) -> dict:
    from nychwm.paths import OUTPUTS
    man = OUTPUTS / "phase2" / "bundle_manifest.json"
    ver = json.loads(man.read_text()).get("bundle_version") if man.exists() else "development tree"
    return dict(schema=SCHEMA_VERSION, model_version=ver, area=area_label, horizon_years=horizon,
                params=asdict(P), interventions=[iv.to_dict() for iv in ivs])


def encode(cfg: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(cfg, separators=(",", ":")).encode()).decode()


def decode(s: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(s.encode()).decode())


def _defaults_from_query() -> dict | None:
    q = st.query_params.get("scenario")
    if q:
        try:
            return decode(q)
        except Exception:
            st.warning("The shared scenario link could not be read; showing defaults.")
    return st.session_state.get("_imported")


def render(choropleth):
    try:
        dm = load_engine_base()
    except Exception as e:  # missing bundle
        st.error(f"The model bundle is not available here ({type(e).__name__}: {e}). Run `make public-bundle`.")
        return
    nets = dm.networks()
    meta = getattr(dm, "network_meta", None) or {}
    tc = ROOT / "config" / "phase2_transport.yaml"
    if not meta and tc.exists():   # network labels, descriptions and (assumed) opening years from the transport config
        import yaml
        for n, m in (yaml.safe_load(tc.read_text()).get("networks") or {}).items():
            meta[n] = dict(label={"sas2": "Second Avenue Subway Phase 2 (real proposal; opening year assumed)",
                                  "g_freq": "G train every 5 minutes (hypothetical service change)"}.get(n, n),
                           description=f"{m.get('description', '')} [{m.get('status', '')}]", **({"opening_year": m["opening_year"]} if "opening_year" in m else {}))
    imp = _defaults_from_query() or {}
    imp_iv = {iv["type"]: iv for iv in imp.get("interventions", []) if iv.get("sites") != "coy_uap"}
    imp_coy = any(iv.get("sites") == "coy_uap" for iv in imp.get("interventions", []))
    imp_P = imp.get("params", {})

    st.subheader("Scenario explorer")
    st.caption("One engine for transit, remote work, zoning and construction cost: households choose tracts (or leave the city) "
               "given housing costs and commuting; projects respond to housing values, costs and permissions; new permits "
               "deliver through the pipeline over several years. Results are scenario comparisons under stated assumptions, "
               "not forecasts of what will happen.")

    # ---------------- 1. area / proposal
    c1, c2, c3 = st.columns(3)
    with c1:
        geo_kind = st.selectbox("Area for zoning and cost changes", ["citywide"] + [f"borough:{k}" for k in BORO],
                                format_func=lambda x: "Citywide" if x == "citywide" else BORO[x.split(":")[1]],
                                index=0 if imp_iv.get("zoning_capacity", {}).get("geography", {}).get("kind", "citywide") == "citywide" else 1)
    with c2:
        net_opts = ["none"] + [n for n in nets if n not in ("base", "pre_sas1")]
        dflt = imp_iv.get("transit_network", {}).get("magnitude", "none")
        net = st.selectbox("Transit proposal / service change", net_opts, index=net_opts.index(dflt) if dflt in net_opts else 0,
                           format_func=lambda n: "None" if n == "none" else meta.get(n, {}).get("label", n))
        if net != "none" and meta.get(net, {}).get("description"):
            st.caption(meta[net]["description"])
    with c3:
        horizon = st.slider("Horizon (years from 2027)", 3, 10, int(imp.get("horizon_years", 10)))
        if horizon > 5:
            st.caption("⚠️ Years after 2031 extrapolate 12-month permit-hazard models and current delivery patterns.")
    geo = {"kind": "citywide", "values": []} if geo_kind == "citywide" else {"kind": "borough", "values": [geo_kind.split(":")[1]]}

    # ---------------- 2. interventions & timing
    st.markdown("**Interventions and timing**")
    a, b, c, d = st.columns(4)
    with a:
        open_year = st.slider("Transit opening year", 2027, 2036, int(imp_iv.get("transit_network", {}).get("start_year",
                              meta.get(net, {}).get("opening_year", 2030) if net != "none" else 2030)), disabled=net == "none")
        tt = st.slider("Travel-time sensitivity (multiplier, all tracts)", 0.8, 1.2, float(imp_iv.get("travel_time", {}).get("magnitude", 1.0)), 0.05,
                       help="A plain multiplier on door-to-door travel times. This is a sensitivity exercise, not transit modeling.")
    with b:
        dd = st.slider("Change in weekly office days (remote-capable workers)", -3.0, 2.0,
                       float(imp_iv.get("office_days", {}).get("magnitude", 0.0)), 0.5,
                       help="Applies to the remote-capable worker groups only; onsite workers and jobs stay fixed. "
                            "Routed through the same commuting-cost and location-choice equations as transit.")
    with c:
        zc = st.slider("Residential capacity change (%)", -20, 100, int(100 * float(imp_iv.get("zoning_capacity", {}).get("magnitude", 0.0))), 5)
        sp = OUTPUTS / "phase2" / "engine" / "supply_parcels.parquet"
        has_coy = sp.exists() and "far_post_uap_or_mih" in __import__("pyarrow.parquet", fromlist=["x"]).read_schema(sp).names
        coy = st.checkbox("Apply City of Yes UAP envelope as measured", value=imp_coy,
                          disabled=not has_coy,
                          help="Lot-specific post/pre allowed FAR from the City of Yes exposure (WS2), not a uniform %. "
                               "Affordable-floor-area requirements are not priced (upper bound on market response).") if has_coy else False
        use_elig = st.checkbox("Allow housing on supported manufacturing-zoned lots", value="use_eligibility" in imp_iv,
                               help="Extensive margin; response calibrated from very few past cases (weak).")
    with d:
        cost = st.slider("Construction-cost change (%)", -30, 30, int(100 * float(imp_iv.get("construction_cost", {}).get("magnitude", 0.0))), 5)
        start = st.slider("Policy start year (zoning, cost, office days)", 2027, 2034, int(imp_iv.get("zoning_capacity", {}).get("start_year", 2027)))
        phase = st.slider("Phase-in (years)", 0, 5, int(imp_iv.get("zoning_capacity", {}).get("phase_in_years", 0)))

    with st.expander("Response assumptions (change these to see how much the answer depends on them)"):
        e1, e2, e3, e4 = st.columns(4)
        with e1:
            fus = st.select_slider("Share of added floor area that projects actually build", [0.0, 0.25, 0.5, 0.75, 1.0],
                                   value=float(imp_P.get("far_use_share", 0.5)))
            st.caption(LABELS["assumed"] + " — not estimated; 0 means more capacity changes nothing about project size.")
        with e2:
            fsig = st.select_slider("Permit response to capacity (σ_FAR)", [0.059, 0.15, 0.30, 2.0], value=float(imp_P.get("far_sigma", 2.0)),
                                    format_func=lambda v: {0.059: "strong (0.059)", 0.15: "0.15", 0.30: "0.30", 2.0: "near zero (2.0)"}[v])
            st.caption(LABELS["calibrated"] + " — weakly identified from past upzonings (interval spans every option shown).")
        with e3:
            delay = st.select_slider("Delay before capacity affects projects (years)", [0, 1, 2, 3], value=int(imp_P.get("far_delay_years", 0)))
            st.caption(LABELS["assumed"])
        with e4:
            sig = st.select_slider("Cost/revenue response dispersion", [0.15, 0.30, 0.60], value=float(imp_P.get("feasibility_sigma", 0.30)))
            st.caption(LABELS["assumed"] + " — smaller = stronger response to costs and housing values.")

    ivs = []
    if net != "none":
        ivs.append(Intervention("transit_network", net, start_year=open_year, provenance=meta.get(net, {}).get("label", net)))
    if abs(tt - 1.0) > 1e-9:
        ivs.append(Intervention("travel_time", tt, start_year=start, phase_in_years=phase, provenance="travel-time sensitivity"))
    if abs(dd) > 1e-9:
        ivs.append(Intervention("office_days", dd, start_year=start, phase_in_years=phase, provenance="user remote-work change"))
    if zc != 0:
        ivs.append(Intervention("zoning_capacity", zc / 100, geography=geo, start_year=start, phase_in_years=phase, provenance="user capacity change"))
    if coy:
        ivs.append(Intervention("zoning_capacity", 1.0, geography=geo, sites="coy_uap", start_year=start, phase_in_years=phase,
                                provenance="City of Yes UAP envelope as measured (WS2 exposure)"))
    if use_elig:
        ivs.append(Intervention("use_eligibility", 1.0, geography=geo, sites="nonresidential_supported", start_year=start,
                                phase_in_years=phase, provenance="user use-eligibility change"))
    if cost != 0:
        ivs.append(Intervention("construction_cost", cost / 100, geography=geo, start_year=start, phase_in_years=phase, provenance="user cost change"))
    P = replace(EngineParams(), years=horizon, far_use_share=fus, far_sigma=fsig, far_delay_years=delay, feasibility_sigma=sig)
    errs = validate(ivs, nets, P.start_year, P.years)
    if geo["kind"] != "citywide" and cost != 0:
        st.caption("Note: construction cost applies citywide in this version (the cost channel has no geography yet).")
    if errs:
        st.error("Unsupported combination: " + "; ".join(errs))
        return
    cfg = config_to_dict(ivs, P, horizon, geo_kind)

    run = st.button("Run scenario", type="primary") or st.session_state.get("_autorun", True)
    st.session_state["_autorun"] = False
    if not run and "_last" not in st.session_state:
        st.info("Set interventions and press **Run scenario**.")
        return
    if run:
        with st.spinner("Solving household locations and project choices year by year…"):
            eng = get_engine(dm, P)
            base = run_cached(eng, [], "baseline")
            scn = run_cached(eng, ivs, "scenario") if ivs else base
        st.session_state["_last"] = (cfg, base, scn)
    cfg, base, scn = st.session_state["_last"]
    show_results(dm, cfg, base, scn, choropleth)


def show_results(dm, cfg, base, scn, choropleth):
    sb, ss = summarize(base, dm), summarize(scn, dm)
    ok = all(scn["checks"][k] for k in ["all_converged", "stock_identity", "nonnegative_stock", "no_site_developed_twice"])
    st.caption(f"Solver: {'✅ converged' if ok else '❌ check failed'}; max relative market residual "
               f"{scn['checks']['max_rel_residual']:.1e}; household conservation error {scn['checks']['household_conservation_err']:.1e}; "
               f"run time {scn.get('seconds', 0):.1f}s. Pipeline: {scn['pipeline_source']}.")
    T = len(sb)
    last = T - 1
    m = st.columns(5)
    d_stock = ss.stock.iloc[last] - sb.stock.iloc[last]
    m[0].metric(f"Housing stock, {int(sb.year.iloc[last])}", f"{ss.stock.iloc[last]:,.0f}", f"{d_stock:+,.0f} vs baseline")
    m[1].metric("Permitted units (cumulative)", f"{ss.permitted_units.sum():,.0f}", f"{ss.permitted_units.sum() - sb.permitted_units.sum():+,.0f}")
    m[2].metric("Completions (cumulative)", f"{ss.completions.sum():,.0f}", f"{ss.completions.sum() - sb.completions.sum():+,.0f}")
    m[3].metric("Housing-cost index (stock-weighted)", f"{ss.cost_index_wavg.iloc[last]:.4f}",
                f"{100 * (ss.cost_index_wavg.iloc[last] / sb.cost_index_wavg.iloc[last] - 1):+.2f}% vs baseline", delta_color="inverse")
    m[4].metric("Households living in NYC", f"{ss.nyc_households.iloc[last]:,.0f}", f"{ss.nyc_households.iloc[last] - sb.nyc_households.iloc[last]:+,.0f}")
    st.caption("Housing-cost index: price of a dwelling-equivalent unit of housing services relative to the 2026 baseline (1.0). "
               "It is not the rent paid by regulated tenants or a sale price. Permitted units are proposed new-building units; "
               "completions are gross additions; the stock is net of demolitions.")

    tab_a, tab_b, tab_c, tab_d, tab_e = st.tabs(["Over time", "Where", "Who", "Why (mechanisms)", "Coverage & export"])
    with tab_a:
        cols = st.columns(2)
        for i, (col, lab) in enumerate([("stock", "Housing stock (dwellings)"), ("permitted_units", "Permitted units"),
                                        ("permit_events", "Permit events (projects)"), ("cost_index_wavg", "Housing-cost index")]):
            fig = go.Figure()
            fig.add_scatter(x=sb.year, y=sb[col], name="Baseline", line=dict(color="#257de0", width=2))
            fig.add_scatter(x=ss.year, y=ss[col], name="Scenario", line=dict(color="#f47230", width=2))
            fig.update_layout(title=lab, height=300, margin=dict(l=10, r=10, t=40, b=10), legend=dict(orientation="h"))
            cols[i % 2].plotly_chart(fig, width="stretch")
        fig = go.Figure()
        fig.add_bar(x=ss.year, y=ss.completions_inherited, name="From pipeline permitted before 2027", marker_color="#9aa5b1")
        fig.add_bar(x=ss.year, y=ss.completions_new, name="From projects permitted 2026H2 onward", marker_color="#f47230")
        fig.add_scatter(x=sb.year, y=sb.completions, name="Baseline total", line=dict(color="#257de0"))
        fig.update_layout(barmode="stack", title="Completions: inherited pipeline vs newly initiated", height=320,
                          margin=dict(l=10, r=10, t=40, b=10), legend=dict(orientation="h"))
        st.plotly_chart(fig, width="stretch")
        st.dataframe(pd.concat([sb.assign(run="baseline"), ss.assign(run="scenario")]).round(4), hide_index=True, width="stretch")
    with tab_b:
        t_last = base["rec"]["stock"].shape[0] - 1
        df = pd.DataFrame({"geoid20": dm.tracts,
                           "d_stock": scn["rec"]["stock"][t_last] - base["rec"]["stock"][t_last],
                           "d_cost_pct": 100 * (np.exp(scn["rec"]["log_cost"][t_last] - base["rec"]["log_cost"][t_last]) - 1),
                           "d_hh": scn["rec"]["hh"][t_last].sum(1) - base["rec"]["hh"][t_last].sum(1)})
        which = st.radio("Map", ["d_cost_pct", "d_stock", "d_hh"], horizontal=True,
                         format_func={"d_cost_pct": "Δ housing-cost index (%)", "d_stock": "Δ dwellings", "d_hh": "Δ households"}.get)
        v = float(np.nanmax(np.abs(df[which]))) or 1.0
        st.plotly_chart(choropleth(df, which, which, scale="RdBu_r", mid=0, rng=(-v, v)), width="stretch")
        out_d = scn["outside"][t_last].sum() - base["outside"][t_last].sum()
        st.caption(f"Outside-NYC option: {out_d:+,.0f} households relative to baseline in the final year "
                   "(households who would otherwise live in the city choose to live outside it, or vice versa).")
    with tab_c:
        g = pd.DataFrame([dict(group=gd["name"], remote_capable=gd.get("remote_capable"), worker=gd.get("worker"),
                               nyc_hh_change=scn["rec"]["hh"][-1][:, i].sum() - base["rec"]["hh"][-1][:, i].sum(),
                               outside_change=scn["outside"][-1, i] - base["outside"][-1, i],
                               commute_min_base=base["commute"][-1, i], commute_min_scn=scn["commute"][-1, i])
                          for i, gd in enumerate(dm.groups)])
        st.dataframe(g.round(2), hide_index=True, width="stretch")
        st.caption("Commute minutes: average one-way door-to-door time for workers in the group (weekday peak network). "
                   "Nonworking households have no commuting burden in the model.")
    with tab_d:
        if scn is base:
            st.info("No intervention selected.")
        else:
            dec = decompose(base, scn)
            st.markdown("Change in permitted units = **event effect** (more or fewer projects) + **size effect** (bigger or smaller "
                        "projects) + interaction; and **completions** follow with delivery lags.")
            st.dataframe(dec.round(1), hide_index=True, width="stretch")
            st.bar_chart(dec.set_index("year")[["event_effect", "size_effect", "interaction"]])
    with tab_e:
        prov = EngineParams().provenance()
        st.dataframe(pd.DataFrame([dict(parameter=k, value=cfg["params"].get(k), label=LABELS.get(v[0].split(" ")[0], v[0]), note=v[1])
                                   for k, v in prov.items()]), hide_index=True, width="stretch")
        st.markdown("**What this version does not model:** jobs, wages and employment locations are fixed; office demand, local "
                    "spending and productivity effects of remote work are not included; rent regulation and tenure are not "
                    "separated (the cost index covers all occupied housing); announced transit is not capitalized before it opens "
                    "(no forward-looking asset pricing); there are no welfare totals. Uncertainty shown here is parameter "
                    "sensitivity and scenario choice, not a statistical interval.")
        st.json(scn["checks"], expanded=False)
        export = dict(config=cfg, checks=scn["checks"], summary_baseline=sb.to_dict("records"), summary_scenario=ss.to_dict("records"))
        st.download_button("Download scenario (JSON: configuration + results)", json.dumps(export, indent=1, default=float),
                           file_name="nychwm_scenario.json", mime="application/json")
        st.text_input("Share link (append to this app's URL)", f"?scenario={encode(cfg)}")
        up = st.file_uploader("Import a scenario JSON to reproduce it", type="json")
        if up is not None:
            d = json.loads(up.read())
            st.session_state["_imported"] = d.get("config", d)
            st.success("Imported. The controls above now use the imported configuration; press Run scenario.")
