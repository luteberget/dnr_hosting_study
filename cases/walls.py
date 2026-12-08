"""Calibration of the cases by the power flow of pgo-driver, without the new customer.

- serves(spec) says whether c1 or c2, held fixed over the whole year, meets every limit of the case's region.
- wall(spec) is the highest equal loading sA = sB of feeders A and B at which a fixed c1 or c2 serves the case, by
  bisection on [0.05, 1.5] to 0.001. None if neither serves it at 0.05.
- solar_wall(spec) is the highest rooftop solar pv_A on feeder A (peak over its head rating) at which a fixed c1 or c2
  serves the case, by bisection on [0, 2] to 0.001.
- substation_peak(spec) is the peak active power over the year out of feeder A's substation in the start
  configuration.

Every check is on all 8760 hours. Each one builds the instance (cases/build.py) in a temporary folder.
"""
import json
import subprocess

from . import build, flow

LO, HI, SOLAR_HI, TOL = 0.05, 1.5, 2.0, 0.001


def serves(spec):
    """"c1" or "c2", the first fixed configuration that meets every limit in every hour without the customer, or None."""
    with flow.case_dir() as d:
        build.write(spec, d)
        c = json.load(open(d / "case.json"))
        fits, _ = flow.check(d, [c["c1"], c["c2"]])
    return "c1" if fits[0] else "c2" if fits[1] else None


def _bisect(ok, lo, hi):
    """The highest x in [lo, hi] with ok(x), to TOL, if ok holds below that and fails above. lo if even lo fails is
    reported as None, hi if hi holds."""
    if ok(hi):
        return hi
    if not ok(lo):
        return None
    while hi - lo > TOL:
        x = round(0.5 * (lo + hi), 4)
        lo, hi = (x, hi) if ok(x) else (lo, x)
    return lo


def wall(spec):
    return _bisect(lambda s: serves(spec | {"sA": s, "sB": s}) is not None, LO, HI)


def solar_wall(spec):
    return _bisect(lambda pv: serves(spec | {"pv_A": pv}) is not None, 0.0, SOLAR_HI)


def substation_peak(spec):
    with flow.case_dir() as d:
        build.write(spec, d)
        g = build.grid(build.DEFAULTS | spec)
        t = g.tree()
        prov = g.node_ids[t.root[t.child_of(g.lidx[spec["feeder_A"]])]]
        subprocess.run(["dotnet", str(flow.DLL), "flow", str(d), "--out", str(d / "flow.json")], check=True, capture_output=True)
        return float(max(json.load(open(d / "flow.json"))["provider_p"][prov]))
