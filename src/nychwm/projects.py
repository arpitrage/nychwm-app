"""WS1 projects: economic-project identity and lineage, DOB permit-level evidence, tax-program registrations, the Brooklyn
2024 large-project audit, the missing-unit waterfall, and quantity evaluation (registry R1/R2).

    python -m nychwm.projects lineage      # project ids + many-to-many lineage table
    python -m nychwm.projects evidence     # DOB permit queries (foundation vs NB), 421-a LOI, 485-x, HPD production links
    python -m nychwm.projects audit        # 14 Brooklyn projects + comparison sample + ex-ante nondevelopers + waterfall
    python -m nychwm.projects bridge       # exact bridge of phase-1 unit ratios
    python -m nychwm.projects evaluate     # R1/R2 quantity evaluation (opened windows -> class E)
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
import time

import numpy as np
import pandas as pd
import requests

from .paths import MANIFEST_JSONL, OUTPUTS, PROCESSED, RAW

OUT = OUTPUTS / "phase2" / "projects"
OUT.mkdir(parents=True, exist_ok=True)
QDIR = RAW / "socrata_queries"
QDIR.mkdir(parents=True, exist_ok=True)
UA = "nychwm-research-mvp/0.1 (academic research; python-requests)"
BENCH_WS1 = OUTPUTS / "phase2" / "benchmarks"
BENCH_WS1.mkdir(parents=True, exist_ok=True)


# ----------------------------------------------------------------------------- project identity
class _UF:
    def __init__(self, items):
        self.p = {i: i for i in items}

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def build_projects(u: pd.DataFrame, same_bbl_days: int = 365) -> pd.DataFrame:
    """Group unit-adding jobs into economic projects (development sites with phases/buildings).

    Rules (each edge is kept as lineage evidence with a confidence):
      * same HPD project id                                   -> same project (high; HPD's own project identity)
      * NB jobs on the same BBL filed within `same_bbl_days`   -> same development site, separate buildings (medium)
    Duplicate filings of the SAME building were already dropped by the phase-1 dedupe (they never enter `u`).
    Common ownership, adjacency and lot mergers are recorded elsewhere as assemblage EVIDENCE only and never merge
    projects (they are not proof of shared development rights)."""
    jobs = u["job_number"].astype(str).tolist()
    uf = _UF(jobs)
    edges = []
    hp = u[u.get("hpd_id", pd.Series(index=u.index, dtype=object)).notna()] if "hpd_id" in u else u.iloc[0:0]
    for pid, g in hp.groupby(hp["hpd_id"].astype(str).str.split("/").str[0]):
        js = g.job_number.astype(str).tolist()
        for j in js[1:]:
            uf.union(js[0], j)
            edges.append((js[0], j, "same_hpd_project", "high"))
    nb = u[u.jt == "NB"].sort_values("datefiled")
    for bbl, g in nb[nb.bbl.notna()].groupby("bbl"):
        if len(g) < 2:
            continue
        d = g.datefiled.to_numpy()
        js = g.job_number.astype(str).to_numpy()
        for i in range(1, len(g)):
            if (d[i] - d[i - 1]) / np.timedelta64(1, "D") <= same_bbl_days:
                uf.union(js[i - 1], js[i])
                edges.append((js[i - 1], js[i], "same_bbl_filed_within_365d", "medium"))
    pid = pd.Series({j: uf.find(j) for j in jobs})
    out = pd.DataFrame({"job_number": jobs})
    out["project_id"] = "P" + out.job_number.map(pid)
    n = out.groupby("project_id").job_number.transform("size")
    conf = {}
    for a, b, kind, c in edges:
        conf[a] = conf.get(a, c) if conf.get(a) == "high" else c
        conf[b] = conf.get(b, c) if conf.get(b) == "high" else c
    out["link_confidence"] = np.where(n == 1, "single_job", out.job_number.map(conf).fillna("medium"))
    pd.DataFrame(edges, columns=["job_a", "job_b", "evidence", "confidence"]).to_csv(OUT / "project_edges.csv", index=False)
    return out


# ----------------------------------------------------------------------------- Socrata queries (cached + logged)
def soql(dataset: str, params: dict, tag: str) -> pd.DataFrame:
    """Cached SoQL query against NYC Open Data; every live request is logged to the acquisition log with its hash."""
    key = hashlib.sha1(json.dumps([dataset, params], sort_keys=True).encode()).hexdigest()[:16]
    dest = QDIR / f"{dataset}_{tag}_{key}.csv"
    if dest.exists():
        return pd.read_csv(dest, dtype=str)
    url = f"https://data.cityofnewyork.us/resource/{dataset}.csv"
    for attempt in range(3):
        try:
            r = requests.get(url, params=params, timeout=120, headers={"User-Agent": UA})
            r.raise_for_status()
            break
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
            time.sleep(3 * (attempt + 1))
    else:
        with open(MANIFEST_JSONL, "a") as f:
            f.write(json.dumps(dict(source_id=f"socrata_{dataset}_{tag}", url=url, params=params, access_result="failed", error=err,
                                    retrieved_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))) + "\n")
        raise RuntimeError(err)
    dest.write_bytes(r.content)
    with open(MANIFEST_JSONL, "a") as f:
        f.write(json.dumps(dict(source_id=f"socrata_{dataset}_{tag}", url=url, params=params, access_result="ok",
                                http_status=r.status_code, bytes=len(r.content), sha256=hashlib.sha256(r.content).hexdigest(),
                                local_path=str(dest.relative_to(RAW.parent.parent)),
                                retrieved_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))) + "\n")
    return pd.read_csv(dest, dtype=str)




# ----------------------------------------------------------------------------- evidence: DOB permits, tax programs, HPD
PLACEHOLDER_BINS = {"1000000", "2000000", "3000000", "4000000", "5000000"}
FOUNDATION_TYPES = ("Foundation", "Earth Work", "Support of Excavation")


def _nb_universe():
    from .pipeline import universe
    u = universe("26q2")
    nb = u[u.jt == "NB"].copy()
    nb["era"] = np.where(nb.job_number.astype(str).str.match(r"^[A-Z]"), "DOB NOW", "BIS")
    nb["bin"] = nb["bin"].astype(str).str.replace(r"\.0$", "", regex=True)
    return u, nb


def dob_now_foundations(nb: pd.DataFrame, since: str = "2019-01-01", batch: int = 150) -> pd.DataFrame:
    """Foundation / earthwork / SOE permits in DOB NOW on the BINs of DOB NOW NB jobs permitted since `since`."""
    sel = nb[(nb.era == "DOB NOW") & (nb.datepermit >= since) & ~nb["bin"].isin(PLACEHOLDER_BINS)]
    bins = sorted(set(sel["bin"]))
    frames = []
    wt = ",".join(f"'{w}'" for w in FOUNDATION_TYPES)
    for i in range(0, len(bins), batch):
        b = ",".join(f"'{x}'" for x in bins[i:i + batch])
        frames.append(soql("rbx6-tga4", {"$select": "job_filing_number,work_type,filing_reason,issued_date,approved_date,bin,bbl,work_permit",
                                         "$where": f"bin in ({b}) AND work_type in ({wt})", "$limit": "50000"}, f"fo_b{i // batch:03d}"))
    f = pd.concat(frames, ignore_index=True)
    f["issued_date"] = pd.to_datetime(f["issued_date"], errors="coerce")
    f["job"] = f["job_filing_number"].str.split("-").str[0]
    return f


def bis_permit_sample(nb: pd.DataFrame, n: int = 200, seed: int = 20261208) -> pd.DataFrame:
    s = nb[(nb.era == "BIS") & nb.datepermit.between("2014-01-01", "2021-12-31") & (nb.units_gross >= 10)]
    s = s.sample(min(n, len(s)), random_state=seed)
    jobs = ",".join(f"'{j}'" for j in s.job_number.astype(str))
    p = soql("ipu4-2q9a", {"$select": "job__,job_type,permit_type,permit_subtype,filing_status,issuance_date,work_type,bin__",
                           "$where": f"job__ in ({jobs})", "$limit": "50000"}, "bis_sample")
    p["issuance_date"] = pd.to_datetime(p["issuance_date"], errors="coerce")
    return s, p


def _read_registrations():
    loi = pd.read_csv(RAW / "tax421a_ext_loi" / "rows.csv", dtype=str)
    loi.columns = [c.strip().lower().replace(" ", "_").replace("(", "").replace(")", "") for c in loi.columns]
    x = pd.read_csv(RAW / "tax485x_reg" / "rows.csv", dtype=str)
    x.columns = [c.strip().lower().replace(" ", "_").replace("(", "").replace(")", "") for c in x.columns]
    for d in (loi, x):
        for c in [c for c in d.columns if "date" in c or c.startswith("reported_anticipated")]:
            d[c] = pd.to_datetime(d[c], errors="coerce", format="mixed")
    return loi, x


def evidence():
    u, nb = _nb_universe()
    # --- 1. DOB NOW: separate foundation jobs before the NB job's first permit
    f = dob_now_foundations(nb)
    nbn = nb[(nb.era == "DOB NOW") & (nb.datepermit >= "2019-01-01")].copy()
    own = f.merge(nbn[["job_number", "bin"]], left_on=["job", "bin"], right_on=["job_number", "bin"])
    own_first = own.groupby("job_number").issued_date.min()
    other = f.merge(nbn[["job_number", "bin"]], on="bin")
    other = other[other.job != other.job_number]
    # a foundation job counts only if it is not itself another NB job of the universe
    other = other[~other.job.isin(set(nb.job_number))]
    oth_first = other.sort_values("issued_date").groupby("job_number").agg(fo_other_job=("job", "first"), fo_other_date=("issued_date", "first"))
    nbn["fo_same_job_date"] = nbn.job_number.map(own_first)
    nbn = nbn.join(oth_first, on="job_number")
    nbn["commencement_proxy"] = pd.concat([nbn.datepermit, nbn.fo_other_date.where(nbn.fo_other_date <= nbn.datepermit)], axis=1).min(axis=1)
    nbn["gap_days"] = (nbn.datepermit - nbn.commencement_proxy).dt.days
    nbn["earlier_separate_foundation"] = nbn.gap_days > 90
    keep = ["job_number", "era", "bbl", "bin", "boro", "units_gross", "datefiled", "datepermit", "datecomplt", "fo_same_job_date",
            "fo_other_job", "fo_other_date", "commencement_proxy", "gap_days", "earlier_separate_foundation", "hpd_id", "hpdaffrdbl"]
    nbn[keep].to_parquet(OUT / "nb_commencement_dobnow.parquet", index=False)
    tab = nbn.assign(py=nbn.datepermit.dt.year, w=nbn.units_gross).groupby(["py", "boro"]).apply(lambda g: pd.Series(dict(
        jobs=len(g), units=g.w.sum(), units_earlier_foundation=(g.w * g.earlier_separate_foundation).sum(),
        units_foundation_by_2022_06_15=(g.w * (g.fo_other_date <= "2022-06-15")).sum())), include_groups=False).reset_index()
    tab.to_csv(OUT / "label_audit_separate_foundation_by_year_boro.csv", index=False)
    print(tab[tab.py >= 2022].to_string())
    # --- 2. BIS sample: is DatePermit the foundation (FO) permit of the same job?
    s, p = bis_permit_sample(nb)
    first = p.sort_values("issuance_date").groupby("job__").first()
    s = s.join(first[["issuance_date", "permit_type", "work_type"]], on="job_number")
    s["datepermit_equals_first_issuance"] = (s.datepermit == s.issuance_date)
    s["first_permit_type"] = s["permit_type"]
    s[["job_number", "units_gross", "datepermit", "issuance_date", "first_permit_type", "datepermit_equals_first_issuance"]].to_csv(
        OUT / "label_audit_bis_sample.csv", index=False)
    print("BIS sample: n=", len(s), "found=", s.issuance_date.notna().sum(), "DatePermit==first issuance:",
          s.datepermit_equals_first_issuance.mean().round(3), "first permit type:", s.first_permit_type.value_counts().to_dict())
    # --- 3. registrations and HPD production linked to NB jobs (BIN first, then BBL)
    loi, x = _read_registrations()
    hpd = pd.read_csv(RAW / "hpd_production_bldg" / "rows.csv", dtype=str)
    hpd["Project Start Date"] = pd.to_datetime(hpd["Project Start Date"], errors="coerce")
    links = []
    nbk = nb[["job_number", "bin", "bbl"]].copy()
    for name, d, binc, bblc, datec, unitc, pub in [
            ("421a_ext_loi", loi, "reported_dob_bin_number", "bbl", "reported_commencement_date", "presumed_building_units", "2024-10-16"),
            ("485x_registration", x, "reported_dob_bin_number" if "reported_dob_bin_number" in x else "reported_dob_bin", "presumed_bbl",
             "reported_commencement_date", "presumed_building_units", "2025-05-23 (rows added semiannually)")]:
        d = d.copy()
        d["bin_s"] = d[binc].astype(str).str.replace(r"\.0$", "", regex=True)
        d["bbl_s"] = d[bblc].astype(str).str.replace(r"\.0$", "", regex=True)
        m1 = d.merge(nbk, left_on="bin_s", right_on="bin")
        m2 = d[~d.bin_s.isin(m1.bin_s)].merge(nbk, left_on="bbl_s", right_on="bbl")
        for m, how in [(m1, "bin"), (m2, "bbl")]:
            for _, r in m.iterrows():
                links.append(dict(job_number=r.job_number, program=name, matched_on=how, submission_date=r.get("form_submission_date"),
                                  reported_commencement=r.get(datec), reported_units=r.get(unitc),
                                  reported_permit_sequence=r.get("reported_dob_permit_sequence"), first_public=pub,
                                  affordability_option=r.get("reported_affordability_option")))
    hm = hpd.merge(nbk, left_on="BIN", right_on="bin")
    for _, r in hm.iterrows():
        links.append(dict(job_number=r.job_number, program="hpd_financed", matched_on="bin", submission_date=None,
                          reported_commencement=r["Project Start Date"], reported_units=r["Total Units"],
                          reported_permit_sequence=r["Project ID"], first_public="HPD production data (lagged; date of record not given)",
                          affordability_option=r["Reporting Construction Type"]))
    L = pd.DataFrame(links)
    L.to_parquet(OUT / "registration_links.parquet", index=False)
    print(L.groupby(["program", "matched_on"]).size())
    return nbn, L


def lineage():
    """Many-to-many lineage: job<->project, job<->BBL (current & original), job<->BIN, BBL<->parent BBL (PLUTO
    apportionment), job<->HPD project, job<->tax registration, job<->separate foundation job."""
    from .pipeline import universe
    u = universe("26q2")
    proj = build_projects(u)
    proj.to_parquet(OUT / "projects_jobs.parquet", index=False)
    rows = []
    add = lambda a_t, a, b_t, b, rel, src, conf: rows.append((a_t, str(a), b_t, str(b), rel, src, conf))
    u = u.merge(proj, on="job_number")
    for r in u.itertuples():
        add("job", r.job_number, "project", r.project_id, "member_of", "nychwm.projects.build_projects", r.link_confidence)
        if pd.notna(r.bbl):
            add("job", r.job_number, "tax_lot", r.bbl, "filed_on", "HDB 26q2.1 bbl", "high")
        if pd.notna(r.bbl_orig) and r.bbl_orig != r.bbl:
            add("job", r.job_number, "tax_lot", r.bbl_orig, "filed_on_original", "HDB bbl_orig (pre-DCP edit)", "medium")
        if pd.notna(r.bin) and str(r.bin) not in PLACEHOLDER_BINS:
            add("job", r.job_number, "building", r.bin, "builds", "HDB bin", "high")
        if pd.notna(r.hpd_id):
            add("job", r.job_number, "hpd_project", str(r.hpd_id).split("/")[0], "financed_by", "HDB hpd_id", "high")
    for v in ["24v4", "26v3"]:
        p = pd.read_parquet(PROCESSED / f"pluto_{v}.parquet", columns=["bbl", "appbbl", "appdate"])
        p = p[p.appbbl.notna() & (p.appbbl != p.bbl)]
        for r in p.itertuples():
            add("tax_lot", r.bbl, "tax_lot", r.appbbl, "apportioned_from", f"PLUTO {v} appbbl/appdate {r.appdate}", "high")
    fo = OUT / "nb_commencement_dobnow.parquet"
    if fo.exists():
        c = pd.read_parquet(fo)
        for r in c[c.fo_other_job.notna()].itertuples():
            add("job", r.job_number, "dob_job", r.fo_other_job, "preceded_by_foundation_job", "DOB NOW approved permits (rbx6-tga4)", "medium")
    rl = OUT / "registration_links.parquet"
    if rl.exists():
        L = pd.read_parquet(rl)
        for r in L.itertuples():
            add("job", r.job_number, r.program, r.reported_permit_sequence, "registered_or_financed", f"{r.program} matched on {r.matched_on}",
                "high" if r.matched_on == "bin" else "medium")
    lin = pd.DataFrame(rows, columns=["a_type", "a_id", "b_type", "b_id", "relation", "evidence_source", "confidence"])
    lin.to_parquet(OUT / "lineage.parquet", index=False)
    print(lin.groupby(["a_type", "relation", "b_type"]).size().to_string())
    # project-level dedup summary: units counted once per job (building); projects with several jobs
    ps = u.groupby("project_id").agg(n_jobs=("job_number", "size"), units=("units_gross", "sum"), conf=("link_confidence", "first"))
    print("projects:", len(ps), "multi-job projects:", int((ps.n_jobs > 1).sum()), "units in multi-job projects:", float(ps.loc[ps.n_jobs > 1, "units"].sum()))


# ----------------------------------------------------------------------------- ratio bridge
def bridge():
    """Exact bridge between the different city / Brooklyn predicted÷observed unit ratios reported in phase 1."""
    R = OUTPUTS / "runs"
    rows = []
    t = pd.read_csv(R / "benchmark_full" / "test_scores.csv")
    m2 = t[(t.model == "M2") & (t.units_obs == 18379)].iloc[0]
    rows.append(dict(window=2025, reported="0.54 (10,016 of 18,379)", event_model="M2", size_model="S0 (M2's own hurdle size)",
                     fit_origins="2020+2021+2023", recalibration="none", sample="eligible lots, all boroughs (855,160)",
                     evidence_class="A (archived single opening)", ratio_city=m2.units_pred / m2.units_obs, ratio_brooklyn=np.nan,
                     source="runs/benchmark_full/test_scores.csv (M2)"))
    h = pd.read_csv(R / "holdout_2024" / "scores.csv")
    hp = h[(h.fit == "primary") & (h.model == "M2+S4") & (h.units_obs == 15146)].iloc[0]
    rows.append(dict(window=2024, reported="0.82", event_model="M2", size_model="S4", fit_origins="2020+2021",
                     recalibration="none", sample="eligible lots (854,671); ACS year-built harmonized (primary)",
                     evidence_class="A (archived single opening)", ratio_city=hp.units_pred / hp.units_obs, ratio_brooklyn=np.nan,
                     source="runs/holdout_2024/scores.csv (primary, M2+S4)"))
    hs = h[(h.fit == "secondary") & (h.model == "M2+S4") & (h.units_obs == 15146)].iloc[0]
    rows.append(dict(window=2024, reported="(secondary) 0.76", event_model="M2", size_model="S4", fit_origins="2020+2021",
                     recalibration="none", sample="eligible lots; ACS year-built as built (sensitivity)",
                     evidence_class="A (archived sensitivity)", ratio_city=hs.units_pred / hs.units_obs, ratio_brooklyn=np.nan,
                     source="runs/holdout_2024/scores.csv (secondary, M2+S4)"))
    a = pd.read_csv(R / "assemblage" / "posthoc_scores.csv")
    for _, r in a.iterrows():
        yr = 2024 if "2024" in r.window else 2025
        rows.append(dict(window=yr, reported={("M2+S4", 2024): "0.82 / Bk 0.56", ("M2a+S4", 2024): "0.81 / Bk 0.57",
                                              ("M2+S4", 2025): "0.59 / Bk 0.53", ("M2a+S4", 2025): "0.71 / Bk 0.53"}.get((r.combo, yr), ""),
                         event_model=r.combo.split("+")[0], size_model=r.combo.split("+")[1],
                         fit_origins="2020+2021" if yr == 2024 else "2020+2021+2023", recalibration="none",
                         sample="eligible lots, all boroughs", evidence_class="E (post-hoc rescoring of opened window)",
                         ratio_city=r.ratio_city, ratio_brooklyn=r.ratio_boro3, source="runs/assemblage/posthoc_scores.csv"))
    rc = pd.read_csv(R / "recalibration" / "posthoc_scores.csv")
    for _, r in rc.iterrows():
        rows.append(dict(window=int(r.target), reported={("U", 2024): "0.75 / Bk 0.41", ("C2", 2024): "0.99 / Bk 0.59",
                                                         ("U", 2025): "0.62 / Bk 0.62", ("Ref", 2025): "0.71 / Bk 0.53",
                                                         ("Ref", 2024): "0.81 / Bk 0.57", ("C3", 2024): "1.04 / Bk 0.70"}.get((r.variant, int(r.target)), ""),
                         event_model="M2a", size_model="S4 (x borough multipliers if C3)", fit_origins=r.fit.replace(", ", "+").strip("[]"),
                         recalibration={"U": "none", "C1": "city intercept", "C2": "borough intercepts", "C3": "borough intercepts + size multipliers",
                                        "Ref": "none (reference fit)"}[r.variant],
                         sample="eligible lots, all boroughs", evidence_class="E (post-hoc)",
                         ratio_city=r.ratio_city, ratio_brooklyn=r.ratio_boro3, source="runs/recalibration/posthoc_scores.csv"))
    v = pd.read_csv(R / "assemblage" / "validation_scores.csv")
    for _, r in v.iterrows():
        rows.append(dict(window=2023, reported="", event_model=r.combo.split("+")[0], size_model=r.combo.split("+")[1],
                         fit_origins="2020+2021", recalibration="none", sample="eligible lots", evidence_class="E (2023 validation, reused)",
                         ratio_city=r.ratio_city, ratio_brooklyn=r.ratio_boro3, source="runs/assemblage/validation_scores.csv"))
    b = pd.DataFrame(rows)
    b["why_different"] = ""
    b.loc[(b.window == 2024) & (b.fit_origins == "2020"), "why_different"] = "base fit on 2020 only (recalibration recipe: calibrate on 2021) -> weaker, lower level"
    b.loc[(b.window == 2025) & (b.fit_origins == "2020+2021"), "why_different"] = "recalibration recipe base fit excludes 2023 (2023 is its calibration year)"
    b.loc[b.size_model.str.startswith("S0"), "why_different"] = "archived test used M2's own size model (S0); S4 was chosen later on 2023 validation"
    b.loc[b.recalibration.str.contains("intercept"), "why_different"] = "logit intercepts re-estimated on the calibration year"
    b.to_csv(OUT / "ratio_bridge.csv", index=False)
    print(b[["window", "reported", "event_model", "size_model", "fit_origins", "recalibration", "evidence_class", "ratio_city", "ratio_brooklyn"]].round(3).to_string())
    return b


# ----------------------------------------------------------------------------- Brooklyn 2024 audit + waterfall
ORIGIN_2024 = pd.Timestamp("2024-01-01")


def _release_units(job_numbers):
    """Proposed units for the same job in earlier releases (initial vs revised size)."""
    out = {}
    for rel in ["20q4_full", "22q2_full", "24q2_full", "26q2_project"]:
        h = pd.read_parquet(PROCESSED / f"hdb_{rel}.parquet", columns=["job_number", "classaprop", "datefiled", "job_status"])
        h = h[h.job_number.isin(job_numbers)].drop_duplicates("job_number").set_index("job_number")
        out[rel.split("_")[0]] = h["classaprop"]
        out[rel.split("_")[0] + "_status"] = h["job_status"]
    return pd.DataFrame(out)


def zap_on_bbls(bbls) -> pd.DataFrame:
    b = ",".join(f"'{x}'" for x in sorted(set(bbls)))
    z = soql("2iga-a6mk", {"$where": f"bbl in ({b})", "$limit": "50000"}, "audit_bbls")
    zp = pd.read_csv(RAW / "zap_projects" / "hgx4-8ukb.csv", dtype=str)
    z = z.merge(zp, on="project_id", how="left")
    for c in ["approval_date", "completed_date", "app_filed_date", "certified_referred"]:
        z[c] = pd.to_datetime(z[c], errors="coerce")
    return z


def audit_table(jobs: pd.DataFrame, origin: pd.Timestamp) -> pd.DataFrame:
    """Per-job evidence table for audited projects (jobs: job_number + link info + model expectation)."""
    from .pipeline import universe
    u = universe("26q2").set_index("job_number")
    j = jobs.copy()
    for c in ["bbl", "bin", "datefiled", "datepermit", "datecomplt", "units_gross", "classainit", "units_co", "hpdaffrdbl", "hpd_id",
              "ownership", "specldst1", "zoningdst1", "floorsprop", "job_status", "geoid20"]:
        j[c] = j.job_number.map(u[c])
    com = pd.read_parquet(OUT / "nb_commencement_dobnow.parquet").set_index("job_number")
    j["fo_other_job"] = j.job_number.map(com["fo_other_job"])
    j["fo_other_date"] = j.job_number.map(com["fo_other_date"])
    L = pd.read_parquet(OUT / "registration_links.parquet")
    for prog in ["421a_ext_loi", "485x_registration", "hpd_financed"]:
        g = L[L.program == prog].sort_values("reported_commencement").groupby("job_number").first()
        j[f"{prog}_commencement"] = j.job_number.map(g["reported_commencement"])
        j[f"{prog}_units"] = j.job_number.map(g["reported_units"])
        j[f"{prog}_submitted"] = j.job_number.map(g["submission_date"])
    ru = _release_units(set(j.job_number))
    j = j.join(ru, on="job_number")
    j["units_initial_visible"] = j[["20q4", "22q2", "24q2"]].bfill(axis=1).iloc[:, 0]
    z = zap_on_bbls(set(j.bbl.dropna()) | set(j.get("link_bbl", pd.Series(dtype=str)).dropna()))
    zz = z[z.approval_date.notna()]
    j["zap_actions_on_bbl"] = j.bbl.map(zz.groupby("bbl").apply(lambda g: "; ".join(sorted(set(
        g.project_id + ":" + g.project_name.fillna("").str[:40] + "(" + g.ulurp_non.fillna("") + ", appr " + g.approval_date.dt.date.astype(str) + ")"))), include_groups=False))
    j["zap_approved_6y_before_permit"] = j.apply(lambda r: bool(((zz.bbl == r.bbl) & (zz.approval_date < r.datepermit) &
                                                                  (zz.approval_date >= r.datepermit - pd.DateOffset(years=6))).any()), axis=1)
    # what was public at the origin
    j["pub_filed_before_origin"] = j.datefiled < origin
    j["pub_foundation_permit_before_origin"] = j.fo_other_date < origin
    j["pub_hpd_start_before_origin"] = j.hpd_financed_commencement < origin
    j["retro_421a_loi"] = j["421a_ext_loi_commencement"].notna()          # public 2024-10-16: after the 2024 origin
    j["retro_485x"] = j["485x_registration_commencement"].notna()        # public 2025-05-23
    j["size_revision"] = j.units_gross - j.units_initial_visible
    return j


WATERFALL_ORDER = ["linkage", "visible_commenced", "visible_filed", "revised_size", "exceptional_permissions", "institutional"]


def waterfall(j: pd.DataFrame, resid_col: str = "residual", order: list[str] | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Sequential allocation of each job's missing units (observed - expected) to the first applicable category in
    `order`; revised size takes only the size increase. Allocation is order-dependent, so flags (overlaps) are kept.
      linkage                 the event is attributed to a lot created after the origin (apportionment/spatial link):
                              the model scored the pre-merger parent lot (assemblage lineage)
      visible_commenced       a foundation permit (separate DOB NOW job) was issued before the origin: construction had
                              legally commenced, the "2024 event" is the NB permit of an earlier economic decision
      visible_filed           the NB application was filed before the origin (public in DOB filings), or HPD reports a
                              project start (financing close) before the origin
      revised_size            proposed units rose after the earliest visible release value
      exceptional_permissions a ZAP land-use action approved on the BBL in the 6 years before the permit, or a special
                              district on the filing
      institutional           421-a(16) extension letter of intent, 485-x registration, or HPD project id (subsidy)"""
    order = order or WATERFALL_ORDER
    cats = []
    for _, r in j.iterrows():
        rem = r[resid_col]
        flags = dict(linkage=r.get("link_method", "exact_bbl") != "exact_bbl",
                     visible_commenced=bool(r.pub_foundation_permit_before_origin),
                     visible_filed=bool(r.pub_filed_before_origin or r.pub_hpd_start_before_origin),
                     revised_size=bool(pd.notna(r.size_revision) and r.size_revision > 0),
                     exceptional_permissions=bool(r.zap_approved_6y_before_permit or (pd.notna(r.specldst1) and str(r.specldst1).strip() != "")),
                     institutional=bool(r.retro_421a_loi or r.retro_485x or pd.notna(r.hpd_id)))
        alloc = {k: 0.0 for k in order + ["unexplained"]}
        if rem > 0:
            for k in order:
                if rem <= 0 or not flags[k]:
                    continue
                x = min(rem, r.size_revision) if k == "revised_size" else rem
                alloc[k], rem = x, rem - x
            alloc["unexplained"] = rem
        cats.append({**{f"alloc_{k}": v for k, v in alloc.items()}, **{f"flag_{k}": v for k, v in flags.items()}})
    c = pd.DataFrame(cats, index=j.index)
    return pd.concat([j, c], axis=1), c


def audit():
    pred = pd.read_parquet(OUTPUTS / "runs" / "holdout_2024" / "predictions_primary.parquet")
    pred = pred.set_index("bbl")
    la = pd.read_csv(OUTPUTS / "audits" / "outcome_linking_h2024.csv", dtype={"bbl": str, "link_bbl": str, "job_number": str})
    la = la[la.link_bbl.isin(pred.index)]
    la["boro"] = la.boro.astype(str)
    # model expectation per job: lot expectation split by the job's share of the lot's observed units (archived M2+S4)
    la["lot_units"] = la.groupby("link_bbl").classaprop.transform("sum")
    la["eu_lot"] = la.link_bbl.map(pred["eu_M2+S4"])
    la["p_lot"] = la.link_bbl.map(pred["p_M2+S4"])
    la["expected"] = la.eu_lot * la.classaprop / la.lot_units
    la["residual"] = la.classaprop - la.expected
    bk = la[la.boro == "3"].copy()
    big = bk[bk.classaprop >= 100].copy()
    others_big = la[(la.boro != "3") & (la.classaprop >= 100)].copy()
    sample = pd.concat([big.assign(group="Brooklyn 2024 >=100 units"), others_big.assign(group="other boroughs 2024 >=100 units")])
    A = audit_table(sample, ORIGIN_2024)
    A, _ = waterfall(A)
    keep = ["group", "job_number", "bbl", "link_bbl", "link_method", "bin", "geoid20", "datefiled", "datepermit", "datecomplt", "job_status",
            "units_gross", "units_initial_visible", "20q4", "22q2", "24q2", "size_revision", "hpdaffrdbl", "hpd_id", "ownership",
            "zoningdst1", "specldst1", "floorsprop", "fo_other_job", "fo_other_date", "421a_ext_loi_commencement", "421a_ext_loi_submitted",
            "421a_ext_loi_units", "485x_registration_commencement", "485x_registration_submitted", "hpd_financed_commencement",
            "zap_actions_on_bbl", "zap_approved_6y_before_permit", "pub_filed_before_origin", "pub_foundation_permit_before_origin",
            "pub_hpd_start_before_origin", "retro_421a_loi", "retro_485x", "p_lot", "expected", "residual"] + \
           [c for c in A.columns if c.startswith("alloc_") or c.startswith("flag_")]
    A[keep].to_csv(OUT / "audit_large_projects_2024.csv", index=False)
    # Brooklyn waterfall: total missing mass = sum over all eligible Brooklyn lots of (observed - expected)
    pb = pred[pred.boro.astype(str) == "3"]
    total_obs, total_pred = pb.y_units.sum(), pb["eu_M2+S4"].sum()
    Bk_all = audit_table(bk, ORIGIN_2024)
    Bk_all, _ = waterfall(Bk_all)
    event_lots = set(bk.link_bbl)
    nonevent_expected = pb.loc[~pb.index.isin(event_lots), "eu_M2+S4"].sum()
    wf = []
    alt_order = ["visible_commenced", "visible_filed", "linkage", "revised_size", "exceptional_permissions", "institutional"]
    Bk_alt, _ = waterfall(audit_table(bk, ORIGIN_2024), order=alt_order)
    alt = {c: float(Bk_alt.loc[Bk_alt.classaprop >= 100, f"alloc_{c}"].sum()) for c in alt_order + ["unexplained"]}
    alt_small = {c: float(Bk_alt.loc[Bk_alt.classaprop < 100, f"alloc_{c}"].sum()) for c in alt_order + ["unexplained"]}
    for grp, g, a in [("events >=100 units", Bk_all[Bk_all.classaprop >= 100], alt), ("events <100 units", Bk_all[Bk_all.classaprop < 100], alt_small)]:
        for c in WATERFALL_ORDER + ["unexplained"]:
            wf.append(dict(group=grp, category=c, units=float(g[f"alloc_{c}"].sum()), units_alt_order_visible_first=a[c]))
        wf.append(dict(group=grp, category="negative residuals (event lots over-predicted)", units=float(g.residual.clip(upper=0).sum())))
    wf.append(dict(group="lots without a 2024 event", category="expected units that did not occur", units=-float(nonevent_expected)))
    W = pd.DataFrame(wf)
    W.loc[len(W)] = dict(group="TOTAL", category=f"observed {total_obs:.0f} - expected {total_pred:.0f}", units=float(total_obs - total_pred),
                         units_alt_order_visible_first=np.nan)
    W.to_csv(OUT / "waterfall_brooklyn_2024.csv", index=False)
    assert abs(W.units.iloc[:-1].sum() - (total_obs - total_pred)) < 1.0, (W.units.iloc[:-1].sum(), total_obs - total_pred)
    ov = Bk_all[[c for c in Bk_all.columns if c.startswith("flag_")]].astype(int)
    ov = ov.assign(w=Bk_all.classaprop).groupby([c for c in ov.columns if c != "w"]).w.agg(["size", "sum"]).reset_index()
    ov.to_csv(OUT / "waterfall_brooklyn_2024_overlaps.csv", index=False)
    print(A[["group", "job_number", "units_gross", "datefiled", "datepermit", "fo_other_date", "hpd_financed_commencement",
             "421a_ext_loi_commencement", "485x_registration_commencement", "size_revision", "zap_approved_6y_before_permit", "expected"]].to_string())
    print(W.to_string())
    # ex-ante candidate sites that did not develop: highest expected Brooklyn lots without a 2024 event
    nd = pb[~pb.index.isin(event_lots)].sort_values("eu_M2+S4", ascending=False).head(40).reset_index()
    from .pipeline import universe
    u = universe("26q2")
    later = u[(u.datepermit >= ORIGIN_2024)].groupby("bbl").agg(later_permit=("datepermit", "min"), later_units=("units_gross", "sum"))
    filed = u[u.datepermit.isna() & ~u.withdrawn].groupby("bbl").agg(open_filing=("datefiled", "min"), open_units=("units_gross", "sum"))
    nd = nd.join(later, on="bbl").join(filed, on="bbl")
    nd[["bbl", "geoid20", "zonedist1", "lotarea", "residfar", "p_M2+S4", "eu_M2+S4", "later_permit", "later_units", "open_filing", "open_units"]].to_csv(
        OUT / "audit_exante_nondevelopers_brooklyn_2024.csv", index=False)
    print(nd[["bbl", "p_M2+S4", "eu_M2+S4", "later_permit", "later_units", "open_filing", "open_units"]].head(20).to_string())
    return A, W


# ----------------------------------------------------------------------------- R1 / R2 quantity evaluation (class E)
EVAL_WINDOWS = {2024: dict(fit=[2020, 2021], label="2024 holdout (opened)"),
                2025: dict(fit=[2020, 2021, 2023], label="2025 test (opened)")}
REL_CUTOFFS = [("20q2_full", "2020-06-30"), ("20q4_full", "2020-12-31"), ("22q2_full", "2022-06-30"), ("24q2_full", "2024-06-30")]


def _eval_frames():
    from .assemblage import attach
    from .benchmark import load
    from .holdout import load_holdout
    full = attach(load("full"))
    return {2023: full[full.origin == 2023].reset_index(drop=True), 2024: attach(load_holdout("harmonized")),
            2025: full[full.origin == 2025].reset_index(drop=True)}, full


def base_predictions(force: bool = False) -> dict:
    """M2a + S4 (frozen configurations) fit on the pre-registered origins; predictions cached (deterministic seed)."""
    from .benchmark import SEED
    from .models import GBHurdle
    from .sizefix import SizeModel
    ch = json.loads((OUTPUTS / "runs" / "benchmark_full" / "frozen_choices.json").read_text())["choices"]
    out = {}
    frames = None
    for W, fit in [(2023, [2020, 2021]), (2024, [2020, 2021]), (2025, [2020, 2021, 2023])]:
        f = OUT / f"r1_base_predictions_{W}.parquet"
        if f.exists() and not force:
            out[W] = pd.read_parquet(f)
            continue
        if frames is None:
            frames, full = _eval_frames()
        tr = full[full.origin.isin(fit)]
        ev = frames[W]
        p = GBHurdle("base+asm", ch["M2"], SEED, "M2a").fit(tr).predict(ev)[0]
        u = SizeModel("S4", SEED, "base").fit(tr).predict(ev)
        d = ev[["origin", "bbl", "boro", "cd", "geoid20", "y", "y_units", "lotarea", "unused_res_sqft"] +
               [c for c in ev.columns if c.startswith("asm_")]].copy()
        d["boro"] = d.boro.astype(str)
        d["p"], d["u"] = p, u
        d.to_parquet(f, index=False)
        out[W] = d
        print("base predictions", W, "fit", fit, "units pred", round(float((p * u).sum())), "obs", d.y_units.sum(), flush=True)
    return out


def _permit_prob_12m(age_months: int, hf: dict) -> float:
    from .pipeline import _monthly_rates
    fa, fl = _monthly_rates(hf)
    S, m = 1.0, 0.0
    from .pipeline import MAX_AGE
    for t in range(12):
        i = min((age_months + t) // 12, MAX_AGE)
        m += S * fa[i]
        S *= 1 - fa[i] - fl[i]
    return m


def pipeline_at_origin(O: pd.Timestamp, u_latest: pd.DataFrame) -> pd.DataFrame:
    """Open NB filings at O (filed, no permit, not lapsed by O) reconstructed from 26q2.1 dates truncated at O, with
    proposed units from the latest release published before O where the job appears (else 26q2.1, flagged), and the
    12-month permit probability from a filed-stage life table estimated on data up to O only."""
    from .pipeline import hazards_for, transitions
    ur = u_latest.copy()
    for c in ["datefiled", "datepermit", "datecomplt", "lapse_date"]:
        ur[c] = ur[c].where(ur[c] < O)
    ur = ur[ur.datefiled.notna()]
    ur["withdrawn"] = ur.lapse_date.notna()
    tr = transitions(ur, O)
    f = ur[(ur.jt == "NB") & ur.datepermit.isna() & ur.lapse_date.isna()].copy()
    f["units_origin"] = np.nan
    f["units_source"] = "26q2.1 (post-origin)"
    for rel, cut in REL_CUTOFFS:
        if pd.Timestamp(cut) >= O:
            continue
        h = pd.read_parquet(PROCESSED / f"hdb_{rel}.parquet", columns=["job_number", "classaprop"]).drop_duplicates("job_number").set_index("job_number")
        m = f.job_number.map(h["classaprop"])
        upd = m.notna()
        f.loc[upd, "units_origin"] = m[upd]
        f.loc[upd, "units_source"] = rel
    f["units_origin"] = f["units_origin"].fillna(f["units_gross"]).clip(lower=1)
    f["age_months"] = ((O - f.datefiled).dt.days / 30.44).astype(int).clip(lower=0)
    f["p12"] = [_permit_prob_12m(int(a), hazards_for(tr, "filed", "NB", b)) for a, b in zip(f.age_months, f.size_band)]
    f["e12"] = f.p12 * f.units_origin
    f["boro"] = f.bbl.astype(str).str[0]
    return f


def _window_target(u_latest, O):
    nb = u_latest[(u_latest.jt == "NB") & (u_latest.datepermit >= O) & (u_latest.datepermit < O + pd.DateOffset(years=1))]
    nb = nb.assign(boro=nb.bbl.astype(str).str[0], from_pipeline=nb.datefiled < O)
    return nb


def _sigma_cd(base23: pd.DataFrame, seed: int, sims: int = 400) -> float:
    """Extra-Bernoulli CD-level log dispersion from 2023 out-of-sample errors (fit 2020+2021), method of moments."""
    d = base23.assign(e=base23.p * base23.u)
    g = d.groupby("cd").agg(obs=("y_units", "sum"), pred=("e", "sum"))
    keep = g.pred > 50
    v_obs = np.log((g.obs[keep] + 1) / (g.pred[keep] + 1)).var()
    rng = np.random.default_rng(seed)
    cd = d.cd.to_numpy()
    sims_v = []
    for _ in range(sims // 4):
        y = rng.random(len(d)) < d.p.to_numpy()
        s = pd.Series(np.where(y, d.u.to_numpy(), 0.0)).groupby(cd).sum()
        sims_v.append(np.log((s[keep[keep].index] + 1) / (g.pred[keep] + 1)).var())
    return float(np.sqrt(max(0.0, v_obs - np.mean(sims_v))))


def _sigma_city(u_latest) -> float:
    nb = u_latest[u_latest.jt == "NB"]
    s = nb.groupby(nb.datepermit.dt.year).units_gross.sum().loc[2011:2021]
    return float(np.log(s).diff().dropna().std())


def _interval(units_lot, p_lot, cd_lot, sig_cd, sig_city, rng, sims=2000):
    """Aggregate predictive distribution: Bernoulli events per site with sizes fixed, x CD and city lognormal shocks."""
    ucd, inv = np.unique(cd_lot, return_inverse=True)
    out_ind, out_sh = [], []
    for _ in range(sims):
        ev = rng.random(len(p_lot)) < p_lot
        tot = units_lot * ev
        out_ind.append(tot.sum())
        if sig_cd > 0 or sig_city > 0:
            z = np.exp(rng.normal(0, sig_cd, len(ucd)) - sig_cd ** 2 / 2)[inv]
            out_sh.append((tot * z).sum() * np.exp(rng.normal(0, sig_city) - sig_city ** 2 / 2))
    q = lambda a: (float(np.percentile(a, 5)), float(np.percentile(a, 95)))
    return q(out_ind), q(out_sh) if out_sh else (np.nan, np.nan)


def evaluate():
    from . import metrics as M
    from .benchmark import SEED
    from .pipeline import universe
    u_latest = universe("26q2")
    base = base_predictions()
    sig_cd = _sigma_cd(base[2023], SEED)
    sig_city = _sigma_city(u_latest)
    rng = np.random.default_rng(SEED)
    rows, ev_rows, boot_rows = [], [], []
    for W in [2024, 2025]:
        O = pd.Timestamp(f"{W}-01-01")
        b = base[W].copy()
        b["bbl"] = b.bbl.astype(str)
        pl = pipeline_at_origin(O, u_latest)
        pl.to_parquet(OUT / f"r1_pipeline_at_{W}.parquet", index=False)
        tgt = _window_target(u_latest, O)
        # --- spec P1: pipeline-enhanced (lots with open filings take the pipeline expectation; no double counting)
        on_lot = pl[pl.bbl.astype(str).isin(set(b.bbl))]
        off_lot = pl[~pl.bbl.astype(str).isin(set(b.bbl))]
        lot_e = on_lot.groupby(on_lot.bbl.astype(str)).e12.sum()
        lot_p = on_lot.groupby(on_lot.bbl.astype(str)).p12.apply(lambda x: 1 - np.prod(1 - x.to_numpy()))
        has = b.bbl.isin(lot_e.index)
        b["e_base"] = b.p * b.u
        b["e_p1"] = np.where(has, b.bbl.map(lot_e), b.e_base)
        b["p_p1"] = np.where(has, b.bbl.map(lot_p), b.p).clip(1e-6, 1 - 1e-6)
        b["u_p1"] = np.where(has, b.e_p1 / b.p_p1, b.u)
        # --- simple benchmark B: pipeline conversion of ALL open filings + trailing same-year filed-and-permitted units
        prev = u_latest[(u_latest.jt == "NB") & (u_latest.datepermit >= O - pd.DateOffset(years=1)) & (u_latest.datepermit < O)
                        & (u_latest.datefiled >= O - pd.DateOffset(years=1))]
        fresh = prev.groupby(prev.bbl.astype(str).str[0]).units_gross.sum()
        Bpipe = pl.groupby("boro").e12.sum()
        offlot = off_lot.groupby("boro").e12.sum()
        boros = ["1", "2", "3", "4", "5"]
        for geo in boros + ["city"]:
            sel = (lambda s: s) if geo == "city" else (lambda s, g=geo: s[s.index == g] if isinstance(s, pd.Series) and s.index.dtype == object else s)
            bm = b if geo == "city" else b[b.boro == geo]
            T_all = tgt.units_gross.sum() if geo == "city" else tgt.loc[tgt.boro == geo, "units_gross"].sum()
            T_pipe = tgt.loc[tgt.from_pipeline if geo == "city" else tgt.from_pipeline & (tgt.boro == geo), "units_gross"].sum()
            T_elig = bm.y_units.sum()
            add_off = offlot.sum() if geo == "city" else offlot.get(geo, 0.0)
            predB = (Bpipe.sum() + fresh.sum()) if geo == "city" else (Bpipe.get(geo, 0.0) + fresh.get(geo, 0.0))
            r = dict(window=W, geo=geo, target_all_NB_units=T_all, target_from_jobs_filed_before_origin=T_pipe,
                     target_eligible_lots=T_elig, pred_M2aS4=bm.e_base.sum(), pred_P1_pipeline_enhanced=bm.e_p1.sum() + add_off,
                     pred_B_pipeline_benchmark=predB)
            for k in ["M2aS4", "P1_pipeline_enhanced", "B_pipeline_benchmark"]:
                r[f"ratio_{k}"] = r[f"pred_{k}"] / T_all if T_all else np.nan
            rows.append(r)
        # intervals (city): independent Bernoulli vs + CD and city shocks
        for k, pcol, ucol, extra in [("M2aS4", "p", "u", None), ("P1_pipeline_enhanced", "p_p1", "u_p1", off_lot)]:
            pp, uu, cd = b[pcol].to_numpy(), b[ucol].to_numpy(), b.cd.fillna(-1).to_numpy()
            if extra is not None and len(extra):
                pp = np.concatenate([pp, extra.p12.to_numpy()])
                uu = np.concatenate([uu, extra.units_origin.to_numpy()])
                cd = np.concatenate([cd, np.full(len(extra), -2)])
            ind, sh = _interval(uu, pp, cd, sig_cd, sig_city, rng)
            ev_rows.append(dict(window=W, model=k, city_pred=float((pp * uu).sum()), city_obs_all=float(tgt.units_gross.sum()),
                                pi90_independent=ind, pi90_cd_city_shocks=sh, sigma_cd=sig_cd, sigma_city=sig_city))
        # event-level (eligible lots): log loss, conditional size on event lots, paired CD bootstrap
        y = b.y.to_numpy()
        sc_b = M.scores(b, b.p.to_numpy(), b.u.to_numpy())
        sc_p = M.scores(b, b.p_p1.to_numpy(), b.u_p1.to_numpy())
        from .sizefix import poisson_dev
        e = y == 1
        bs = M.cluster_bootstrap(b, {"P1": (b.p_p1.to_numpy(), b.u_p1.to_numpy()), "M2aS4": (b.p.to_numpy(), b.u.to_numpy())},
                                 [("P1", "M2aS4")], "cd", 500, SEED)
        bs["window"] = W
        boot_rows.append(bs)
        for k, sc, uu in [("M2aS4", sc_b, b.u), ("P1_pipeline_enhanced", sc_p, b.u_p1)]:
            ev_rows[-2 if k == "M2aS4" else -1].update(dict(logloss=sc["logloss"], avg_precision=sc["avg_precision"],
                                                             top_decile_event_capture=sc["top_decile_event_capture"],
                                                             cond_units_poisson_dev_event_lots=float(poisson_dev(b.y_units.to_numpy()[e], uu.to_numpy()[e])),
                                                             eligible_units_pred=sc["units_pred"], eligible_units_obs=sc["units_obs"],
                                                             pipeline_lots=int(has.sum()), pipeline_lot_events=int(b.loc[has, "y"].sum()),
                                                             pipeline_lot_units_obs=float(b.loc[has, "y_units"].sum())))
        print(W, "open NB filings at origin:", len(pl), "units", round(pl.units_origin.sum()), "E12", round(pl.e12.sum()),
              "| on eligible lots:", int(has.sum()), "| post-origin size share", round((pl.units_source.str.startswith("26q2")).mean(), 3), flush=True)
    R = pd.DataFrame(rows)
    R.to_csv(BENCH_WS1 / "ws1_R1_quantity_by_borough.csv", index=False)
    E = pd.DataFrame(ev_rows)
    E.to_csv(BENCH_WS1 / "ws1_R1_event_and_intervals.csv", index=False)
    B = pd.concat(boot_rows, ignore_index=True)
    B.to_csv(BENCH_WS1 / "ws1_R1_bootstrap.csv", index=False)
    print(R.round(3).to_string())
    print(E.round(5).to_string())
    print(B.round(6).to_string())
    portfolios(base, u_latest)


def portfolios(base: dict, u_latest: pd.DataFrame):
    """R2: origin-dated large-site candidate portfolios (rules fixed a priori, no fitting), all sites incl. nondevelopers.
      CAP : unused residential capacity >= 100,000 sq ft (about 100 units at 1,000 gross sq ft per unit)
      ASM : lot apportioned (merged/split) in the 3 years before origin and lot area >= 10,000 sq ft
      PIPE: an open NB filing of >= 100 proposed units at origin (reconstructed; units as known at origin)
    Large project = lot-window with >= 100 permitted units. Compared with M2a+S4 top-k sites (k = portfolio size)."""
    from .assemblage import attach
    from .benchmark import load
    from .holdout import load_holdout
    full = attach(load("full"))
    frames = {o: full[full.origin == o] for o in [2020, 2021, 2023, 2025]}
    frames[2024] = attach(load_holdout("harmonized"))
    rows = []
    for O, d in sorted(frames.items()):
        d = d.copy()
        d["bbl"] = d.bbl.astype(str)
        asm_col = "asm_recent_app" if "asm_recent_app" in d.columns else None
        pl = pipeline_at_origin(pd.Timestamp(f"{O}-01-01"), u_latest)
        big_f = set(pl.loc[pl.units_origin >= 100, "bbl"].astype(str))
        cap = d.unused_res_sqft.fillna(0) >= 100_000
        asm = (d[asm_col].fillna(0) > 0) & (d.lotarea >= 10_000) if asm_col else pd.Series(False, index=d.index)
        pipe = d.bbl.isin(big_f)
        port = cap | asm | pipe
        large = d.y_units >= 100
        r = dict(origin=O, asm_feature=asm_col, sites=len(d), portfolio_sites=int(port.sum()), cap=int(cap.sum()), asm=int(asm.sum()),
                 pipe=int(pipe.sum()), large_lot_windows=int(large.sum()), large_units=float(d.loc[large, "y_units"].sum()),
                 capture_large_events=float((port & large).sum() / max(large.sum(), 1)),
                 capture_large_units=float(d.loc[port & large, "y_units"].sum() / max(d.loc[large, "y_units"].sum(), 1)),
                 capture_by_cap=float((cap & large).sum() / max(large.sum(), 1)), capture_by_asm=float((asm & large).sum() / max(large.sum(), 1)),
                 capture_by_pipe=float((pipe & large).sum() / max(large.sum(), 1)),
                 portfolio_event_rate=float(d.loc[port, "y"].mean()), portfolio_large_rate=float(large[port].mean()),
                 nondevelopers_share=float(1 - d.loc[port, "y"].mean()))
        if O in base:
            b = base[O].copy()
            b["bbl"] = b.bbl.astype(str)
            b = b.set_index("bbl").reindex(d.bbl)
            e = (b.p * b.u).to_numpy()
            k = int(port.sum())
            top = np.zeros(len(d), bool)
            top[np.argsort(-np.nan_to_num(e))[:k]] = True
            r.update(m2a_topk_capture_large_events=float((top & large.to_numpy()).sum() / max(large.sum(), 1)),
                     m2a_topk_capture_large_units=float(d.loc[top & large.to_numpy(), "y_units"].sum() / max(d.loc[large, "y_units"].sum(), 1)),
                     portfolio_mean_p_M2a=float(np.nanmean(b.p.to_numpy()[port.to_numpy()])),
                     portfolio_expected_large_M2a=float(np.nansum((b.p * (b.u >= 100)).to_numpy()[port.to_numpy()])))
        rows.append(r)
        print({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()}, flush=True)
    P = pd.DataFrame(rows)
    P.to_csv(BENCH_WS1 / "ws1_R2_portfolios.csv", index=False)
    return P


if __name__ == "__main__":
    {"lineage": lineage, "evidence": evidence, "bridge": bridge, "audit": audit, "evaluate": evaluate}[sys.argv[1]]()
