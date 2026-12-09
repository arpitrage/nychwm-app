"""Unit-size fix (protocol: docs/size_fix_protocol.md). Changes only E[units | event]; event probabilities are frozen.

    python -m nychwm.sizefix validate     # fit S0..S4 on 2020+2021 events, score on 2023 events, freeze the choice
"""
from __future__ import annotations

import datetime as dt
import json
import sys

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from .benchmark import CFG, SEED, load
from .models import GBHurdle, Prep, duan, feature_lists
from .paths import OUTPUTS

OUT = OUTPUTS / "runs" / "sizefix"
OUT.mkdir(parents=True, exist_ok=True)
CANDIDATES = ["S0", "S1", "S2", "S3", "S4"]
BANDS = [0, 9, 49, 199, 1e9]
BAND_LABELS = ["1-9", "10-49", "50-199", "200+"]


def cap_units(df: pd.DataFrame) -> np.ndarray:
    """Capacity units = max(ResidFAR x lot area, 1,000 sq ft) / 1,000 (origin-vintage PLUTO)."""
    c = (df["residfar"].fillna(0) * df["lotarea"].fillna(0)).to_numpy(float)
    return np.maximum(c, 1000.0) / 1000.0


class SizeModel:
    """E[units | event] for one candidate. `prep` is fit on all training lots (as in M2) so features are identical."""

    BOOST = dict(learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=20, l2_regularization=1.0, max_iter=300,
                 early_stopping=True, validation_fraction=0.15, n_iter_no_change=30)

    def __init__(self, kind: str, seed: int = SEED, feature_set: str = "base"):
        self.kind, self.seed, self.feature_set = kind, seed, feature_set

    def _reg(self, loss="squared_error"):
        return HistGradientBoostingRegressor(categorical_features=self.prep.cat_mask, loss=loss, random_state=self.seed, **self.BOOST)

    def fit(self, train_all: pd.DataFrame):
        self.prep = Prep(*feature_lists(self.feature_set)).fit(train_all)
        ev = train_all[train_all["y"] == 1]
        X, y, cap = self.prep.tree(ev), ev["y_units"].to_numpy(float), cap_units(ev)
        k = self.kind
        if k in ("S0", "S4"):
            t = np.log1p(y)
            self.reg = self._reg().fit(X, t)
            r = t - self.reg.predict(X)
            self.smear = duan(r)
            if k == "S4":  # smearing by quantile bin of predicted log size
                f = self.reg.predict(X)
                self.edges = np.quantile(f, [0.2, 0.4, 0.6, 0.8])
                b = np.digitize(f, self.edges)
                self.bin_smear = np.array([duan(r[b == i]) for i in range(5)])
        elif k == "S1":
            t = np.log1p(y) - np.log(cap)
            self.reg = self._reg().fit(X, t)
            self.smear = duan(t - self.reg.predict(X))
        elif k == "S2":
            self.reg = self._reg("poisson").fit(X, y)
        elif k == "S3":
            self.reg = HistGradientBoostingRegressor(categorical_features=self.prep.cat_mask, loss="poisson",
                                                     random_state=self.seed, **self.BOOST)
            self.reg.fit(X, y / cap, sample_weight=cap)
        else:
            raise ValueError(k)
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        X, cap, k = self.prep.tree(df), cap_units(df), self.kind
        if k == "S0":
            u = np.exp(self.reg.predict(X)) * self.smear - 1
        elif k == "S4":
            f = self.reg.predict(X)
            u = np.exp(f) * self.bin_smear[np.digitize(f, self.edges)] - 1
        elif k == "S1":
            u = np.exp(self.reg.predict(X) + np.log(cap)) * self.smear - 1
        elif k == "S2":
            u = self.reg.predict(X)
        else:
            u = self.reg.predict(X) * cap
        return np.clip(u, 1, None)


def poisson_dev(y, mu):
    y, mu = np.asarray(y, float), np.asarray(mu, float)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(y > 0, y * np.log(y / mu), 0.0)
    return float(np.mean(2 * (t - (y - mu))))


def size_scores(ev_all: pd.DataFrame, p: np.ndarray, u: np.ndarray) -> dict:
    e = ev_all["y"].to_numpy() == 1
    y = ev_all["y_units"].to_numpy(float)
    out = dict(events=int(e.sum()), units_obs=float(y[e].sum()),
               poisson_dev=poisson_dev(y[e], u[e]),
               log_mae=float(np.mean(np.abs(np.log1p(u[e]) - np.log1p(y[e])))),
               size_ratio_all=float(u[e].sum() / y[e].sum()))
    band = pd.cut(pd.Series(y[e]), BANDS, labels=BAND_LABELS)
    for b in BAND_LABELS:
        m = (band == b).to_numpy()
        out[f"size_ratio_{b}"] = float(u[e][m].sum() / y[e][m].sum()) if m.any() else np.nan
    big = y[e] >= 50
    out["size_ratio_50plus"] = float(u[e][big].sum() / y[e][big].sum())
    eu = p * u
    out["exp_units_total"] = float(eu.sum())
    out["city_bias_units"] = float(eu.sum() - y.sum())
    g = pd.DataFrame(dict(t=ev_all["geoid20"].to_numpy(), o=y, pdx=eu)).groupby("t")[["o", "pdx"]].sum()
    out["tract_unit_mae"] = float((g.pdx - g.o).abs().mean())
    for b in sorted(ev_all["boro"].astype(str).unique()):
        m = (ev_all["boro"].astype(str) == b).to_numpy()
        out[f"bias_boro{b}"] = float(eu[m].sum() - y[m].sum())
    return out


def validate():
    if (OUT / "size_choice.json").exists():
        raise SystemExit("size choice already frozen (outputs/runs/sizefix/size_choice.json); not re-selecting")
    fz = json.loads((OUTPUTS / "runs" / "benchmark_full" / "frozen_choices.json").read_text())
    df = load("full")
    vf = CFG["fits"]["validation_fit"]
    tr = df[df.origin.isin(vf["train_origins"])]
    ev = df[df.origin == vf["eval_origin"]].reset_index(drop=True)
    # frozen event model (validation fit), refit exactly as in the benchmark; only its p is used
    p, _ = GBHurdle("base", fz["choices"]["M2"], SEED, "M2").fit(tr).predict(ev)
    rows = []
    preds = ev[["bbl", "origin", "boro", "geoid20", "y", "y_units"]].copy()
    preds["p_M2"] = p
    for k in CANDIDATES:
        u = SizeModel(k).fit(tr).predict(ev)
        preds[f"u_{k}"] = u
        s = size_scores(ev, p, u)
        rows.append(dict(candidate=k, **s))
        print(k, {kk: round(v, 3) if isinstance(v, float) else v for kk, v in s.items() if kk in
                  ("poisson_dev", "log_mae", "size_ratio_all", "size_ratio_50plus", "size_ratio_200+", "exp_units_total", "tract_unit_mae")}, flush=True)
    r = pd.DataFrame(rows)
    r.to_csv(OUT / "validation_size_scores.csv", index=False)
    preds.to_parquet(OUT / "validation_size_predictions.parquet", index=False)
    best = r.poisson_dev.min()
    tied = r[r.poisson_dev <= best * 1.02].copy()
    tied["tb"] = (tied.size_ratio_50plus - 1).abs()
    choice = tied.sort_values(["tb", "poisson_dev"]).iloc[0].candidate
    (OUT / "size_choice.json").write_text(json.dumps(dict(
        choice=choice, rule="min Poisson deviance on 2023 validation events; tie (<=2%) -> 50+ size ratio closest to 1",
        tied=tied.candidate.tolist(), frozen_at=dt.datetime.now().isoformat(timespec="seconds"),
        protocol="docs/size_fix_protocol.md"), indent=2))
    print("CHOICE", choice, "tied:", tied.candidate.tolist())


if __name__ == "__main__":
    {"validate": validate}[sys.argv[1]]()
