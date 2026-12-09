"""Model zoo for the parcel development benchmark. Every transformer is fit on training rows only."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import sparse
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression, Ridge

NUMERIC = [
    "lotarea", "bldgarea", "resarea", "comarea", "numbldgs", "numfloors", "unitsres", "unitstotal", "lotfront",
    "lotdepth", "builtfar", "residfar", "commfar", "facilfar", "assessland", "assesstot", "bldg_age",
    "res_capacity_sqft", "unused_res_sqft", "far_gap", "far_util", "land_share", "assess_land_psf", "units_per_kft",
    "r_level", "blk_nb_permits_3y", "blk_nb_units_3y", "blk_demo_permits_3y", "tract_nb_permits_3y",
    "tract_nb_units_3y", "acs_renter_share", "acs_vacancy", "acs_rent_vac", "acs_med_rent", "acs_med_income",
    "acs_med_value", "acs_med_year_built", "acs_hu", "x_ft", "y_ft",
]
BOOL = ["vacant_no_bldg", "has_overlay", "has_spdist", "has_ltdheight", "splitzone", "histdist", "landmark",
        "edesig", "condo", "irregular"]
CATEG = ["boro", "landuse", "bldgclass1", "zonedist1", "zone_family", "ownertype", "lottype"]
PIPELINE = ["pl_nb_filed_pending", "pl_demo_recent"]
AI = ["ai_far_base", "ai_far_max_asofright", "ai_far_affordable_max", "ai_far_gap_vs_pluto", "ai_unused_sqft_max",
      "ai_supported", "ai_unsupported_special", "ai_equiv_r_level"]
ASM = ["asm_owner_block_lots", "asm_owner_block_area", "asm_owner_block_cap", "asm_owner_block_vacant",
       "asm_owner_city_lots", "asm_recent_app", "asm_years_since_app", "asm_block_recent_app"]  # docs/assemblage_protocol.md
SKEW = {"lotarea", "bldgarea", "resarea", "comarea", "assessland", "assesstot", "res_capacity_sqft",
        "unused_res_sqft", "assess_land_psf", "units_per_kft", "blk_nb_units_3y", "tract_nb_units_3y", "acs_hu",
        "acs_med_value", "acs_med_income", "unitsres", "unitstotal", "ai_unused_sqft_max", "numbldgs",
        "blk_nb_permits_3y", "tract_nb_permits_3y", "blk_demo_permits_3y", "lotfront", "lotdepth",
        "asm_owner_block_area", "asm_owner_block_cap", "asm_owner_city_lots"}


def feature_lists(feature_set: str) -> tuple[list[str], list[str], list[str]]:
    num, bol, cat = list(NUMERIC), list(BOOL), list(CATEG)
    if "pipeline" in feature_set:
        num += PIPELINE
    if "ai" in feature_set.split("+"):
        num += AI
    if "asm" in feature_set.split("+"):
        num += ASM
    return num, bol, cat


# ----------------------------------------------------------------------------- M0
class M0Rates:
    """Training-period event rate by (borough x zoning family x vacant flag), empirical-Bayes shrinkage toward
    the borough rate; units per event shrunk toward the borough mean."""

    name = "M0"

    def __init__(self, k_lots: float = 2000.0, k_events: float = 5.0):
        self.k_lots, self.k_events = k_lots, k_events

    @staticmethod
    def _cell(df):
        return df["boro"].astype(str) + "|" + df["zone_family"].astype(str) + "|" + df["vacant_no_bldg"].astype(str)

    def fit(self, df: pd.DataFrame):
        c = self._cell(df)
        b = df["boro"].astype(str)
        br = df.groupby(b)["y"].mean()
        bu = df[df.y == 1].groupby(b[df.y == 1])["y_units"].mean()
        g = df.assign(cell=c, b=b).groupby("cell").agg(n=("y", "size"), e=("y", "sum"), u=("y_units", "sum"), b=("b", "first"))
        g["rate"] = (g.e + self.k_lots * g.b.map(br)) / (g.n + self.k_lots)
        g["upe"] = (g.u + self.k_events * g.b.map(bu)) / (g.e + self.k_events)
        self.tab, self.br, self.bu = g, br, bu
        self.global_rate, self.global_upe = df.y.mean(), df.loc[df.y == 1, "y_units"].mean()
        return self

    def predict(self, df):
        c = self._cell(df)
        b = df["boro"].astype(str)
        p = c.map(self.tab["rate"]).fillna(b.map(self.br)).fillna(self.global_rate).to_numpy(float)
        u = c.map(self.tab["upe"]).fillna(b.map(self.bu)).fillna(self.global_upe).to_numpy(float)
        return p, u


# ----------------------------------------------------------------------------- shared preprocessing
class Prep:
    """Train-only preprocessing. Linear: log1p skewed, median impute + missing flags, standardize, one-hot
    (min frequency). Trees: raw numeric (NaN kept), categories integer-coded with rare levels pooled."""

    def __init__(self, num, bol, cat, min_cat=200, max_levels=250):
        self.num, self.bol, self.cat, self.min_cat, self.max_levels = num, bol, cat, min_cat, max_levels

    def fit(self, df):
        X = self._num(df)
        self.med = X.median()
        Xi = X.fillna(self.med)
        self.mu, self.sd = Xi.mean(), Xi.std().replace(0, 1)
        self.levels = {}
        for c in self.cat:
            vc = df[c].astype(str).value_counts()
            keep = vc[vc >= self.min_cat].index[: self.max_levels - 2].tolist()
            self.levels[c] = keep
        return self

    def _num(self, df):
        X = df[self.num].astype(float).copy()
        for c in self.num:
            if c in SKEW:
                X[c] = np.sign(X[c]) * np.log1p(np.abs(X[c]))
        return X

    def linear(self, df):
        X = self._num(df)
        miss = X.isna().astype(float).add_suffix("_na")
        Xs = (X.fillna(self.med) - self.mu) / self.sd
        blocks = [sparse.csr_matrix(Xs.to_numpy()), sparse.csr_matrix(miss.to_numpy()),
                  sparse.csr_matrix(df[self.bol].astype(float).to_numpy())]
        for c in self.cat:
            v = df[c].astype(str)
            codes = pd.Categorical(v.where(v.isin(self.levels[c]), "__OTHER__"), categories=self.levels[c] + ["__OTHER__"]).codes
            blocks.append(sparse.csr_matrix((np.ones(len(v)), (np.arange(len(v)), codes)), shape=(len(v), len(self.levels[c]) + 1)))
        return sparse.hstack(blocks).tocsr()

    def tree(self, df):
        X = df[self.num].astype(float).copy()
        for c in self.bol:
            X[c] = df[c].astype(float)
        for c in self.cat:
            v = df[c].astype(str)
            X[c] = pd.Categorical(v.where(v.isin(self.levels[c]), "__OTHER__"), categories=self.levels[c] + ["__OTHER__"]).codes
        return X

    @property
    def cat_mask(self):
        return [False] * (len(self.num) + len(self.bol)) + [True] * len(self.cat)


def duan(resid: np.ndarray) -> float:
    return float(np.mean(np.exp(resid)))


# ----------------------------------------------------------------------------- M1
class M1Hurdle:
    name = "M1"

    def __init__(self, feature_set="base", C=0.1, alpha=10.0, seed=0):
        self.fs, self.C, self.alpha, self.seed = feature_set, C, alpha, seed

    def fit(self, df):
        self.prep = Prep(*feature_lists(self.fs)).fit(df)
        X = self.prep.linear(df)
        self.clf = LogisticRegression(C=self.C, max_iter=2000, solver="lbfgs")
        self.clf.fit(X, df["y"].to_numpy())
        pos = df["y"].to_numpy() == 1
        yl = np.log1p(df.loc[pos, "y_units"].to_numpy())
        self.reg = Ridge(alpha=self.alpha).fit(X[pos], yl)
        self.smear = duan(yl - self.reg.predict(X[pos]))
        return self

    def predict(self, df):
        X = self.prep.linear(df)
        p = self.clf.predict_proba(X)[:, 1]
        u = np.clip(np.exp(self.reg.predict(X)) * self.smear - 1, 1, None)
        return p, u


# ----------------------------------------------------------------------------- M2 / M3
class GBHurdle:
    def __init__(self, feature_set="base", params=None, seed=0, name="M2"):
        self.fs, self.params, self.seed, self.name = feature_set, dict(params or {}), seed, name

    def fit(self, df):
        self.prep = Prep(*feature_lists(self.fs)).fit(df)
        X = self.prep.tree(df)
        self.clf = HistGradientBoostingClassifier(
            categorical_features=self.prep.cat_mask, early_stopping=True, validation_fraction=0.1,
            n_iter_no_change=30, random_state=self.seed, **self.params)
        self.clf.fit(X, df["y"].to_numpy())
        pos = df["y"].to_numpy() == 1
        yl = np.log1p(df.loc[pos, "y_units"].to_numpy())
        self.reg = HistGradientBoostingRegressor(
            categorical_features=self.prep.cat_mask, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=20,
            l2_regularization=1.0, max_iter=300, early_stopping=True, validation_fraction=0.15, n_iter_no_change=30,
            random_state=self.seed)
        self.reg.fit(X[pos], yl)
        self.smear = duan(yl - self.reg.predict(X[pos]))
        return self

    def predict(self, df):
        X = self.prep.tree(df)
        p = self.clf.predict_proba(X)[:, 1]
        u = np.clip(np.exp(self.reg.predict(X)) * self.smear - 1, 1, None)
        return p, u
