"""Borough recalibration of event probabilities (and size) on the latest labeled year. Protocol: docs/recalibration_protocol.md.

    python -m nychwm.recalib posthoc     # POST-HOC on the opened 2024 and 2025 windows (decides nothing)
"""
from __future__ import annotations

import json
import sys

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.special import expit, logit

from . import metrics as M
from .assemblage import attach
from .benchmark import CFG, SEED, load
from .holdout import load_holdout
from .models import GBHurdle
from .paths import OUTPUTS
from .sizefix import SizeModel

OUT = OUTPUTS / "runs" / "recalibration"
K = 50.0  # shrinkage toward the citywide value, in events
EPS = 1e-6
# target origin -> (calibration origin R, base-fit origins < R, reference fit with all contract-allowed origins)
TARGETS = {2025: (2023, [2020, 2021], [2020, 2021, 2023]), 2024: (2021, [2020], [2020, 2021])}
BOROS = ["1", "2", "3", "4", "5"]


def _shift(z, y):
    """Maximum-likelihood logit shift a with sum(sigmoid(z + a)) = sum(y)."""
    f = lambda a: expit(z + a).sum() - y.sum()
    return brentq(f, -10, 10)


def fit_calibration(cal: pd.DataFrame, p: np.ndarray, u: np.ndarray) -> dict:
    z = logit(np.clip(p, EPS, 1 - EPS))
    y = cal["y"].to_numpy()
    units = cal["y_units"].to_numpy(float)
    b = cal["boro"].astype(str).to_numpy()
    e = y == 1
    a_city = _shift(z, y)
    m_city = np.log(units[e].sum() / u[e].sum())
    out = dict(a_city=a_city, m_city=float(np.exp(m_city)), a={}, m={}, events={})
    for bb in BOROS:
        s = b == bb
        n = int(y[s].sum())
        a_b = _shift(z[s], y[s]) if n else a_city
        m_b = np.log(units[s & e].sum() / u[s & e].sum()) if n else m_city
        out["events"][bb] = n
        out["a"][bb] = float((n * a_b + K * a_city) / (n + K))
        out["m"][bb] = float(np.exp((n * m_b + K * m_city) / (n + K)))
    return out


def apply(ev: pd.DataFrame, p: np.ndarray, u: np.ndarray, cal: dict) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    z = logit(np.clip(p, EPS, 1 - EPS))
    b = ev["boro"].astype(str).to_numpy()
    ab = np.array([cal["a"].get(x, cal["a_city"]) for x in b])
    mb = np.array([cal["m"].get(x, cal["m_city"]) for x in b])
    p2 = expit(z + ab)
    return {"U": (p, u), "C1": (expit(z + cal["a_city"]), u), "C2": (p2, u), "C3": (p2, u * mb)}


def _ratios(ev, p, u):
    eu = p * u
    y = ev["y_units"].to_numpy(float)
    b = ev["boro"].astype(str).to_numpy()
    r = {"ratio_city": float(eu.sum() / y.sum())}
    for bb in BOROS:
        s = b == bb
        r[f"ratio_boro{bb}"] = float(eu[s].sum() / y[s].sum())
    return r


def _chance_band(ev, p, u, boro="3", n=2000, seed=SEED):
    """90% band of predicted/observed units if the model were exactly right (Bernoulli events, sizes fixed)."""
    rng = np.random.default_rng(seed)
    s = ev["boro"].astype(str).to_numpy() == boro
    pp, uu = p[s], u[s]
    exp = (pp * uu).sum()
    sims = np.array([(uu * (rng.random(len(pp)) < pp)).sum() for _ in range(n)])
    return [float(x) for x in np.percentile(exp / sims, [5, 95])]


def posthoc():
    OUT.mkdir(parents=True, exist_ok=True)
    ch = json.loads((OUTPUTS / "runs" / "benchmark_full" / "frozen_choices.json").read_text())["choices"]
    asm = json.loads((OUTPUTS / "runs" / "assemblage" / "asm_choice.json").read_text())
    assert asm["event"] == "M2a" and asm["size"] == "S4", asm
    full = attach(load("full"))
    evs = {2025: full[full.origin == 2025].reset_index(drop=True), 2024: attach(load_holdout("harmonized"))}
    rows, boots, cals = [], [], {}
    for target, (R, base, ref) in TARGETS.items():
        ev, calw = evs[target], full[full.origin == R].reset_index(drop=True)
        tr = full[full.origin.isin(base)]
        em, sm = GBHurdle("base+asm", ch["M2"], SEED, "M2a").fit(tr), SizeModel("S4", SEED, "base").fit(tr)
        cal = fit_calibration(calw, em.predict(calw)[0], sm.predict(calw))
        cals[target] = dict(calibration_origin=R, base_fit=base, **cal)
        preds = apply(ev, em.predict(ev)[0], sm.predict(ev), cal)
        trr = full[full.origin.isin(ref)]
        preds["Ref"] = (GBHurdle("base+asm", ch["M2"], SEED, "M2a").fit(trr).predict(ev)[0], SizeModel("S4", SEED, "base").fit(trr).predict(ev))
        for k, (p, u) in preds.items():
            rows.append(dict(target=target, variant=k, calibration_origin=R if k != "Ref" else None,
                             fit=str(base if k != "Ref" else ref), **M.scores(ev, p, u), **_ratios(ev, p, u),
                             brooklyn_chance_band=_chance_band(ev, p, u)))
        r = [x for x in rows if x["target"] == target]
        print(f"[{target}] R={R} base={base} a_city={cal['a_city']:+.3f} a_BK={cal['a']['3']:+.3f} m_BK={cal['m']['3']:.3f}  " +
              "  ".join(f"{x['variant']}: ll={x['logloss']:.5f} city={x['ratio_city']:.2f} BK={x['ratio_boro3']:.2f}" for x in r), flush=True)
        boots.append(M.cluster_bootstrap(ev, preds, [("C1", "U"), ("C2", "U"), ("C3", "U"), ("C2", "C1"), ("C2", "Ref")],
                                         "cd", CFG["uncertainty"]["reps"], SEED).assign(target=target))
    pd.DataFrame(rows).to_csv(OUT / "posthoc_scores.csv", index=False)
    pd.concat(boots, ignore_index=True).to_csv(OUT / "posthoc_bootstrap.csv", index=False)
    (OUT / "calibration_params.json").write_text(json.dumps(cals, indent=2))
    print(pd.concat(boots)[lambda d: d.metric == "logloss"].round(6).to_string())


if __name__ == "__main__":
    {"posthoc": posthoc}[sys.argv[1]]()
