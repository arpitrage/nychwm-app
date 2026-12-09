"""2024 holdout: score frozen models on an origin no model has been scored on (docs/holdout_2024_protocol.md).

    python -m nychwm.panel --holdout      # build panel_h2024 (features dated before 2024-01-01; v1.0 labels)
    python -m nychwm.holdout features     # AI features for origin 2024 (regime A)
    python -m nychwm.holdout open         # ONE opening: fits (frozen configs) -> scores -> bootstrap -> decisions

No configuration is chosen here. Event-model configs come from benchmark_full/frozen_choices.json and the size model
from sizefix/size_choice.json, both frozen before this file was written.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time

import numpy as np
import pandas as pd

from . import metrics as M
from .benchmark import CFG, SEED, attach_ai, load, panel_hash
from .models import GBHurdle, M0Rates, M1Hurdle
from .paths import OUTPUTS, PROCESSED
from .sizefix import SizeModel, poisson_dev, size_scores
from .zoning import district_table, load_regime

OUT = OUTPUTS / "runs" / "holdout_2024"
ORIGIN, REGIME = 2024, "A"
FITS = {"primary": [2020, 2021], "secondary": [2020, 2021, 2023]}
CODINGS = ["harmonized", "as_built"]  # Amendment 1: ACS "1939 or earlier" is 0 in training years, 1938 from 2022 on
PAIRS = [("M1", "M0"), ("M2", "M1"), ("M2", "M0"), ("M3", "M2")]
REPS = CFG["uncertainty"]["reps"]


def ai_features():
    cols = ["origin", "zonedist1", "ai_far_base", "ai_far_max_asofright", "ai_far_affordable_max", "ai_supported", "ai_equiv_r_level"]
    t = district_table(load_regime(REGIME)).assign(origin=ORIGIN).rename(columns={"district_scope": "zonedist1"})[cols]
    for c in ["ai_far_base", "ai_far_max_asofright", "ai_far_affordable_max", "ai_equiv_r_level"]:
        t[c] = pd.to_numeric(t[c], errors="coerce")
    t.to_parquet(PROCESSED / "ai_features_h2024.parquet", index=False)
    print(f"ai_features_h2024: {len(t)} districts, supported={int(t.ai_supported.sum())}")
    return t


def load_holdout(coding: str) -> pd.DataFrame:
    p = pd.read_parquet(PROCESSED / "panel_h2024.parquet")
    p = p[p["eligible"]].reset_index(drop=True)
    if coding == "harmonized":
        p.loc[p["acs_med_year_built"] == 1938, "acs_med_year_built"] = 0.0
    return attach_ai(p, pd.read_parquet(PROCESSED / "ai_features_h2024.parquet"))


def size_bootstrap(ev: pd.DataFrame, u: dict[str, np.ndarray], p: np.ndarray, reps=REPS, seed=SEED) -> pd.DataFrame:
    """Paired cluster bootstrap (community districts) of S4 - S0 on the size metrics; event rows for deviance."""
    rng = np.random.default_rng(seed)
    cl = ev["cd"].fillna(-1).to_numpy()
    uniq, inv = np.unique(cl, return_inverse=True)
    rows_by = [np.flatnonzero(inv == k) for k in range(len(uniq))]
    y, e = ev["y_units"].to_numpy(float), ev["y"].to_numpy() == 1
    out = {m: [] for m in ("poisson_dev", "abs_log_city_ratio")}
    for _ in range(reps):
        idx = np.concatenate([rows_by[k] for k in rng.integers(0, len(uniq), len(uniq))])
        ie = idx[e[idx]]
        d = {}
        for k in ("S4", "S0"):
            d[k] = dict(poisson_dev=poisson_dev(y[ie], u[k][ie]),
                        abs_log_city_ratio=abs(np.log((p[idx] * u[k][idx]).sum() / y[idx].sum())))
        for m in out:
            out[m].append(d["S4"][m] - d["S0"][m])
    return pd.DataFrame([dict(pair="S4-S0", metric=m, mean_diff=np.mean(v), lo95=np.percentile(v, 2.5),
                              hi95=np.percentile(v, 97.5), reps=reps, clusters=len(uniq)) for m, v in out.items()])


def open_holdout(dry: bool = False):
    """dry=True runs the identical code path on the already-scored 2023 validation origin (20 reps, scratch output),
    to catch errors before the single real opening. It never reads panel_h2024."""
    out = OUTPUTS / "runs" / "holdout_2024_dryrun_on_2023" if dry else OUT
    out.mkdir(parents=True, exist_ok=True)
    reps = 20 if dry else REPS
    flag = out / "holdout_opened.json"
    if flag.exists() and not dry:
        raise SystemExit(f"2024 holdout already opened ({flag}); it is scored once.")
    fz = json.loads((OUTPUTS / "runs" / "benchmark_full" / "frozen_choices.json").read_text())
    szc = json.loads((OUTPUTS / "runs" / "sizefix" / "size_choice.json").read_text())
    assert szc["choice"] == "S4", szc
    full = load("full")
    if dry:
        v = full[full.origin == 2023].reset_index(drop=True)
        evs = {"harmonized": v, "as_built": v}
    else:
        evs = {c: load_holdout(c) for c in CODINGS}
    flag.write_text(json.dumps(dict(
        dry_run_on_2023=dry, opened_at=dt.datetime.now().isoformat(timespec="seconds"), protocol="docs/holdout_2024_protocol.md (incl. Amendment 1)",
        frozen_choices=fz["choices"], size_choice=szc, train_panel_hash=panel_hash(full),
        holdout_panel_hash=panel_hash(evs["harmonized"]), rows=len(evs["harmonized"])), indent=2))
    ch = fz["choices"]
    rows, srows, boots, cal = [], [], [], []
    for fit, origins in FITS.items():
        tr = full[full.origin.isin(origins)]
        t0 = time.time()
        models = {"M0": M0Rates().fit(tr), "M1": M1Hurdle("base", **ch["M1"]).fit(tr),
                  "M2": GBHurdle("base", ch["M2"], SEED, "M2").fit(tr), "M3": GBHurdle("base+ai", ch["M3"], SEED, "M3").fit(tr)}
        sizes = {k: SizeModel(k).fit(tr) for k in ("S0", "S4")}
        print(f"[{fit}] fitted on {origins} in {time.time() - t0:.0f}s", flush=True)
        for coding, ev in evs.items():
            preds = {k: m.predict(ev) for k, m in models.items()}
            u = {k: s.predict(ev) for k, s in sizes.items()}
            assert np.allclose(u["S0"], preds["M2"][1]), "S0 must reproduce the M2 size model"
            preds["M2+S4"] = (preds["M2"][0], u["S4"])
            sub = ev["ai_supported"].to_numpy() == 1
            obs = {f"obs_boro{b}": float(v) for b, v in ev.groupby(ev["boro"].astype(str), observed=True)["y_units"].sum().items()}
            for k, (p, uu) in preds.items():
                rows.append(dict(fit=fit, coding=coding, sample="all_eligible", model=k, **M.scores(ev, p, uu), **obs))
                rows.append(dict(fit=fit, coding=coding, sample="ai_supported_subset", model=k, **M.scores(ev[sub], p[sub], uu[sub])))
                if fit == "primary":
                    cal.append(M.calibration_table(ev["y"].to_numpy(), p).assign(fit=fit, coding=coding, model=k))
            for k in ("S0", "S4"):
                srows.append(dict(fit=fit, coding=coding, candidate=k, **size_scores(ev, preds["M2"][0], u[k])))
            r = [x for x in rows if x["fit"] == fit and x["coding"] == coding and x["sample"] == "all_eligible"]
            print(f"[{fit}/{coding}] " + "  ".join(f"{x['model']} ll={x['logloss']:.5f} td={x['top_decile_event_capture']:.3f}" for x in r), flush=True)
            if fit == "primary":
                t1 = time.time()
                bp = {k: preds[k] for k in ("M0", "M1", "M2", "M3")}
                boots.append(M.cluster_bootstrap(ev, bp, PAIRS, "cd", reps, SEED).assign(fit=fit, coding=coding, sample="all_eligible"))
                boots.append(M.cluster_bootstrap(ev[sub].reset_index(drop=True), {k: (p[sub], uu[sub]) for k, (p, uu) in bp.items()},
                                                 [("M3", "M2")], "cd", reps, SEED).assign(fit=fit, coding=coding, sample="ai_supported_subset"))
                boots.append(size_bootstrap(ev, u, preds["M2"][0], reps).assign(fit=fit, coding=coding, sample="events"))
                print(f"[{fit}/{coding}] bootstrap {time.time() - t1:.0f}s", flush=True)
                if coding == "harmonized":
                    keep = ["origin", "bbl", "boro", "cd", "geoid20", "zonedist1", "y", "y_units", "lotarea", "residfar", "ai_supported"]
                    pr = ev[keep].copy()
                    for k, (p, uu) in preds.items():
                        pr[f"p_{k}"], pr[f"eu_{k}"] = p, p * uu
                    pr["u_S0"], pr["u_S4"] = u["S0"], u["S4"]
                    pr.to_parquet(out / "predictions_primary.parquet", index=False)
    sc, ss, bs = pd.DataFrame(rows), pd.DataFrame(srows), pd.concat(boots, ignore_index=True)
    sc.to_csv(out / "scores.csv", index=False)
    ss.to_csv(out / "size_scores.csv", index=False)
    bs.to_csv(out / "bootstrap.csv", index=False)
    pd.concat(cal).to_csv(out / "calibration.csv", index=False)
    decide(sc, ss, bs, out)


def decide(sc, ss, bs, out_dir=OUT):
    """Apply the pre-registered rules to the primary fit with harmonized coding; record the as-built result alongside."""
    res = {}
    for coding in CODINGS:
        b = bs[(bs.fit == "primary") & (bs.coding == coding)]
        g = lambda pair, m, s="all_eligible": b[(b.pair == pair) & (b.metric == m) & (b["sample"] == s)].iloc[0]
        s2 = sc[(sc.fit == "primary") & (sc.coding == coding) & (sc["sample"] == "all_eligible")].set_index("model")
        sz = ss[(ss.fit == "primary") & (ss.coding == coding)].set_index("candidate")
        iv = lambda r: [round(float(r.mean_diff), 6), round(float(r.lo95), 6), round(float(r.hi95), 6)]
        dev, m20, m21, m32 = g("S4-S0", "poisson_dev", "events"), g("M2-M0", "logloss"), g("M2-M1", "logloss"), g("M3-M2", "logloss")
        e = s2.loc["M2+S4"]
        res[coding] = dict(
            size_fix=dict(rule="95% CI of S4-S0 Poisson deviance entirely < 0", diff_ci=iv(dev), confirmed=bool(dev.hi95 < 0),
                          poisson_dev=dict(S0=float(sz.loc["S0", "poisson_dev"]), S4=float(sz.loc["S4", "poisson_dev"]))),
            forecast_go=dict(rule="M2-M0 and M2-M1 log-loss CIs entirely < 0 and M2 top-decile capture >= 0.80",
                             m2_m0=iv(m20), m2_m1=iv(m21), top_decile=float(s2.loc["M2", "top_decile_event_capture"]),
                             confirmed=bool(m20.hi95 < 0 and m21.hi95 < 0 and s2.loc["M2", "top_decile_event_capture"] >= 0.80)),
            ai_rules=dict(rule="M3-M2 log-loss CI entirely < 0", m3_m2=iv(m32),
                          m3_m2_ai_subset=iv(g("M3-M2", "logloss", "ai_supported_subset")), adds_information=bool(m32.hi95 < 0)),
            unit_totals=dict(condition="citywide and borough bias of p_M2 x S4 within +/-15% (go/no-go)",
                             city_ratio=float(e["units_pred"] / e["units_obs"]),
                             boro_ratio={c[len("obs_boro"):]: float((e["bias_boro" + c[len("obs_boro"):]] + e[c]) / e[c])
                                         for c in s2.columns if c.startswith("obs_boro")},
                             met=None),
        )
    for r in res.values():
        u = r["unit_totals"]
        u["met"] = bool(all(abs(v - 1) <= 0.15 for v in [u["city_ratio"], *u["boro_ratio"].values()]))
    (out_dir / "decisions.json").write_text(json.dumps(dict(primary="harmonized", results=res), indent=2))
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    {"features": ai_features, "open": open_holdout, "dryrun": lambda: open_holdout(dry=True)}[sys.argv[1]]()
