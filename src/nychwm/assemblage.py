"""Lot-assemblage signals at each origin (protocol: docs/assemblage_protocol.md).

Everything comes from the origin-vintage PLUTO file (published before the origin):
* common ownership on the block: other lots with the same normalized owner name, their area and base capacity;
* owner portfolio size citywide;
* recent apportionment (lot merger or split recorded by DOF): PLUTO's APPBBL / APPDATE, dated before the origin.

    python -m nychwm.assemblage build      # owner extracts + data/processed/asm_features.parquet (all origins)
    python -m nychwm.assemblage validate   # M2a / S4a vs M2 / S4 on 2023 validation; freezes asm_choice.json
    python -m nychwm.assemblage posthoc    # POST-HOC rescoring of the opened 2024 holdout and 2025 test (decides nothing)
"""
from __future__ import annotations

import re
import sys

import numpy as np
import pandas as pd

from .ingest import RAW, _read_zip_csv, norm_bbl
from .paths import OUTPUTS, PROCESSED

# origin -> (date, origin-vintage PLUTO). 2020-2025 per contract v1.0, 2024 per the holdout protocol, 2026 = scenario state.
ORIGINS = {2020: ("2020-01-01", "19v2"), 2021: ("2021-01-01", "20v8"), 2023: ("2023-01-01", "22v3"),
           2024: ("2024-01-01", "23v3"), 2025: ("2025-01-01", "24v4")}
CURRENT = {2026: ("2026-07-01", "26v3")}  # scenario initial state (panel.build_current), not a scored origin
RECENT_YEARS = 3
PUBLIC_OWNERTYPE = {"C", "M", "O", "X"}  # city, mixed city/private, other public, fully tax-exempt (PLUTO data dictionary)
PLACEHOLDER = re.compile(r"^(|UNAVAILABLE OWNER|NAME NOT ON FILE|OWNER|NOT ON FILE|UNKNOWN|N A|NA|NONE)$")
from .models import ASM  # noqa: E402  (single definition of the feature list)


def norm_owner(s: pd.Series) -> pd.Series:
    x = s.fillna("").str.upper().str.replace(r"[^A-Z0-9 ]", " ", regex=True).str.replace(r"\s+", " ", regex=True).str.strip()
    return x.where(~x.str.fullmatch(PLACEHOLDER.pattern), "")


def owners(v: str) -> pd.DataFrame:
    """BBL -> raw and normalized owner name from the raw PLUTO download (owner names are not in the processed files)."""
    out = PROCESSED / f"pluto_{v}_owners.parquet"
    if out.exists():
        return pd.read_parquet(out)
    z = next((RAW / f"pluto_{v}").glob("*.zip"))
    d, _ = _read_zip_csv(z, "pluto", usecols=lambda c: c.lower() in {"borough", "block", "lot", "ownername"})
    d.columns = [c.lower() for c in d.columns]
    from .ingest import BORO_LETTER
    boro = d["borough"].str.strip().map(lambda x: BORO_LETTER.get(x, x))
    d = pd.DataFrame({"bbl": norm_bbl(boro, d["block"], d["lot"]).values, "ownername": d["ownername"].values})
    d = d[d.bbl.notna()].drop_duplicates("bbl")
    d["owner_norm"] = norm_owner(d["ownername"])
    d.to_parquet(out, index=False)
    return d


def features_for(origin: int, date: str, v: str) -> pd.DataFrame:
    lots = pd.read_parquet(PROCESSED / f"pluto_{v}.parquet",
                           columns=["bbl", "boro", "block", "ownertype", "lotarea", "residfar", "bldgarea", "numbldgs", "appdate"])
    lots = lots[lots.bbl.notna()].drop_duplicates("bbl").merge(owners(v)[["bbl", "owner_norm"]], on="bbl", how="left")
    o = pd.Timestamp(date)
    blk = lots["bbl"].str[:6]
    private = ~lots["ownertype"].fillna("").str.strip().str.upper().isin(PUBLIC_OWNERTYPE) & lots["owner_norm"].fillna("").ne("")
    key = blk + "|" + lots["owner_norm"].fillna("")
    la = lots["lotarea"].fillna(0)
    cap = lots["residfar"].fillna(0) * la
    vac = (lots["numbldgs"].fillna(0) == 0) & (lots["bldgarea"].fillna(0) == 0)
    g = pd.DataFrame({"k": key, "n": 1, "a": la, "c": cap, "v": vac.astype(int)})[private]
    agg = g.groupby("k")[["n", "a", "c", "v"]].sum()
    f = pd.DataFrame({"bbl": lots["bbl"]})
    f["asm_owner_block_lots"] = np.where(private, key.map(agg["n"]).fillna(1) - 1, 0)
    f["asm_owner_block_area"] = np.where(private, key.map(agg["a"]), la)
    f["asm_owner_block_cap"] = np.where(private, key.map(agg["c"]), cap)
    f["asm_owner_block_vacant"] = np.where(private, key.map(agg["v"]).fillna(0) - vac.astype(int), 0)
    city = lots[private].groupby("owner_norm").size()
    f["asm_owner_city_lots"] = np.where(private, lots["owner_norm"].map(city).fillna(1), 0)
    ad = pd.to_datetime(lots["appdate"], format="%m/%d/%Y", errors="coerce")
    ad = ad.where(ad < o)  # only apportionments recorded before the origin
    yrs = (o - ad).dt.days / 365.25
    f["asm_recent_app"] = (yrs <= RECENT_YEARS).astype(int)
    f["asm_years_since_app"] = yrs
    f["asm_block_recent_app"] = blk.map(f.groupby(blk)["asm_recent_app"].sum()) - f["asm_recent_app"]
    f["origin"] = origin
    return f


def build() -> pd.DataFrame:
    out = pd.concat([features_for(o, d, v) for o, (d, v) in {**ORIGINS, **CURRENT}.items()], ignore_index=True)
    out.to_parquet(PROCESSED / "asm_features.parquet", index=False)
    print(out.groupby("origin")[ASM].mean().round(3).T.to_string())
    return out


def attach(p: pd.DataFrame) -> pd.DataFrame:
    a = pd.read_parquet(PROCESSED / "asm_features.parquet")
    q = p.merge(a, on=["origin", "bbl"], how="left")
    assert len(q) == len(p)
    return q


# ----------------------------------------------------------------------------- selection and post-hoc scoring
OUT = OUTPUTS / "runs" / "assemblage"


def _dev_bootstrap(ev, u_a, u_b, reps, seed):
    """Paired cluster bootstrap (community districts) of mean Poisson deviance on realized events: a - b."""
    from .sizefix import poisson_dev
    rng = np.random.default_rng(seed)
    cl = ev["cd"].fillna(-1).to_numpy()
    uniq, inv = np.unique(cl, return_inverse=True)
    rows_by = [np.flatnonzero(inv == k) for k in range(len(uniq))]
    y, e = ev["y_units"].to_numpy(float), ev["y"].to_numpy() == 1
    d = []
    for _ in range(reps):
        idx = np.concatenate([rows_by[k] for k in rng.integers(0, len(uniq), len(uniq))])
        ie = idx[e[idx]]
        d.append(poisson_dev(y[ie], u_a[ie]) - poisson_dev(y[ie], u_b[ie]))
    return dict(mean_diff=float(np.mean(d)), lo95=float(np.percentile(d, 2.5)), hi95=float(np.percentile(d, 97.5)), reps=reps)


def _fit_all(tr, ch, seed):
    from .models import GBHurdle
    from .sizefix import SizeModel
    return {"M2": GBHurdle("base", ch["M2"], seed, "M2").fit(tr), "M2a": GBHurdle("base+asm", ch["M2"], seed, "M2a").fit(tr),
            "S4": SizeModel("S4", seed, "base").fit(tr), "S4a": SizeModel("S4", seed, "base+asm").fit(tr)}


def _score(ev, m, reps, seed, label):
    from . import metrics as M
    from .sizefix import size_scores
    p = {k: m[k].predict(ev)[0] for k in ("M2", "M2a")}
    u = {k: m[k].predict(ev) for k in ("S4", "S4a")}
    combos = {"M2+S4": ("M2", "S4"), "M2a+S4": ("M2a", "S4"), "M2+S4a": ("M2", "S4a"), "M2a+S4a": ("M2a", "S4a")}
    obs = {f"obs_boro{b}": float(v) for b, v in ev.groupby(ev["boro"].astype(str), observed=True)["y_units"].sum().items()}
    rows = []
    for name, (pk, uk) in combos.items():
        sc = M.scores(ev, p[pk], u[uk])
        r = dict(window=label, combo=name, **sc, **obs)
        for b in obs:
            bb = b[len("obs_boro"):]
            r[f"ratio_boro{bb}"] = (sc[f"bias_boro{bb}"] + obs[b]) / obs[b]
        r["ratio_city"] = sc["units_pred"] / sc["units_obs"]
        rows.append(r)
    sz = [dict(window=label, size_model=k, **size_scores(ev, p["M2"], u[k])) for k in ("S4", "S4a")]
    bs = M.cluster_bootstrap(ev, {"M2a": (p["M2a"], u["S4"]), "M2": (p["M2"], u["S4"])}, [("M2a", "M2")], "cd", reps, seed)
    bs = bs.assign(window=label)
    dev = dict(window=label, pair="S4a-S4", metric="poisson_dev", **_dev_bootstrap(ev, u["S4a"], u["S4"], reps, seed))
    return pd.DataFrame(rows), pd.DataFrame(sz), pd.concat([bs, pd.DataFrame([dev])], ignore_index=True), p, u


def validate():
    import datetime as dt
    import json
    from .benchmark import CFG, SEED, load
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "asm_choice.json").exists():
        raise SystemExit("assemblage choice already frozen (outputs/runs/assemblage/asm_choice.json); not re-selecting")
    ch = json.loads((OUT.parent / "benchmark_full" / "frozen_choices.json").read_text())["choices"]
    df = attach(load("full"))
    vf = CFG["fits"]["validation_fit"]
    tr, ev = df[df.origin.isin(vf["train_origins"])], df[df.origin == vf["eval_origin"]].reset_index(drop=True)
    m = _fit_all(tr, ch, SEED)
    sc, sz, bs, p, u = _score(ev, m, CFG["uncertainty"]["reps"], SEED, "validation_2023")
    sc.to_csv(OUT / "validation_scores.csv", index=False)
    sz.to_csv(OUT / "validation_size_scores.csv", index=False)
    bs.to_csv(OUT / "validation_bootstrap.csv", index=False)
    ll = bs[(bs.pair == "M2a-M2") & (bs.metric == "logloss")].iloc[0]
    d = sz.set_index("size_model").poisson_dev
    choice = dict(event="M2a" if ll.hi95 < 0 else "M2", size="S4a" if d["S4a"] < 0.98 * d["S4"] else "S4",
                  event_rule="adopt M2a if 95% CI of M2a-M2 validation log loss entirely < 0",
                  event_evidence=[float(ll.mean_diff), float(ll.lo95), float(ll.hi95)],
                  size_rule="adopt S4a if 2023 Poisson deviance > 2% below S4",
                  size_evidence=dict(S4=float(d["S4"]), S4a=float(d["S4a"]), rel_change=float(d["S4a"] / d["S4"] - 1)),
                  frozen_at=dt.datetime.now().isoformat(timespec="seconds"), protocol="docs/assemblage_protocol.md")
    (OUT / "asm_choice.json").write_text(json.dumps(choice, indent=2))
    print(sc[["combo", "logloss", "avg_precision", "top_decile_event_capture", "ratio_city"] +
             [c for c in sc.columns if c.startswith("ratio_boro")]].round(4).to_string())
    print(sz[["size_model", "poisson_dev", "size_ratio_all", "size_ratio_50plus", "size_ratio_200+"]].round(3).to_string())
    print(bs.round(6).to_string())
    print(json.dumps(choice, indent=2))


def posthoc():
    """POST-HOC: both windows are already opened and the 2024 Brooklyn gap motivated this work. Descriptive only."""
    import json
    from .benchmark import CFG, SEED, load
    from .holdout import load_holdout
    if not (OUT / "asm_choice.json").exists():
        raise SystemExit("run validate first: the choice must be frozen before any post-hoc look")
    ch = json.loads((OUT.parent / "benchmark_full" / "frozen_choices.json").read_text())["choices"]
    full = attach(load("full"))
    windows = [("holdout_2024_posthoc", [2020, 2021], attach(load_holdout("harmonized"))),
               ("test_2025_posthoc", CFG["fits"]["test_fit"]["train_origins"], full[full.origin == 2025].reset_index(drop=True))]
    out = [[], [], []]
    for label, trn, ev in windows:
        m = _fit_all(full[full.origin.isin(trn)], ch, SEED)
        for i, x in enumerate(_score(ev, m, CFG["uncertainty"]["reps"], SEED, label)[:3]):
            out[i].append(x)
        print(label, "done", flush=True)
    sc, sz, bs = (pd.concat(x, ignore_index=True) for x in out)
    sc.to_csv(OUT / "posthoc_scores.csv", index=False)
    sz.to_csv(OUT / "posthoc_size_scores.csv", index=False)
    bs.to_csv(OUT / "posthoc_bootstrap.csv", index=False)
    print(sc[["window", "combo", "logloss", "top_decile_event_capture", "units_pred", "units_obs", "ratio_city"] +
             [c for c in sc.columns if c.startswith("ratio_boro")]].round(4).to_string())
    print(sz[["window", "size_model", "poisson_dev", "size_ratio_all", "size_ratio_50plus"]].round(3).to_string())
    print(bs[bs.metric.isin(["logloss", "poisson_dev"])].round(6).to_string())


if __name__ == "__main__":
    {"build": build, "validate": validate, "posthoc": posthoc}[sys.argv[1]]()
