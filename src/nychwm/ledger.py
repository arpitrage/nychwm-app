"""Phase-2 results ledger: one row per saved phase-1/phase-2 result, with the metadata needed to read it correctly.

    python -m nychwm.ledger      # -> outputs/phase2/ledger/results_ledger.csv (+ module hashes)

Nothing is re-estimated here; every number is read from a saved artifact. Code versions: the repository has no git
history, so `code_version` is the SHA-256 (first 12) of the module file *as it is now*; the archived runs pre-date the
ledger, which is stated in `code_version_note`.
"""
from __future__ import annotations

import hashlib
import json

import pandas as pd

from .paths import OUTPUTS, ROOT

RUNS = OUTPUTS / "runs"
OUT = OUTPUTS / "phase2" / "ledger"
OUT.mkdir(parents=True, exist_ok=True)
BORO = {"1": "manhattan", "2": "bronx", "3": "brooklyn", "4": "queens", "5": "staten_island"}

# information sets per origin (contract v1.0, config/experiment.yaml)
INFO = {2020: "PLUTO 19v2; ACS 2014-18; ZR 2019-12-23", 2021: "PLUTO 20v8; ACS 2015-19; ZR 2020-12-21; HDB 20q2 (pipeline only)",
        2023: "PLUTO 22v3; ACS 2017-21; ZR 2021-11-29; HDB 22q2 (pipeline only)",
        2024: "PLUTO 23v3; ACS 2018-22; ZR 2021-11-29 regime A; no pipeline features",
        2025: "PLUTO 24v4; ACS 2019-23; ZR 2024-10-02; HDB 24q2 (pipeline only)"}
LABELS = "HDB 26q2.1 project file (inactive incl.); label = first NB permit (DatePermit) with Class A proposed units >= 1 in 12 months after origin"
QTY = "permit events; proposed Class A units of qualifying NB jobs (gross, not net of demolitions; not completions; tenure not distinguished)"


def h(mod: str) -> str:
    p = ROOT / "src" / "nychwm" / f"{mod}.py"
    return hashlib.sha256(p.read_bytes()).hexdigest()[:12] if p.exists() else "missing"


def _ratios(r: pd.Series) -> dict:
    out = {}
    if "units_obs" in r and pd.notna(r.get("units_obs")) and "units_pred" in r:
        out["ratio_city"] = r["units_pred"] / r["units_obs"]
    for b, nm in BORO.items():
        if f"ratio_boro{b}" in r and pd.notna(r.get(f"ratio_boro{b}")):
            out[f"ratio_{nm}"] = r[f"ratio_boro{b}"]
        elif f"obs_boro{b}" in r and pd.notna(r.get(f"obs_boro{b}")) and pd.notna(r.get(f"bias_boro{b}")):
            out[f"ratio_{nm}"] = (r[f"obs_boro{b}"] + r[f"bias_boro{b}"]) / r[f"obs_boro{b}"]
    return out


def rows_from(path, exp_id, meta, model_col, filt=None, extra=None):
    df = pd.read_csv(path)
    if filt is not None:
        df = df[filt(df)]
    recs = []
    for _, r in df.iterrows():
        rec = dict(experiment_id=exp_id, source_file=str(path.relative_to(ROOT)), model=str(r[model_col]), **meta)
        if extra:
            rec.update(extra(r))
        for k in ["n", "events", "units_obs", "units_pred", "logloss", "avg_precision", "top_decile_event_capture"]:
            if k in r:
                rec[k] = r[k]
        rec.update(_ratios(r))
        recs.append(rec)
    return recs


def build() -> pd.DataFrame:
    recs = []
    base = dict(outcome_vintage=LABELS, population="all eligible lots (lotarea>0, not in active pipeline at origin)",
                quantity_definition=QTY, calibration_target="none")
    recs += rows_from(RUNS / "benchmark_full/validation_scores.csv", "P1-VAL-2023",
                      dict(base, code_version=h("benchmark"), fitting_sample="origins 2020+2021", forecast_origin=2023,
                           information_cutoff=INFO[2023], size_model="each model's own (M2 size = S0)",
                           evaluation_status="validation (model selection); 2023 later reused adaptively by sizefix/assemblage -> later uses are E",
                           evidence_class="validation"), "model", extra=lambda r: dict(config=r.get("config")))
    recs += rows_from(RUNS / "benchmark_full/test_scores.csv", "P1-TEST-2025",
                      dict(base, code_version=h("benchmark"), fitting_sample="origins 2020+2021+2023", forecast_origin=2025,
                           information_cutoff=INFO[2025], size_model="each model's own (M2 size = S0)",
                           evaluation_status="sealed test, opened once 2026-12-07T13:50", evidence_class="A"), "model",
                      filt=lambda d: d["sample"] == "all_eligible")
    recs += rows_from(RUNS / "holdout_2024/scores.csv", "P1-HOLD-2024",
                      dict(base, code_version=h("holdout"), forecast_origin=2024, information_cutoff=INFO[2024],
                           size_model="each model's own (M2 size = S0)",
                           evaluation_status="holdout opened once (primary = fit 2020+2021, harmonized ACS coding)", evidence_class="A"),
                      "model", filt=lambda d: d["sample"] == "all_eligible",
                      extra=lambda r: dict(fitting_sample="origins 2020+2021" if r["fit"] == "primary" else "origins 2020+2021+2023",
                                           acs_coding=r["coding"],
                                           evidence_class="A" if (r["fit"] == "primary" and r["coding"] == "harmonized") else "A-sensitivity"))
    recs += rows_from(RUNS / "assemblage/validation_scores.csv", "P1-ASM-VAL-2023",
                      dict(base, code_version=h("assemblage"), fitting_sample="origins 2020+2021", forecast_origin=2023,
                           information_cutoff=INFO[2023] + "; owner names/apportionment from origin PLUTO",
                           evaluation_status="validation reused (2nd selection on 2023)", evidence_class="E"), "combo",
                      extra=lambda r: dict(size_model=r["combo"].split("+")[1]))
    recs += rows_from(RUNS / "assemblage/posthoc_scores.csv", "P1-ASM-POSTHOC",
                      dict(base, code_version=h("assemblage"), evaluation_status="post-hoc rescoring of opened windows",
                           evidence_class="E"), "combo",
                      extra=lambda r: dict(forecast_origin=2024 if "2024" in r["window"] else 2025,
                                           fitting_sample="origins 2020+2021" if "2024" in r["window"] else "origins 2020+2021+2023",
                                           information_cutoff=INFO[2024] if "2024" in r["window"] else INFO[2025],
                                           size_model=r["combo"].split("+")[1], window=r["window"]))
    recs += rows_from(RUNS / "recalibration/posthoc_scores.csv", "P1-RECAL-POSTHOC",
                      dict(base, code_version=h("recalib"), evaluation_status="post-hoc on opened windows; recipe fixed beforehand",
                           evidence_class="E", size_model="S4 (C3: S4 x borough multipliers)"), "variant",
                      extra=lambda r: dict(forecast_origin=int(r["target"]), fitting_sample=f"origins {r['fit']}",
                                           calibration_target=f"borough logit intercepts on origin {r['calibration_origin']}",
                                           information_cutoff=INFO[int(r['target'])]))
    sz = pd.read_csv(RUNS / "holdout_2024/size_scores.csv")
    for _, r in sz.iterrows():
        recs.append(dict(experiment_id="P1-HOLD-2024-SIZE", source_file="outputs/runs/holdout_2024/size_scores.csv",
                         model=r["candidate"], forecast_origin=2024, fitting_sample="origins 2020+2021" if r["fit"] == "primary" else "origins 2020+2021+2023",
                         acs_coding=r["coding"], quantity_definition="expected units = sum over lots p(M2) x size model; size scored on event lots",
                         evidence_class="A" if (r["fit"] == "primary" and r["coding"] == "harmonized") else "A-sensitivity",
                         units_obs=r["units_obs"], units_pred=r["exp_units_total"], ratio_city=r["exp_units_total"] / r["units_obs"],
                         evaluation_status="holdout opened once", code_version=h("holdout")))
    est = json.loads((RUNS / "rezoning/estimates.json").read_text())
    recs.append(dict(experiment_id="P1-REZ-2016-21", source_file="outputs/runs/rezoning/estimates.json", model="ratio-in-ratios, K=5 matched",
                     fitting_sample="MIH neighborhood actions 2016-2021, intensive margin; risk score fit on origins 2020+2021",
                     forecast_origin="event time -4..3", information_cutoff="stack origin Jan 1 of year c-1; PLUTO vintage before it",
                     outcome_vintage=LABELS, population="1,931 treated lots (88% in two plans) + matched controls",
                     quantity_definition="NB permit events per lot-year; units per lot (secondary)", calibration_target="maps to sim far_sigma",
                     evaluation_status="single outcome run 2026-12-08", evidence_class="A", code_version=h("rezoning"),
                     estimate=json.dumps({k: est[k] for k in list(est)[:6]}, default=str)[:400]))
    recs.append(dict(experiment_id="P1-SCN-BASELINE", source_file="outputs/scenarios/annual_city.csv", model="M2a+S4 operational",
                     fitting_sample="origins 2020, 2021, 2023, 2025 (2024 not added)", forecast_origin="2026-07-01 scenario start",
                     information_cutoff="PLUTO 26v3 (Oct 2026), HDB 26q2 pipeline, apportionments before 2026-07-01 -> mid-2026 state, NOT a January-2026 information set",
                     evaluation_status="production refit; not an evaluation", evidence_class="P", code_version=h("scenarios"),
                     quantity_definition="permitted units (gross proposed), completions (lag model), stock"))
    df = pd.DataFrame(recs)
    df["code_version_note"] = "module SHA at ledger build (no VCS); archived runs predate it"
    df.to_csv(OUT / "results_ledger.csv", index=False)
    return df


if __name__ == "__main__":
    d = build()
    cols = ["experiment_id", "model", "fitting_sample", "forecast_origin", "evidence_class", "units_obs", "units_pred", "ratio_city", "ratio_brooklyn"]
    print(d[[c for c in cols if c in d]].to_string(max_rows=200))
