"""Temporal benchmark: validation model selection, single sealed-test opening, geographic transfer test.

    python -m nychwm.benchmark validate --tag full
    python -m nychwm.benchmark test --tag full            # refuses to run twice without --rerun-reason
    python -m nychwm.benchmark geo --tag full             # transfer test (after test)
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import time

import numpy as np
import pandas as pd
import yaml

from . import metrics as M
from .models import GBHurdle, M0Rates, M1Hurdle
from .paths import CONFIG, OUTPUTS, PROCESSED

CFG = yaml.safe_load((CONFIG / "experiment.yaml").read_text())
SEED = CFG["seed"]


def run_dir(tag):
    d = OUTPUTS / "runs" / f"benchmark_{tag}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load(tag) -> pd.DataFrame:
    p = pd.read_parquet(PROCESSED / f"panel_{tag}.parquet")
    p = p[p["eligible"]].reset_index(drop=True)
    ai = PROCESSED / "ai_features.parquet"
    if ai.exists():
        a = pd.read_parquet(ai)
        p = attach_ai(p, a)
    return p


def attach_ai(p: pd.DataFrame, a: pd.DataFrame) -> pd.DataFrame:
    """AI features are district/vintage-level rules applied to lots by the origin-dated zoning district."""
    key = ["origin", "zonedist1"]
    a = a.copy()
    a["zonedist1"] = a["zonedist1"].astype(str)
    q = p.assign(zonedist1_s=p["zonedist1"].astype(str)).merge(
        a.rename(columns={"zonedist1": "zonedist1_s"}), on=["origin", "zonedist1_s"], how="left").drop(columns="zonedist1_s")
    la = q["lotarea"].where(q["lotarea"] > 0)
    q["ai_far_gap_vs_pluto"] = q["ai_far_max_asofright"] - q["residfar"]
    q["ai_unused_sqft_max"] = (q["ai_far_max_asofright"] * la - q["bldgarea"].fillna(0)).clip(lower=0)
    q["ai_unsupported_special"] = (q["ai_supported"].fillna(0) == 1) & q["has_spdist"]
    q["ai_supported"] = q["ai_supported"].fillna(0)
    assert len(q) == len(p)
    return q


def panel_hash(df):
    return hashlib.sha256(pd.util.hash_pandas_object(df[["origin", "bbl", "y", "y_units"]], index=False).values.tobytes()).hexdigest()[:16]


def fit_predict(model, tr, ev):
    t0 = time.time()
    model.fit(tr)
    p, u = model.predict(ev)
    return p, u, round(time.time() - t0, 1)


# ----------------------------------------------------------------------------- validation
def validate(tag, only=None):
    d = run_dir(tag)
    if (d / "test_opened.json").exists():
        raise SystemExit("validation choices are frozen: the sealed test was already opened (test_opened.json). "
                         "Re-tuning now would leak test information; start a new contract version instead.")
    df = load(tag)
    vf = CFG["fits"]["validation_fit"]
    tr, ev = df[df.origin.isin(vf["train_origins"])], df[df.origin == vf["eval_origin"]]
    has_ai = "ai_far_base" in df.columns
    rows, choices = [], {}

    def rec(name, cfg, p, u, secs):
        s = M.scores(ev, p, u)
        rows.append(dict(model=name, config=json.dumps(cfg), seconds=secs, **s))
        print(f"{name:14s} {json.dumps(cfg)[:70]:70s} ll={s['logloss']:.5f} ap={s['avg_precision']:.4f} td={s['top_decile_event_capture']:.3f} trMAE={s['tract_unit_mae']:.2f} ({secs}s)", flush=True)
        return s

    if only:  # append-only mode (e.g. M3 after the AI features exist); earlier choices are kept unchanged
        old = json.loads((d / "frozen_choices.json").read_text())
        choices = old["choices"]
    if not only:
        p, u, s = fit_predict(M0Rates(), tr, ev)
        rec("M0", {}, p, u, s)
    best = None
    for C in ([] if only else CFG["tuning"]["m1_logit_C"]):
        p, u, s = fit_predict(M1Hurdle("base", C=C), tr, ev)
        sc = rec("M1", {"C": C}, p, u, s)
        if best is None or sc["logloss"] < best[0]:
            best = (sc["logloss"], {"C": C})
    if not only:
        choices["M1"] = best[1]
    specs = [("base", "M2"), ("base+pipeline", "M2_pipeline")] + ([("base+ai", "M3")] if has_ai else [])
    for fs, name in [x for x in specs if not only or x[1] in only]:
        best = None
        for i, g in enumerate(CFG["tuning"]["m2_grid"]):
            p, u, s = fit_predict(GBHurdle(fs, g, SEED, name), tr, ev)
            sc = rec(name, g, p, u, s)
            if best is None or sc["logloss"] < best[0]:
                best = (sc["logloss"], g)
        choices[name] = best[1]
    vs = d / "validation_scores.csv"
    new = pd.DataFrame(rows)
    if only and vs.exists():
        old_rows = pd.read_csv(vs)
        new = pd.concat([old_rows[~old_rows.model.isin(only)], new], ignore_index=True)
    new.to_csv(vs, index=False)
    frozen = dict(choices=choices, frozen_at=dt.datetime.now().isoformat(timespec="seconds"), panel_hash=panel_hash(df),
                  has_ai=has_ai, contract_version=CFG["contract_version"])
    (d / "frozen_choices.json").write_text(json.dumps(frozen, indent=2))
    print(json.dumps(frozen, indent=2))


# ----------------------------------------------------------------------------- sealed test
def build_models(ch):
    ms = {"M0": M0Rates(), "M1": M1Hurdle("base", **ch["M1"]), "M2": GBHurdle("base", ch["M2"], SEED, "M2"),
          "M2_pipeline": GBHurdle("base+pipeline", ch["M2_pipeline"], SEED, "M2_pipeline")}
    if "M3" in ch:
        ms["M3"] = GBHurdle("base+ai", ch["M3"], SEED, "M3")
    return ms


def test(tag, rerun_reason=None):
    d = run_dir(tag)
    fz = json.loads((d / "frozen_choices.json").read_text())
    opened = d / "test_opened.json"
    if opened.exists() and not rerun_reason:
        raise SystemExit(f"Sealed test already opened ({opened}). Re-running requires --rerun-reason, which is logged.")
    df = load(tag)
    tf = CFG["fits"]["test_fit"]
    tr, ev = df[df.origin.isin(tf["train_origins"])], df[df.origin == tf["eval_origin"]].reset_index(drop=True)
    log = json.loads(opened.read_text()) if opened.exists() else {"openings": []}
    log["openings"].append(dict(at=dt.datetime.now().isoformat(timespec="seconds"), reason=rerun_reason or "first opening",
                                frozen_choices=fz, panel_hash=panel_hash(df)))
    opened.write_text(json.dumps(log, indent=2))
    preds, rows, cal = {}, [], []
    for name, m in build_models(fz["choices"]).items():
        p, u, s = fit_predict(m, tr, ev)
        preds[name] = (p, u)
        sc = M.scores(ev, p, u)
        rows.append(dict(model=name, sample="all_eligible", seconds=s, **sc))
        c = M.calibration_table(ev["y"].to_numpy(), p)
        cal.append(c.assign(model=name))
        print(f"TEST {name:12s} ll={sc['logloss']:.5f} brier={sc['brier']:.6f} ap={sc['avg_precision']:.4f} "
              f"td_ev={sc['top_decile_event_capture']:.3f} td_un={sc['top_decile_unit_capture']:.3f} "
              f"trMAE={sc['tract_unit_mae']:.2f} bias={sc['city_bias_units']:.0f}", flush=True)
    # common-sample comparison on lots with AI rule coverage
    if "M3" in preds:
        sub = ev["ai_supported"].to_numpy() == 1
        for name, (p, u) in preds.items():
            rows.append(dict(model=name, sample="ai_supported_subset", seconds=None, **M.scores(ev[sub], p[sub], u[sub])))
    # zero-event reference
    z = np.full(len(ev), 1e-6)
    rows.append(dict(model="ZeroEvent", sample="all_eligible", seconds=0, **M.scores(ev, z, np.ones(len(ev)))))
    pd.DataFrame(rows).to_csv(d / "test_scores.csv", index=False)
    pd.concat(cal).to_csv(d / "test_calibration.csv", index=False)
    out = ev[["origin", "bbl", "boro", "cd", "geoid20", "zonedist1", "zone_family", "y", "y_units", "y_projects",
              "y_ambiguous", "latitude", "longitude", "lotarea", "residfar", "has_spdist", "vacant_no_bldg"]].copy()
    if "ai_supported" in ev:
        out["ai_supported"] = ev["ai_supported"].to_numpy()
    for name, (p, u) in preds.items():
        out[f"p_{name}"], out[f"eu_{name}"] = p, p * u
    out.to_parquet(d / "test_predictions.parquet", index=False)
    pairs = [("M1", "M0"), ("M2", "M1"), ("M2", "M0"), ("M2_pipeline", "M2")] + ([("M3", "M2")] if "M3" in preds else [])
    bs = M.cluster_bootstrap(ev, preds, pairs, "cd", CFG["uncertainty"]["reps"], SEED)
    bs.to_csv(d / "test_bootstrap.csv", index=False)
    if "M3" in preds:
        sub = ev["ai_supported"].to_numpy() == 1
        bs2 = M.cluster_bootstrap(ev[sub].reset_index(drop=True), {k: (p[sub], u[sub]) for k, (p, u) in preds.items()},
                                  [("M3", "M2")], "cd", CFG["uncertainty"]["reps"], SEED)
        bs2.to_csv(d / "test_bootstrap_ai_subset.csv", index=False)
    print(bs.to_string())


# ----------------------------------------------------------------------------- geographic transfer
def geo(tag):
    d = run_dir(tag)
    fz = json.loads((d / "frozen_choices.json").read_text())
    df = load(tag)
    rng = np.random.default_rng(SEED)
    cds = np.sort(df["cd"].dropna().unique())
    hold = set(rng.choice(cds, int(round(CFG["geo_holdout"]["share"] * len(cds))), replace=False))
    tf = CFG["fits"]["test_fit"]
    tr = df[df.origin.isin(tf["train_origins"]) & ~df.cd.isin(hold)]
    ev = df[(df.origin == tf["eval_origin"]) & df.cd.isin(hold)].reset_index(drop=True)
    pr = pd.read_parquet(d / "test_predictions.parquet")
    pr = ev[["bbl"]].merge(pr, on="bbl", how="left")
    rows = []
    for name, m in [("M1", M1Hurdle("base", **fz["choices"]["M1"])), ("M2", GBHurdle("base", fz["choices"]["M2"], SEED))]:
        p, u, s = fit_predict(m, tr, ev)
        rows.append(dict(model=name, fit="holdout_cds_excluded", **M.scores(ev, p, u)))
        rows.append(dict(model=name, fit="all_cds_in_training", **M.scores(ev, pr[f"p_{name}"].to_numpy(), (pr[f"eu_{name}"] / pr[f"p_{name}"]).to_numpy())))
    r = pd.DataFrame(rows)
    r["holdout_cds"] = ",".join(str(int(c)) for c in sorted(hold))
    r.to_csv(d / "geo_transfer_scores.csv", index=False)
    print(r[["model", "fit", "n", "events", "logloss", "avg_precision", "top_decile_event_capture", "tract_unit_mae"]].to_string())


def by_origin(tag):
    """Diagnostic one-step-ahead fits inside the history (2020->2021 violates the publication lag; diagnostic)."""
    d = run_dir(tag)
    fz = json.loads((d / "frozen_choices.json").read_text())
    df = load(tag)
    rows = []
    for trn, evo, note in [([2020], 2021, "diagnostic: 2020 labels published mid-2021, after this origin"),
                           ([2020, 2021], 2023, "validation fit"), ([2020, 2021, 2023], 2025, "test fit")]:
        tr, ev = df[df.origin.isin(trn)], df[df.origin == evo]
        for name, m in [("M0", M0Rates()), ("M2", GBHurdle("base", fz["choices"]["M2"], SEED))]:
            p, u, _ = fit_predict(m, tr, ev)
            rows.append(dict(train=str(trn), eval_origin=evo, model=name, note=note, **M.scores(ev, p, u)))
    r = pd.DataFrame(rows)
    r.to_csv(d / "by_origin_scores.csv", index=False)
    print(r[["train", "eval_origin", "model", "events", "prevalence", "logloss", "avg_precision", "top_decile_event_capture"]].to_string())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["validate", "test", "geo", "by_origin"])
    ap.add_argument("--tag", default="full")
    ap.add_argument("--rerun-reason")
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    {"validate": lambda: validate(a.tag, a.only), "test": lambda: test(a.tag, a.rerun_reason),
     "geo": lambda: geo(a.tag), "by_origin": lambda: by_origin(a.tag)}[a.stage]()
