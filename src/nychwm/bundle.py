"""Versioned public model bundle: everything the hosted app needs, and nothing it does not.

    python -m nychwm.bundle derive            # small display tables derived from large archived prediction files
    python -m nychwm.bundle build <version>   # -> outputs/phase2/bundle/<version>/ (refuses to overwrite)
    python -m nychwm.bundle check <dir>       # secrets / private-path scan + hash verification

The bundle mirrors the repository layout (config/, docs/, outputs/...) so the app runs with NYCHWM_ROOT=<bundle dir> and
reads only bundled files. Excluded: raw downloads, processed parcel panels, fitted model pickles, lot-level forecast
predictions, acquisition logs, anything matching a secret pattern. All bundled data derive from public sources whose
terms permit redistribution (listed in ATTRIBUTION.md inside the bundle).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import shutil
import sys

import numpy as np
import pandas as pd

from .paths import OUTPUTS, ROOT

B = OUTPUTS / "phase2" / "bundle"
DER = OUTPUTS / "phase2" / "derived"
INCLUDE = [  # (glob relative to ROOT)
    "config/*.yaml",
    "docs/*.md", "docs/phase2/*.md",
    "outputs/app/tracts.geojson", "outputs/app/tract_nb_history.parquet",
    "outputs/audits/*.csv", "outputs/audits/*.json",
    "outputs/runs/benchmark_full/*.csv", "outputs/runs/benchmark_full/*.json",
    "outputs/runs/holdout_2024/*.csv", "outputs/runs/holdout_2024/*.json",
    "outputs/runs/assemblage/*.csv", "outputs/runs/assemblage/*.json",
    "outputs/runs/recalibration/*.csv", "outputs/runs/recalibration/*.json",
    "outputs/runs/sizefix/*.csv", "outputs/runs/sizefix/*.json",
    "outputs/runs/rezoning/*.csv", "outputs/runs/rezoning/*.json",
    "outputs/scenarios/*.csv", "outputs/scenarios/*.json",
    "outputs/zoning/*.csv",
    "outputs/phase2/derived/*.csv",
    "outputs/phase2/ledger/*.csv", "outputs/phase2/ledger/*.json",
    "outputs/phase2/forecasts/*/manifest.json", "outputs/phase2/forecasts/*/summary.json", "outputs/phase2/forecasts/*/recalibration.json",
    "outputs/phase2/engine/supply_parcels.parquet", "outputs/phase2/engine/pipeline_inherited.parquet",
    "outputs/phase2/engine/pipeline_meta.json", "outputs/phase2/engine/*.csv", "outputs/phase2/engine/*.json",
    "outputs/phase2/engine/tract_outputs.parquet", "outputs/phase2/engine/tract_levels.parquet",
    "outputs/phase2/demand/**/*", "outputs/phase2/transport/**/*",
    "outputs/phase2/projects/*.csv", "outputs/phase2/projects/*.json",
    "outputs/phase2/pipeline/*.csv", "outputs/phase2/pipeline/*.json",
    "outputs/phase2/coy/*.csv", "outputs/phase2/coy/*.json",
    "outputs/phase2/rezoning_audit/*.csv", "outputs/phase2/rezoning_audit/*.json",
    "outputs/phase2/institutions/*.csv", "outputs/phase2/institutions/*.json",
    "outputs/phase2/benchmarks/*.csv", "outputs/phase2/benchmarks/*.json",
]
EXCLUDE = re.compile(r"(\.pkl$|\.part$|/raw/|gtfs_.*\.zip$|\.log$|predictions.*\.parquet$|/zr_text/)")
MAX_FILE = 80 * 2 ** 20
SECRET = re.compile(r"(sk-ant-[A-Za-z0-9_-]{10,}|ANTHROPIC_API_KEY\s*=\s*\S+|api[_-]?key\s*[:=]\s*['\"][A-Za-z0-9]{16,}|"
                    r"password\s*[:=]\s*\S+|BEGIN (RSA|OPENSSH) PRIVATE KEY|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})", re.I)
PRIVATE = re.compile(r"/Users/[^/\s\"']+|/private/tmp/|scratch-workspaces")

ATTRIBUTION = """# Data sources and terms (bundled derivatives only)
* NYC Department of City Planning — PLUTO, Housing Database, Zoning Resolution text: NYC Open Data / DCP BYTES of the BIG APPLE,
  public and free; DCP disclaimer applies (no warranty).
* U.S. Census Bureau — ACS 5-year tables (public domain, Census API terms) and LEHD LODES (public).
* MTA — GTFS static schedules, used under the MTA developer data terms (https://www.mta.info/developers); the bundle contains derived
  travel-time matrices and stop/segment summaries, not the original feeds.
* Model outputs and code: produced in this project. Results are research estimates; see docs/phase2 for limitations.
"""


def sha(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def derive():
    DER.mkdir(parents=True, exist_ok=True)
    run = OUTPUTS / "runs"
    pr = pd.read_parquet(run / "benchmark_full" / "test_predictions.parquet", columns=["geoid20", "y_units", "eu_M2", "eu_M0"])
    pr.groupby("geoid20").agg(observed=("y_units", "sum"), M2=("eu_M2", "sum"), M0=("eu_M0", "sum")).reset_index() \
        .to_csv(DER / "test_tract_units.csv", index=False)
    p4 = pd.read_parquet(run / "holdout_2024" / "predictions_primary.parquet", columns=["boro", "y_units", "eu_M2+S4"])
    bo = p4.assign(boro=p4.boro.astype(str)).groupby("boro", observed=True).agg(observed=("y_units", "sum"),
                                                                                 predicted=("eu_M2+S4", "sum")).reset_index()
    bo.to_csv(DER / "holdout_boro_units_primary.csv", index=False)
    print("derived:", sorted(p.name for p in DER.iterdir()))


def _slim_supply(src, dst):
    par = pd.read_parquet(src)
    keep = [c for c in ["bbl", "geoid20", "boro", "cd", "zonedist1", "p", "u", "exist_units", "supported", "nonres_supported",
                        "coy_supported", "cap_pre_sqft", "cap_post_unrestricted_sqft", "cap_post_uap_sqft", "uap_affordable_share",
                        "tod_eligible", "town_center_eligible", "adu_eligible",
                        "far_pre_effective", "far_post_unrestricted", "far_post_uap_or_mih"] if c in par]  # FAR: City of Yes channel
    par = par[keep]
    for c in par.columns:
        if par[c].dtype == "float64":
            par[c] = par[c].astype("float32") if c not in ("p",) else par[c]
    par.to_parquet(dst, index=False)


def scan(d) -> list[str]:
    probs = []
    for p in d.rglob("*"):
        if p.is_file() and p.suffix in {".csv", ".json", ".md", ".yaml", ".txt", ".geojson", ".py"}:
            t = p.read_text(errors="ignore")
            if SECRET.search(t):
                probs.append(f"secret-like pattern in {p.relative_to(d)}")
            m = PRIVATE.search(t)
            if m:
                probs.append(f"private path '{m.group(0)}' in {p.relative_to(d)}")
    return probs


def _scrub(p):
    """Replace machine-specific absolute paths in text files with a placeholder (paths are provenance noise, not data)."""
    if p.suffix in {".csv", ".json", ".md", ".yaml", ".txt"}:
        t = p.read_text(errors="ignore")
        t2 = re.sub(r"/Users/[^\s\"',]*?/nychwm/", "<repo>/", t)
        t2 = re.sub(r"(/Users/[^\s\"',]+|/private/tmp/[^\s\"',]+)", "<local path>", t2)
        if t2 != t:
            p.write_text(t2)


def build(version: str):
    dest = B / version
    if dest.exists():
        raise SystemExit(f"bundle {version} exists; bundles are immutable - choose a new version")
    files = set()
    for g in INCLUDE:
        for p in ROOT.glob(g):
            if p.is_file() and not EXCLUDE.search(str(p.relative_to(ROOT))) and p.stat().st_size <= MAX_FILE:
                files.add(p)
    dest.mkdir(parents=True)
    for p in sorted(files):
        rel = p.relative_to(ROOT)
        q = dest / rel
        q.parent.mkdir(parents=True, exist_ok=True)
        if rel.as_posix() == "outputs/phase2/engine/supply_parcels.parquet":
            _slim_supply(p, q)
        else:
            shutil.copy2(p, q)
        _scrub(q)
    (dest / "ATTRIBUTION.md").write_text(ATTRIBUTION)
    probs = scan(dest)
    if probs:
        shutil.rmtree(dest)
        raise SystemExit("bundle refused:\n" + "\n".join(probs))
    man = dict(bundle_version=version, created_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
               code_sha256={f.name: sha(f) for f in sorted((ROOT / "src" / "nychwm").glob("*.py"))},
               files={str(p.relative_to(dest)): dict(bytes=p.stat().st_size, sha256=sha(p)) for p in sorted(dest.rglob("*")) if p.is_file()},
               notes="Load with NYCHWM_ROOT=<this directory>. No downloads, fitting or LLM calls at runtime.")
    man["total_bytes"] = int(sum(v["bytes"] for v in man["files"].values()))
    (dest / "outputs" / "phase2").mkdir(parents=True, exist_ok=True)
    (dest / "outputs" / "phase2" / "bundle_manifest.json").write_text(json.dumps(man, indent=1))
    print(f"bundle {version}: {len(man['files'])} files, {man['total_bytes'] / 2**20:.1f} MiB -> {dest.relative_to(ROOT)}")


def check(d):
    from pathlib import Path
    d = Path(d)
    man = json.loads((d / "outputs" / "phase2" / "bundle_manifest.json").read_text())
    bad = [f for f, v in man["files"].items() if sha(d / f) != v["sha256"]]
    probs = scan(d)
    print(dict(files=len(man["files"]), hash_mismatches=bad, scan_problems=probs))
    return not bad and not probs


ENGINE_PROBE = """
import json, sys
import pandas as pd
from nychwm.demand import DemandModel
from nychwm.engine import Engine, EngineParams, standard_scenarios, summarize
dm = DemandModel.load(); P = EngineParams(); eng = Engine(dm, P); scs = standard_scenarios(dm, P)
out = {}
for n in sys.argv[1:]:
    s = summarize(eng.run(scs[n], n), dm)
    out[n] = dict(permitted_units=float(s.permitted_units.sum()), completions=float(s.completions.sum()),
                  stock_end=float(s.stock.iloc[-1]), cost_index_end=float(s.cost_index_wavg.iloc[-1]))
print("PROBE" + json.dumps(out))
"""


def verify_engine(d, scenarios=("baseline", "upzone25", "coy_uap"), rtol=1e-3) -> bool:
    """Run the engine with NYCHWM_ROOT=<bundle> in a fresh process and compare scenario totals with the results recorded
    in the bundle (outputs/phase2/engine/annual_city.csv, written by the full research tree). Catches silent fallbacks
    when an engine input is missing from the bundle."""
    import os
    import subprocess
    from pathlib import Path
    d = Path(d).resolve()
    env = dict(os.environ, NYCHWM_ROOT=str(d))
    r = subprocess.run([sys.executable, "-c", ENGINE_PROBE, *scenarios], env=env, capture_output=True, text=True)
    line = [x for x in r.stdout.splitlines() if x.startswith("PROBE")]
    if r.returncode or not line:
        print(dict(engine_equivalence=False, error=(r.stderr or r.stdout)[-800:]))
        return False
    got = json.loads(line[0][5:])
    rec = pd.read_csv(d / "outputs" / "phase2" / "engine" / "annual_city.csv")
    rows, ok = [], True
    for n in scenarios:
        s = rec[rec.scenario == n]
        exp = dict(permitted_units=s.permitted_units.sum(), completions=s.completions.sum(),
                   stock_end=s.stock.iloc[-1], cost_index_end=s.cost_index_wavg.iloc[-1])
        for k, v in exp.items():
            rel = abs(got[n][k] - v) / max(abs(v), 1e-9)
            ok &= rel <= rtol
            rows.append(dict(scenario=n, metric=k, recorded=round(float(v), 4), bundle=round(got[n][k], 4), rel_diff=float(rel)))
    print(pd.DataFrame(rows).to_string(index=False))
    print(dict(engine_equivalence=ok, rtol=rtol))
    return ok


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "derive":
        derive()
    elif cmd == "build":
        build(sys.argv[2])
    else:
        sys.exit(0 if check(sys.argv[2]) and verify_engine(sys.argv[2]) else 1)
