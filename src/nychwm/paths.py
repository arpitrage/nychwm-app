"""Central paths. Raw data are immutable caches; processed data are Parquet; outputs keyed by run id.

NYCHWM_ROOT (optional) points the package at another tree with the same layout, e.g. a public model bundle
(outputs/phase2/bundle/<version>/), so the hosted app reads only bundled files.
"""
import os
from pathlib import Path

ROOT = Path(os.environ.get("NYCHWM_ROOT") or Path(__file__).resolve().parents[2])
CONFIG = ROOT / "config"
DATA = ROOT / "data"
RAW = DATA / "raw"
INTERIM = DATA / "interim"
PROCESSED = DATA / "processed"
OUTPUTS = ROOT / "outputs"
DOCS = ROOT / "docs"
MANIFEST_JSONL = DATA / "acquisition_log.jsonl"

if not os.environ.get("NYCHWM_ROOT"):
    for p in (RAW, INTERIM, PROCESSED, OUTPUTS):
        p.mkdir(parents=True, exist_ok=True)
