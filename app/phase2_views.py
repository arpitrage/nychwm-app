"""Phase-2 evidence views (presentation only). Each view shows whatever its workstream produced and says plainly what is
missing; nothing here computes results."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from nychwm.paths import OUTPUTS

P2 = OUTPUTS / "phase2"


def _csv_block(csv, table, path, title, note=None, n=None):
    if not path.exists():
        st.caption(f"⬜ {title}: not available in this build ({path.relative_to(OUTPUTS.parent)}).")
        return None
    df = csv(path)
    st.markdown(f"**{title}**")
    if note:
        st.caption(note)
    st.dataframe(df if n is None else df.head(n), hide_index=True, width="stretch")
    return df


def _json_block(path, title, note=None, expanded=False):
    if not path.exists():
        st.caption(f"⬜ {title}: not available in this build.")
        return None
    st.markdown(f"**{title}**")
    if note:
        st.caption(note)
    d = json.loads(path.read_text())
    st.json(d, expanded=expanded)
    return d


def _dir_files(csv, folder, titles: dict, skip=()):
    """Show every CSV/JSON a workstream wrote in `folder` (known files first, with titles), each in an expander.
    Files are listed from disk, so the view never claims a file that is not in this build."""
    if not folder.exists():
        st.caption(f"⬜ {folder.name}: not available in this build.")
        return
    files = sorted(f for f in folder.iterdir() if f.suffix in (".csv", ".json") and f.name not in skip and f.stat().st_size < 20e6)
    files = sorted(files, key=lambda f: (f.name not in titles, list(titles).index(f.name) if f.name in titles else 0, f.name))
    for f in files:
        title = titles.get(f.name, f.name)
        with st.expander(f"{title}  ·  {f.relative_to(OUTPUTS.parent)}", expanded=f.name in titles and list(titles).index(f.name) == 0):
            if f.suffix == ".csv":
                st.dataframe(csv(f), hide_index=True, width="stretch")
            else:
                st.json(json.loads(f.read_text()), expanded=False)


def _md(path, title):
    if path.exists():
        with st.expander(title):
            st.markdown(path.read_text())


def ledger(csv, table, badge):
    st.subheader("Results ledger (every reported number, with its fit, sample, origin and evidence class)")
    st.caption("Evidence classes: A = archived single opening; E = exploratory (informed by opened windows or reused validation); "
               "P = production refit (not an evaluation); U = unopened benchmark; F = forecast issued before outcomes exist. "
               "A protocol written before a fit does not turn a reused window back into a clean test.")
    p = P2 / "ledger" / "results_ledger.csv"
    if p.exists():
        d = csv(p)
        cls = st.multiselect("Evidence class", sorted(d.evidence_class.dropna().unique()), default=sorted(d.evidence_class.dropna().unique()))
        cols = [c for c in ["experiment_id", "model", "evidence_class", "fitting_sample", "forecast_origin", "size_model", "acs_coding",
                            "units_obs", "units_pred", "ratio_city", "ratio_brooklyn", "logloss", "evaluation_status"] if c in d]
        st.dataframe(d[d.evidence_class.isin(cls)][cols], hide_index=True, width="stretch")
    _csv_block(csv, table, P2 / "projects" / "ratio_bridge.csv", "Bridge between the different city/Brooklyn unit ratios reported in phase 1")
    _csv_block(csv, table, P2 / "ledger" / "contract11_comparison.csv", "Contract v1.1 (harmonized ACS year built): does the fix change archived results?",
               "Rescores of already-opened windows (class E); the question is only whether the corrected input moves the numbers.")
    st.subheader("Locked forecasts")
    for fid in ["R9_2026", "R10_2027"]:
        d = P2 / "forecasts" / fid
        if (d / "manifest.json").exists():
            man = json.loads((d / "manifest.json").read_text())
            sm = json.loads((d / "summary.json").read_text())
            iv = sm["intervals"]["city"]
            st.markdown(f"**{fid}** — origin {man['forecast_origin']}, issued {man['issued_at']} (class {man['evidence_class']}); "
                        f"primary {man['primary']}: expected {sm['expected_events']:,.0f} permit events and {sm['expected_units']:,.0f} "
                        f"proposed units; city 5–95% range {iv['p05']:,.0f}–{iv['p95']:,.0f}.")
            st.caption(man["information_set"] + ". Labels: " + man["future_labels"] + ". Scoring: docs/phase2/forecast_protocol.md.")
        else:
            st.caption(f"⬜ {fid}: not frozen in this build.")


def projects(csv, table, badge):
    st.subheader("Projects, pipeline and delivery")
    st.caption("Permit events, permitted (proposed) units, completed gross additions, net stock change and rental units are kept "
               "separate throughout. Case audits diagnose mechanisms; they are not unbiased performance metrics.")
    _dir_files(csv, P2 / "projects", {
        "waterfall_brooklyn_2024.csv": "Brooklyn 2024: where the missing permitted units went (waterfall)",
        "audit_large_projects_2024.csv": "Large-project case audit, 2024 (dated evidence)",
        "audit_exante_nondevelopers_brooklyn_2024.csv": "Ex-ante high-risk Brooklyn sites that did not develop",
        "label_audit_bis_sample.csv": "Permit-label audit (sample checked against DOB records)",
        "label_audit_separate_foundation_by_year_boro.csv": "Separate foundation permits by year and borough",
        "ratio_bridge.csv": "Ratio bridge (also in Forecast evidence)"}, skip=("project_edges.csv",))
    st.markdown("**Pipeline and delivery**")
    _dir_files(csv, P2 / "pipeline", {
        "reconcile_2025_completions.csv": "Why ~39k completions in 2025: reconciliation by permit cohort",
        "reconcile_cohorts.csv": "Completions by permit cohort",
        "delivery_schedule.json": "Delivery schedule for new permit cohorts (share completed by year)",
        "transitions.json": "Stage transition hazards",
        "inventory_meta.json": "Pipeline inventory, mid-2026: metadata"})
    st.markdown("**Delivery backtests (R3)**")
    _dir_files(csv, P2 / "benchmarks", {"ws1_R3_delivery_backtest_summary.csv": "R3 summary", "ws1_R3_delivery_backtest.csv": "R3 detail"},
               skip=tuple(f.name for f in (P2 / "benchmarks").glob("ws3_*")) if (P2 / "benchmarks").exists() else ())
    for doc in ["project_audit.md", "pipeline_delivery.md"]:
        _md(OUTPUTS.parent / "docs" / "phase2" / doc, f"Documentation: {doc}")


def institutions(csv, table, badge):
    st.subheader("City of Yes exposure, rezoning audit and the institutional-alternatives pilot")
    st.markdown("**City of Yes exposure** (pre-reform lots under pre and post rules; unsupported lots stay unsupported; not a uniform FAR increase)")
    _dir_files(csv, P2 / "coy", {"coverage.json": "Coverage", "exposure_by_borough.csv": "Exposure by channel and borough",
                                 "retro_descriptive.csv": "Retrospective look (descriptive, class E; not causal)",
                                 "retro_units_rate_ratio.csv": "Retrospective unit-rate ratios (class E)",
                                 "rule_table.csv": "Rule table (pre vs post, with ZR citations)",
                                 "unsupported_cases.csv": "Unsupported cases"})
    st.markdown("**Rezoning audit** (plan level, cohort level, timing)")
    _dir_files(csv, P2 / "rezoning_audit", {"audit_summary.json": "Summary", "plan_level.csv": "Plan-level estimates",
                                            "cohort_level.csv": "Cohort (staggered) estimates", "per_area_cumulative.csv": "Cumulative events and units per land area",
                                            "timing_vs_certification.csv": "Timing vs certification"})
    st.markdown("**Institutional-alternatives pilot** (AI-extracted rule alternatives; expert review blank = not reviewed)")
    _dir_files(csv, P2 / "institutions", {"pilot_metrics.json": "Pilot metrics: coverage, reliability, cost",
                                          "alternatives.csv": "Alternatives", "cases.csv": "Cases",
                                          "expert_review_queue.csv": "Expert review queue",
                                          "realized_vs_feasible.csv": "Realized vs feasible (R4 comparison)",
                                          "bunching_tests.csv": "Bunching tests"})
    for doc in ["coy_exposure.md", "rezoning_audit.md", "institutional_pilot.md", "institutions.md"]:
        _md(OUTPUTS.parent / "docs" / "phase2" / doc, f"Documentation: {doc}")


def transport(csv, table, badge, choropleth):
    st.subheader("Transit network and household location model")
    t = P2 / "transport"
    _json_block(t / "network_summary.json", "Transit graph", "Frequency-based weekday AM-peak approximation from MTA GTFS; current schedules are not historical service.")
    _csv_block(csv, table, t / "scenario_accessibility.csv", "Accessibility change by network configuration")
    dmd = P2 / "demand"
    _csv_block(csv, table, dmd / "groups.csv", "Household groups (anchored to ACS households; LODES gives workplace weights only)")
    _json_block(dmd / "calibration.json", "Demand calibration diagnostics", "Baseline attractiveness reproduces observed shares by construction (initialization, not identification).")
    _csv_block(csv, table, dmd / "parameters.csv", "Demand parameters and their provenance")
    b = P2 / "benchmarks"
    _json_block(b / "ws3_r7_take_the_q_train.json", "Benchmark R7: Second Avenue Subway (Take the Q Train): comparison with known published results (class E)",
                "Direction and gradient match; the magnitude scales with the assumed housing-cost coefficient alpha, so rent agreement is not validation.")
    _json_block(b / "ws3_r8_remote_work_replay.json", "Benchmark R8: remote-work conditional replay 2019→2023 (class E): FAILED",
                "The model predicts costs rising away from Midtown (a donut); observed ACS rent growth fell with distance. Rank correlation with observed tract changes is -0.06.")
    _md(OUTPUTS.parent / "docs" / "phase2" / "transport_demand.md", "Documentation: transport_demand.md")


def engine_results(csv, table):
    """Precomputed standard scenario set from `python -m nychwm.engine run` (the explorer above runs custom scenarios live)."""
    e = P2 / "engine"
    st.subheader("Standard scenario set (precomputed)")
    st.caption("Ten-year differences from the baseline, 2027–2036. Years 6–10 extrapolate 12-month hazards. The baseline holds the regional "
               "household total fixed, so its cost path is not a forecast; read differences, not levels. Magnitudes are set by assumed and "
               "weakly calibrated parameters (see the sensitivity table): signs and rankings are the readable part.")
    for f, t in [("totals_vs_baseline.csv", "Ten-year totals vs baseline"), ("interactions.csv", "Interactions: joint change minus the sum of standalone changes"),
                 ("decomposition.csv", "Permitted-unit change split into event, size and interaction channels")]:
        _csv_block(csv, table, e / f, t)
    p = e / "sensitivity.csv"
    if p.exists():
        s = csv(p)
        st.markdown("**Sensitivity: ten-year permitted-unit change across the assumption grid**")
        st.dataframe(s.groupby("scenario")["permitted_units_diff"].describe()[["count", "min", "25%", "50%", "75%", "max"]].round(0), width="stretch")
    _json_block(e / "checks.json", "Numerical checks (every scenario)")
    _md(OUTPUTS.parent / "docs" / "phase2" / "engine.md", "Documentation: engine.md")
