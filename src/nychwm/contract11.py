"""Data contract v1.1: harmonized ACS median year built, and a re-score showing whether the correction changes results.

    python -m nychwm.contract11 run

Contract v1.0 stored ACS B25035 "1939 or earlier" as 0 (summary files before 2022) and as 1938 (2022 on). v1.1 codes it
as 1939 in every origin and sets impossible values (0 < year < 1900) to missing. Nothing in v1.0 is overwritten: the
corrected panels are built in memory, and results go to outputs/phase2/ledger/contract11_*.csv as new versioned rows.

Every v1.1 score is evidence class E: the windows (2023 validation, 2024 holdout, 2025 test) were already opened.
The question answered is only "does the corrected input change the archived numbers?".
"""
from __future__ import annotations

import json
import sys

import numpy as np
import pandas as pd

from . import metrics as M
from .assemblage import attach
from .benchmark import attach_ai, load
from .models import GBHurdle
from .paths import OUTPUTS, PROCESSED
from .sizefix import SizeModel

OUT = OUTPUTS / "phase2" / "ledger"
SEED = 20261207
FITS = [("val2023", [2020, 2021], 2023), ("hold2024", [2020, 2021], 2024), ("test2025", [2020, 2021, 2023], 2025)]


def harmonize(s: pd.Series) -> pd.Series:
    s = s.astype(float).copy()
    s[(s == 0) | (s == 1938)] = 1939.0
    s[(s > 0) & (s < 1900)] = np.nan
    return s


def panels(coding: str) -> pd.DataFrame:
    full = load("full")
    h = pd.read_parquet(PROCESSED / "panel_h2024.parquet")
    h = attach_ai(h[h["eligible"]].reset_index(drop=True), pd.read_parquet(PROCESSED / "ai_features_h2024.parquet"))
    df = pd.concat([full, h[full.columns.intersection(h.columns)]], ignore_index=True)
    if coding == "v1.1":
        df["acs_med_year_built"] = harmonize(df["acs_med_year_built"])
    elif coding == "v1.0_harmonized_holdout":  # the archived 2024 primary: 1938 -> 0 only in the holdout rows
        m = (df.origin == 2024) & (df.acs_med_year_built == 1938)
        df.loc[m, "acs_med_year_built"] = 0.0
    return attach(df)


def run():
    fz = json.loads((OUTPUTS / "runs" / "benchmark_full" / "frozen_choices.json").read_text())["choices"]["M2"]
    rows, counts = [], {}
    for coding in ["v1.0_as_stored", "v1.1"]:
        df = panels(coding)
        counts[coding] = {int(o): dict(n_1939=int((g.acs_med_year_built == 1939).sum()), n_0=int((g.acs_med_year_built == 0).sum()),
                                       n_1938=int((g.acs_med_year_built == 1938).sum()), n_nan=int(g.acs_med_year_built.isna().sum()))
                          for o, g in df.groupby("origin")}
        for name, tr_o, ev_o in FITS:
            tr, ev = df[df.origin.isin(tr_o)], df[df.origin == ev_o]
            s4 = SizeModel("S4", SEED, "base").fit(tr)
            u = s4.predict(ev)
            for ev_model, fs in [("M2", "base"), ("M2a", "base+asm")]:
                m = GBHurdle(fs, fz, SEED, ev_model).fit(tr)
                p = m.predict(ev)[0]
                sc = M.scores(ev, p, u)
                bo = ev.groupby(ev.boro.astype(str))["y_units"].sum()
                rows.append(dict(contract=coding, window=name, fit=str(tr_o), origin=ev_o, model=f"{ev_model}+S4", **sc,
                                 ratio_city=sc["units_pred"] / sc["units_obs"],
                                 ratio_brooklyn=(bo["3"] + sc["bias_boro3"]) / bo["3"]))
                print(rows[-1]["contract"], name, ev_model, round(sc["logloss"], 6), round(rows[-1]["ratio_city"], 3),
                      round(rows[-1]["ratio_brooklyn"], 3), flush=True)
    res = pd.DataFrame(rows)
    res.to_csv(OUT / "contract11_rescore.csv", index=False)
    (OUT / "contract11_coding_counts.json").write_text(json.dumps(counts, indent=2))
    piv = res.pivot_table(index=["window", "model"], columns="contract", values=["logloss", "ratio_city", "ratio_brooklyn"])
    piv.to_csv(OUT / "contract11_comparison.csv")
    print(piv.round(5).to_string())


if __name__ == "__main__":
    {"run": run}[sys.argv[1]]()
