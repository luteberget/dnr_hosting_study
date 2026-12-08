"""The synthetic load types, fitted to measured series.

Reads raw_data/cineldi/ (the residential library, see cases/loads.py), raw_data/smartds/GSO_urban/ (the
commercial kW shapes, and Loads.dss for the kW of the loads that use each shape) and raw_data/met/kongsberg_2018.csv.
Writes output/02_loads/types.json (in stage 2).

Model, for hour t of 2018 on the wall clock index of cases/loads.py,

    p(t) = s(hour, weekday or weekend) m(month) (1 + beta HDH(t)),    HDH = max(0, 15 - T),

with s 24 weekday and 24 weekend values and m twelve monthly factors. The tables are scaled so that the model has
yearly mean 1 under the 2018 Kongsberg temperature.

Fit (`fit_table`). For a fixed beta the tables s and m are found by 30 alternating ratio of sums updates (a
multiplicative fit). beta is chosen on a grid of 0 to 0.15 per K in steps of 0.0025 by the least squares error of
the full model. Tables are rounded to 5 decimals. The fitted types are
  res-no      the unweighted mean of the CINELDI residential library series, with the heating term
  office-us   the SMART-DS GSO urban commercial shapes, weighted by the summed kW of the loads that use each shape,
              without temperature (beta = 0, no Greensboro temperature, the seasons lie in m)
"""
import json
import re

import numpy as np

from . import loads as L

BETA_GRID = np.linspace(0, 0.15, 61)
DT = L.WEEKEND.astype(int)            # 0 weekday, 1 weekend


def _ipf(r, iters=30):
    s, m = np.ones((2, 24)), np.ones(12)
    for _ in range(iters):
        m = np.bincount(L.MONTH, r, 12) / np.bincount(L.MONTH, s[DT, L.HOUR], 12)
        k = DT * 24 + L.HOUR
        s = (np.bincount(k, r, 48) / np.bincount(k, m[L.MONTH], 48)).reshape(2, 24)
    return s, m


def fit_table(x, T, heating):
    """Fits s (2, 24), m (12,) and beta to the series x (8760,). Returns a type dict with the fit quality."""
    best = None
    for b in (BETA_GRID if heating else [0.0]):
        r = x / (1 + b * L.hdh(T)) if b else x
        s, m = _ipf(r)
        sse = ((x - L._det(s, m, b, T)) ** 2).sum()
        if best is None or sse < best[0]:
            best = (sse, s, m, b)
    sse, s, m, b = best
    s = s / L._det(s, m, b, T).mean()
    return {"weekday": s[0].round(5).tolist(), "weekend": s[1].round(5).tolist(), "monthly": m.round(5).tolist(),
            "beta": float(b), "fit_r2_hourly": float(1 - sse / ((x - x.mean()) ** 2).sum())}


def smartds_kw(kind):
    """The summed kW of the GSO urban loads that use each kW shape of a kind (res or com), in smartds_profiles order."""
    w = {}
    pat = re.compile(r"kW=(\S+).*?yearly=" + kind + r"_kw_(\d+)_pu", re.I)
    for f in sorted((L.RAW / "smartds" / "GSO_urban").glob("*/*/Loads.dss")):
        for m in pat.finditer(f.read_text()):
            w[int(m[2])] = w.get(int(m[2]), 0.0) + float(m[1])
    return np.array([w.get(int(i), 0.0) for i in L.smartds_profiles(kind)[0]])


def fit_all():
    T = L.temperature()
    res = L.cineldi_residential()
    ids, com = L.smartds_profiles("com")
    wc = smartds_kw("com")
    src = {
        "res-no": (res.mean(1), True, f"CINELDI residential library, share >= 0.8, {res.shape[1]} series, unweighted mean of mean 1 series, "
                                      "2018 Kongsberg temperature"),
        "office-us": (com @ wc / wc.sum(), False, f"SMART-DS GSO urban commercial, {len(ids)} shapes, kW weighted mean, no temperature (beta = 0)"),
    }
    return {"model": "p(t) = E s(hour, weekday|weekend) m(month) (1 + beta HDH) noise, with the tables scaled to a yearly mean of 1 under the 2018 temperature",
            "time_index": "2018 wall clock hours (Norway local time with DST for the CINELDI fits), hour h = [h, h+1), 2018-01-01 a Monday",
            "hdh_base_C": L.T_HEAT,
            "types": {k: fit_table(x, T, heat) | {"fitted_to": note} for k, (x, heat, note) in src.items()}}


def build(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(fit_all(), indent=1))
    print(f"{path.name}: {', '.join(json.loads(path.read_text())['types'])}", flush=True)
