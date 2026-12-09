"""WS1 pipeline: dated inherited-pipeline inventories, stage/age life tables, delivery schedule, delivery backtests and the
2025 completion reconciliation.

    python -m nychwm.pipeline build        # inventories + transitions.json + delivery_schedule.json (engine interface)
    python -m nychwm.pipeline backtest     # registry R3: as-of snapshots 20q2, 20q4, 22q2, 24q2 (+ 25-01-01 reconstruction)
    python -m nychwm.pipeline reconcile    # 2025 completions vs the phase-1 baseline universe

Conventions (all outputs carry them):
* job universe: Housing Database jobs that add Class A units: New Building (NB, ClassAProp >= 1, deduplicated with the
  phase-1 rule) and Alteration type I (A1) with ClassANet > 0. Demolitions are losses and are reported separately.
* units: `units_gross` = ClassAProp for NB, ClassANet for A1 (gross additions); `units_net` = ClassANet (NB: equals
  ClassAProp unless the record has existing units). Completion = first certificate of occupancy (DCP's DateComplt), the
  same convention as DCP's official CompYYYY series, which counts a job's whole ClassANet in the year of its first CO.
  Later temporary/final COs are not dated in the project file, so units completing after the first CO are not tracked
  separately (stated approximation; phased multi-building projects ARE tracked, job by job).
* stages at an as-of date S: `filed` (filed <= S, no permit by S), `permitted` (first partial permit <= S, no first CO by
  S), `partially_completed` (project level: some buildings of a multi-job project have a first CO, others do not).
* life tables are piecewise-constant hazards on annual age intervals (age = years since stage entry), units-weighted,
  estimated from calendar exposure inside a window [W0, C] only: right censoring at the release cutoff C and delayed
  entry at W0 are exact (exposure counts only time inside the window). Competing exits: advance/complete vs lapse
  (withdrawn: status 9 with last-update date as the lapse date proxy; inactive jobs likewise). Jobs filed before
  2010-01-01 are excluded from estimation because the database keeps them only if completed (left truncation by outcome).
"""
from __future__ import annotations

import io
import json
import sys
import zipfile

import numpy as np
import pandas as pd

from .panel import dedupe_nb, qualifying_nb
from .paths import OUTPUTS, PROCESSED, RAW

OUT = OUTPUTS / "phase2" / "pipeline"
OUT.mkdir(parents=True, exist_ok=True)
BENCH = OUTPUTS / "phase2" / "benchmarks"
BENCH.mkdir(parents=True, exist_ok=True)

# release -> (processed file, data cutoff). Publication follows the cutoff by ~2-3 months (DCP revision tab).
RELEASES = {"20q2": ("20q2_full", "2020-06-30"), "20q4": ("20q4_full", "2020-12-31"),
            "22q2": ("22q2_full", "2022-06-30"), "24q2": ("24q2_full", "2024-06-30"),
            "26q2": ("26q2_project", "2026-06-30")}
SIZE_BANDS = [0, 2, 9, 49, 99, 1e9]
SIZE_LABELS = ["1-2", "3-9", "10-49", "50-99", "100+"]
MAX_AGE = 10                 # ages >= 10 pooled in the last interval
EST_START = pd.Timestamp("2010-01-01")
WINDOW_YEARS = 5             # period life table window length
BORO_FIPS = {"1": "061", "2": "005", "3": "047", "4": "081", "5": "085"}


# ----------------------------------------------------------------------------- universe
def inactive_jobs_26q2() -> set:
    """Jobs in the 'inactive included' file but not in DCP's active file (DCP excludes them from official counts)."""
    with zipfile.ZipFile(next((RAW / "hdb_26q2_full").glob("*.zip"))) as z:
        post = pd.read_csv(io.TextIOWrapper(z.open("HousingDB_post2010.csv"), encoding="latin-1"), dtype=str, usecols=["Job_Number"])
    allj = pd.read_parquet(PROCESSED / "hdb_26q2_project.parquet", columns=["job_number"])
    return set(allj.job_number) - set(post.Job_Number)


def geoid20_from_bct(bct: pd.Series) -> pd.Series:
    b = bct.astype("string").str.replace(r"\.0$", "", regex=True)
    ok = b.str.len() == 7
    return ("36" + b.str[0].map(BORO_FIPS) + b.str[1:]).where(ok)


def universe(release: str = "26q2") -> pd.DataFrame:
    """Unit-adding jobs (NB deduplicated with the phase-1 rule + A1 with ClassANet > 0) from one release."""
    fname, cutoff = RELEASES[release]
    h = pd.read_parquet(PROCESSED / f"hdb_{fname}.parquet")
    nb, dups = dedupe_nb(qualifying_nb(h))
    a1 = h[(h.job_type == "Alteration") & (h.classanet.fillna(0) > 0)].copy()
    u = pd.concat([nb.assign(jt="NB"), a1.assign(jt="A1")], ignore_index=True)
    u["units_gross"] = np.where(u.jt == "NB", u.classaprop, u.classanet).astype(float)
    u["units_net"] = u.classanet.fillna(u.classaprop).astype(float)
    u["size_band"] = pd.cut(u.units_gross, SIZE_BANDS, labels=SIZE_LABELS).astype(str)
    u["withdrawn"] = u.job_status.astype(str).str.startswith("9")
    u["inactive"] = False
    if release == "26q2":
        u["inactive"] = u.job_number.isin(inactive_jobs_26q2()) & ~u.withdrawn & u.datecomplt.isna()
    # lapse date proxy: last DOB update for withdrawn / inactive jobs
    u["lapse_date"] = u.datelstupd.where(u.withdrawn | u.inactive)
    for c in ["hpd_id", "hpdaffrdbl", "geoid20"]:
        if c not in u:
            u[c] = np.nan
    u["cutoff"] = pd.Timestamp(cutoff)
    u["release"] = release
    u["n_dups_dropped"] = 0
    if len(dups):
        nd = dups.groupby("dup_of").size()
        u.loc[u.jt == "NB", "n_dups_dropped"] = u.loc[u.jt == "NB", "job_number"].map(nd).fillna(0).astype(int).values
    if "bct2020" in u and u["geoid20"].isna().all():
        u["geoid20"] = geoid20_from_bct(u["bct2020"])
    return u


# ----------------------------------------------------------------------------- life tables
def _exposure(entry_age, exit_age, w, events_mask, nbin=MAX_AGE + 1):
    """Units-weighted exposure (unit-years) and events per annual age interval; last interval open-ended."""
    expo = np.zeros(nbin)
    ev = np.zeros(nbin)
    for k in range(nbin):
        lo = k
        hi = k + 1 if k < nbin - 1 else np.inf
        t = np.clip(np.minimum(exit_age, hi) - np.maximum(entry_age, lo), 0, None)
        expo[k] = (t * w).sum()
        in_k = (exit_age >= lo) & (exit_age < hi) & (exit_age > entry_age)
        ev[k] = (w * (events_mask & in_k)).sum()
    return expo, ev


def life_table(j: pd.DataFrame, start_col: str, adv_col: str, C: pd.Timestamp, window_years: int = WINDOW_YEARS,
               min_start: pd.Timestamp = EST_START) -> dict:
    """Piecewise-exponential competing-risk life table for one stage.

    j: jobs that entered the stage (start_col not null). adv_col: date of the advancing exit (permit for `filed`, first CO
    for `permitted`). Lapse = lapse_date. Exposure counted only inside [C - window, C] (delayed entry + right censoring)."""
    W0 = max(C - pd.DateOffset(years=window_years), min_start)
    j = j[j[start_col].notna() & (j[start_col] <= C) & (j["datefiled"] >= min_start)].copy()
    s = j[start_col]
    adv = j[adv_col].where(j[adv_col] <= C)
    lap = j["lapse_date"].where((j["lapse_date"] <= C) & adv.isna())
    end = pd.concat([adv, lap], axis=1).min(axis=1).fillna(C)
    end = end.where(end >= s, s)  # data errors (exit before entry) -> zero exposure
    j = j[end > W0]
    s, adv, lap, end = s[j.index], adv[j.index], lap[j.index], end[j.index]
    yr = lambda d: (d - s).dt.days.to_numpy(float) / 365.25
    entry_age = np.maximum(0.0, ((W0 - s).dt.days.to_numpy(float) / 365.25))
    exit_age = yr(end)
    w = j["units_gross"].to_numpy(float)
    is_adv = adv.notna().to_numpy() & (adv == end).to_numpy()
    is_lap = lap.notna().to_numpy() & ~is_adv
    expo, e_adv = _exposure(entry_age, exit_age, w, is_adv)
    _, e_lap = _exposure(entry_age, exit_age, w, is_lap)
    jobs_expo, _ = _exposure(entry_age, exit_age, np.ones_like(w), is_adv)
    lam_a = np.divide(e_adv, expo, out=np.zeros_like(expo), where=expo > 0)
    lam_l = np.divide(e_lap, expo, out=np.zeros_like(expo), where=expo > 0)
    lam = lam_a + lam_l
    q = 1 - np.exp(-lam)                       # annual exit probability
    q_adv = np.where(lam > 0, q * lam_a / np.where(lam > 0, lam, 1), 0.0)
    q_lap = q - q_adv
    return dict(window=[str(W0.date()), str(C.date())], ages=list(range(MAX_AGE)) + [f"{MAX_AGE}+"],
                hazard_advance=q_adv.tolist(), hazard_lapse=q_lap.tolist(),
                exposure_unit_years=expo.tolist(), exposure_job_years=jobs_expo.tolist(),
                events_advance_units=e_adv.tolist(), events_lapse_units=e_lap.tolist(), n_jobs=int(len(j)))


def cohort_schedule(lt: dict, horizon: int = 10) -> dict:
    """New stage-entry cohort -> share of units exiting by advance / lapse in age interval k; survival conserved."""
    qa, ql = np.array(lt["hazard_advance"]), np.array(lt["hazard_lapse"])
    S = 1.0
    adv, lap = [], []
    for k in range(horizon + 1):
        i = min(k, len(qa) - 1)
        adv.append(S * qa[i])
        lap.append(S * ql[i])
        S = S * (1 - qa[i] - ql[i])
    return dict(advance_by_age=adv, lapse_by_age=lap, open_after=S,
                mass_check=float(sum(adv) + sum(lap) + S))


def transitions(u: pd.DataFrame, C: pd.Timestamp, window_years: int = WINDOW_YEARS) -> dict:
    out = {"definition": "annual exit probabilities by stage, job type and size band; age = years since stage entry; "
                         "units-weighted; piecewise-exponential competing risks; exposure only inside the window "
                         "(right censoring at the release cutoff, delayed entry at the window start)",
           "cutoff": str(C.date()), "window_years": window_years, "stages": {}}
    for stage, start_col, adv_col in [("filed", "datefiled", "datepermit"), ("permitted", "datepermit", "datecomplt")]:
        st = {}
        for jt in ["NB", "A1"]:
            g = u[u.jt == jt]
            st[f"{jt}|all"] = life_table(g, start_col, adv_col, C, window_years)
            for b in SIZE_LABELS:
                gb = g[g.size_band == b]
                if len(gb) >= 30:
                    st[f"{jt}|{b}"] = life_table(gb, start_col, adv_col, C, window_years)
        out["stages"][stage] = st
    return out


def hazards_for(tr: dict, stage: str, jt: str, band: str) -> dict:
    s = tr["stages"][stage]
    return s.get(f"{jt}|{band}") or s[f"{jt}|all"]


# ----------------------------------------------------------------------------- inventory
def stage_at(u: pd.DataFrame, S: pd.Timestamp, use_release_status: bool) -> pd.Series:
    """Job stage at S. With use_release_status the release's own status/withdrawal info is used (as-of snapshot);
    otherwise dates only (retrospective reconstruction from a later release)."""
    filed = u.datefiled <= S
    permitted = u.datepermit.notna() & (u.datepermit <= S)
    complete = u.datecomplt.notna() & (u.datecomplt <= S)
    lapsed = u.lapse_date.notna() & (u.lapse_date <= S) & ~complete
    stg = pd.Series("not_yet", index=u.index)
    stg[filed] = "filed"
    stg[permitted] = "permitted"
    stg[complete] = "complete"
    stg[lapsed] = "lapsed"
    if use_release_status:
        stg[u.withdrawn & ~complete] = "lapsed"
    return stg


def inventory(u: pd.DataFrame, S: pd.Timestamp, use_release_status: bool, projects: pd.DataFrame | None = None) -> pd.DataFrame:
    """Jobs alive in the pipeline at S, with project ids; project-level partial completion flagged."""
    u = u.copy()
    u["stage"] = stage_at(u, S, use_release_status)
    if projects is not None:
        u = u.merge(projects[["job_number", "project_id", "link_confidence"]], on="job_number", how="left")
    if "project_id" not in u:
        u["project_id"] = "J" + u.job_number.astype(str)
        u["link_confidence"] = "job_only"
    u["project_id"] = u["project_id"].fillna("J" + u.job_number.astype(str))
    proj_done = u[u.stage == "complete"].groupby("project_id").units_gross.sum()
    alive = u[u.stage.isin(["filed", "permitted"])].copy()
    alive["stage_entry_date"] = np.where(alive.stage == "permitted", alive.datepermit, alive.datefiled)
    alive["stage_entry_date"] = pd.to_datetime(alive["stage_entry_date"])
    alive["age_years"] = ((S - alive.stage_entry_date).dt.days / 365.25).astype(float)
    alive["project_units_completed_to_date"] = alive.project_id.map(proj_done).fillna(0.0)
    alive["project_stage"] = np.where(alive.project_units_completed_to_date > 0, "partially_completed", alive.stage)
    alive["asof"] = S
    return alive


def project_rows(alive: pd.DataFrame) -> pd.DataFrame:
    """Interface table: one row per deduplicated economic project alive at the as-of date."""
    def bbls(x):
        return sorted(set(x.dropna().astype(str)))
    g = alive.sort_values("units_gross", ascending=False).groupby("project_id")
    out = g.agg(bbls=("bbl", bbls), bbl_primary=("bbl", "first"), geoid20=("geoid20", "first"),
                boro=("boro", "first"), stage=("project_stage", "first"),
                stage_entry_date=("stage_entry_date", "min"), age_years=("age_years", "max"),
                units_proposed=("units_gross", "sum"), units_net=("units_net", "sum"),
                units_completed_to_date=("project_units_completed_to_date", "first"),
                job_type=("jt", lambda x: "+".join(sorted(set(x)))), n_jobs=("job_number", "size"),
                jobs=("job_number", lambda x: list(x)), hpd_affordable=("hpdaffrdbl", "sum"),
                link_confidence=("link_confidence", "first"), size_band=("size_band", "first"),
                asof=("asof", "first")).reset_index()
    # stage of the remaining (not yet complete) units: the least advanced remaining job
    rem_stage = alive.groupby("project_id").stage.agg(lambda x: "filed" if (x == "filed").all() else "permitted")
    out["remaining_stage"] = out.project_id.map(rem_stage)
    out["stage"] = np.where(out.stage == "partially_completed", "partially_completed", out.remaining_stage)
    hpd = alive.groupby("project_id").hpd_id.apply(lambda x: x.notna().any()) if "hpd_id" in alive else None
    out["tenure_hint"] = np.where(out.project_id.map(hpd).fillna(False), "HPD-financed (affordable; mostly rental)", "unknown") if hpd is not None else "unknown"
    return out


# ----------------------------------------------------------------------------- projection
def project_inherited(alive: pd.DataFrame, tr: dict, years: int = 3) -> pd.DataFrame:
    """Expected first-CO units from an inventory in each of the next `years` years (life-table model).
    Filed jobs pass through the permitted stage (permit hazard, then permitted-age-0 completion hazards); mass conserved."""
    rows = []
    for _, r in alive.iterrows():
        jt, band = r.jt, r.size_band
        hp = hazards_for(tr, "permitted", jt, band)
        qa, ql = np.array(hp["hazard_advance"]), np.array(hp["hazard_lapse"])
        w = r.units_gross
        out = np.zeros(years)
        if r.stage == "permitted":
            a = int(min(np.floor(r.age_years), MAX_AGE))
            S = 1.0
            for t in range(years):
                i = min(a + t, MAX_AGE)
                out[t] = S * qa[i]
                S *= 1 - qa[i] - ql[i]
        else:  # filed: annual permit probability, then completion clock starts (at permit-age 0 mid-year approx.)
            hf = hazards_for(tr, "filed", jt, band)
            fa, fl = np.array(hf["hazard_advance"]), np.array(hf["hazard_lapse"])
            a = int(min(np.floor(r.age_years), MAX_AGE))
            Sf = 1.0
            permitted_mass = np.zeros(years)   # mass permitted in year t
            for t in range(years):
                i = min(a + t, MAX_AGE)
                permitted_mass[t] = Sf * fa[i]
                Sf *= 1 - fa[i] - fl[i]
            for t0 in range(years):
                S = permitted_mass[t0]
                for t in range(t0, years):
                    k = t - t0
                    out[t] += S * qa[k]
                    S *= 1 - qa[k] - ql[k]
        rows.append(out * w)
    a = np.array(rows) if rows else np.zeros((0, years))
    return pd.DataFrame(a, index=alive.index, columns=[f"y{t + 1}" for t in range(years)])


def phase1_lag(u: pd.DataFrame, C: pd.Timestamp) -> np.ndarray:
    """Phase-1 lag method (audits.completion_timing) re-estimated on data available at C: NB cohorts permitted
    2012..C with full k-year follow-up; h[k] = share of units with first CO in year k (k = 1..8)."""
    nb = u[(u.jt == "NB") & u.datepermit.between("2012-01-01", C)].copy()
    t = (nb.datecomplt.where(nb.datecomplt <= C) - nb.datepermit).dt.days / 365.25
    fu = (C - nb.datepermit).dt.days / 365.25
    a = []
    for k in range(1, 9):
        g = fu >= k
        if g.sum() < 30:
            break
        a.append(nb.loc[g & (t <= k), "classaprop"].sum() / nb.loc[g, "classaprop"].sum())
    a = np.array(a)
    inc = np.clip(np.diff(np.concatenate([[0.0], a])), 0, None)
    h = np.zeros(21)
    h[1:1 + len(inc)] = inc
    return h


def project_phase1(alive: pd.DataFrame, h: np.ndarray, S: pd.Timestamp, years: int = 3) -> pd.DataFrame:
    """Exactly the phase-1 simulator rule: only NB permitted within 5 years before S; age = floor days/365;
    completion in year t = units * h[a+t+1] / (1 - F[a])."""
    F = np.cumsum(h)
    p = alive[(alive.jt == "NB") & (alive.stage == "permitted") & (alive.datepermit >= S - pd.DateOffset(years=5))]
    out = np.zeros((len(p), years))
    age = ((S - p.datepermit).dt.days // 365).astype(int).to_numpy()
    u = p.units_gross.to_numpy(float)
    for t in range(years):
        k = age + t + 1
        ok = k < len(h)
        den = np.maximum(1e-9, 1 - F[np.minimum(age, len(F) - 1)])
        out[ok, t] = u[ok] * h[k[ok]] / den[ok]
    return pd.DataFrame(out, index=p.index, columns=[f"y{t + 1}" for t in range(years)])


# ----------------------------------------------------------------------------- monthly projection (engine timing)
def _monthly_rates(lt: dict) -> tuple[np.ndarray, np.ndarray]:
    """Constant-within-interval monthly exit probabilities implied by the annual competing-risk probabilities."""
    qa, ql = np.array(lt["hazard_advance"]), np.array(lt["hazard_lapse"])
    q = np.clip(qa + ql, 0, 1 - 1e-12)
    qm = 1 - (1 - q) ** (1 / 12)
    share_a = np.divide(qa, q, out=np.zeros_like(q), where=q > 0)
    return qm * share_a, qm * (1 - share_a)


def project_monthly(stage: str, age_months: int, months: int, hp: dict, hf: dict | None) -> np.ndarray:
    """Completion mass per month (share of the job's units) for a job in `stage` at age `age_months`."""
    ma, ml = _monthly_rates(hp)
    out = np.zeros(months)
    if stage == "permitted":
        S = 1.0
        for t in range(months):
            i = min((age_months + t) // 12, MAX_AGE)
            out[t] = S * ma[i]
            S *= 1 - ma[i] - ml[i]
        return out
    fa, fl = _monthly_rates(hf)
    Sf = 1.0
    perm = np.zeros(months)
    for t in range(months):
        i = min((age_months + t) // 12, MAX_AGE)
        perm[t] = Sf * fa[i]
        Sf *= 1 - fa[i] - fl[i]
    # completion clock starts at permit (age 0)
    kern = np.zeros(months)
    S = 1.0
    for t in range(months):
        i = min(t // 12, MAX_AGE)
        kern[t] = S * ma[i]
        S *= 1 - ma[i] - ml[i]
    return np.convolve(perm, kern)[:months]


def calendar_schedule(lt: dict, years: int = 15) -> dict:
    """Share of a NEW permitted cohort's units completed k calendar years after the permit year (k = 0..years),
    permits assumed uniform over the permit year; lapses are the residual."""
    out = np.zeros(years + 1)
    for m in range(12):
        prof = project_monthly("permitted", 0, (years + 1) * 12, lt, None)
        for t, v in enumerate(prof):
            k = (m + t) // 12
            if k <= years:
                out[k] += v / 12
    return {str(k): float(v) for k, v in enumerate(out)}


def inherited_deliveries(alive: pd.DataFrame, tr: dict, S: pd.Timestamp, last_year: int = 2040) -> pd.DataFrame:
    """Expected first-CO units from the inventory at S by calendar year (S's year = the remainder of that year)."""
    months = (last_year - S.year) * 12 + (12 - S.month)
    rows = []
    for (stage, jt, band, am), g in alive.assign(am=(alive.age_years * 12).astype(int).clip(lower=0)).groupby(
            ["stage", "jt", "size_band", "am"]):
        prof = project_monthly(stage, int(am), months, hazards_for(tr, "permitted", jt, band),
                               hazards_for(tr, "filed", jt, band) if stage == "filed" else None)
        yrs = np.array([(S.year * 12 + S.month - 1 + t + 1) // 12 for t in range(months)])
        byy = pd.Series(prof).groupby(yrs).sum()
        tg = g.groupby(g.geoid20.fillna("unknown")).units_gross.sum()
        for y, sh in byy.items():
            for geo, w in tg.items():
                rows.append((geo, int(y), stage, float(w * sh)))
    d = pd.DataFrame(rows, columns=["geoid20", "year", "stage", "u"])
    d = d.pivot_table(index=["geoid20", "year"], columns="stage", values="u", aggfunc="sum", fill_value=0.0).reset_index()
    for c in ["filed", "permitted"]:
        if c not in d:
            d[c] = 0.0
    d = d.rename(columns={"filed": "expected_units_from_filed", "permitted": "expected_units_from_permitted"})
    d["expected_units"] = d.expected_units_from_filed + d.expected_units_from_permitted
    d.columns.name = None
    return d[["geoid20", "year", "expected_units", "expected_units_from_permitted", "expected_units_from_filed"]]


# ----------------------------------------------------------------------------- build (interface files)
def build():
    from .projects import build_projects
    u = universe("26q2")
    C = pd.Timestamp(RELEASES["26q2"][1])
    proj = build_projects(u)
    tr = transitions(u, C)
    (OUT / "transitions.json").write_text(json.dumps(tr, indent=1))
    # delivery schedule for a newly permitted cohort (units-weighted by the recent size mix of new NB permits)
    sched = {"definition": "share of a newly permitted cohort's units with first CO in age interval k = [k, k+1) years "
                           "after the first permit (k=0..10), and share lapsing; computed from the permitted-stage life "
                           "table (right-censored, period window); `phase1_compatible_by_year` re-indexes k -> k+1 like "
                           "outputs/audits/completion_lag_distribution.json", "cutoff": str(C.date()), "by_type_size": {}}
    for jt in ["NB", "A1"]:
        for key in [f"{jt}|all"] + [f"{jt}|{b}" for b in SIZE_LABELS]:
            if key in tr["stages"]["permitted"]:
                sched["by_type_size"][key] = cohort_schedule(tr["stages"]["permitted"][key])
    recent = u[(u.jt == "NB") & u.datepermit.between(C - pd.DateOffset(years=3), C)]
    mix = recent.groupby("size_band").units_gross.sum()
    mix = mix / mix.sum()
    comp = np.zeros(11)
    lap = np.zeros(11)
    for b, sh in mix.items():
        cs = sched["by_type_size"].get(f"NB|{b}", sched["by_type_size"]["NB|all"])
        comp += sh * np.array(cs["advance_by_age"])
        lap += sh * np.array(cs["lapse_by_age"])
    sched["NB_recent_mix"] = dict(size_mix={k: float(v) for k, v in mix.items()}, advance_by_age=comp.tolist(),
                                  lapse_by_age=lap.tolist(), open_after=float(1 - comp.sum() - lap.sum()),
                                  phase1_compatible_by_year={str(k + 1): float(v) for k, v in enumerate(comp)})
    # engine key: calendar-year offsets from the permit year, recent NB size mix, unconditional (lapse = residual)
    cal = np.zeros(16)
    for b, sh in mix.items():
        lt = tr["stages"]["permitted"].get(f"NB|{b}", tr["stages"]["permitted"]["NB|all"])
        cal += sh * np.array(list(calendar_schedule(lt, 15).values()))
    sched["share_completed_by_year"] = {str(k): float(v) for k, v in enumerate(cal)}
    sched["share_completed_by_year_note"] = (
        "k = calendar years after the permit year (k=0: same calendar year; permits uniform within the year); "
        "unconditional on survival: 1 - sum = lapsed/withdrawn/inactive or still open after 15 years. Hazards: "
        "permitted-stage life tables by NB size band (ages >= 10 pooled), period window "
        f"{tr['stages']['permitted']['NB|all']['window'][0]}..{tr['stages']['permitted']['NB|all']['window'][1]}, right-censored at "
        "the release cutoff, delayed entry at the window start; weighted by the size mix of NB units permitted in the last 3 years")
    sched["share_completed_by_year_sum"] = float(cal.sum())
    (OUT / "delivery_schedule.json").write_text(json.dumps(sched, indent=1))
    # inventories: as-of snapshots from each release (release status), plus dated reconstructions from 26q2
    meta = []
    for rel, (fname, cut) in RELEASES.items():
        ur = u if rel == "26q2" else universe(rel)
        if rel != "26q2":
            g = ur.merge(u[["job_number", "geoid20"]], on="job_number", how="left", suffixes=("_x", ""))
            ur["geoid20"] = g["geoid20"].values
        S = pd.Timestamp(cut)
        alive = inventory(ur, S, use_release_status=True, projects=proj)
        alive.to_parquet(OUT / f"inventory_jobs_{rel}.parquet", index=False)
        pr = project_rows(alive)
        pr.to_parquet(OUT / f"inventory_{rel}.parquet", index=False)
        if rel == "26q2":
            pr.to_parquet(OUT / "inventory_2026-06-30.parquet", index=False)
            inh = inherited_deliveries(alive, tr, S, 2040)
            inh.to_parquet(OUT / "inherited_deliveries_2026.parquet", index=False)
            print("inherited deliveries by year:", inh.groupby("year").expected_units.sum().round(0).to_dict())
        meta.append(dict(asof=cut, source=f"as-of release {rel}", jobs=len(alive), projects=len(pr),
                         units_by_stage=pr.groupby("stage").units_proposed.sum().round(0).to_dict()))
    for S in ["2025-01-01", "2026-01-01"]:
        S = pd.Timestamp(S)
        alive = inventory(u, S, use_release_status=False, projects=proj)
        tag = f"recon_{S.date()}"
        alive.to_parquet(OUT / f"inventory_jobs_{tag}.parquet", index=False)
        pr = project_rows(alive)
        pr.to_parquet(OUT / f"inventory_{tag}.parquet", index=False)
        meta.append(dict(asof=str(S.date()), source="retrospective reconstruction from 26q2.1 dates (later withdrawals "
                         "known; not what was public at the date)", jobs=len(alive), projects=len(pr),
                         units_by_stage=pr.groupby("stage").units_proposed.sum().round(0).to_dict()))
    (OUT / "inventory_meta.json").write_text(json.dumps(meta, indent=1, default=str))
    print(json.dumps(meta, indent=1, default=str))
    s = sched["NB_recent_mix"]
    print("NB recent-mix delivery by age:", np.round(s["advance_by_age"], 3), "lapse", round(sum(s["lapse_by_age"]), 3), "open", round(s["open_after"], 3))


# ----------------------------------------------------------------------------- backtest (registry R3)
def _actual_inherited(alive: pd.DataFrame, latest: pd.DataFrame, S: pd.Timestamp, years: int) -> np.ndarray:
    L = latest.set_index("job_number")
    dc = alive.job_number.map(L["datecomplt"])
    w = alive.units_gross.to_numpy(float)
    out = []
    for t in range(years):
        a, b = S + pd.DateOffset(years=t), S + pd.DateOffset(years=t + 1)
        out.append(float((w * ((dc > a) & (dc <= b)).to_numpy()).sum()))
    return np.array(out)


def backtest():
    latest = universe("26q2")
    rows = []
    snaps = [("20q2", True), ("20q4", True), ("22q2", True), ("24q2", True), ("recon_2025-01-01", False)]
    for rel, asof_release in snaps:
        if asof_release:
            ur = universe(rel)
            S = pd.Timestamp(RELEASES[rel][1])
        else:
            S = pd.Timestamp(rel.split("_")[1])
            ur = latest.copy()
            # information available at S only: drop later events
            for c in ["datefiled", "datepermit", "datecomplt", "lapse_date"]:
                ur[c] = ur[c].where(ur[c] <= S)
            ur = ur[ur.datefiled.notna()]
            ur["withdrawn"] = ur.lapse_date.notna()
        years = int(min(3, np.floor((pd.Timestamp("2026-06-30") - S).days / 365.25)))
        tr = transitions(ur, S)
        alive = inventory(ur, S, use_release_status=asof_release)
        act = _actual_inherited(alive, latest, S, years)
        lt = project_inherited(alive, tr, years).sum().to_numpy()
        h = phase1_lag(ur, S)
        p1 = project_phase1(alive, h, S, years).sum().to_numpy()
        # naive persistence: trailing-12-month first-CO units of the universe, held constant
        trailing = ur[(ur.datecomplt > S - pd.DateOffset(years=1)) & (ur.datecomplt <= S)].units_gross.sum()
        # total completions (inherited + new) actually observed in each year
        tot = [float(latest[(latest.datecomplt > S + pd.DateOffset(years=t)) & (latest.datecomplt <= S + pd.DateOffset(years=t + 1))].units_gross.sum()) for t in range(years)]
        for t in range(years):
            rows.append(dict(snapshot=rel, asof=str(S.date()), info="as-of release" if asof_release else "reconstruction (26q2 dates truncated at S)",
                             year_ahead=t + 1, inventory_units=float(alive.units_gross.sum()),
                             inventory_permitted_units=float(alive.loc[alive.stage == "permitted", "units_gross"].sum()),
                             actual_inherited=act[t], pred_lifetable=lt[t], pred_phase1=p1[t],
                             actual_total=tot[t], pred_naive_total=float(trailing),
                             ratio_lifetable=lt[t] / act[t] if act[t] else np.nan,
                             ratio_phase1=p1[t] / act[t] if act[t] else np.nan,
                             ratio_naive_total=trailing / tot[t] if tot[t] else np.nan))
        print(pd.DataFrame(rows[-years:]).round(2).to_string())
    r = pd.DataFrame(rows)
    r.to_csv(BENCH / "ws1_R3_delivery_backtest.csv", index=False)
    summ = r.groupby("year_ahead").apply(lambda g: pd.Series(dict(
        snapshots=len(g), mape_lifetable=float((g.pred_lifetable / g.actual_inherited - 1).abs().mean()),
        mape_phase1=float((g.pred_phase1 / g.actual_inherited - 1).abs().mean()),
        mape_naive_total=float((g.pred_naive_total / g.actual_total - 1).abs().mean()))), include_groups=False)
    summ.to_csv(BENCH / "ws1_R3_delivery_backtest_summary.csv")
    print(summ.round(3).to_string())
    return r


# ----------------------------------------------------------------------------- 2025 reconciliation
def reconcile():
    """Why the phase-1 baseline (~14-17k completions/yr) is far below the 38,689 NB gross / 43,654 official net in 2025."""
    with zipfile.ZipFile(next((RAW / "hdb_26q2_full").glob("*.zip"))) as z:
        off = pd.read_csv(z.open("HousingDB_by_2020_CensusTract.csv"))
    h = pd.read_parquet(PROCESSED / "hdb_26q2_project.parquet")
    inact = inactive_jobs_26q2()
    h["active_file"] = ~h.job_number.isin(inact)
    c25 = h[(h.datecomplt.dt.year == 2025)]
    nb, dups = dedupe_nb(qualifying_nb(h))
    nb25 = nb[nb.datecomplt.dt.year == 2025]
    rows = [
        ("official DCP CompYYYY 2025 (net Class A: NB + A1 + DM, first-CO year, active jobs)", float(off["comp2025"].sum())),
        ("  of which NB net (active file)", float(c25[c25.active_file & (c25.job_type == "New Building")].classanet.sum())),
        ("  of which A1 net (active file)", float(c25[c25.active_file & (c25.job_type == "Alteration")].classanet.sum())),
        ("  of which demolitions (net, counted at permit)", float(c25[c25.active_file & (c25.job_type == "Demolition")].classanet.sum())),
        ("NB gross (ClassAProp), first CO in 2025, phase-1 qualifying + deduplicated", float(nb25.classaprop.sum())),
        ("  NB gross from jobs permitted in 2022 (421-a deadline cohort)", float(nb25[nb25.datepermit.dt.year == 2022].classaprop.sum())),
        ("  NB gross from jobs permitted 2023-2025", float(nb25[nb25.datepermit.dt.year.between(2023, 2025)].classaprop.sum())),
        ("  NB gross from jobs permitted before 2021-07-01 (outside phase-1's 5-year pipeline window at 2026-07-01)", float(nb25[nb25.datepermit < "2021-07-01"].classaprop.sum())),
        ("NB units_co on first CO (may include Class B/hotel units), 2025", float(nb25.units_co.sum())),
        ("dedupe: NB duplicate filings dropped with first CO in 2025 (units)", float(dups[dups.datecomplt.dt.year == 2025].classaprop.sum())),
    ]
    # NB permitted units by year (cohort sizes) and remaining at 2026-06-30
    coh = nb.groupby(nb.datepermit.dt.year).agg(permitted_units=("classaprop", "sum"))
    rem = nb[nb.datepermit.notna() & nb.datecomplt.isna() & ~nb.job_status.astype(str).str.startswith("9")]
    coh["open_2026_06_30_units"] = rem.groupby(rem.datepermit.dt.year).classaprop.sum()
    coh["completed_2024"] = nb[nb.datecomplt.dt.year == 2024].groupby(nb.datepermit.dt.year).classaprop.sum()
    coh["completed_2025"] = nb25.groupby(nb25.datepermit.dt.year).classaprop.sum()
    coh = coh.loc[2015:2026].fillna(0)
    coh.to_csv(OUT / "reconcile_cohorts.csv")
    # what the phase-1 baseline method predicts for calendar 2025 from a 2025-01-01 reconstruction, and for 2026H2-27H1
    u = universe("26q2")
    S = pd.Timestamp("2025-01-01")
    ur = u.copy()
    for c in ["datefiled", "datepermit", "datecomplt", "lapse_date"]:
        ur[c] = ur[c].where(ur[c] <= S)
    ur = ur[ur.datefiled.notna()]
    alive = inventory(ur, S, use_release_status=False)
    h1 = phase1_lag(ur, S)
    p1 = project_phase1(alive, h1, S, 1).sum().iloc[0]
    tr = transitions(ur, S)
    lt = project_inherited(alive, tr, 1).sum().iloc[0]
    act = _actual_inherited(alive[alive.jt == "NB"], u, S, 1)[0]
    act_all = _actual_inherited(alive, u, S, 1)[0]
    rows += [
        ("backtest from 2025-01-01 (reconstruction): phase-1 method, inherited NB only", float(p1)),
        ("backtest from 2025-01-01: life-table model, inherited NB + A1", float(lt)),
        ("actual 2025 first-CO units from the 2025-01-01 inventory: NB", float(act)),
        ("actual 2025 first-CO units from the 2025-01-01 inventory: NB + A1", float(act_all)),
    ]
    r = pd.DataFrame(rows, columns=["item", "units"])
    r.to_csv(OUT / "reconcile_2025_completions.csv", index=False)
    print(r.to_string())
    print(coh.to_string())
    return r


if __name__ == "__main__":
    {"build": build, "backtest": backtest, "reconcile": reconcile}[sys.argv[1]]()
