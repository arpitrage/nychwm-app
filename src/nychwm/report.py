"""Reporting: data manifest, app artifacts (tile-free tract geometry, tract history), run status."""
from __future__ import annotations

import json
import platform
from importlib import metadata

import geopandas as gpd
import pandas as pd
import yaml

from .paths import CONFIG, DATA, OUTPUTS, PROCESSED, RAW, ROOT

APP = OUTPUTS / "app"
APP.mkdir(parents=True, exist_ok=True)

COVERAGE = {
    "pluto_19v2": ("tax lots as of Nov 2019 data", "2019-11 (readme 'November 2019')"),
    "pluto_20v8": ("tax lots as of Dec 2020 data", "2020-12 (readme 'December 2020')"),
    "pluto_22v3": ("tax lots, data ~Oct/Nov 2022", "2022-11-21 (HTTP Last-Modified)"),
    "pluto_24v4": ("tax lots, data Nov 2024", "2024-12-23 (HTTP Last-Modified; readme 'November 2024')"),
    "pluto_26v3": ("tax lots, data Oct 2026", "2026 (current release)"),
    "hdb_26q2_project": ("DOB jobs filed/completed 2010-01-01..2026-06-30 (+ some earlier)", "2026-09-30"),
    "hdb_26q2_full": ("same + official aggregate tables", "2026-11-04 (HTTP Last-Modified)"),
    "hdb_20q2_full": ("DOB jobs through 2020-06-30", "2020-12-13 (HTTP Last-Modified)"),
    "hdb_20q4_full": ("DOB jobs through 2020-12-31", "2021-04-01 (HTTP Last-Modified)"),
    "hdb_22q2_full": ("DOB jobs through 2022-06-30", "2022-12-01 (HTTP Last-Modified)"),
    "hdb_24q2_full": ("DOB jobs through 2024-06-30", "2024-12-24 (HTTP Last-Modified)"),
}


def manifest():
    reg = {s["id"]: s for s in yaml.safe_load((CONFIG / "sources.yaml").read_text())["sources"]}
    terms = yaml.safe_load((CONFIG / "sources.yaml").read_text())["terms"]
    log = [json.loads(l) for l in (DATA / "acquisition_log.jsonl").read_text().splitlines()]
    rows = []
    seen = set()
    for r in log:
        sid = r["source_id"]
        key = (sid, r.get("url"))
        if key in seen and r.get("access_result") == "ok":
            continue
        seen.add(key)
        s = reg.get(sid, {})
        acs = sid.startswith("acs5")
        cov, pub = COVERAGE.get(sid, ("", ""))
        rows.append(dict(
            source_id=sid, url=r.get("url"), retrieved_at=r.get("retrieved_at"), access_result=r.get("access_result"),
            http_status=r.get("http_status"), error=r.get("error", ""),
            release=s.get("release", "ACS 5-year summary file" if acs else ""),
            observation_coverage=cov or ("ACS 5-year period estimates; see census.py RELEASES" if acs else s.get("role", "")),
            publication_date=pub or s.get("publication_evidence", "") or r.get("last_modified", ""),
            geographic_coverage=s.get("geography", "NYC census tracts (5 counties)" if acs else ""),
            sha256=r.get("sha256"), bytes=r.get("bytes"), local_path=r.get("local_path", ""),
            schema="see data_dictionary.md", terms=terms.get(s.get("terms", "census" if acs else ""), ""),
            intended_use=s.get("intended_use", "feature/calibration" if acs else "")))
    m = pd.DataFrame(rows)
    m.to_csv(ROOT / "data_manifest.csv", index=False)
    print("manifest rows", len(m), m.access_result.value_counts().to_dict())


def app_artifacts():
    t = gpd.read_file(next((RAW / "tiger_cb_2024_tract").glob("*.zip")))
    t = t[t.COUNTYFP.isin(["061", "005", "047", "081", "085"])][["GEOID", "geometry"]].to_crs(4326)
    t["geometry"] = t.geometry.simplify(0.0002)
    t.to_file(APP / "tracts.geojson", driver="GeoJSON")
    h = pd.read_parquet(PROCESSED / "hdb_26q2_project.parquet")
    h["geoid20"] = "36" + h["bct2020"].astype(str).str[0].map({"1": "061", "2": "005", "3": "047", "4": "081", "5": "085"}) + h["bct2020"].astype(str).str[1:7]
    nb = h[(h.job_type == "New Building") & (h.classaprop >= 1) & h.datepermit.between("2015-01-01", "2026-06-30")]
    hist = nb.groupby(["geoid20", nb.datepermit.dt.year.rename("year")]).agg(nb_permits=("job_number", "size"), nb_units=("classaprop", "sum")).reset_index()
    hist.to_parquet(APP / "tract_nb_history.parquet", index=False)
    tr = pd.read_parquet(PROCESSED / "sim_tracts.parquet")
    tr.to_parquet(APP / "tract_state_2026.parquet", index=False)


def run_status():
    exists = lambda p: (ROOT / p).exists()
    st = {
        "generated_by": "python -m nychwm.report",
        "python": platform.python_version(),
        "packages": {p: metadata.version(p) for p in ["pandas", "duckdb", "scikit-learn", "geopandas", "streamlit", "plotly", "pymupdf"]},
        "components": {
            "acquisition": {"status": "completed", "evidence": "data_manifest.csv; data/acquisition_log.jsonl"},
            "census_api": {"status": "blocked", "evidence": "api.census.gov redirects keyless requests to missing_key.html",
                           "missing_input": "Census API key", "workaround": "official ACS summary files (completed)"},
            "zr_archive_2022_to_may_2024": {"status": "restricted", "evidence": "archive listing pager returns the same 10 rows for any page; only 2019-09..2021-11 and 2024-06..2026-09 reachable",
                                           "missing_input": "dated ZR snapshots Dec 2021 - May 2024"},
            "parcel_panel": {"status": "completed", "evidence": "data/processed/panel_full.parquet; outputs/audits/*"},
            "label_vintages": {"status": "restricted", "evidence": "labels from 26q2.1 (reconstructed historical benchmark); revision audit outputs/audits/label_revision.csv"},
            "benchmark_validation": {"status": "completed", "evidence": "outputs/runs/benchmark_full/validation_scores.csv"},
            "sealed_test": {"status": "completed", "evidence": "outputs/runs/benchmark_full/test_opened.json, test_scores.csv"},
            "geo_transfer": {"status": "completed" if exists("outputs/runs/benchmark_full/geo_transfer_scores.csv") else "not attempted",
                             "evidence": "outputs/runs/benchmark_full/geo_transfer_scores.csv"},
            "ai_extraction_in_session": {"status": "completed", "evidence": "outputs/zoning/extractions/*.jsonl (in-session Claude Code subagent)"},
            "ai_extraction_api_runner": {"status": "not attempted (implemented, not executed)", "evidence": "src/nychwm/api_extract.py",
                                         "missing_input": "authorized ANTHROPIC_API_KEY and budget"},
            "expert_rule_review": {"status": "not attempted", "missing_input": "human zoning expert; queue at outputs/zoning/review_queue.csv"},
            "m3_comparison": {"status": "completed", "evidence": "test_scores.csv (M3 rows), test_bootstrap*.csv"},
            "scenarios": {"status": "completed", "evidence": "outputs/scenarios/checks.json, annual_city.csv, sensitivity.csv"},
            "historical_policy_replay": {"status": "not attempted", "reason": "optional; core first"},
            "app": {"status": "completed", "evidence": "app/app.py (loads outputs/ only); four views rendered without errors in a local browser check"},
            "tests": {"status": "completed", "evidence": "tests/test_core.py (pytest)"},
            "figures": {"status": "completed", "evidence": "outputs/figures/fig1..fig6 (.png, .svg)"},
            "docs": {"status": "completed", "evidence": "README.md; docs/findings_memo.md, go_no_go.md, availability_report.md, data_dictionary.md, related_work.md, decision_log.md, experiment_contract.md"},
            "m3_postcoy_sensitivity": {"status": "completed", "evidence": "outputs/runs/benchmark_full/m3_postcoy_sensitivity.csv (document dated after origin; sensitivity only)"},
            "rolling_origin_diagnostic": {"status": "completed", "evidence": "outputs/runs/benchmark_full/by_origin_scores.csv"},
            "size_fix": {"status": "completed" if exists("outputs/runs/sizefix/size_choice.json") else "not attempted",
                         "evidence": "docs/size_fix_protocol.md; outputs/runs/sizefix/size_choice.json, validation_size_scores.csv"},
            "assemblage": {"status": "completed" if exists("outputs/runs/assemblage/asm_choice.json") else "not attempted",
                           "evidence": "docs/assemblage_protocol.md; outputs/runs/assemblage/asm_choice.json, validation_*.csv, posthoc_*.csv"},
            "recalibration": {"status": "completed (post-hoc only)" if exists("outputs/runs/recalibration/posthoc_scores.csv") else "not attempted",
                              "evidence": "docs/recalibration_protocol.md; outputs/runs/recalibration/posthoc_scores.csv, posthoc_bootstrap.csv, calibration_params.json"},
            "rezoning_event_study": {"status": "completed" if exists("outputs/runs/rezoning/estimates.json") else "not attempted",
                                     "evidence": "docs/rezoning_event_study_protocol.md; outputs/runs/rezoning/estimates.json, estimates.csv, matching_audit_K5.csv"},
            "holdout_2024": {"status": "completed" if exists("outputs/runs/holdout_2024/decisions.json") else "not attempted",
                             "evidence": "docs/holdout_2024_protocol.md; outputs/runs/holdout_2024/holdout_opened.json, decisions.json, scores.csv, bootstrap.csv"},
        },
    }
    (ROOT / "run_status.json").write_text(json.dumps(st, indent=2))


def main():
    manifest()
    app_artifacts()
    run_status()


if __name__ == "__main__":
    main()
