"""NYC Housing World Model — research application (phase 2).

Reads ONLY precomputed artifacts under outputs/ (or, when NYCHWM_ROOT is set, the versioned public model bundle). Opening
the app or moving a control never downloads data, fits a model, or calls an LLM. The Scenario explorer runs the integrated
engine (nychwm.engine) on the bundled inputs when you press Run.

    uv run streamlit run app/app.py                                   # development tree
    NYCHWM_ROOT=outputs/phase2/bundle/<version> uv run streamlit run app/app.py   # public bundle only
"""
from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from nychwm.paths import ROOT  # noqa: E402  (honours NYCHWM_ROOT)
import explorer  # noqa: E402
import phase2_views  # noqa: E402

OUT = ROOT / "outputs"
RUN = OUT / "runs" / "benchmark_full"
COL = {"M0": "#257de0", "M1": "#f47230", "M2": "#00b894", "M3": "#f2a600", "M2_pipeline": "#6a4ce2",
       "baseline": "#257de0", "upzone25": "#f47230", "cost10": "#00b894"}
BORO = {"1": "Manhattan", "2": "Bronx", "3": "Brooklyn", "4": "Queens", "5": "Staten Island"}
TAG = {"observed": "🟦 OBSERVED", "fitted": "🟩 BACKTESTED / PREDICTED", "calibrated": "🟨 CALIBRATED (weakly identified)",
       "assumed": "🟧 ASSUMED", "provisional": "🟨 PROVISIONAL (not human-reviewed)", "unavailable": "⬜ UNAVAILABLE"}

st.set_page_config(page_title="NYC Housing World Model", layout="wide")


def badge(kind: str, text: str = ""):
    st.caption(f"**{TAG[kind]}** {text}")


@st.cache_data
def csv(p):
    return pd.read_csv(p, dtype={"geoid20": str, "bbl": str, "GEOID": str})


@st.cache_data
def pq(p, cols=None):
    return pd.read_parquet(p, columns=cols)


@st.cache_data
def geojson():
    return json.loads((OUT / "app" / "tracts.geojson").read_text())


def choropleth(df, col, label, scale="Blues", mid=None, rng=None):
    """Tile-free tract map (no basemap download): plotly geo with the bundled 2020 tract boundaries."""
    gj = geojson()
    allg = pd.DataFrame({"geoid20": [f["properties"]["GEOID"] for f in gj["features"]]})
    d = allg.merge(df[["geoid20", col]], on="geoid20", how="left")
    fig = px.choropleth(d, geojson=gj, locations="geoid20", featureidkey="properties.GEOID", color=col,
                        color_continuous_scale=scale, color_continuous_midpoint=mid, range_color=rng,
                        labels={col: label}, hover_data={"geoid20": True, col: ":.2f"})
    fig.update_geos(fitbounds="locations", visible=False, bgcolor="rgba(0,0,0,0)")
    fig.update_traces(marker_line_width=0)
    fig.update_layout(height=520, margin=dict(l=0, r=0, t=0, b=0))
    return fig


def table(df, label="Table view"):
    with st.expander(label):
        st.dataframe(df, width="stretch", hide_index=True)


def missing(paths):
    m = [str(p.relative_to(ROOT)) for p in paths if not p.exists()]
    if m:
        st.info("Not included in this build: " + ", ".join(m))
        return True
    return False


st.title("NYC Housing World Model")
st.caption("A research model of how New York absorbs changes in access (transit, remote work) and development opportunities "
           "(zoning, construction costs). Every number comes from recorded runs on real public data (PLUTO, DCP Housing Database, "
           "ACS, LODES, MTA GTFS, Zoning Resolution). Synthetic test fixtures are never loaded here. "
           "Legend: " + " · ".join(TAG.values()))
tabs = st.tabs(["1 · Scenario explorer", "2 · Forecast evidence", "3 · Projects & pipeline", "4 · Zoning & institutions",
                "5 · Transit & households", "6 · City data", "7 · Phase-1 sandbox (archived)"])

with tabs[0]:
    explorer.render(choropleth)
    st.divider()
    phase2_views.engine_results(csv, table)
with tabs[2]:
    phase2_views.projects(csv, table, badge)
with tabs[4]:
    phase2_views.transport(csv, table, badge, choropleth)

# ---------------------------------------------------------------- City data
with tabs[5]:
  if not missing([OUT / "app" / "tract_nb_history.parquet", OUT / "audits" / "risk_set_full.csv"]):
    hist = pq(OUT / "app" / "tract_nb_history.parquet")
    badge("observed", "DCP Housing Database 26Q2: first-permit dates and proposed units of residential New Building jobs.")
    c1, c2 = st.columns([1, 2])
    with c1:
        yr = st.slider("Permit years", 2015, 2026, (2023, 2025))
        if yr[1] == 2026:
            st.info("2026 covers permits through 2026-06-30 only (26Q2 file).")
        h = hist[hist.year.between(*yr)].groupby("geoid20")[["nb_permits", "nb_units"]].sum().reset_index()
        st.caption("Tracts with no NB permit in the selected years are drawn blank.")
        city = hist.groupby("year")[["nb_permits", "nb_units"]].sum().reset_index()
        st.metric("NB units permitted (selected years)", f"{h.nb_units.sum():,.0f}")
        st.metric("Tracts with ≥1 NB permit", f"{(h.nb_permits > 0).sum():,}")
        fig = go.Figure(go.Bar(x=city.year, y=city.nb_units, marker_color=COL["M0"]))
        fig.update_layout(height=260, margin=dict(l=0, r=0, t=30, b=0), title="Citywide NB units by first-permit year")
        st.plotly_chart(fig, width="stretch")
    with c2:
        h["log_units"] = np.log1p(h.nb_units)
        st.plotly_chart(choropleth(h, "log_units", "log(1+units)"), width="stretch")
    table(h.sort_values("nb_units", ascending=False), "Table view: units by 2020 tract")
    st.subheader("Coverage and data-quality audits")
    a, b = st.columns(2)
    with a:
        badge("observed", "Risk set per forecast origin (eligible = no open NB in the pipeline at origin, lot area > 0).")
        st.dataframe(csv(OUT / "audits" / "risk_set_full.csv"), hide_index=True)
        badge("observed", "How 12-month permit events link to origin-vintage lots (share of units).")
        ls = csv(OUT / "audits" / "linking_summary_full.csv")
        st.plotly_chart(px.bar(ls, x="origin", y="share_units", color="link_method", barmode="stack", height=280,
                               color_discrete_sequence=["#257de0", "#f47230", "#00b894", "#ec4647"]), width="stretch")
        table(ls)
        st.dataframe(csv(OUT / "audits" / "unit_conservation_full.csv"), hide_index=True)
    with b:
        badge("observed", "Label revision: same 12-month window counted in an archived release vs 26Q2.1.")
        st.dataframe(csv(OUT / "audits" / "label_revision.csv"), hide_index=True)
        badge("observed", "Project-level net completions reconcile to DCP's official tract totals.")
        st.dataframe(csv(OUT / "audits" / "reconciliation_official_tract_totals.csv"), hide_index=True)
        lag = json.loads((OUT / "audits" / "completion_lag_distribution.json").read_text())
        badge("observed", "Permit-to-first-CO timing used as the simulator's completion lag (estimated).")
        st.json(lag, expanded=False)

# ---------------------------------------------------------------- 2. Forecast evidence
with tabs[1]:
  phase2_views.ledger(csv, table, badge)
  if not missing([RUN / "test_scores.csv", OUT / "phase2" / "derived" / "test_tract_units.csv", RUN / "test_bootstrap.csv"]):
    st.subheader("Archived phase-1 evaluations")
    opened = json.loads((RUN / "test_opened.json").read_text())
    badge("fitted", f"Sealed 2025 test (origin 2025-01-01; outcome = first qualifying NB permit in 2025). Openings recorded: {len(opened['openings'])} (first at {opened['openings'][0]['at']}; reason: {opened['openings'][0]['reason']}).")
    s = csv(RUN / "test_scores.csv")
    sa = s[s["sample"] == "all_eligible"].copy()
    order = ["ZeroEvent", "M0", "M1", "M2", "M3", "M2_pipeline"]
    sa["model"] = pd.Categorical(sa.model, [m for m in order if m in set(sa.model)], ordered=True)
    sa = sa.sort_values("model")
    show = sa[["model", "n", "events", "logloss", "avg_precision", "roc_auc", "top_decile_event_capture", "top_decile_unit_capture",
               "tract_unit_mae", "tract_unit_corr", "units_pred", "units_obs", "city_bias_units"]]
    st.dataframe(show.style.format(precision=5), hide_index=True, width="stretch")
    st.caption("M0 = borough×zone×vacancy rates; M1 = regularized logit hurdle; M2 = gradient boosting hurdle; M3 = M2 + AI-extracted "
               "rule features; M2_pipeline = M2 + pre-origin permit-pipeline features (separate comparison, not part of M0–M3). "
               "ZeroEvent predicts no permits anywhere: it beats every model on tract unit MAE, which is why MAE is not the primary metric.")
    bs = csv(RUN / "test_bootstrap.csv")
    badge("fitted", "Paired differences with 95% intervals from a 500-rep bootstrap over 71 community districts (negative log-loss diff = first model better).")
    st.dataframe(bs, hide_index=True, width="stretch")
    c1, c2 = st.columns(2)
    with c1:
        cal = csv(RUN / "test_calibration.csv")
        fig = go.Figure()
        for m in ["M0", "M1", "M2", "M3"]:
            d = cal[cal.model == m]
            fig.add_trace(go.Scatter(x=d.mean_p, y=d.obs_rate.clip(lower=1e-6), mode="lines+markers", name=m, line=dict(color=COL[m], width=2)))
        fig.add_trace(go.Scatter(x=[1e-6, 0.2], y=[1e-6, 0.2], mode="lines", name="perfect", line=dict(color="#666", dash="dash", width=1)))
        fig.update_layout(xaxis_type="log", yaxis_type="log", height=380, title="Calibration by predicted-probability decile",
                          xaxis_title="mean predicted p", yaxis_title="observed rate", margin=dict(t=40))
        st.plotly_chart(fig, width="stretch")
        table(cal)
    with c2:
        tr = csv(OUT / "phase2" / "derived" / "test_tract_units.csv")
        which = st.radio("Tract map", ["observed units (2025)", "M2 expected units", "M2 − observed"], horizontal=True)
        if which.startswith("observed"):
            tr["v"] = np.log1p(tr.observed); fig = choropleth(tr, "v", "log(1+units)")
        elif which.startswith("M2 expected"):
            tr["v"] = np.log1p(tr.M2); fig = choropleth(tr, "v", "log(1+units)", "Greens")
        else:
            tr["v"] = tr.M2 - tr.observed; lim = float(tr.v.abs().quantile(0.98))
            fig = choropleth(tr, "v", "units (pred − obs)", "RdBu", mid=0, rng=(-lim, lim))
        st.plotly_chart(fig, width="stretch")
        table(tr.sort_values("observed", ascending=False), "Table view: observed vs predicted by tract")
    st.subheader("Robustness")
    c1, c2 = st.columns(2)
    with c1:
        badge("fitted", "Rolling-origin diagnostic (M0 vs M2 per evaluation year).")
        st.dataframe(csv(RUN / "by_origin_scores.csv"), hide_index=True)
        badge("fitted", "Geographic transfer: 14 held-out community districts, model trained with vs without them.")
        st.dataframe(csv(RUN / "geo_transfer_scores.csv")[["model", "fit", "n", "events", "logloss", "avg_precision", "top_decile_event_capture", "tract_unit_mae"]], hide_index=True)
    with c2:
        badge("fitted", "Where M2's errors concentrate (sealed test).")
        eb = csv(RUN / "error_breakdown.csv")
        dim = st.selectbox("Dimension", eb.dimension.unique())
        st.dataframe(eb[eb.dimension == dim], hide_index=True)
        table(csv(RUN / "representative_errors.csv"), "Representative misses and false alarms")
    p = RUN / "m3_postcoy_sensitivity.csv"
    if p.exists():
        badge("fitted", "Labeled sensitivity only: M3 scored with post-City-of-Yes rules dated AFTER the test origin (not a valid forecast).")
        st.dataframe(csv(p), hide_index=True)

    # ------------------------------------------------------------ 2024 holdout (pre-registered confirmation)
    st.subheader("Confirmation on the 2024 holdout")
    HO = OUT / "runs" / "holdout_2024"
    if not (HO / "decisions.json").exists():
        st.info("2024 holdout not run yet (`make holdout`).")
    else:
        ho_open = json.loads((HO / "holdout_opened.json").read_text())
        dec = json.loads((HO / "decisions.json").read_text())["results"]["harmonized"]
        badge("fitted", f"Origin 2024-01-01: an embargo year in contract v1.0, never fit or scored before. Protocol and decision rules "
                        f"written before the build (docs/holdout_2024_protocol.md). Opened once at {ho_open['opened_at']}. "
                        f"Frozen models trained on 2020 + 2021; {ho_open['rows']:,} eligible lots.")
        ci = lambda v: f"{v[0]:+.6f} [{v[1]:+.6f}, {v[2]:+.6f}]"
        verdict = lambda ok, yes, no: f"✅ {yes}" if ok else f"❌ {no}"
        f, a, z, u = dec["forecast_go"], dec["ai_rules"], dec["size_fix"], dec["unit_totals"]
        st.dataframe(pd.DataFrame([
            dict(question="Forecast GO (M2 vs M0, M1)", rule=f["rule"],
                 result=f"M2−M0 {ci(f['m2_m0'])}; M2−M1 {ci(f['m2_m1'])}; top decile {f['top_decile']:.1%}",
                 decision=verdict(f["confirmed"], "confirmed", "not confirmed")),
            dict(question="AI base-FAR rules (M3 vs M2)", rule=a["rule"],
                 result=f"all lots {ci(a['m3_m2'])}; AI-supported lots {ci(a['m3_m2_ai_subset'])}",
                 decision=verdict(a["adds_information"], "adds information", "no added information")),
            dict(question="Size fix (S4 vs S0)", rule=z["rule"],
                 result=f"{z['diff_ci'][0]:+.3f} [{z['diff_ci'][1]:+.3f}, {z['diff_ci'][2]:+.3f}] (S0 {z['poisson_dev']['S0']:.2f}, S4 {z['poisson_dev']['S4']:.2f})",
                 decision=verdict(z["confirmed"], "confirmed", "not confirmed")),
            dict(question="Unit totals (go/no-go)", rule=u["condition"],
                 result=f"city {u['city_ratio']:.2f}; " + ", ".join(f"{BORO[b]} {r:.2f}" for b, r in u["boro_ratio"].items()),
                 decision=verdict(u["met"], "met", "not met")),
        ])[["question", "decision", "result", "rule"]], hide_index=True, width="stretch")

        hs = csv(HO / "scores.csv")
        hp = hs[(hs.fit == "primary") & (hs.coding == "harmonized") & (hs["sample"] == "all_eligible")]
        st.dataframe(hp[["model", "events", "units_obs", "logloss", "avg_precision", "roc_auc", "top_decile_event_capture",
                         "top_decile_unit_capture", "units_pred", "tract_unit_mae"]].style.format(
                         {"units_obs": "{:,.0f}", "units_pred": "{:,.0f}", "logloss": "{:.5f}", "avg_precision": "{:.4f}",
                          "roc_auc": "{:.3f}", "top_decile_event_capture": "{:.1%}", "top_decile_unit_capture": "{:.1%}",
                          "tract_unit_mae": "{:.2f}"}),
                     hide_index=True, width="stretch")
        st.caption("M2+S4 = M2 event probabilities with the S4 size model (binned smearing) selected on 2023 validation.")

        c1, c2 = st.columns(2)
        with c1:
            hb = csv(HO / "bootstrap.csv")
            hb = hb[(hb.fit == "primary") & (hb.coding == "harmonized") & (hb.metric == "logloss")].copy()
            hb["label"] = hb["pair"].str.replace("-", " − ") + np.where(hb["sample"] == "ai_supported_subset", " (AI-supported lots)", "")
            hb = hb.iloc[::-1]
            fig = go.Figure(go.Scatter(
                x=hb.mean_diff, y=hb.label, mode="markers", marker=dict(size=10, color=COL["M2"]),
                error_x=dict(type="data", symmetric=False, array=hb.hi95 - hb.mean_diff, arrayminus=hb.mean_diff - hb.lo95,
                             thickness=2, width=6, color=COL["M2"]),
                customdata=np.c_[hb.lo95, hb.hi95],
                hovertemplate="%{y}<br>diff %{x:+.6f}<br>95% CI [%{customdata[0]:+.6f}, %{customdata[1]:+.6f}]<extra></extra>"))
            fig.add_vline(x=0, line=dict(color="#666", width=1, dash="dash"))
            fig.update_layout(height=320, title="Log-loss difference, 2024 (< 0: first model better)",
                              xaxis_title="Δ log loss, 95% CI (district bootstrap)", margin=dict(t=40, l=10))
            st.plotly_chart(fig, width="stretch")
            table(hb[["pair", "sample", "mean_diff", "lo95", "hi95", "reps", "clusters"]])
        with c2:
            bo = csv(OUT / "phase2" / "derived" / "holdout_boro_units_primary.csv").astype({"boro": str})
            bo.loc[len(bo)] = ["city", bo.observed.sum(), bo.predicted.sum()]
            bo["name"] = bo.boro.map(BORO).fillna("Citywide")
            bo["ratio"] = bo.predicted / bo.observed
            fig = go.Figure(go.Bar(
                x=bo.name, y=bo.ratio, marker_color=["#257de0"] * (len(bo) - 1) + ["#666"],
                text=bo.ratio.map("{:.2f}".format), textposition="outside",
                customdata=np.c_[bo.observed, bo.predicted],
                hovertemplate="%{x}<br>predicted / observed %{y:.2f}<br>observed %{customdata[0]:,.0f} units<br>"
                              "predicted %{customdata[1]:,.0f} units<extra></extra>"))
            fig.add_hrect(y0=0.85, y1=1.15, fillcolor="#00b894", opacity=0.12, line_width=0)
            fig.add_hline(y=1, line=dict(color="#666", width=1, dash="dash"))
            fig.update_layout(height=320, title="Predicted ÷ observed units, 2024 (band: ±15%)",
                              yaxis_title="ratio", yaxis_range=[0, max(1.7, bo.ratio.max() * 1.15)], margin=dict(t=40))
            st.plotly_chart(fig, width="stretch")
            table(bo[["name", "observed", "predicted", "ratio"]])

        sz = csv(HO / "size_scores.csv")
        szp = sz[(sz.fit == "primary") & (sz.coding == "harmonized")]
        badge("fitted", "Size given a permit on the 674 realized 2024 events (ratio of predicted to observed units, by project size).")
        st.dataframe(szp[["candidate", "poisson_dev", "log_mae", "size_ratio_all", "size_ratio_1-9", "size_ratio_10-49",
                          "size_ratio_50-199", "size_ratio_200+", "size_ratio_50plus", "exp_units_total", "units_obs"]]
                     .style.format(precision=3), hide_index=True, width="stretch")
        with st.expander("Sensitivities: ACS year-built coding (Amendment 1) and secondary fit (adds 2023 labels; diagnostic)"):
            st.caption("ACS codes 'built 1939 or earlier' as 0 in the 2018/2019/2021 files used for training and as 1938 from 2022 on. "
                       "Primary = holdout recoded to the training code; as_built = raw code (as the 2025 test was scored). "
                       "The secondary fit uses 2023 labels that were not yet published at 2024-01-01, so it is a diagnostic only.")
            st.dataframe(hs[hs["sample"] == "all_eligible"][["fit", "coding", "model", "logloss", "avg_precision",
                                                           "top_decile_event_capture", "units_pred", "units_obs"]]
                         .style.format(precision=5), hide_index=True, width="stretch")

    # ------------------------------------------------------------ assemblage signals (owner + lot-merger data)
    st.subheader("Assemblage signals and the Brooklyn gap")
    AS = OUT / "runs" / "assemblage"
    if not (AS / "asm_choice.json").exists():
        st.info("Assemblage signals not run yet (`make assemblage`).")
    else:
        chc = json.loads((AS / "asm_choice.json").read_text())
        ev_ = chc["event_evidence"]
        badge("fitted", f"Selected on 2023 validation only (docs/assemblage_protocol.md; frozen {chc['frozen_at']}). "
                        f"Event model: {chc['event']} (M2a − M2 log loss {ev_[0]:+.5f} [{ev_[1]:+.5f}, {ev_[2]:+.5f}]). "
                        f"Size model: {chc['size']} (S4a deviance {chc['size_evidence']['rel_change']:+.1%} vs S4: not adopted).")
        rcols = ["window", "combo", "logloss", "avg_precision", "top_decile_event_capture", "ratio_city"] + [f"ratio_boro{b}" for b in BORO]
        ren = {f"ratio_boro{b}": f"{n} ratio" for b, n in BORO.items()} | {"ratio_city": "city ratio"}
        fmt = {"logloss": "{:.5f}", "avg_precision": "{:.3f}", "top_decile_event_capture": "{:.1%}"} | {v: "{:.2f}" for v in ren.values()}
        va = csv(AS / "validation_scores.csv")
        st.dataframe(va[rcols].rename(columns=ren).style.format(fmt), hide_index=True, width="stretch")
        ph = AS / "posthoc_scores.csv"
        if ph.exists():
            badge("fitted", "POST-HOC (decides nothing): the 2024 holdout and 2025 test were already opened, and the 2024 Brooklyn gap "
                            "motivated this work. Ratios are predicted ÷ observed units.")
            st.dataframe(csv(ph)[rcols].rename(columns=ren).style.format(fmt), hide_index=True, width="stretch")
        st.caption("Reading: assemblage features sharpen which lots get permits (log loss, average precision) in all three windows, "
                   "but Brooklyn's unit ratio does not move. 82% of Brooklyn's 2024 units were already on top-decile lots; the miss is the "
                   "level of probability on those lots. The model's own 90% chance band for Brooklyn in one year is 0.79–1.33.")
        table(csv(AS / "validation_bootstrap.csv"), "Validation bootstrap (M2a − M2; S4a − S4)")

    RC = OUT / "runs" / "recalibration" / "posthoc_scores.csv"
    if RC.exists():
        st.subheader("Borough recalibration (post-hoc)")
        badge("fitted", "POST-HOC (decides nothing). Recipe fixed before fitting (docs/recalibration_protocol.md): borough logit intercepts "
                        "estimated on the latest labeled year available two years before the target, shrunk to the city (k = 50 events). "
                        "U = uncalibrated; C1 = city intercept; C2 = borough intercepts; C3 = C2 + borough size multipliers; "
                        "Ref = the usual fit without recalibration.")
        rc = csv(RC)
        rc["Brooklyn 90% chance band"] = rc["brooklyn_chance_band"].map(lambda x: "–".join(f"{float(v):.2f}" for v in x.strip("[]").split(",")))
        cols = ["target", "variant", "calibration_origin", "fit", "logloss", "ratio_city"] + [f"ratio_boro{b}" for b in BORO] + ["Brooklyn 90% chance band"]
        st.dataframe(rc[cols].rename(columns=ren).style.format(fmt | {"calibration_origin": "{:.0f}"}, na_rep="—"),
                     hide_index=True, width="stretch")
        st.caption("Reading: recalibration fixes the citywide level (2024: 0.99) but Brooklyn stays at 0.59–0.73, below its chance band. "
                   "In 2023, the latest year a 2025 forecast could calibrate on, Brooklyn was not under-predicted; its shortfall appeared in "
                   "2024–2025. The 2026 origin, calibrated on 2024, is the first window where this can be caught.")
        table(csv(OUT / "runs" / "recalibration" / "posthoc_bootstrap.csv"), "Bootstrap (log loss and other metrics, by pair)")

# ---------------------------------------------------------------- 7. Phase-1 sandbox (archived)
with tabs[6]:
  if not missing([OUT / "scenarios" / "annual_city.csv"]):
    st.warning("ARCHIVED phase-1 results (tract nested-logit sandbox, start 2026-07-01). Superseded by the Scenario explorer, which "
               "adds household location choice, transit, remote work and a dated project pipeline. Kept for comparison only.")
    st.markdown("**Corrections to how these results were described in phase 1:**\n"
                "* σ_FAR is a weakly identified calibration from one set of past upzonings (mostly two neighborhood plans), mapped "
                "through the simulator's own functional form. It is not an estimated universal policy elasticity, and it was shown "
                "here with a green 'estimated' label that overstated it.\n"
                "* The signs holding across the sensitivity grid only show that every grid cell assumes a positive response; "
                "they do not validate the model.\n"
                "* Most of the remaining upzoning gain came from assuming projects use all added floor area (far_use_share = 1), "
                "which nothing in the data identifies.\n"
                "* Zero treated permits in the year before adoption is not evidence of no pre-trend; it is one noisy year with "
                "about 7 expected events.")
    ann = csv(OUT / "scenarios" / "annual_city.csv")
    st.dataframe(ann.round(3), hide_index=True, width="stretch")
    badge("assumed", "Phase-1 sensitivity grid (σ × σ_FAR × α × delivery).")
    sens = csv(OUT / "scenarios" / "sensitivity.csv")
    st.dataframe(sens.groupby("scenario")[["permits_units_5y_diff", "completions_5y_diff", "rent_index_y5_pct_diff"]].describe().T, width="stretch")
    pp = csv(OUT / "scenarios" / "parameters_provenance.csv")
    pp.loc[pp.parameter == "far_sigma", "class"] = "calibrated (weak) — relabeled in phase 2"
    st.dataframe(pp, hide_index=True)

    # ---- where sigma_FAR comes from
    rz = OUT / "runs" / "rezoning"
    if (rz / "estimates.json").exists():
        st.subheader("Where σ_FAR comes from: rezoning event study (phase 1; audited in phase 2 — see Zoning & institutions)")
        badge("calibrated", "Permit hazards on lots upzoned by 2016–2021 neighborhood plans (MIH areas) vs. matched never-rezoned lots "
                        "with the same pre-rezoning M2 risk, borough and zoning family. Ratio-in-ratios difference-in-differences, "
                        "years 1–3 after adoption vs. years −4 to −2; 95% intervals from a block-cluster bootstrap. "
                        "Protocol: docs/rezoning_event_study_protocol.md.")
        ej = json.loads((rz / "estimates.json").read_text())
        p_, u_ = ej["primary"], ej["units"]
        k = st.columns(4)
        k[0].metric("Permit-hazard multiplier", f"{p_['multiplier']:.2f}", help=f"95% interval {p_['lo95']:.2f}–{p_['hi95']:.2f}")
        k[1].metric("95% interval", f"{p_['lo95']:.2f}–{p_['hi95']:.2f}")
        k[2].metric("Carried to +25% FAR", f"{ej['hazard_multiplier_at_plus25']['point']:.2f}",
                    help=f"interval {ej['hazard_multiplier_at_plus25']['lo95']:.2f}–{ej['hazard_multiplier_at_plus25']['hi95']:.2f}")
        k[3].metric("Units-per-lot multiplier", f"{u_['multiplier']:.2f}", help=f"95% interval {u_['lo95']:.2f}–{u_['hi95']:.2f}")
        st.caption(f"{p_['n_treated']:,} upzoned lots (mean FAR increase {100 * (np.exp(ej['mean_dlogfar']) - 1):.0f}%) in {p_['blocks']} blocks; "
                   "East New York and East Harlem are 88% of them. Treated lots had only 12 permits in the reference years and 18 after, so the "
                   "interval is wide: every value of σ the simulator used to assume lies inside it. Simulator multipliers at +25% FAR: "
                   f"σ 0.15 → {ej['sim_multiplier_at_current_sigma']['s015']:.2f}, 0.30 → {ej['sim_multiplier_at_current_sigma']['s030']:.2f}, "
                   f"0.60 → {ej['sim_multiplier_at_current_sigma']['s060']:.2f}.")
        est = csv(rz / "estimates.csv")
        ev = est[est.spec.str.startswith("event")].assign(e=lambda d: d.spec.str.extract(r"e=(-?\d)")[0].astype(int))
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=ev.e, y=ev.multiplier, mode="markers", marker=dict(size=9, color="#257de0"), name="ratio vs reference",
                                 error_y=dict(type="data", symmetric=False, array=(ev.hi95 - ev.multiplier).clip(lower=0),
                                              arrayminus=(ev.multiplier - ev.lo95).clip(lower=0))))
        fig.add_hline(y=1, line_color="#666")
        fig.add_vrect(x0=-4.5, x1=-1.5, fillcolor="#999", opacity=0.12, line_width=0)
        fig.update_layout(height=280, margin=dict(t=10), xaxis_title="years from adoption (shaded: reference years)",
                          yaxis_title="treated ÷ control, vs reference", yaxis_type="log", showlegend=False)
        st.plotly_chart(fig, width="stretch")
        st.caption("Year −1 (public review before adoption) is not drawn: treated lots had no permits that year, against about 7 "
                   "expected from controls, so its ratio is 0 and cannot sit on a log axis. Intervals that reach 0 are cut at the axis. "
                   "A single zero year is not evidence about pre-trends either way.")
        show = est[~est.spec.str.startswith("event")][["spec", "n_treated", "t_ref", "t_post", "c_ref", "c_post", "multiplier", "lo95", "hi95"]]
        table(show.round(2), "Table view: all specifications (rates per 1,000 lot-years)")

# ---------------------------------------------------------------- 4. Zoning & institutions
with tabs[3]:
  phase2_views.institutions(csv, table, badge)
  if not missing([OUT / "zoning" / "extraction_records_all.csv", OUT / "zoning" / "audit_vs_pluto_summary.csv"]):
    st.subheader("Phase-1 AI zoning extraction (base FAR)")
    badge("provisional", "AI-extracted residential FAR rules from dated Zoning Resolution text. Reference = PLUTO ResidFAR, a "
                         "machine field that is itself a simplification; no human zoning expert has reviewed these records.")
    st.dataframe(csv(OUT / "zoning" / "audit_vs_pluto_summary.csv"), hide_index=True, width="stretch")
    st.caption("Regimes: A = ZR 2019-12-23 (used for origins 2020/2021/2023), B = ZR 2024-10-02 (origin 2025, pre-City of Yes), "
               "C = ZR 2025-03-21 (post-City of Yes; sensitivity only), D = ZR 2026-09-21 (scenario state).")
    bd = csv(OUT / "zoning" / "audit_vs_pluto_by_district.csv")
    reg = st.selectbox("Regime", sorted(bd.regime.unique()))
    v = bd[bd.regime == reg].sort_values("lots", ascending=False)
    only_bad = st.checkbox("Show only districts where extracted base FAR ≠ PLUTO", value=True)
    if only_bad:
        v = v[~v.match_base.astype(bool)]
    st.dataframe(v, hide_index=True, width="stretch")
    st.subheader("Inspect a record with its source excerpt")
    rec = csv(OUT / "zoning" / "extraction_records_all.csv")
    c1, c2 = st.columns([1, 2])
    with c1:
        rg = st.selectbox("Document", sorted(rec.regime.unique()))
        r1 = rec[rec.regime == rg]
        dist = st.selectbox("District", sorted(r1.district_scope.astype(str).unique()))
        r2 = r1[r1.district_scope.astype(str) == dist]
    with c2:
        for _, r in r2.iterrows():
            st.markdown(f"**{r.rule_name}** · confidence *{r.confidence}* · {r.section_or_page}")
            st.text(f"value: {r.value} {r.units if pd.notna(r.units) else ''}")
            st.caption(f"Conditions: {r.conditions}")
            st.code(str(r.supporting_excerpt), language=None)
            if pd.notna(r.ambiguity_or_unsupported_reason):
                st.caption(f"Ambiguity: {r.ambiguity_or_unsupported_reason}")
            st.caption(f"[source PDF]({r.source_url}) · sha256 {str(r.source_hash)[:16]}… · {r.extraction_method}")
    st.subheader("Human review queue (82 records: flagged + random)")
    st.caption("Columns reviewer_verdict / reviewer_correct_value / reviewer_notes are blank: the audit stays provisional until a reviewer fills them.")
    st.dataframe(csv(OUT / "zoning" / "review_queue.csv"), hide_index=True, width="stretch")
    c1, c2 = st.columns(2)
    with c1:
        badge("fitted", "Does adding the AI rule features help? (sealed test, identical rows)")
        st.dataframe(csv(RUN / "test_bootstrap.csv").query("pair.str.contains('M3')", engine="python"), hide_index=True)
        p = RUN / "test_bootstrap_ai_subset.csv"
        if p.exists():
            st.caption("Common sample: lots in AI-supported districts only")
            st.dataframe(csv(p), hide_index=True)
    with c2:
        badge("observed", "Rule reuse across snapshots: section amendment dates and numeric tokens.")
        st.dataframe(csv(OUT / "zoning" / "reuse_check.csv"), hide_index=True)
