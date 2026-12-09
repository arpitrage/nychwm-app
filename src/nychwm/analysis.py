"""Post-test error analysis (no model choices are made here).

* where do M2's errors concentrate: large projects, parcel changes (non-exact links), special districts,
  AI-unsupported districts, zone family, borough
* representative misses and false alarms
* labeled sensitivity: M3 with post-City-of-Yes extracted rules (document dated AFTER the test origin)
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from . import metrics as M
from .benchmark import CFG, SEED, attach_ai, load, run_dir
from .models import GBHurdle
from .paths import OUTPUTS, PROCESSED


def breakdown(tag="full"):
    d = run_dir(tag)
    pr = pd.read_parquet(d / "test_predictions.parquet")
    la = pd.read_csv(OUTPUTS / "audits" / f"outcome_linking_{tag}.csv", dtype={"link_bbl": str, "bbl": str})
    la = la[la.origin == 2025]
    meth = la.groupby("link_bbl")["link_method"].agg(lambda s: "exact_bbl" if (s == "exact_bbl").all() else "parcel_change_link")
    pr["link_method"] = pr["bbl"].map(meth).fillna("no_event")
    pr["size_band"] = pd.cut(pr.y_units, [-1, 0, 9, 49, 199, 1e9], labels=["none", "1-9", "10-49", "50-199", "200+"])
    eps = 1e-6
    for m in ["M0", "M1", "M2", "M3"]:
        p = pr[f"p_{m}"].clip(eps, 1 - eps)
        pr[f"ll_{m}"] = -(pr.y * np.log(p) + (1 - pr.y) * np.log(1 - p))
    rows = []
    groups = {"size_band": pr.size_band.astype(str), "link_method": pr.link_method, "special_district": pr.has_spdist,
              "ai_supported": pr.get("ai_supported", pd.Series(np.nan, index=pr.index)), "zone_family": pr.zone_family.astype(str),
              "boro": pr.boro.astype(str), "vacant_lot": pr.vacant_no_bldg}
    for gname, g in groups.items():
        for val, idx in pr.groupby(g, observed=True).groups.items():
            s = pr.loc[idx]
            ev = s[s.y == 1]
            rows.append(dict(dimension=gname, value=str(val), lots=len(s), events=int(s.y.sum()), units=float(s.y_units.sum()),
                             share_of_total_logloss_M2=float(s.ll_M2.sum() / pr.ll_M2.sum()),
                             mean_logloss_M2=float(s.ll_M2.mean()), mean_logloss_M3=float(s.ll_M3.mean()),
                             events_in_M2_top_decile=float((ev.p_M2 >= pr.p_M2.quantile(0.9)).mean()) if len(ev) else np.nan,
                             units_pred_M2=float(s.eu_M2.sum()), units_bias_M2=float(s.eu_M2.sum() - s.y_units.sum())))
    b = pd.DataFrame(rows)
    b.to_csv(d / "error_breakdown.csv", index=False)
    thr = pr.p_M2.quantile(0.9)
    miss = pr[pr.y == 1].sort_values("y_units", ascending=False).head(15)
    fa = pr[pr.y == 0].sort_values("p_M2", ascending=False).head(15)
    cols = ["bbl", "boro", "zonedist1", "lotarea", "residfar", "has_spdist", "vacant_no_bldg", "y_units", "y_projects", "link_method",
            "p_M0", "p_M2", "p_M3", "eu_M2"]
    rep = pd.concat([miss[cols].assign(kind="largest realized projects"), fa[cols].assign(kind="highest-probability non-events")])
    rep["in_M2_top_decile"] = rep.p_M2 >= thr
    rep.to_csv(d / "representative_errors.csv", index=False)
    print(b.to_string())
    print(rep.to_string())


def postcoy_sensitivity(tag="full"):
    d = run_dir(tag)
    fz = json.loads((d / "frozen_choices.json").read_text())
    df = load(tag)
    tf = CFG["fits"]["test_fit"]
    tr = df[df.origin.isin(tf["train_origins"])]
    ev = df[df.origin == tf["eval_origin"]].reset_index(drop=True)
    m = GBHurdle("base+ai", fz["choices"]["M3"], SEED, "M3").fit(tr)
    rows = []
    p, u = m.predict(ev)
    rows.append(dict(variant="M3 with 2024-10-02 rules (main, dated before origin)", **M.scores(ev, p, u)))
    alt = pd.read_parquet(PROCESSED / "ai_features_2025_postcoy_sensitivity.parquet")
    aicols = [c for c in ev.columns if c.startswith("ai_")]
    ev2 = attach_ai(ev.drop(columns=aicols), alt)
    p2, u2 = m.predict(ev2)
    rows.append(dict(variant="M3 with 2025-03-21 post-City-of-Yes rules (dated AFTER origin; sensitivity only)", **M.scores(ev2, p2, u2)))
    r = pd.DataFrame(rows)
    r.to_csv(d / "m3_postcoy_sensitivity.csv", index=False)
    print(r[["variant", "logloss", "avg_precision", "top_decile_event_capture", "tract_unit_mae"]].to_string())


if __name__ == "__main__":
    breakdown()
    postcoy_sensitivity()
