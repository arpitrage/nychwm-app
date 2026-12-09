"""Institutional measurement: turn cited rule extractions into district/vintage features, audit them against
PLUTO's official ResidFAR field, check that reuse across snapshots is justified, and emit a review queue.

Reference status: PROVISIONAL. PLUTO ResidFAR is an official structured field with a documented, different
definition; agreement with it is not legal validation. No human expert review has been performed.
"""
from __future__ import annotations

import json
import re

import numpy as np
import pandas as pd

from .paths import INTERIM, OUTPUTS, PROCESSED

Z = OUTPUTS / "zoning"
REGIMES = {"A": "A_zr_2019_12_23", "B": "B_zr_2024_10_02", "C": "C_zr_2025_03_21", "D": "D_zr_2026_09_21"}
# which extraction governs which origin (latest archived snapshot dated before origin; see contract)
ORIGIN_REGIME = {2020: "A", 2021: "A", 2023: "A", 2025: "B"}
AUDIT_PLUTO = {"A": ["19v2", "20v8", "22v3"], "B": ["24v4"], "C": ["26v3"], "D": ["26v3"]}


def load_regime(r: str) -> pd.DataFrame:
    d = pd.read_json(Z / "extractions" / f"{REGIMES[r]}.jsonl", lines=True, dtype=False)
    d["regime"] = r
    return d


def district_table(d: pd.DataFrame) -> pd.DataFrame:
    num = d[d.rule_name.isin(["far_base", "far_alternative", "far_affordable_max"])].copy()
    num["v"] = pd.to_numeric(num["value"], errors="coerce")
    g = num.groupby("district_scope")
    t = pd.DataFrame({
        "ai_far_base": num[num.rule_name == "far_base"].groupby("district_scope")["v"].max(),
        "ai_far_max_asofright": num[num.rule_name.isin(["far_base", "far_alternative"])].groupby("district_scope")["v"].max(),
        "ai_far_affordable_max": num[num.rule_name == "far_affordable_max"].groupby("district_scope")["v"].max(),
        "ai_values_all": g["v"].apply(lambda s: sorted(set(s.dropna().round(3)))),
        "min_confidence": g["confidence"].apply(lambda s: "low" if (s == "low").any() else ("medium" if (s == "medium").any() else "high")),
    })
    t["equiv"] = None
    eq = d[d.rule_name == "residential_equivalent_district"].drop_duplicates("district_scope").set_index("district_scope")["value"]
    rows = []
    for c, r in eq.items():
        if c in t.index:
            continue
        base = t.loc[r] if r in t.index else None
        rows.append(dict(district_scope=c, equiv=r,
                         ai_far_base=None if base is None else base.ai_far_base,
                         ai_far_max_asofright=None if base is None else base.ai_far_max_asofright,
                         ai_far_affordable_max=None if base is None else base.ai_far_affordable_max,
                         ai_values_all=[] if base is None else base.ai_values_all,
                         min_confidence="high" if base is None else base.min_confidence))
    t = pd.concat([t.reset_index().rename(columns={"index": "district_scope"}), pd.DataFrame(rows)], ignore_index=True)
    t["ai_supported"] = t[["ai_far_base", "ai_far_max_asofright"]].notna().any(axis=1).astype(int)
    t["ai_equiv_r_level"] = pd.to_numeric(t["equiv"].fillna(t["district_scope"]).str.extract(r"^R(\d+)")[0], errors="coerce")
    return t


def pluto_district_far(v: str) -> pd.DataFrame:
    p = pd.read_parquet(PROCESSED / f"pluto_{v}.parquet", columns=["zonedist1", "residfar"])
    p["zonedist1"] = p["zonedist1"].str.upper().str.strip()
    return p.groupby("zonedist1").agg(lots=("residfar", "size"), pluto_residfar=("residfar", lambda s: s.mode().iloc[0] if s.notna().any() else np.nan),
                                      pluto_n_values=("residfar", "nunique")).reset_index()


def audit() -> pd.DataFrame:
    rows = []
    for r in REGIMES:
        t = district_table(load_regime(r))
        for v in AUDIT_PLUTO[r]:
            pf = pluto_district_far(v)
            m = pf.merge(t, left_on="zonedist1", right_on="district_scope", how="left")
            m = m[m.zonedist1.str.match(r"^(R\d|C\d)")]  # residence & commercial districts are in scope
            m["regime"], m["pluto_version"] = r, v
            m["covered"] = m["ai_supported"].fillna(0).eq(1)
            m["match_base"] = (m.ai_far_base - m.pluto_residfar).abs() <= 0.005
            m["match_any"] = m.apply(lambda x: any(abs(a - x.pluto_residfar) <= 0.005 for a in (x.ai_values_all if isinstance(x.ai_values_all, list) else [])), axis=1)
            m["abs_err_base"] = (m.ai_far_base - m.pluto_residfar).abs()
            rows.append(m)
    a = pd.concat(rows, ignore_index=True)
    a.drop(columns=["ai_values_all"]).to_csv(Z / "audit_vs_pluto_by_district.csv", index=False)
    summ = a.groupby(["regime", "pluto_version"]).apply(lambda g: pd.Series(dict(
        districts=len(g), districts_covered=int(g.covered.sum()), lots=int(g.lots.sum()),
        lot_coverage=float(g.loc[g.covered, "lots"].sum() / g.lots.sum()),
        base_agree_districts=float(g.loc[g.covered, "match_base"].mean()),
        base_agree_lots=float(g.loc[g.covered & g.match_base, "lots"].sum() / g.loc[g.covered, "lots"].sum()),
        any_value_agree_lots=float(g.loc[g.covered & g.match_any, "lots"].sum() / g.loc[g.covered, "lots"].sum()),
        mean_abs_err_base=float(g.loc[g.covered, "abs_err_base"].mean()),
        base_missing_covered=int((g.covered & g.ai_far_base.isna()).sum()))), include_groups=False)
    summ.to_csv(Z / "audit_vs_pluto_summary.csv")
    print(summ.to_string())
    return a


def reuse_check() -> pd.DataFrame:
    """Is it legitimate to reuse the 2019-12-23 extraction for the 2020-12-21 and 2021-11-29 snapshots?
    Compare LAST AMENDED dates and the multiset of decimal numbers (FAR-like tokens) in each section."""
    out = []
    recs = {s: {r["section"]: r for r in map(json.loads, (INTERIM / "zr" / s / "sections.jsonl").read_text().splitlines())}
            for s in ["zr_2019_12_23", "zr_2020_12_21", "zr_2021_11_29", "zr_2024_10_02"]}
    num = lambda t: sorted(re.findall(r"\b\d{1,2}\.\d{2}\b", t))
    base = recs["zr_2019_12_23"]
    for snap in ["zr_2020_12_21", "zr_2021_11_29", "zr_2024_10_02"]:
        for sec, r in base.items():
            o = recs[snap].get(sec)
            out.append(dict(reference="zr_2019_12_23", snapshot=snap, section=sec, last_amended_ref=r["last_amended"],
                            last_amended_snap=o["last_amended"] if o else None,
                            same_last_amended=bool(o) and o["last_amended"] == r["last_amended"],
                            same_decimal_tokens=bool(o) and num(o["text"]) == num(r["text"]),
                            same_token_hash=bool(o) and o["token_sha256"] == r["token_sha256"]))
    df = pd.DataFrame(out)
    df.to_csv(Z / "reuse_check.csv", index=False)
    print(df.groupby("snapshot")[["same_last_amended", "same_decimal_tokens", "same_token_hash"]].mean())
    return df


def features() -> pd.DataFrame:
    tabs = {r: district_table(load_regime(r)) for r in REGIMES}
    rows = []
    for origin, r in list(ORIGIN_REGIME.items()) + [(2026, "D")]:
        t = tabs[r].assign(origin=origin, regime=r)
        rows.append(t)
    f = pd.concat(rows, ignore_index=True).rename(columns={"district_scope": "zonedist1"})
    cols = ["origin", "zonedist1", "regime", "ai_far_base", "ai_far_max_asofright", "ai_far_affordable_max", "ai_supported", "ai_equiv_r_level"]
    f = f[cols]
    for c in ["ai_far_base", "ai_far_max_asofright", "ai_far_affordable_max", "ai_equiv_r_level"]:
        f[c] = pd.to_numeric(f[c], errors="coerce")
    f[f.origin != 2026].drop(columns="regime").to_parquet(PROCESSED / "ai_features.parquet", index=False)
    f[f.origin == 2026].to_parquet(PROCESSED / "ai_features_current.parquet", index=False)
    # post-City-of-Yes sensitivity for the 2025 test (document dated AFTER origin; never used in the main test)
    tabs["C"].assign(origin=2025).rename(columns={"district_scope": "zonedist1"})[cols[:2] + cols[3:]].to_parquet(
        PROCESSED / "ai_features_2025_postcoy_sensitivity.parquet", index=False)
    return f


def review_queue(a: pd.DataFrame, n_random: int = 40, seed: int = 7) -> pd.DataFrame:
    recs = pd.concat([load_regime(r) for r in REGIMES], ignore_index=True)
    recs = recs[recs.rule_name != "unsupported_flag"]
    rng = np.random.default_rng(seed)
    strata = recs.groupby(["regime", "rule_name"])
    pick = []
    for _, g in strata:
        k = max(1, int(round(n_random * len(g) / len(recs))))
        pick += list(rng.choice(g.index, min(k, len(g)), replace=False))
    flagged = recs[(recs.confidence == "low") | recs.value.isna()].index.tolist()
    # districts where the base value disagrees with PLUTO (consequential for measurement)
    dis = a[a.covered & ~a.match_base & a.lots.gt(1000)][["regime", "zonedist1"]].drop_duplicates()
    for _, r in dis.iterrows():
        flagged += recs[(recs.regime == r.regime) & (recs.district_scope == r.zonedist1) & (recs.rule_name == "far_base")].index.tolist()
    q = recs.loc[sorted(set(pick) | set(flagged))].copy()
    q["queue_reason"] = np.where(q.index.isin(flagged), "flagged (low confidence / null / disagrees with PLUTO)", "random stratified sample")
    pl = a.drop_duplicates(["regime", "zonedist1"]).set_index(["regime", "zonedist1"])["pluto_residfar"]
    q["pluto_residfar_same_period"] = [pl.get((r, d), np.nan) for r, d in zip(q.regime, q.district_scope)]
    q["reviewer_verdict"] = ""
    q["reviewer_correct_value"] = ""
    q["reviewer_notes"] = ""
    q.to_csv(Z / "review_queue.csv", index=False)
    print("review queue rows:", len(q), q.queue_reason.value_counts().to_dict())
    return q


def main():
    rc = reuse_check()
    a = audit()
    f = features()
    review_queue(a)
    allrec = pd.concat([load_regime(r) for r in REGIMES], ignore_index=True)
    allrec.to_csv(Z / "extraction_records_all.csv", index=False)
    print("features rows", len(f))


if __name__ == "__main__":
    main()
