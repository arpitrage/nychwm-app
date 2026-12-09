"""Measurement audits that can change the research conclusion:
1. label revision across Housing DB vintages (is the benchmark contemporaneous?)
2. reconciliation of project-level records to DCP's official tract aggregates
3. permit -> completion timing with censoring and failure (feeds the scenario lag distribution)
"""
from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pandas as pd

from .panel import dedupe_nb, qualifying_nb
from .paths import OUTPUTS, PROCESSED, RAW

A = OUTPUTS / "audits"
A.mkdir(parents=True, exist_ok=True)
DATA_CUTOFF = pd.Timestamp("2026-06-30")


def label_revision():
    latest = pd.read_parquet(PROCESSED / "hdb_26q2_project.parquet")
    rows = []
    for rel, year in [("20q4_full", 2020), ("22q2_full", 2021), ("24q2_full", 2023)]:
        old = pd.read_parquet(PROCESSED / f"hdb_{rel}.parquet")
        w0, w1 = pd.Timestamp(f"{year}-01-01"), pd.Timestamp(f"{year + 1}-01-01")
        sel = lambda h: qualifying_nb(h)[lambda d: (d.datepermit >= w0) & (d.datepermit < w1)]
        o, n = sel(old), sel(latest)
        both = o.merge(n, on="job_number", suffixes=("_old", "_new"))
        rows.append(dict(window=year, old_release=rel.split("_")[0], new_release="26q2.1",
                         old_events=len(o), new_events=len(n), old_units=o.classaprop.sum(), new_units=n.classaprop.sum(),
                         jobs_in_both=len(both), new_only=len(set(n.job_number) - set(o.job_number)),
                         old_only=len(set(o.job_number) - set(n.job_number)),
                         units_changed_jobs=int((both.classaprop_old != both.classaprop_new).sum()),
                         units_revision_in_both=float((both.classaprop_new - both.classaprop_old).sum()),
                         bbl_changed_jobs=int((both.bbl_old != both.bbl_new).sum())))
    r = pd.DataFrame(rows)
    r.to_csv(A / "label_revision.csv", index=False)
    print(r.to_string())
    return r


def reconcile_official():
    h = pd.read_parquet(PROCESSED / "hdb_26q2_project.parquet")
    with zipfile.ZipFile(next((RAW / "hdb_26q2_full").glob("*.zip"))) as z:
        off = pd.read_csv(z.open("HousingDB_by_2020_CensusTract.csv"), dtype={"bct2020": str})
        post = pd.read_csv(io.TextIOWrapper(z.open("HousingDB_post2010.csv"), encoding="latin-1"), dtype=str, usecols=["Job_Number"])
    active = set(post["Job_Number"])
    h["in_active_file"] = h["job_number"].isin(active)
    h["cy"] = h["datecomplt"].dt.year
    rows = []
    for y in range(2010, 2026):
        col = f"comp{y}"
        o = off[col].sum()
        mine_all = h.loc[h.cy == y, "classanet"].sum()
        mine_act = h.loc[(h.cy == y) & h.in_active_file, "classanet"].sum()
        nb_gross = h.loc[(h.cy == y) & h.in_active_file & (h.job_type == "New Building"), "classaprop"].sum()
        demo = h.loc[(h.cy == y) & h.in_active_file & (h.job_type == "Demolition"), "classanet"].sum()
        rows.append(dict(year=y, official_net_completions=o, project_net_active_file=mine_act,
                         project_net_incl_inactive=mine_all, diff_active=mine_act - o,
                         nb_gross_completed_units=nb_gross, demolition_net_units=demo))
    r = pd.DataFrame(rows)
    r.to_csv(A / "reconciliation_official_tract_totals.csv", index=False)
    print(r.to_string())
    return r


def completion_timing():
    """Cumulative incidence of first CO after first permit for qualifying NB jobs permitted 2012-2023,
    treating withdrawal/inactivity as a competing outcome and censoring at the data cutoff."""
    h = pd.read_parquet(PROCESSED / "hdb_26q2_project.parquet")
    nb, _ = dedupe_nb(qualifying_nb(h))
    nb = nb[nb.datepermit.between("2012-01-01", "2023-12-31")].copy()
    nb["t_complete"] = (nb.datecomplt - nb.datepermit).dt.days / 365.25
    nb["followup"] = (DATA_CUTOFF - nb.datepermit).dt.days / 365.25
    nb["withdrawn"] = nb.job_status.str.startswith("9")
    nb["size_band"] = pd.cut(nb.classaprop, [0, 2, 9, 49, 1e9], labels=["1-2", "3-9", "10-49", "50+"])
    out = []
    for band, g in [("all", nb)] + list(nb.groupby("size_band", observed=True)):
        for k in range(1, 9):
            at_risk = g[g.followup >= k]  # cohort with full k-year follow-up (no censoring inside the window)
            if len(at_risk) < 30:
                continue
            comp = (at_risk.t_complete <= k).mean()
            wd = (at_risk.withdrawn & ~(at_risk.t_complete <= k)).mean()
            unit_comp = at_risk.loc[at_risk.t_complete <= k, "classaprop"].sum() / at_risk.classaprop.sum()
            out.append(dict(size_band=band, years_since_permit=k, cohort_jobs=len(at_risk), share_jobs_completed=comp,
                            share_units_completed=unit_comp, share_withdrawn_not_completed=wd))
    r = pd.DataFrame(out)
    r.to_csv(A / "permit_to_completion.csv", index=False)
    print(r[r.size_band == "all"].to_string())
    # annual hazard for units (all sizes) used by the scenario model
    a = r[r.size_band == "all"].set_index("years_since_permit")["share_units_completed"]
    inc = a.diff().fillna(a.iloc[0]).clip(lower=0)
    lag = {int(k): float(v) for k, v in inc.items()}
    (A / "completion_lag_distribution.json").write_text(json.dumps(dict(
        definition="share of permitted proposed Class A units with first CO in year k after first permit; cohorts with full k-year follow-up; NB jobs permitted 2012-2023, latest release",
        by_year=lag, ever_completed_within_8y=float(a.iloc[-1])), indent=2))
    return r


if __name__ == "__main__":
    label_revision()
    reconcile_official()
    completion_timing()
