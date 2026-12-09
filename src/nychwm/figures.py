"""Standalone figures (PNG + SVG) built only from recorded run artifacts."""
from __future__ import annotations

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from .paths import OUTPUTS, RAW

FIG = OUTPUTS / "figures"
FIG.mkdir(parents=True, exist_ok=True)
RUN = OUTPUTS / "runs" / "benchmark_full"
# validated categorical palette (fixed order; color follows the entity)
COL = {"M0": "#257de0", "M1": "#f47230", "M2": "#00b894", "M3": "#f2a600", "M2_pipeline": "#6a4ce2",
       "baseline": "#257de0", "upzone25": "#f47230", "cost10": "#00b894"}
INK, INK2, GRID = "#191919", "#666666", "#e7e7e7"
plt.rcParams.update({"font.size": 10, "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
                     "axes.spines.top": False, "axes.spines.right": False, "figure.dpi": 130})


def save(fig, name):
    fig.tight_layout()
    fig.savefig(FIG / f"{name}.png", bbox_inches="tight")
    fig.savefig(FIG / f"{name}.svg", bbox_inches="tight")
    plt.close(fig)


def tracts():
    t = gpd.read_file(next((RAW / "tiger_cb_2024_tract").glob("*.zip")))
    return t[t.COUNTYFP.isin(["061", "005", "047", "081", "085"])][["GEOID", "geometry"]].to_crs(2263)


def fig_coverage():
    ls = pd.read_csv(OUTPUTS / "audits" / "linking_summary_full.csv")
    piv = ls.pivot_table(index="origin", columns="link_method", values="share_units", aggfunc="sum").fillna(0)
    za = pd.read_csv(OUTPUTS / "zoning" / "audit_vs_pluto_summary.csv")
    fig, ax = plt.subplots(1, 2, figsize=(11, 4))
    order = [c for c in ["exact_bbl", "apportionment_bbl", "spatial_nearest_same_block", "unmatched"] if c in piv]
    cols = ["#257de0", "#f47230", "#00b894", "#ec4647"]
    left = np.zeros(len(piv))
    for c, col in zip(order, cols):
        ax[0].barh(piv.index.astype(str), piv[c], left=left, color=col, label=c.replace("_", " "), edgecolor="white", linewidth=2)
        left += piv[c].to_numpy()
    ax[0].set_xlabel("share of permitted units in the 12-month window")
    ax[0].set_title("How permit events link to origin-vintage lots", loc="left", color=INK)
    ax[0].legend(frameon=False, fontsize=8, loc="lower right")
    za = za.drop_duplicates("regime")
    lab = {"A": "2019-12 text", "B": "2024-10 text", "C": "2025-03 text\n(post City of Yes)", "D": "2026-09 text"}
    x = np.arange(len(za))
    ax[1].bar(x - 0.2, za.lot_coverage, 0.4, color="#257de0", label="lots in a covered district")
    ax[1].bar(x + 0.2, za.base_agree_lots, 0.4, color="#f47230", label="covered lots: extracted base FAR = PLUTO ResidFAR")
    for i, (a, b) in enumerate(zip(za.lot_coverage, za.base_agree_lots)):
        ax[1].text(i - 0.2, a + 0.01, f"{a:.0%}", ha="center", fontsize=8, color=INK)
        ax[1].text(i + 0.2, b + 0.01, f"{b:.0%}", ha="center", fontsize=8, color=INK)
    ax[1].set_xticks(x, [lab[r] for r in za.regime], fontsize=8)
    ax[1].set_ylim(0, 1.12)
    ax[1].set_title("AI rule extraction: coverage and agreement (provisional)", loc="left", color=INK)
    ax[1].legend(frameon=False, fontsize=8, loc="lower left")
    save(fig, "fig1_coverage")


def fig_obs_pred():
    pr = pd.read_parquet(RUN / "test_predictions.parquet")
    tr = pr.groupby("geoid20").agg(obs=("y_units", "sum"), pred=("eu_M2", "sum")).reset_index()
    geo = tracts().merge(tr, left_on="GEOID", right_on="geoid20", how="left")
    fig, ax = plt.subplots(1, 3, figsize=(15, 5), gridspec_kw={"width_ratios": [1, 1, 1.1]})
    for a, col, title in [(ax[0], "obs", "Observed: units in 2025 first permits"), (ax[1], "pred", "M2 forecast (origin 2025-01-01): expected units")]:
        geo.plot(column=np.log1p(geo[col].fillna(0)), ax=a, cmap="Blues", vmin=0, vmax=np.log1p(1500), linewidth=0, missing_kwds={"color": "#efefef"})
        a.set_axis_off()
        a.set_title(title, loc="left", fontsize=10, color=INK)
    ax[2].scatter(np.log1p(tr.pred), np.log1p(tr.obs), s=10, color="#257de0", alpha=0.5, edgecolor="white", linewidth=0.3)
    m = np.log1p(max(tr.obs.max(), tr.pred.max()))
    ax[2].plot([0, m], [0, m], color=INK2, lw=1, ls="--")
    tk = [0, 10, 100, 1000]
    ax[2].set_xticks(np.log1p(tk), tk)
    ax[2].set_yticks(np.log1p(tk), tk)
    ax[2].set_xlabel("predicted units per 2020 tract (log scale)")
    ax[2].set_ylabel("observed units per 2020 tract (log scale)")
    c = np.corrcoef(tr.pred, tr.obs)[0, 1]
    ax[2].set_title(f"Sealed test, 2025 (tract corr = {c:.2f}; color scale: log units)", loc="left", fontsize=10, color=INK)
    save(fig, "fig2_observed_vs_predicted_tracts")


def fig_calibration():
    cal = pd.read_csv(RUN / "test_calibration.csv")
    fig, ax = plt.subplots(figsize=(6, 5))
    for m in ["M0", "M1", "M2", "M3"]:
        c = cal[cal.model == m]
        ax.plot(c.mean_p, c.obs_rate.clip(lower=1e-6), marker="o", ms=5, lw=2, color=COL[m], label=m)
    lim = [1e-6, 0.2]
    ax.plot(lim, lim, color=INK2, lw=1, ls="--")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("mean predicted probability (decile)")
    ax.set_ylabel("observed event rate (decile)")
    ax.set_title("Event calibration, sealed 2025 test", loc="left", color=INK)
    ax.legend(frameon=False)
    save(fig, "fig3_calibration")


def fig_models():
    s = pd.read_csv(RUN / "test_scores.csv")
    s = s[s["sample"] == "all_eligible"].set_index("model")
    bs = pd.read_csv(RUN / "test_bootstrap.csv")
    order = ["M0", "M1", "M2", "M3", "M2_pipeline"]
    fig, ax = plt.subplots(1, 3, figsize=(14, 4.2))
    y = np.arange(len(order))
    for a, met, lab in [(ax[0], "logloss", "event log loss (lower is better)"),
                        (ax[1], "avg_precision", "average precision (prevalence 0.087%)"),
                        (ax[2], "top_decile_event_capture", "share of events in top decile")]:
        v = s.loc[order, met]
        a.barh(y, v, color=[COL[m] for m in order], height=0.6)
        for i, val in enumerate(v):
            a.text(val, i, f" {val:.4f}" if met != "top_decile_event_capture" else f" {val:.2f}", va="center", fontsize=8, color=INK)
        a.set_yticks(y, ["M0 rates", "M1 logit", "M2 boosting", "M3 = M2 + AI rules", "M2 + pipeline (separate)"])
        a.invert_yaxis()
        a.set_title(lab, loc="left", fontsize=10, color=INK)
    r = bs[(bs.pair == "M3-M2") & (bs.metric == "logloss")].iloc[0]
    fig.suptitle(f"Sealed 2025 test. M3 − M2 log loss = {r.mean_diff:+.6f} (95% CD-cluster bootstrap {r.lo95:+.6f} to {r.hi95:+.6f})",
                 x=0.01, ha="left", fontsize=10, color=INK2)
    save(fig, "fig4_model_comparison")


def fig_scenarios():
    a = pd.read_csv(OUTPUTS / "scenarios" / "annual_city.csv")
    sens = pd.read_csv(OUTPUTS / "scenarios" / "sensitivity.csv")
    fig, ax = plt.subplots(1, 3, figsize=(15, 4.3))
    for n in ["baseline", "upzone25", "cost10"]:
        d = a[a.scenario == n]
        ax[0].plot(d.year, d.permits_units, marker="o", lw=2, color=COL[n], label=n)
        ax[1].plot(d.year, d.completions, marker="o", lw=2, color=COL[n], label=n)
    ax[0].set_title("Permitted units per year (assumed responses)", loc="left", fontsize=10, color=INK)
    ax[1].set_title("Completed units per year (estimated lags)", loc="left", fontsize=10, color=INK)
    for x in ax[:2]:
        x.set_xlabel("simulation year (from 2026-07-01)")
        x.legend(frameon=False, fontsize=8)
    for i, n in enumerate(["upzone25", "cost10"]):
        d = sens[sens.scenario == n].rent_index_y5_pct_diff
        ax[2].scatter(np.full(len(d), i) + np.random.default_rng(0).uniform(-0.08, 0.08, len(d)), d, s=18, color=COL[n], edgecolor="white", linewidth=0.5)
        ax[2].plot([i - 0.2, i + 0.2], [d.median()] * 2, color=INK, lw=2)
    ax[2].axhline(0, color=INK2, lw=1)
    ax[2].set_xticks([0, 1], ["+25% FAR (supported)", "−10% construction cost"])
    ax[2].set_ylabel("year-5 rent index vs baseline (%)")
    ax[2].set_title("Sensitivity grid (18 cells each; bar = median)", loc="left", fontsize=10, color=INK)
    save(fig, "fig5_scenarios_sensitivity")


def fig_scenario_map():
    t = pd.read_parquet(OUTPUTS / "scenarios" / "tract_year5.parquet")
    t["d_rent"] = 100 * (t.upzone25_rent_index_y5 / t.baseline_rent_index_y5 - 1)
    t["d_comp"] = t.upzone25_completions5y - t.baseline_completions5y
    geo = tracts().merge(t, left_on="GEOID", right_on="geoid20", how="left")
    fig, ax = plt.subplots(1, 2, figsize=(12, 5.5))
    geo.plot(column="d_comp", ax=ax[0], cmap="Blues", vmin=0, vmax=geo.d_comp.quantile(0.98), linewidth=0, legend=True,
             legend_kwds={"shrink": 0.6, "label": "extra completed units, 5 yrs"}, missing_kwds={"color": "#efefef"})
    lim = max(abs(geo.d_rent.quantile(0.02)), abs(geo.d_rent.quantile(0.98)))
    geo.plot(column="d_rent", ax=ax[1], cmap="RdBu", vmin=-lim, vmax=lim, linewidth=0, legend=True,
             legend_kwds={"shrink": 0.6, "label": "year-5 rent index vs baseline (%)"}, missing_kwds={"color": "#efefef"})
    for a, ttl in zip(ax, ["+25% FAR scenario: extra completions", "+25% FAR scenario: rent change"]):
        a.set_axis_off()
        a.set_title(ttl + " (assumed responses)", loc="left", fontsize=10, color=INK)
    save(fig, "fig6_scenario_maps")


def main():
    for f in [fig_coverage, fig_obs_pred, fig_calibration, fig_models, fig_scenarios, fig_scenario_map]:
        f()
        print("ok", f.__name__)


if __name__ == "__main__":
    main()
