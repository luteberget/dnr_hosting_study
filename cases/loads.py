"""Load types, customer profiles and the base load sets.

Reads raw_data/cineldi/ (load series and customer shares), raw_data/smartds/GSO_urban/profiles/ and
raw_data/met/ (temperature and irradiance), the converted grids in output/01_grids/ and the fitted types in
output/02_loads/types.json. Stage 2 writes output/02_loads/<grid>/<loadset>.P.npy, .Q.npy and .consumers.json.

Time index. Every series is 8760 hourly values of 2018, t = 24 d + h, with d the day of the year (2018-01-01 a
Monday) and h the hour of day as Norwegian wall clock time with daylight saving, the hour [h, h+1).

Sources
- CINELDI MV reference system (Sperstad et al. 2023, CC BY 4.0), 104 series. CINELDI labels hours 01 to 24 as hour
  ending. On 2018-03-25 the missing hour is interpolated and on 2018-10-28 the doubled hour is averaged. Series
  that are empty or zero in more than 5 % of the hours are not used. Each series is rescaled to mean 1. The
  residential library is the series with a residential share of at least 0.8.
- SMART-DS Greensboro shapes (15 minutes, averaged per hour, each rescaled to mean 1). The SMART-DS year also starts
  on a Monday.
- Temperature and irradiance at Kongsberg, ERA5 reanalysis through the Open-Meteo archive API.

Types
- res-no-lib is a CINELDI residential library series.
- office-nohyb is a SMART-DS commercial series with its monthly means flattened to the yearly mean.
- Synthetic types (types.json, fitted in cases/loadtypes.py), p(t) = s(hour, weekday or weekend) m(month)
  (1 + beta HDH(t)), with HDH = max(0, 15 - T). `contrast` scales the daily tables around their mean, and
  `peak_shift` rolls them. `season_mix` w replaces the seasonal envelope by 1 + (1 - 2w)(E_ref(t) - 1) for w <= 0.5
  and by 1 + (2w - 1)(E_ref(t + 182 days) - 1) above, E_ref the envelope of res-no. So w = 0.5 is a flat year and
  w = 1 the opposite season.
A consumer's draw is a library series (or a synthetic shape), a circular shift of -1, 0 or +1 hour for library
series, and multiplicative AR(1) noise (sd 0.08, lag-1 correlation 0.8). Random generators are seeded from crc32 of
a set name and the consumer id, so the draws of a consumer do not depend on other consumers.

Base load sets on a grid, with columns in consumers.csv order
- smartds holds the SMART-DS loads as converted, kW and kvar times their shapes, summed per consumer bus.
- cineldi-l060 keeps the annual energy of each bus's residential and of its commercial SMART-DS loads. The
  residential part draws res-no-lib, the commercial part office-nohyb, with reactive power at the SMART-DS ratio.
  Then each feeder of the start configuration is scaled so that its head's peak current is 0.6 times its rating,
  with no rated line and no provider above its rating, and no feeder up by more than a factor 2
  (`scale_to_planning`).
"""
import functools
import json
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.signal import lfilter

from . import flow
from .grid import Grid

from . import paths
from .paths import GRIDS, LOADS, RAW, ROOT
NT = 8760
DAY = np.arange(NT) // 24
HOUR = np.arange(NT) % 24
WEEKEND = DAY % 7 >= 5
MONTH = np.array([(date(2018, 1, 1) + timedelta(int(d))).month - 1 for d in range(365)])[DAY]
T_HEAT = 15.0
PV_SYSTEM = 0.86      # DC to AC, soiling and temperature


def _local_to_utc(shift):
    """UTC time of each wall clock hour start, plus shift hours. CEST holds from 2018-03-25 03:00 to 2018-10-28 02:00."""
    local = np.datetime64("2018-01-01T00:00") + np.arange(NT).astype("timedelta64[h]")
    summer = (local >= np.datetime64("2018-03-25T03:00")) & (local < np.datetime64("2018-10-28T02:00"))
    return local - np.where(summer, 2, 1).astype("timedelta64[h]") + np.timedelta64(shift, "h")


def _meteo(name, column):
    df = pd.read_csv(RAW / "met" / name, skiprows=3)
    return pd.to_datetime(df.iloc[:, 0]).to_numpy(), df.iloc[:, column].to_numpy(float)


@functools.lru_cache(None)
def _temperature():
    tu, T = _meteo("kongsberg_2018.csv", 1)
    utc = _local_to_utc(0)
    i = np.searchsorted(tu, utc)
    assert (tu[i] == utc).all() and np.isfinite(T).all()
    return 0.5 * (T[i] + T[i + 1])      # the two instants that bound the hour


def temperature():
    """2018 hourly air temperature (8760,) in deg C, Kongsberg."""
    return _temperature().copy()


def hdh(T, base=T_HEAT):
    return np.maximum(0.0, base - np.asarray(T))


@functools.lru_cache(None)
def _pv():
    tu, gti = _meteo("kongsberg_2018_irradiance.csv", 1)
    utc_end = _local_to_utc(1)          # Open-Meteo gives the mean over the preceding hour
    i = np.searchsorted(tu, utc_end)
    assert (tu[i] == utc_end).all()
    return np.clip(np.nan_to_num(gti[i]) / 1000.0 * PV_SYSTEM, 0.0, 1.0)


def pv_shape():
    """Hourly AC output per kWp (8760,) of a 35 degree south facing roof, Kongsberg 2018."""
    return _pv().copy()


# ---------------------------------------------------------------- libraries
@functools.lru_cache(None)
def cineldi_residential():
    """The CINELDI residential library (8760, series), each series with mean 1."""
    df = pd.read_csv(RAW / "cineldi" / "load_data_CINELDI_MV_reference_system.csv", sep=";")
    lab = df["Time"].str.split(" ", expand=True)
    d = np.array([(datetime.strptime(s, "%d/%m/%y").date() - date(2018, 1, 1)).days for s in lab[0]])
    t = d * 24 + lab[1].astype(int).to_numpy() - 1
    vals = df.drop(columns="Time").to_numpy(float)
    ids = df.columns[1:].astype(int).to_numpy()
    use = ~np.all(np.isnan(vals), 0)
    X, cnt = np.full((NT, use.sum()), np.nan), np.zeros(NT)
    S = np.zeros_like(X)
    np.add.at(S, t, vals[:, use])
    np.add.at(cnt, t, 1)
    X[cnt > 0] = S[cnt > 0] / cnt[cnt > 0, None]
    for i in np.flatnonzero(cnt == 0):
        X[i] = 0.5 * (X[i - 1] + X[i + 1])
    X /= X.mean(0)
    ok = (X <= 1e-9).mean(0) <= 0.05
    ids, X = ids[use][ok], X[:, ok]
    share = pd.read_csv(RAW / "cineldi" / "share_load_per_customer_type.csv", sep=";").set_index("time_series_ID")
    return X[:, share.loc[ids, "residential"].to_numpy(float) >= 0.8]


@functools.lru_cache(None)
def smartds_profiles(kind):
    """(ids, X) of the SMART-DS GSO urban kW shapes of a kind (res or com), hourly, each with mean 1, by id."""
    fs = sorted((RAW / "smartds" / "GSO_urban" / "profiles").glob(f"{kind}_kw_*_pu.csv"), key=lambda f: int(f.name.split("_")[-2]))
    X = np.stack([pd.read_csv(f, header=None).to_numpy(float)[:4 * NT, 0].reshape(NT, 4).mean(1) for f in fs], 1)
    return np.array([int(f.name.split("_")[-2]) for f in fs]), X / X.mean(0)


@functools.lru_cache(None)
def _office_nohyb():
    X = smartds_profiles("com")[1].copy()
    for m in range(12):
        X[MONTH == m] /= X[MONTH == m].mean(0, keepdims=True)
    return X / X.mean(0, keepdims=True)


LIBRARIES = {"res-no-lib": cineldi_residential, "office-nohyb": _office_nohyb}


def rng_for(set_name, consumer_id, seed):
    return np.random.default_rng([zlib.crc32(f"{set_name}/{consumer_id}".encode()), int(seed)])


def ar1_noise(rng, n=NT, sigma=0.08, rho=0.8):
    """Multiplicative noise 1 + e, e AR(1) with stationary sd sigma and lag-1 correlation rho, at least 0."""
    z = rng.standard_normal(n) * sigma * np.sqrt(1 - rho ** 2)
    e = lfilter([1.0], [1.0, -rho], z, zi=[sigma * rng.standard_normal() * rho])[0]
    return np.maximum(1 + e, 0.0)


def draw_library(name, rng):
    """One consumer series from a library. A uniform column, shifted -1, 0 or +1 hour, times AR(1) noise."""
    X = LIBRARIES[name]()
    j = int(rng.choice(X.shape[1]))
    s = int(rng.choice([-1, 0, 1], p=(0.2, 0.6, 0.2)))
    return np.roll(X[:, j], s) * ar1_noise(rng, NT)


# ---------------------------------------------------------------- synthetic types
@functools.lru_cache(None)
def types():
    return json.loads((LOADS / "types.json").read_text())["types"]


def _det(s, m, beta=0.0, T=None):
    """The deterministic model s(hour, weekday or weekend) m(month) (1 + beta HDH) of daily tables s (2, 24)."""
    x = s[WEEKEND.astype(int), HOUR] * m[MONTH]
    if beta:
        x = x * (1 + beta * hdh(T))
    return x


def envelope(type):
    """Seasonal envelope m(month) (1 + beta HDH) of a type over 2018, mean 1."""
    d = types()[type]
    x = np.asarray(d["monthly"])[MONTH]
    if d["beta"]:
        x = x * (1 + d["beta"] * hdh(temperature()))
    return x / x.mean()


def shape(type, contrast=1.0, peak_shift=0, season_mix=None):
    """Deterministic 8760 shape of a synthetic type with mean 1."""
    d = types()[type]
    s = np.array([d["weekday"], d["weekend"]])
    mu = s.mean(1, keepdims=True)
    s = np.roll(np.maximum(mu + contrast * (s - mu), 0.0), int(peak_shift), axis=1)
    if season_mix is not None:
        e, w = envelope("res-no"), season_mix
        e = 1 + (1 - 2 * w) * (e - 1) if w <= 0.5 else 1 + (2 * w - 1) * (np.roll(e, -182 * 24) - 1)
        x = s[WEEKEND.astype(int), HOUR] * (e / e.mean())
        return x / x.mean()
    x = _det(s, np.asarray(d["monthly"]), d["beta"], temperature() if d["beta"] else None)
    return x / x.mean()


def ev_block():
    """Evening charging, 18 to 23, weekday 1.0, weekend 0.7."""
    return ((HOUR >= 18) & (HOUR <= 23)) * np.where(WEEKEND, 0.7, 1.0)


def hp_term():
    """Heat pumps, proportional to heating degree hours, mean 1."""
    hd = hdh(temperature())
    return hd / hd.mean()


def profile(name):
    """Customer profile s(t) with maximum 1. The study uses only datacenter, flat between 0.9 and 1.0."""
    if name != "datacenter":
        raise ValueError(name)
    x = 0.95 + 0.05 * np.clip(ar1_noise(rng_for("cond-datacenter", "profile", 1), NT, 1.0, 0.9) - 1, -1, 1)
    return x / x.max()


# ---------------------------------------------------------------- base load sets
def _shape_file(pdir, name):
    v = np.loadtxt(ROOT / pdir / f"{name}.csv")
    return v[: len(v) // 4 * 4].reshape(-1, 4).mean(1)


@functools.lru_cache(None)
def energy_by_type(gdir):
    """Per consumer bus (consumers.csv order), the MWh per year of its residential and its commercial SMART-DS loads,
    and the kvar per kW of each."""
    cons = pd.read_csv(Path(gdir) / "consumers.csv", float_precision="round_trip")
    loads = pd.read_csv(Path(gdir) / "loads.csv", float_precision="round_trip")
    sums = {}
    def ssum(pdir, name):
        if (pdir, name) not in sums:
            sums[(pdir, name)] = _shape_file(pdir, name).sum()
        return sums[(pdir, name)]
    loads["mwh"] = [r.kw * ssum(r.profile_dir, r.shape) / 1000 for r in loads.itertuples()]
    loads["kind"] = np.where(loads["shape"].str.startswith("res_"), "res", "com")
    e = loads.pivot_table(index="bus", columns="kind", values="mwh", aggfunc="sum").reindex(cons.bus).fillna(0.0)
    cons["e_res_mwh"] = e.get("res", 0.0).values
    cons["e_com_mwh"] = e.get("com", 0.0).values
    cons["qr_res"] = np.where(cons.kw_res > 0, cons.kvar_res / cons.kw_res.replace(0, np.nan), 0.0)
    cons["qr_com"] = np.where(cons.kw_com > 0, cons.kvar_com / cons.kw_com.replace(0, np.nan), 0.0)
    return cons.fillna({"qr_res": 0.0, "qr_com": 0.0})


def mixed_qr(cons, k):
    """kvar per kW of bus k, energy weighted over its residential and commercial loads."""
    e = cons.e_res_mwh[k] + cons.e_com_mwh[k]
    return (cons.qr_res[k] * cons.e_res_mwh[k] + cons.qr_com[k] * cons.e_com_mwh[k]) / e if e > 0 else 0.0


def smartds(gdir):
    """The SMART-DS loads as converted, P and Q (8760 x consumers, MW and Mvar)."""
    cons = pd.read_csv(Path(gdir) / "consumers.csv")
    loads = pd.read_csv(Path(gdir) / "loads.csv", float_precision="round_trip")
    shapes = {}
    def sh(pdir, name, kind):
        key = (pdir, name.replace("_kw_", f"_{kind}_"))
        if key not in shapes:
            shapes[key] = _shape_file(*key)
        return shapes[key]
    col = {b: k for k, b in enumerate(cons.bus)}
    P, Q = np.zeros((NT, len(cons))), np.zeros((NT, len(cons)))
    for b, grp in loads.groupby("bus", sort=False):
        P[:, col[b]] = sum(r.kw * sh(r.profile_dir, r.shape, "kw") for r in grp.itertuples())
        Q[:, col[b]] = sum(r.kvar * sh(r.profile_dir, r.shape, "kvar") for r in grp.itertuples())
    return P / 1000.0, Q / 1000.0


def cineldi(g, lam=0.6, seed=1, name="cineldi-l060"):
    """The Norwegian base load set on grid g (module doc). Returns P, Q and the feeder scaling table."""
    cons = energy_by_type(str(g.path))
    e_tot = cons.e_res_mwh + cons.e_com_mwh
    # e_res and e_com go through the share, which changes the last bits, and the saved sets depend on it
    share = np.where(e_tot > 0, cons.e_res_mwh / e_tot.replace(0, np.nan), 0.0)
    e_res, e_com = e_tot * share, e_tot * (1 - share)
    qr = np.nan_to_num(np.where(e_tot > 0, (cons.qr_res * cons.e_res_mwh + cons.qr_com * cons.e_com_mwh) / e_tot.replace(0, np.nan), 0.0))
    P = np.zeros((NT, len(cons)))
    for k, b in enumerate(cons.bus):
        if e_res[k] > 0:
            P[:, k] += e_res[k] / NT * draw_library("res-no-lib", rng_for(name, f"{b}/res", seed))
        if e_com[k] > 0:
            P[:, k] += e_com[k] / NT * draw_library("office-nohyb", rng_for(name, f"{b}/com", seed))
    Q = P * qr[None, :]
    fcons, tab = scale_to_planning(g, P, Q, lam)
    return P * fcons, Q * fcons, tab


def scale_to_planning(g, P, Q, lam, passes=3, max_factor=2.0, top=150):
    """Per feeder factors so that the head's peak current is lam times its rating, with no rated line and no
    provider above its rating, and no factor above max_factor. Three passes on the hours that carry the peaks at
    factor 1 (the `top` hours of every head and provider), then a check on the whole year. Returns the factor of
    every consumer and a table per feeder."""
    t = g.tree()
    with flow.case_dir() as d:
        flow.write_case(d, g, P, Q)
        year_flow = lambda hours, fcons: flow.flow(d, g, hours=hours, factors=fcons, lines=t.heads)
        return _scale(g, t, P, year_flow, lam, passes, max_factor, top)


def _scale(g, t, P, year_flow, lam, passes, max_factor, top):
    fc = t.feeder[g.cons_node]
    heads = t.heads
    rating = np.array([t.head_rating[h] for h in heads])
    line_feeder = np.array([-1 if e in t.open else t.feeder[t.child_of(e)] for e in range(g.E)])
    yf0 = year_flow(None, None)
    hours = set()
    for k in range(len(heads)):
        hours |= set(np.argsort(yf0["lines_I"][k])[-top:].tolist())
    for kp in range(len(g.providers)):
        hours |= set(np.argsort(np.abs(yf0["gen"][kp]))[-top:].tolist())
    hours = np.array(sorted(hours))
    f = np.ones(len(heads))
    binding = ["head"] * len(heads)
    prov_of_head = [t.root[t.child_of(h)] for h in heads]

    def per_consumer(f):
        fcons = np.ones(P.shape[1])
        for k, h in enumerate(heads):
            fcons[fc == h] = f[k]
        return fcons
    for _ in range(passes):
        fcons = per_consumer(f)
        yf = year_flow(hours, fcons)
        new = f.copy()
        for k, h in enumerate(heads):
            peak = yf["lines_I"][k].max()
            if peak <= 0 or np.isnan(rating[k]):
                continue
            target = lam * rating[k] / peak
            lines = np.where((line_feeder == h) & ~np.isnan(g.imax) & (yf["I_peak"] > 0))[0]
            trunk = (g.imax[lines] / yf["I_peak"][lines]).min() if len(lines) else np.inf
            cap = max_factor / f[k]
            if trunk < min(target, cap):
                new[k] = f[k] * trunk * 0.999
                binding[k] = "line " + g.line_ids[lines[np.argmin(g.imax[lines] / yf["I_peak"][lines])]]
            elif cap < target:
                new[k], binding[k] = max_factor, "cap"
            else:
                new[k], binding[k] = f[k] * target, "head"
        for kp, pr in enumerate(g.providers):
            capmw = g.pgen_max.get(pr)
            ks = [k for k in range(len(heads)) if prov_of_head[k] == pr]
            if capmw is None or not ks:
                continue
            peak = np.abs(yf["gen"][kp]).max() * max(new[k] / f[k] for k in ks)
            if peak > capmw:
                for k in ks:
                    new[k] *= 0.999 * capmw / peak
                    binding[k] = "provider"
        f = new
    # a line that peaks outside the hours above scales its feeder down once more
    fcons = per_consumer(f)
    yfull = year_flow(None, fcons)
    for k, h in enumerate(heads):
        lines = np.where((line_feeder == h) & ~np.isnan(g.imax) & (yfull["I_peak"] > 0))[0]
        if len(lines):
            worst = (yfull["I_peak"][lines] / g.imax[lines]).max()
            if worst > 1.0:
                f[k] *= 0.998 / worst
                binding[k] = "line " + g.line_ids[lines[np.argmax(yfull["I_peak"][lines] / g.imax[lines])]] + " (year check)"
    # rated lines above the feeder heads (busbar elements) scale every feeder below them
    for e in np.where((line_feeder == -1) & ~np.isnan(g.imax) & (yfull["I_peak"] > g.imax))[0]:
        if e in t.open:
            continue
        ratio = yfull["I_peak"][e] / g.imax[e]
        for k, h in enumerate(heads):
            if t.below(e, np.array([t.child_of(h)]))[0]:
                f[k] *= 0.998 / ratio
                binding[k] = "busbar " + g.line_ids[e] + " (year check)"
    tab = pd.DataFrame({"head": [g.line_ids[h] for h in heads], "rating_a": rating, "factor": f, "binding": binding,
                        "consumers": [int((fc == h).sum()) for h in heads]})
    return per_consumer(f), tab


def build_base(grid, loadset, out):
    """Builds the base load set loadset (smartds or cineldi-l060) of a converted grid into out/<grid>/. The consumer
    ids are written last."""
    g = Grid.load(GRIDS / grid)
    if loadset == "smartds":
        P, Q = smartds(g.path)
    else:
        P, Q, tab = cineldi(g)
    d = out / grid
    d.mkdir(parents=True, exist_ok=True)
    np.save(d / f"{loadset}.P.npy", P)
    np.save(d / f"{loadset}.Q.npy", Q)
    json.dump(list(g.cons_ids), open(d / f"{loadset}.consumers.json", "w"))
    print(f"{grid} {loadset}: {P.sum(1).max():.1f} MW peak, {P.sum() / 1000:.1f} GWh", flush=True)


LOADSETS = [(g, "cineldi-l060") for g in ("gso-us/A", "gso-us/B", "gso-us/C", "gso-us/D", "gso-us/E", "gso-us/F", "gso-us-ind/D")]
LOADSETS += [(g, "smartds") for g in ("gso-us/B", "gso-us/C", "gso-us/F")]


def main():
    """Stage 2. Fits the load types and builds every base load set that is missing (its consumers.json is written
    last), then writes the checksums."""
    from . import loadtypes
    if not (LOADS / "types.json").exists():
        loadtypes.build(LOADS / "types.json")
    for g, s in LOADSETS:
        if not (LOADS / g / f"{s}.consumers.json").exists():
            build_base(g, s, LOADS)
    files = [LOADS / "types.json"] + [LOADS / g / f"{s}.{x}" for g, s in LOADSETS for x in ("P.npy", "Q.npy", "consumers.json")]
    paths.write_sums(LOADS, files)
    print(f"stage 2 done, {LOADS}", flush=True)


if __name__ == "__main__":
    main()
