"""Evaluation metrics (natural prevalence) and paired cluster bootstrap."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score

EPS = 1e-6


def logloss(y, p):
    p = np.clip(p, EPS, 1 - EPS)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def top_decile(y, units, score, frac=0.10):
    n = max(1, int(round(frac * len(score))))
    idx = np.argsort(-score, kind="stable")[:n]
    ev = y[idx].sum() / max(y.sum(), 1)
    un = units[idx].sum() / max(units.sum(), 1e-9)
    return float(ev), float(un)


def scores(df: pd.DataFrame, p: np.ndarray, eu: np.ndarray) -> dict:
    y = df["y"].to_numpy()
    u = df["y_units"].to_numpy()
    exp_units = p * eu
    td_ev, _ = top_decile(y, u, p)
    _, td_un = top_decile(y, u, exp_units)
    tr = pd.DataFrame({"g": df["geoid20"].to_numpy(), "o": u, "e": exp_units}).groupby("g").sum()
    bo = pd.DataFrame({"b": df["boro"].astype(str).to_numpy(), "o": u, "e": exp_units}).groupby("b").sum()
    return dict(
        n=len(y), events=int(y.sum()), prevalence=float(y.mean()), units_obs=float(u.sum()),
        logloss=logloss(y, p), brier=float(np.mean((p - y) ** 2)),
        avg_precision=float(average_precision_score(y, p)) if y.sum() else np.nan,
        roc_auc=float(roc_auc_score(y, p)) if 0 < y.sum() < len(y) else np.nan,
        mean_p=float(p.mean()), top_decile_event_capture=td_ev, top_decile_unit_capture=td_un,
        parcel_unit_mae=float(np.mean(np.abs(exp_units - u))),
        tract_unit_mae=float(np.mean(np.abs(tr.e - tr.o))),
        tract_unit_corr=float(np.corrcoef(tr.e, tr.o)[0, 1]),
        units_pred=float(exp_units.sum()), city_bias_units=float(exp_units.sum() - u.sum()),
        **{f"bias_boro{b}": float(r.e - r.o) for b, r in bo.iterrows()},
    )


def calibration_table(y, p, bins=10) -> pd.DataFrame:
    q = pd.qcut(pd.Series(p).rank(method="first"), bins, labels=False)
    return pd.DataFrame({"bin": q, "y": y, "p": p}).groupby("bin").agg(n=("y", "size"), mean_p=("p", "mean"), obs_rate=("y", "mean")).reset_index()


def cluster_bootstrap(df: pd.DataFrame, preds: dict[str, tuple[np.ndarray, np.ndarray]], pairs: list[tuple[str, str]],
                      cluster_col="cd", reps=500, seed=0) -> pd.DataFrame:
    """Paired bootstrap over clusters: resample clusters with replacement; recompute metric differences on the
    same resampled rows for each model pair. Returns mean diff and 95% percentile interval."""
    rng = np.random.default_rng(seed)
    cl = df[cluster_col].fillna(-1).to_numpy()
    uniq, inv = np.unique(cl, return_inverse=True)
    rows_by = [np.flatnonzero(inv == k) for k in range(len(uniq))]
    y = df["y"].to_numpy()
    u = df["y_units"].to_numpy()
    g = df["geoid20"].astype(str).to_numpy()
    out = {f"{a}-{b}|{m}": [] for a, b in pairs for m in ("logloss", "brier", "avg_precision", "top_decile_event_capture", "tract_unit_mae")}

    def met(idx, p, eu):
        yy, uu, pp = y[idx], u[idx], p[idx]
        ex = pp * eu[idx]
        n = max(1, int(round(0.1 * len(idx))))
        top = np.argsort(-pp, kind="stable")[:n]
        tr = pd.DataFrame({"g": g[idx], "o": uu, "e": ex}).groupby("g").sum()
        return dict(logloss=logloss(yy, pp), brier=float(np.mean((pp - yy) ** 2)),
                    avg_precision=float(average_precision_score(yy, pp)) if yy.sum() else np.nan,
                    top_decile_event_capture=float(yy[top].sum() / max(yy.sum(), 1)),
                    tract_unit_mae=float(np.mean(np.abs(tr.e - tr.o))))

    for _ in range(reps):
        pick = rng.integers(0, len(uniq), len(uniq))
        idx = np.concatenate([rows_by[k] for k in pick])
        cache = {}
        for a, b in pairs:
            for mname in (a, b):
                if mname not in cache:
                    cache[mname] = met(idx, *preds[mname])
            for m in ("logloss", "brier", "avg_precision", "top_decile_event_capture", "tract_unit_mae"):
                out[f"{a}-{b}|{m}"].append(cache[a][m] - cache[b][m])
    res = []
    for k, v in out.items():
        pair, m = k.split("|")
        v = np.array(v, float)
        res.append(dict(pair=pair, metric=m, mean_diff=np.nanmean(v), lo95=np.nanpercentile(v, 2.5),
                        hi95=np.nanpercentile(v, 97.5), reps=len(v), clusters=len(uniq)))
    return pd.DataFrame(res)
