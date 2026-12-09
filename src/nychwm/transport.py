"""Transit graph and tract-to-workplace travel-cost matrices (WS3; docs/phase2/transport_demand.md).

Frequency-based weekday AM-peak approximation built from the MTA static GTFS feeds (subway + SIR + all MTA buses):
  * route-stop nodes (route, direction, stop); in-vehicle edges = median scheduled run time between consecutive stops
    over trips in the peak window; boarding edges station -> route-stop with expected wait min(headway/2, cap);
    alighting edges route-stop -> station (0); transfers from GTFS transfers.txt plus walking between stations/stops
    within a radius; manual ferry links (config).
  * tract residence points (LODES home-block internal points weighted by resident primary jobs) connect to stops within
    the access radius by walking; destination tract points (job-weighted) connect from stops the same way; pure walking
    is allowed up to a distance; an assumed other-mode fallback covers pairs with no path.
  * tract x tract minutes are aggregated to coarse workplace zones by job weights; outside-NYC zones = time to the best
    gateway station + assumed onward minutes.
Networks are named configurations (base, sas2, g_freq, pre_sas1); every scenario rebuilds the graph and recomputes all
routes. A travel-time multiplier is a sensitivity, not transit modeling (it lives in demand.py).

    python -m nychwm.transport feed       # parse GTFS once (cached)
    python -m nychwm.transport zones      # tract points + workplace zones
    python -m nychwm.transport build [network ...]
"""
from __future__ import annotations

import json
import sys
import time
import zipfile

import numpy as np
import pandas as pd
import yaml
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from sklearn.cluster import KMeans
from sklearn.neighbors import BallTree

from .paths import CONFIG, OUTPUTS, PROCESSED, RAW

TC = yaml.safe_load((CONFIG / "phase2_transport.yaml").read_text())
OUT = OUTPUTS / "phase2" / "transport"
OUT.mkdir(parents=True, exist_ok=True)
NYC_COUNTIES = {"36005": "2", "36047": "3", "36061": "1", "36081": "4", "36085": "5"}
FEEDS = {"subway": "gtfs_subway/gtfs_subway.zip", "bx": "gtfs_bus_bx/gtfs_bx.zip", "b": "gtfs_bus_b/gtfs_b.zip",
         "m": "gtfs_bus_m/gtfs_m.zip", "q": "gtfs_bus_q/gtfs_q.zip", "si": "gtfs_bus_si/gtfs_si.zip",
         "busco": "gtfs_bus_busco/gtfs_busco.zip"}
R_EARTH = 6_371_000.0


def _sec(s: pd.Series) -> np.ndarray:
    p = s.str.split(":", expand=True).astype(int)
    return (p[0] * 3600 + p[1] * 60 + p[2]).to_numpy()


def _active_services(z: zipfile.ZipFile, date: str) -> set:
    dow = pd.Timestamp(date).day_name().lower()
    cal = pd.read_csv(z.open("calendar.txt"), dtype=str)
    act = set(cal[(cal[dow] == "1") & (cal.start_date <= date) & (cal.end_date >= date)].service_id)
    if "calendar_dates.txt" in z.namelist():
        cd = pd.read_csv(z.open("calendar_dates.txt"), dtype=str)
        cd = cd[cd.date == date]
        act |= set(cd[cd.exception_type == "1"].service_id)
        act -= set(cd[cd.exception_type == "2"].service_id)
    return act


def parse_feeds() -> None:
    """Peak-window route-stop headways and segment run times from every feed (observed schedules)."""
    date, (w0, w1) = TC["service_date"], TC["peak_window"]
    a, b = _sec(pd.Series([w0]))[0], _sec(pd.Series([w1]))[0]
    stops_all, hw_all, seg_all, info = [], [], [], {}
    seen_trips: set = set()
    for feed, rel in FEEDS.items():
        z = zipfile.ZipFile(RAW / rel)
        act = _active_services(z, date)
        fi = pd.read_csv(z.open("feed_info.txt"), dtype=str).iloc[0].to_dict() if "feed_info.txt" in z.namelist() else {}
        trips = pd.read_csv(z.open("trips.txt"), dtype=str, usecols=["route_id", "service_id", "trip_id", "direction_id"])
        trips = trips[trips.service_id.isin(act) & ~trips.trip_id.isin(seen_trips)]
        seen_trips |= set(trips.trip_id)
        st = pd.read_csv(z.open("stop_times.txt"), dtype=str,
                         usecols=["trip_id", "stop_id", "arrival_time", "departure_time", "stop_sequence"])
        st = st[st.trip_id.isin(set(trips.trip_id))].copy()
        st["arr"], st["dep"] = _sec(st.arrival_time), _sec(st.departure_time)
        st["seq"] = st.stop_sequence.astype(int)
        st = st.merge(trips[["trip_id", "route_id", "direction_id"]], on="trip_id")
        st["route_id"] = feed + ":" + st.route_id
        st = st.sort_values(["trip_id", "seq"])
        # departures in window per route-direction-stop -> headway
        inwin = st[(st.dep >= a) & (st.dep < b)]
        hw = inwin.groupby(["route_id", "direction_id", "stop_id"]).size().rename("n_dep").reset_index()
        hw["headway_min"] = (b - a) / 60.0 / hw.n_dep
        # segments of trips that are in the window at the segment start
        nxt = st.groupby("trip_id")[["stop_id", "arr"]].shift(-1)
        seg = st.assign(to_stop=nxt.stop_id, to_arr=nxt.arr)
        seg = seg[seg.to_stop.notna() & (seg.dep >= a - 1800) & (seg.dep < b)]
        seg = seg.assign(run_min=(seg.to_arr - seg.dep) / 60.0)
        seg = seg.groupby(["route_id", "direction_id", "stop_id", "to_stop"]).run_min.median().reset_index()
        stops = pd.read_csv(z.open("stops.txt"), dtype=str)
        stops["feed"] = feed
        stops_all.append(stops)
        hw_all.append(hw.assign(feed=feed))
        seg_all.append(seg.assign(feed=feed))
        info[feed] = dict(service_date=date, active_service_ids=len(act), trips_on_date=int(len(trips)),
                          route_stop_nodes_in_peak=int(len(hw)), segments=int(len(seg)),
                          feed_version=fi.get("feed_version"), feed_start=fi.get("feed_start_date"), feed_end=fi.get("feed_end_date"))
        print(feed, info[feed], flush=True)
    S = pd.concat(stops_all, ignore_index=True)
    S = S[["feed", "stop_id", "stop_name", "stop_lat", "stop_lon"] + [c for c in ["location_type", "parent_station"] if c in S]]
    S.to_parquet(OUT / "gtfs_stops.parquet", index=False)
    pd.concat(hw_all).to_parquet(OUT / "gtfs_peak_headways.parquet", index=False)
    pd.concat(seg_all).to_parquet(OUT / "gtfs_peak_segments.parquet", index=False)
    (OUT / "gtfs_feed_info.json").write_text(json.dumps(info, indent=2))


# ----------------------------------------------------------------------------- tract points & zones
def _block_tables(year: int = 2023):
    xw = pd.read_csv(RAW / "lodes8_ny_xwalk" / "ny_xwalk.csv.gz", dtype={"tabblk2020": str, "trct": str},
                     usecols=["tabblk2020", "trct", "blklatdd", "blklondd"])
    od = pd.read_csv(RAW / f"lodes8_ny_od_main_jt01_{year}" / f"ny_od_main_JT01_{year}.csv.gz",
                     dtype={"w_geocode": str, "h_geocode": str}, usecols=["w_geocode", "h_geocode", "S000"])
    aux = pd.read_csv(RAW / f"lodes8_ny_od_aux_jt01_{year}" / f"ny_od_aux_JT01_{year}.csv.gz",
                      dtype={"w_geocode": str, "h_geocode": str}, usecols=["w_geocode", "h_geocode", "S000"])
    res = od.groupby("h_geocode").S000.sum()
    wrk = pd.concat([od, aux]).groupby("w_geocode").S000.sum()
    xw = xw[xw.tabblk2020.str[:5].isin(NYC_COUNTIES)].copy()
    xw["res"] = xw.tabblk2020.map(res).fillna(0.0)
    xw["jobs"] = xw.tabblk2020.map(wrk).fillna(0.0)
    return xw


def build_zones() -> None:
    xw = _block_tables()

    def wpoint(df, w):
        ww = df[w] + 1e-6
        return pd.Series({"lat": np.average(df.blklatdd, weights=ww), "lon": np.average(df.blklondd, weights=ww), w: df[w].sum()})
    rp = xw.groupby("trct").apply(wpoint, "res", include_groups=False)
    jp = xw.groupby("trct").apply(wpoint, "jobs", include_groups=False)
    pts = rp.rename(columns={"lat": "res_lat", "lon": "res_lon"}).join(jp.rename(columns={"lat": "job_lat", "lon": "job_lon"}))
    pts.index.name = "geoid20"
    # tract -> community district (majority of lots in PLUTO 24v4)
    pl = pd.read_parquet(PROCESSED / "pluto_24v4.parquet", columns=["geoid20_pluto", "cd"]).dropna()
    pl["cd"] = pl.cd.astype(float).astype(int)
    cd = pl.groupby("geoid20_pluto").cd.agg(lambda s: s.mode().iloc[0])
    pts["cd"] = pts.index.map(cd)
    # tracts without lots (parks, water): nearest tract's CD
    miss = pts.cd.isna()
    if miss.any():
        tree = BallTree(np.radians(pts.loc[~miss, ["job_lat", "job_lon"]].to_numpy()), metric="haversine")
        _, ix = tree.query(np.radians(pts.loc[miss, ["job_lat", "job_lon"]].to_numpy()), k=1)
        pts.loc[miss, "cd"] = pts.loc[~miss, "cd"].to_numpy()[ix[:, 0]]
    pts["cd"] = pts.cd.astype(int)
    pts["zone"] = "CD" + pts.cd.astype(str)
    # parks/joint-interest areas (CD 164, 226, 227, 228, 355, 356, 480-484, 595) keep their own codes; merge tiny ones by boro
    cbd = pts.cd.between(101, 108)
    k = TC["workplace_zones"]["manhattan_cbd_clusters"]
    km = KMeans(n_clusters=k, n_init=10, random_state=20261208)
    lab = km.fit_predict(pts.loc[cbd, ["job_lat", "job_lon"]].to_numpy() * [1.0, 0.76], sample_weight=pts.loc[cbd, "jobs"] + 1)
    pts.loc[cbd, "zone"] = [f"MN_CBD{l:02d}" for l in lab]
    # tiny zones (< 1,000 jobs) merge into the nearest zone in the same borough by job centroid
    for _ in range(3):
        zj = pts.groupby("zone").agg(jobs=("jobs", "sum"), lat=("job_lat", "mean"), lon=("job_lon", "mean"))
        small = zj[zj.jobs < 1000].index
        if not len(small):
            break
        big = zj[zj.jobs >= 1000]
        for zname in small:
            d = (big.lat - zj.at[zname, "lat"]) ** 2 + ((big.lon - zj.at[zname, "lon"]) * 0.76) ** 2
            pts.loc[pts.zone == zname, "zone"] = d.idxmin()
    pts["boro"] = pts.index.str[:5].map(NYC_COUNTIES)
    pts.reset_index().to_parquet(OUT / "tract_points.parquet", index=False)
    z = pts.groupby("zone").agg(jobs=("jobs", "sum"), residents=("res", "sum"), tracts=("res", "size")).reset_index()
    print(z.describe().to_string(), len(z))


# ----------------------------------------------------------------------------- graph
def _hav_pairs(a_ll: np.ndarray, b_ll: np.ndarray, radius_m: float):
    tree = BallTree(np.radians(b_ll), metric="haversine")
    ind, dist = tree.query_radius(np.radians(a_ll), r=radius_m / R_EARTH, return_distance=True)
    ii = np.repeat(np.arange(len(a_ll)), [len(x) for x in ind])
    jj = np.concatenate(ind) if len(ind) else np.array([], int)
    dd = np.concatenate(dist) * R_EARTH if len(ind) else np.array([])
    return ii, jj.astype(int), dd


def _walk_min(d_m):
    return d_m * TC["walk_detour"] / TC["walk_m_per_min"]


def network_spec(name: str) -> dict:
    return TC["networks"][name]


def build_graph(network: str = "base"):
    stops = pd.read_parquet(OUT / "gtfs_stops.parquet")
    hw = pd.read_parquet(OUT / "gtfs_peak_headways.parquet")
    seg = pd.read_parquet(OUT / "gtfs_peak_segments.parquet")
    stops["stop_lat"], stops["stop_lon"] = stops.stop_lat.astype(float), stops.stop_lon.astype(float)
    # station key: subway platforms -> parent station; bus stops are their own station
    sub = stops.feed == "subway"
    stops["station"] = np.where(sub & stops.parent_station.notna(), "S:" + stops.parent_station.fillna(""),
                                np.where(sub, "S:" + stops.stop_id, "B:" + stops.stop_id))
    stmap = stops.drop_duplicates(["feed", "stop_id"]).set_index(stops.feed + "|" + stops.stop_id)["station"]
    spec = network_spec(network)
    hw = hw.copy()
    seg = seg.copy()
    hw["rkey"] = hw.route_id + "|" + hw.direction_id
    seg["rkey"] = seg.route_id + "|" + seg.direction_id
    # ---- network modifications
    for route, rm in (spec.get("remove_route_stops") or {}).items():
        rid = "subway:" + route
        drop = lambda s: s.str[:3].isin(rm)
        hw = hw[~((hw.route_id == rid) & drop(hw.stop_id))]
        seg = seg[~((seg.route_id == rid) & (drop(seg.stop_id) | drop(seg.to_stop)))]
    for route, h in (spec.get("route_headway_min") or {}).items():
        hw.loc[hw.route_id == "subway:" + route, "headway_min"] = float(h)
    extra_stations = []
    if "stations" in spec:   # new line extension appended after an existing stop, both directions
        rid = "subway:" + spec["route"]
        qn = hw[(hw.route_id == rid) & (hw.stop_id == spec["after_stop"] + "N")]
        qs = hw[(hw.route_id == rid) & (hw.stop_id == spec["after_stop"] + "S")]
        assert len(qn) and len(qs), "anchor stop not served in peak"
        dir_n, dir_s = qn.direction_id.iloc[0], qs.direction_id.iloc[0]
        h_n, h_s = qn.headway_min.min(), qs.headway_min.min()
        prev = spec["after_stop"]
        for s in spec["stations"]:
            sid = s["id"]
            extra_stations.append(dict(feed="subway", stop_id=sid, stop_name=s["name"], stop_lat=s["lat"], stop_lon=s["lon"],
                                       station="S:" + (s.get("transfer_to") or sid)))
            for suf, d, h in [("N", dir_n, h_n), ("S", dir_s, h_s)]:
                hw = pd.concat([hw, pd.DataFrame([dict(route_id=rid, direction_id=d, stop_id=sid + suf, n_dep=np.nan,
                                                       headway_min=h, feed="subway", rkey=rid + "|" + d)])])
            seg = pd.concat([seg, pd.DataFrame([
                dict(route_id=rid, direction_id=dir_n, stop_id=prev + "N", to_stop=sid + "N", run_min=s["run_min"], feed="subway", rkey=rid + "|" + dir_n),
                dict(route_id=rid, direction_id=dir_s, stop_id=sid + "S", to_stop=prev + "S", run_min=s["run_min"], feed="subway", rkey=rid + "|" + dir_s)])])
            prev = sid
        for e in extra_stations:
            for suf in "NS":
                stmap[f"subway|{e['stop_id']}{suf}"] = e["station"]
    # ---- station table
    st_tab = stops.groupby("station").agg(lat=("stop_lat", "mean"), lon=("stop_lon", "mean"), name=("stop_name", "first"))
    for e in extra_stations:
        if e["station"] not in st_tab.index:
            st_tab.loc[e["station"]] = [e["stop_lat"], e["stop_lon"], e["stop_name"]]
    # ferry stations
    ferry_edges = []
    for k, f in enumerate(TC.get("ferries", [])):
        a, b = f"F:{k}a", f"F:{k}b"
        st_tab.loc[a] = [f["a"][0], f["a"][1], f["name"] + " A"]
        st_tab.loc[b] = [f["b"][0], f["b"][1], f["name"] + " B"]
        ferry_edges.append((a, b, f["minutes"], f["headway"]))
    st_tab = st_tab.reset_index()
    sidx = {s: i for i, s in enumerate(st_tab.station)}
    nS = len(sidx)
    # ---- route-stop nodes
    hw["station"] = (hw.feed + "|" + hw.stop_id).map(stmap)
    hw = hw[hw.station.notna()]
    hw["rs"] = hw.rkey + "|" + hw.feed + "|" + hw.stop_id
    rs = hw.drop_duplicates("rs").reset_index(drop=True)
    ridx = {r: nS + i for i, r in enumerate(rs.rs)}
    nR = len(rs)
    rows, cols, wts = [], [], []

    def add(a, b, w):
        rows.extend(a); cols.extend(b); wts.extend(w)
    cap = TC["wait_cap_min"]
    wait = np.minimum(rs.headway_min.to_numpy(float) / 2.0, cap)
    st_i = rs.station.map(sidx).to_numpy()
    rs_i = np.arange(nS, nS + nR)
    add(st_i, rs_i, wait)                         # board
    add(rs_i, st_i, np.full(nR, 1e-3))           # alight
    seg = seg.assign(a=(seg.rkey + "|" + seg.feed + "|" + seg.stop_id).map(ridx),
                     b=(seg.rkey + "|" + seg.feed + "|" + seg.to_stop).map(ridx)).dropna(subset=["a", "b"])
    add(seg.a.astype(int).to_numpy(), seg.b.astype(int).to_numpy(), np.maximum(seg.run_min.to_numpy(float), 0.1))
    # GTFS subway transfers between parent stations
    z = zipfile.ZipFile(RAW / FEEDS["subway"])
    tr = pd.read_csv(z.open("transfers.txt"), dtype=str)
    tr = tr[tr.from_stop_id != tr.to_stop_id]
    ta, tb = ("S:" + tr.from_stop_id).map(sidx), ("S:" + tr.to_stop_id).map(sidx)
    ok = ta.notna() & tb.notna()
    add(ta[ok].astype(int), tb[ok].astype(int), tr.loc[ok, "min_transfer_time"].astype(float).fillna(180).to_numpy() / 60.0)
    # walking links among stations/stops
    ll = st_tab[["lat", "lon"]].to_numpy()
    ii, jj, dd = _hav_pairs(ll, ll, TC["transfer_walk_radius_m"])
    m = ii != jj
    add(ii[m], jj[m], _walk_min(dd[m]))
    for a, b, mins, h in ferry_edges:
        add([sidx[a], sidx[b]], [sidx[b], sidx[a]], [mins + min(h / 2, cap)] * 2)
    # ---- tract origin / destination nodes
    pts = pd.read_parquet(OUT / "tract_points.parquet")
    nT = len(pts)
    o_base, d_base = nS + nR, nS + nR + nT
    oi, sj, dd = _hav_pairs(pts[["res_lat", "res_lon"]].to_numpy(), ll, TC["access_radius_m"])
    add(o_base + oi, sj, _walk_min(dd))
    di, sj2, dd2 = _hav_pairs(pts[["job_lat", "job_lon"]].to_numpy(), ll, TC["access_radius_m"])
    add(sj2, d_base + di, _walk_min(dd2))
    oi3, dj3, dd3 = _hav_pairs(pts[["res_lat", "res_lon"]].to_numpy(), pts[["job_lat", "job_lon"]].to_numpy(), TC["direct_walk_max_m"])
    add(o_base + oi3, d_base + dj3, _walk_min(dd3))
    n = nS + nR + 2 * nT
    G = csr_matrix((np.asarray(wts, float), (np.asarray(rows, int), np.asarray(cols, int))), shape=(n, n))
    meta = dict(network=network, stations=nS, route_stop_nodes=nR, tracts=nT, edges=int(G.nnz),
                tracts_with_access=int(len(np.unique(oi))), new_stations=[e["stop_id"] for e in extra_stations])
    return G, dict(sidx=sidx, o_base=o_base, d_base=d_base, nT=nT, st_tab=st_tab), meta


def tract_matrix(network: str = "base", batch: int = 150):
    """Tract-origin x tract-destination minutes plus minutes to gateway stations."""
    G, ix, meta = build_graph(network)
    nT, o_base, d_base = ix["nT"], ix["o_base"], ix["d_base"]
    gw = sorted({g for z in TC["outside_zones"].values() for g in z["gateways"]})
    gw_nodes = [ix["sidx"]["S:" + g] for g in gw]
    TT = np.full((nT, nT), np.inf, np.float32)
    TG = np.full((nT, len(gw)), np.inf, np.float32)
    t0 = time.time()
    for s in range(0, nT, batch):
        src = np.arange(o_base + s, o_base + min(nT, s + batch))
        D = dijkstra(G, directed=True, indices=src, limit=TC["max_minutes"])
        TT[s:s + len(src)] = D[:, d_base:d_base + nT]
        TG[s:s + len(src)] = D[:, gw_nodes]
    meta["dijkstra_seconds"] = round(time.time() - t0, 1)
    pts = pd.read_parquet(OUT / "tract_points.parquet")
    # fallback for unreachable pairs: assumed other-mode speed on crow-fly distance
    lat1, lon1 = np.radians(pts.res_lat.to_numpy())[:, None], np.radians(pts.res_lon.to_numpy())[:, None]
    lat2, lon2 = np.radians(pts.job_lat.to_numpy())[None, :], np.radians(pts.job_lon.to_numpy())[None, :]
    h = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    dist_km = 2 * R_EARTH * np.arcsin(np.sqrt(h)) / 1000
    fb = TC["fallback"]
    fall = (dist_km / fb["speed_km_h"] * 60 + fb["fixed_min"]).astype(np.float32)
    unreach = ~np.isfinite(TT)
    meta["share_pairs_fallback"] = float(unreach.mean())
    TT = np.where(unreach, np.minimum(fall, TC["max_minutes"]), TT)
    # transit used? approximate: pure-walk times are > walk-only reference -> a pair is 'walk' if within direct walk and
    # its time equals the walk time; fare charged otherwise
    walk = (dist_km * 1000 * TC["walk_detour"] / TC["walk_m_per_min"]).astype(np.float32)
    walk_only = (dist_km * 1000 <= TC["direct_walk_max_m"]) & (np.abs(TT - walk) < 0.05)
    meta["share_pairs_walk_only"] = float(walk_only.mean())
    return TT, TG, walk_only, gw, meta


def zone_matrices(network: str = "base"):
    TT, TG, walk_only, gw, meta = tract_matrix(network)
    pts = pd.read_parquet(OUT / "tract_points.parquet")
    zones_in = sorted(pts.zone.unique())
    zones_out = list(TC["outside_zones"])
    Z = zones_in + zones_out
    I = len(pts)
    time_z = np.zeros((I, len(Z)), np.float32)
    fare_z = np.zeros((I, len(Z)), np.float32)
    fare = TC["fare"]["local_one_way"]
    for k, zn in enumerate(zones_in):
        m = (pts.zone == zn).to_numpy()
        w = pts.jobs.to_numpy()[m] + 1e-3
        time_z[:, k] = (TT[:, m] * w).sum(1) / w.sum()
        fare_z[:, k] = fare * (1 - (walk_only[:, m] * w).sum(1) / w.sum())
    gpos = {g: i for i, g in enumerate(gw)}
    for k, zn in enumerate(zones_out):
        spec = TC["outside_zones"][zn]
        tg = np.min(np.stack([TG[:, gpos[g]] for g in spec["gateways"]], 1), 1)
        tg = np.where(np.isfinite(tg), tg, TC["max_minutes"])
        time_z[:, len(zones_in) + k] = tg + spec["onward_min"]
        fare_z[:, len(zones_in) + k] = fare + spec["extra_fare"]
    # accessibility: NYC jobs reachable within 45 / 60 minutes (tract-level, for maps)
    jobs = pts.jobs.to_numpy()
    acc45 = (TT <= 45).astype(np.float32) @ jobs
    acc60 = (TT <= 60).astype(np.float32) @ jobs
    np.savez_compressed(OUT / f"tt_{network}.npz", time=time_z, fare=fare_z, tracts=pts.geoid20.to_numpy(),
                        zones=np.array(Z), access45=acc45, access60=acc60)
    meta.update(I=I, Z=len(Z), zones_in=len(zones_in), mean_time_to_zone=float(time_z[:, :len(zones_in)].mean()),
                jobs_45min_mean=float(np.average(acc45, weights=pts.res + 1e-3)))
    (OUT / f"tt_{network}_meta.json").write_text(json.dumps(meta, indent=2))
    print(json.dumps(meta), flush=True)
    return meta


def summarize() -> None:
    """network_summary.json + scenario_accessibility.csv (tract x network accessibility vs base)."""
    pts = pd.read_parquet(OUT / "tract_points.parquet")
    base = np.load(OUT / "tt_base.npz", allow_pickle=True)
    zones = list(base["zones"])
    zin = [k for k, z in enumerate(zones) if z not in TC["outside_zones"]]
    zj = pts.groupby("zone").jobs.sum()
    wz = np.array([zj.get(zones[k], 0.0) for k in zin]); wz = wz / wz.sum()
    summ, rows = {}, []
    for nw, spec in TC["networks"].items():
        f = OUT / f"tt_{nw}.npz"
        if not f.exists():
            continue
        d = np.load(f, allow_pickle=True)
        meta = json.loads((OUT / f"tt_{nw}_meta.json").read_text())
        mt = d["time"][:, zin] @ wz
        mt0 = base["time"][:, zin] @ wz
        dt = d["time"] - base["time"]
        summ[nw] = dict(label={"base": "Current network (fall 2026)", "sas2": "Second Avenue Subway Phase 2",
                               "g_freq": "G line every 5 minutes", "pre_sas1": "Before Second Avenue Subway Phase 1 (reconstruction)"}.get(nw, nw),
                        status=spec["status"], description=spec["description"], opening_year=spec.get("opening_year"),
                        use={"pre_sas1": "benchmark R7 only (not a policy scenario)"}.get(nw, "scenario"),
                        graph=dict((k, meta[k]) for k in ["stations", "route_stop_nodes", "edges", "tracts_with_access", "new_stations",
                                                         "share_pairs_fallback", "share_pairs_walk_only"]),
                        tract_zone_pairs_changed=float((np.abs(dt) > 0.01).mean()),
                        tracts_gaining_over_1min_to_jobweighted_zone=int(((mt - mt0) < -1).sum()),
                        max_minutes_saved=float(-dt.min()), max_minutes_lost=float(dt.max()),
                        mean_access45=float(np.average(d["access45"], weights=pts.res + 1e-3)),
                        resident_weighted_mean_change_access45=float(np.average(d["access45"] - base["access45"], weights=pts.res + 1e-3)),
                        feeds=json.loads((OUT / "gtfs_feed_info.json").read_text()) if nw == "base" else "same feeds as base")
        rows.append(pd.DataFrame(dict(geoid20=pts.geoid20, network=nw, access45=d["access45"], access60=d["access60"],
                                      d_access45=d["access45"] - base["access45"], mean_minutes_to_jobs=mt, d_mean_minutes_to_jobs=mt - mt0)))
    summ["_notes"] = ("Frequency-based weekday AM-peak approximation of the fall-2026 MTA GTFS (subway, SIR, all MTA buses) plus a manual "
                      "Staten Island Ferry link; walk access/egress within 1 km; assumed fallback for unreachable pairs. Current GTFS is not "
                      "historical service. Outside-NYC zones use assumed onward times from gateway stations. A plain travel-time multiplier in "
                      "demand.py is a sensitivity, not transit modeling.")
    (OUT / "network_summary.json").write_text(json.dumps(summ, indent=2, default=str))
    pd.concat(rows).to_csv(OUT / "scenario_accessibility.csv", index=False)
    print(json.dumps({k: {kk: v[kk] for kk in ["tract_zone_pairs_changed", "max_minutes_saved", "max_minutes_lost",
                                                 "resident_weighted_mean_change_access45"]} for k, v in summ.items() if k != "_notes"}, indent=1))


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "feed":
        parse_feeds()
    elif cmd == "zones":
        build_zones()
    elif cmd == "build":
        for nw in (sys.argv[2:] or list(TC["networks"])):
            zone_matrices(nw)
        summarize()
    elif cmd == "summary":
        summarize()
