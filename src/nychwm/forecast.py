"""Locked forecasts (registry R9, R10). Issued once; outputs are immutable, hashed and timestamped.

    python -m nychwm.forecast freeze R9_2026   # origin 2026-01-01 confirmation, January-2026 information set
    python -m nychwm.forecast freeze R10_2027  # origin 2027-01-01 forecast, data public at issuance (2026-12)
    python -m nychwm.forecast verify           # re-hash every frozen file

Rules
* Features use only the information set named in SPECS (PLUTO vintage, ACS release, Housing DB release for job history
  and the active pipeline). Nothing from the mid-2026 scenario state (current_state_2026) is used.
* Fitting rows are contract origins with mature labels (HDB 26q2.1 labels, as in contract v1.0). For R9 the pre-registered
  base fit is 2020+2021+2023 and the recalibration year is 2024 (docs/recalibration_protocol.md). The 26q2 labels for those
  windows include revisions published after 2026-01-01; this is recorded as a deviation (label revisions only).
* ACS median year built uses contract v1.1 coding (src/nychwm/contract11.py) in fitting and prediction.
* A forecast directory is never overwritten; a revised forecast gets a new id and keeps its predecessor.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import pickle
import platform
import sys

import numpy as np
import pandas as pd
import sklearn

from .assemblage import attach as attach_asm_all
from .assemblage import features_for
from .benchmark import load
from .contract11 import harmonize
from .models import GBHurdle, M0Rates
from .panel import (CFG, Linker, acs_features, assign_geoid20, dedupe_nb, history_features, load_jobs, lot_features,
                    qualifying_nb)
from .paths import OUTPUTS, PROCESSED, ROOT
from .recalib import apply as recal_apply
from .recalib import fit_calibration
from .sizefix import SizeModel

OUT = OUTPUTS / "phase2" / "forecasts"
SEED = 20261207
SPECS = {
    "R9_2026": dict(origin=2026, date="2026-01-01", pluto="25v3", acs_end_year=2023, hdb="25q2_full",
                    fit=[2020, 2021, 2023], recal_origin=2024, models=["M2", "M2a"], sizes=["S4", "S4a"],
                    info="PLUTO 25v3 (Last-Modified 2025-10-27); ACS 2019-23 (released 2024-12; the 2020-24 release date "
                         "relative to 2026-01-01 was not verified, so it is not used); Housing DB 25q2 (Last-Modified 2025-09-22) "
                         "for job history and active pipeline; apportionments dated before 2026-01-01",
                    labels="Housing DB 27q2 or later (first NB permit with Class A proposed >= 1 in 2026)"),
    "R10_2027": dict(origin=2027, date="2027-01-01", pluto="26v3", acs_end_year=2024, hdb="26q2_project",
                     fit=[2020, 2021, 2023, 2024, 2025], recal_origin=None, models=["M2", "M2a"], sizes=["S4"],
                     info="PLUTO 26v3 (Oct 2026 data); ACS 2020-24; Housing DB 26q2.1 (2026-11) for job history and active "
                          "pipeline; NB permits issued 2026-07..12 are NOT observed at issuance (they remain in the risk set)",
                     labels="Housing DB 28q2 or later (first NB permit with Class A proposed >= 1 in 2027)"),
}


def sha(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def origin_state(s: dict) -> pd.DataFrame:
    """Origin-dated lot state without labels; risk set as contract v1.0 (lotarea > 0, not in the active pipeline)."""
    origin = pd.Timestamp(s["date"])
    acs = pd.read_parquet(PROCESSED / "acs5_tracts.parquet")
    jobs = load_jobs(s["hdb"])
    jobs = jobs[jobs["datepermit"].isna() | (jobs["datepermit"] < origin)]
    nb, _ = dedupe_nb(qualifying_nb(jobs))
    lots = pd.read_parquet(PROCESSED / f"pluto_{s['pluto']}.parquet")
    lots = lots[lots["bbl"].notna()].reset_index(drop=True)
    ref22 = pd.read_parquet(PROCESSED / "pluto_22v3.parquet", columns=["bbl", "geoid20_pluto"])
    lots["geoid20"] = assign_geoid20(lots, ref22).values
    linker = Linker(lots, [])
    pipe = nb[(nb["datepermit"] < origin) & (nb["datepermit"] >= origin - pd.DateOffset(years=5)) & ~(nb["datecomplt"] < origin)]
    pipe = pipe.join(linker.link(pipe))
    f = lot_features(lots, s["origin"])
    f["geoid20"] = lots["geoid20"].values
    jl = jobs[jobs["datepermit"] < origin].copy()
    jl = jl.assign(geoid20=jl["bbl"].map(lots.set_index("bbl")["geoid20"]))
    f = f.join(history_features(f, jl, origin))
    f = f.join(acs_features(f, acs, s["acs_end_year"]))
    f["origin"] = s["origin"]
    f["pluto_version"] = s["pluto"]
    f["in_active_pipeline"] = f["bbl"].isin(set(pipe["link_bbl"].dropna()))
    f["eligible"] = (f["lotarea"].fillna(0) > CFG["risk_set"]["require_lotarea_gt"]) & ~f["in_active_pipeline"]
    f = f[f["eligible"]].reset_index(drop=True)
    f["acs_med_year_built"] = harmonize(f["acs_med_year_built"])
    asm = features_for(s["origin"], s["date"], s["pluto"])
    f = f.merge(asm, on=["origin", "bbl"], how="left")
    for c in ["landuse", "bldgclass1", "zonedist1", "zone_family", "ownertype", "lottype", "boro"]:
        f[c] = f[c].astype(str)
    return f, pipe


def training(origins) -> pd.DataFrame:
    full = load("full")
    parts = [full[full.origin.isin(origins)]]
    if 2024 in origins:
        h = pd.read_parquet(PROCESSED / "panel_h2024.parquet")
        parts.append(h[h["eligible"]][full.columns.intersection(h.columns)])
    tr = attach_asm_all(pd.concat(parts, ignore_index=True))
    tr["acs_med_year_built"] = harmonize(tr["acs_med_year_built"])
    for c in ["landuse", "bldgclass1", "zonedist1", "zone_family", "ownertype", "lottype", "boro"]:
        tr[c] = tr[c].astype(str)
    return tr


def interval_sim(state, p, u, hist_ratios: dict, reps=4000, seed=SEED):
    """Predictive intervals for city and borough units. Two sources, stated: (i) lot events Bernoulli(p) with size u fixed;
    (ii) a shared borough-year multiplicative shock, lognormal with sd = the dispersion of log(observed/predicted) across the
    scored years supplied in hist_ratios (cluster/macro risk). Project-size dispersion within events is not added, so
    intervals remain too narrow for very large projects."""
    rng = np.random.default_rng(seed)
    b = state["boro"].astype(str).to_numpy()
    out = {"city": []} | {k: [] for k in "12345"}
    sd = {k: float(np.std(np.log(v), ddof=1)) if len(v) > 1 else 0.3 for k, v in hist_ratios.items()}
    for _ in range(reps):
        ev = rng.random(len(p)) < p
        tot = 0.0
        for k in "12345":
            s = b == k
            x = (u[s & ev]).sum() / np.exp(rng.normal(0, sd.get(k, 0.3)))
            out[k].append(x)
            tot += x
        out["city"].append(tot)
    return {k: dict(p05=float(np.percentile(v, 5)), p50=float(np.percentile(v, 50)), p95=float(np.percentile(v, 95)),
                    shock_sd=sd.get(k)) for k, v in out.items()}


def freeze(fid: str):
    s = SPECS[fid]
    d = OUT / fid
    if (d / "manifest.json").exists():
        raise SystemExit(f"{fid} already frozen at {json.loads((d / 'manifest.json').read_text())['issued_at']} - never overwritten")
    d.mkdir(parents=True, exist_ok=True)
    fz = json.loads((OUTPUTS / "runs" / "benchmark_full" / "frozen_choices.json").read_text())["choices"]["M2"]
    state, pipe = origin_state(s)
    tr = training(s["fit"])
    models = {"M0": M0Rates().fit(tr)}
    for m in s["models"]:
        models[m] = GBHurdle("base+asm" if m == "M2a" else "base", fz, SEED, m).fit(tr)
    for z in s["sizes"]:
        models[z] = SizeModel("S4", SEED, "base+asm" if z == "S4a" else "base").fit(tr)
    pred = state[["bbl", "boro", "cd", "geoid20", "zonedist1", "lotarea"]].copy()
    pred["p_M0"], pred["u_M0"] = models["M0"].predict(state)
    for m in s["models"]:
        pred[f"p_{m}"] = models[m].predict(state)[0]
    for z in s["sizes"]:
        pred[f"u_{z}"] = models[z].predict(state)
    cal = None
    if s["recal_origin"]:
        h = pd.read_parquet(PROCESSED / "panel_h2024.parquet")
        h = attach_asm_all(h[h["eligible"]].reset_index(drop=True))
        h["acs_med_year_built"] = harmonize(h["acs_med_year_built"])
        for c in ["landuse", "bldgclass1", "zonedist1", "zone_family", "ownertype", "lottype", "boro"]:
            h[c] = h[c].astype(str)
        cal = fit_calibration(h, models["M2a"].predict(h)[0], models["S4"].predict(h))
        v = recal_apply(state, pred["p_M2a"].to_numpy(), pred["u_S4"].to_numpy(), cal)
        pred["p_M2a_C2"], pred["u_S4_C3"] = v["C2"][0], v["C3"][1]
    primary = ("p_M2a", "u_S4")
    pred["exp_units_primary"] = pred[primary[0]] * pred[primary[1]]
    # historical predicted/observed unit ratios of the adopted combination (ledger rows; evidence class noted in manifest)
    led = pd.read_csv(OUTPUTS / "phase2" / "ledger" / "results_ledger.csv")
    hr = led[(led.model == "M2a+S4") & led.experiment_id.isin(["P1-ASM-VAL-2023", "P1-ASM-POSTHOC"])]
    names = {"1": "manhattan", "2": "bronx", "3": "brooklyn", "4": "queens", "5": "staten_island"}
    hist = {k: (1.0 / hr[f"ratio_{n}"].dropna()).tolist() for k, n in names.items()}
    iv = interval_sim(state, pred[primary[0]].to_numpy(), pred[primary[1]].to_numpy(), hist)
    summary = dict(lots=len(pred), expected_events=float(pred[primary[0]].sum()), expected_units=float(pred.exp_units_primary.sum()),
                   by_boro={b: dict(events=float(g[primary[0]].sum()), units=float(g.exp_units_primary.sum()))
                            for b, g in pred.groupby(pred.boro.astype(str))},
                   intervals=iv, active_pipeline_jobs_excluded=int(len(pipe)), active_pipeline_units=float(pipe.classaprop.sum()))
    if cal:
        summary["recal_C2_expected_units"] = float((pred.p_M2a_C2 * pred.u_S4).sum())
        summary["recal_C3_expected_units"] = float((pred.p_M2a_C2 * pred.u_S4_C3).sum())
    pred.to_parquet(d / "predictions.parquet", index=False)
    with open(d / "models.pkl", "wb") as f:
        pickle.dump(models, f)
    (d / "summary.json").write_text(json.dumps(summary, indent=2))
    if cal:
        (d / "recalibration.json").write_text(json.dumps(cal, indent=2))
    files = sorted(p.name for p in d.iterdir() if p.name != "manifest.json")
    src_files = ["forecast.py", "models.py", "panel.py", "sizefix.py", "assemblage.py", "recalib.py", "contract11.py"]
    man = dict(id=fid, issued_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
               forecast_origin=s["date"], window=f"{s['date']} to {s['origin']}-12-31", information_set=s["info"],
               fit_origins=s["fit"], label_source_for_fit="HDB 26q2.1 (contract v1.0 labels; revisions after 2026-01-01 included for R9)",
               future_labels=s["labels"], primary=f"{primary[0][2:]} + {primary[1][2:]}", evidence_class="F",
               frozen_hyperparameters=fz, acs_coding="contract v1.1",
               scoring_protocol="docs/phase2/forecast_protocol.md",
               file_sha256={fn: sha(d / fn) for fn in files},
               code_sha256={fn: sha(ROOT / "src" / "nychwm" / fn) for fn in src_files},
               input_sha256={k: sha(PROCESSED / k) for k in [f"pluto_{s['pluto']}.parquet", f"hdb_{s['hdb']}.parquet",
                                                             "panel_full.parquet", "panel_h2024.parquet", "acs5_tracts.parquet"]},
               env=dict(python=platform.python_version(), sklearn=sklearn.__version__, numpy=np.__version__, pandas=pd.__version__))
    (d / "manifest.json").write_text(json.dumps(man, indent=2))
    for p in d.iterdir():
        os.chmod(p, 0o444)
    print(json.dumps(summary, indent=2)[:3000])
    print("frozen", fid, man["issued_at"])


def verify():
    ok = True
    for d in sorted(OUT.iterdir()):
        if not (d / "manifest.json").exists():
            continue
        man = json.loads((d / "manifest.json").read_text())
        for fn, h in man["file_sha256"].items():
            good = sha(d / fn) == h
            ok &= good
            print(d.name, fn, "ok" if good else "MISMATCH")
    return ok


if __name__ == "__main__":
    if sys.argv[1] == "freeze":
        freeze(sys.argv[2])
    else:
        sys.exit(0 if verify() else 1)
