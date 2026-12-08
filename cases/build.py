"""One problem instance from one case (an entry of output/04_cases/cases.json, or a case being calibrated in stage 4).

A case names a grid, a location (normally open switch, swap line, customer node, feeders A and B), the loads of the
two feeders and changes to the network. The instance is the network of the case's region with the loads of every
consumer in every hour of 2018 and the new customer's node and profile. Built from output/01_grids/ and output/02_loads/ only.

How a case is built
1. Network. The converted grid, with the changes of the case.
   - tau. Every rated line that only c2 uses on the customer's path (not a feeder head, not a busbar element) gets
     a rating of at least tau times feeder A's head rating.
   - zfac. The lines of feeders A and B in the start configuration and the switch get zfac times their impedance.
   - capA. The provider of feeder A's substation gets a capacity of capA MW.
2. Base loads. Every consumer gets the base load set `loadset` (cineldi-l060 unless given).
3. Feeders A and B. With type "asis" a feeder keeps its base loads. Otherwise each consumer of the feeder gets the
   type's shape times its annual energy and its own AR(1) noise (sd 0.08, lag-1 correlation 0.8), with reactive
   power at its SMART-DS ratio. The residential type is res-no. The office type is office-us with its daily tables
   rolled by 10 - delta hours, and with the seasonal envelope of res-no (season_w 0). contrast scales the daily
   swing of both. Then electric vehicle and heat pump layers are added, and the feeder is scaled so that its peak
   apparent power over the year is sA (sB) times its head rating (asis and no sA keep the level).
4. Rooftop solar on feeder A with peak pv_A times its head rating, spread over its consumers in proportion to their
   energy, subtracted after the scaling.
5. The customer, a datacenter at `point`, 0.9 to 1 of its size in every hour.
6. The region, every node fed (in the start configuration) by a substation of the case, the substations of the
   customer and of both ends of the switch, together with every feeder joined to their feeders by a normally open
   switch. Only the region is written, and limits are checked only there.

The written folder holds network.json and start.json (PGO's format), year.json and year.bin (P then Q in MW and Mvar,
float32, hour major), and case.json (region nodes and providers, the open switches of c1 and c2, and whether the
case has rooftop solar). This is the input of pgo-driver.
"""
import copy
import json
from pathlib import Path

import numpy as np

from . import loads
from .grid import BUSBAR_A, KV, Grid
from .loads import NT
from .paths import GRIDS, LOADS

DEFAULTS = {"loadset": "cineldi-l060", "tau": None, "zfac": 1.0, "capA": None, "delta": 12, "contrast": 1.0,
            "typeA": "res", "typeB": "office", "sA": None, "sB": None, "layers": None, "pv_A": 0.0, "profile": "datacenter"}


def mva(amps):
    return float(amps) * KV / 1000.0


def c1c2(g, sp):
    """Open lines of c1 (the start configuration) and c2 (switch closed, swap line open)."""
    c1 = frozenset(g.start_open)
    return c1, frozenset((set(c1) - {g.lidx[sp["switch"]]}) | {g.lidx[sp["swap_line"]]})


def route_lines(g, sp):
    """Rated lines that only c2 uses on the customer's path, without feeder heads and busbar elements."""
    c1, c2 = c1c2(g, sp)
    node = g.nidx[sp["point"]]
    t1, t2 = g.tree(c1), g.tree(c2)
    p1, heads = set(t1.path_lines(node)), set(t2.heads) | set(t1.heads)
    return [e for e in t2.path_lines(node) if e not in p1 and e not in heads and not (g.imax[e] >= BUSBAR_A)]


def grid(sp):
    """The grid of case sp with its changes (step 1)."""
    g = Grid.load(GRIDS / sp["grid"])
    if sp["tau"] is None and sp["zfac"] == 1.0 and sp["capA"] is None:
        return g
    t = g.tree()
    net = copy.deepcopy(g.net)
    lines = net["lines"]
    hA = float(t.head_rating[g.lidx[sp["feeder_A"]]])
    if sp["tau"] is not None:
        for e in route_lines(g, sp):
            if not np.isnan(g.imax[e]) and sp["tau"] * hA > float(g.imax[e]) + 1e-9:
                lines[e]["imax"] = sp["tau"] * hA
    if sp["zfac"] != 1.0:
        fe = {g.lidx[sp["feeder_A"]], g.lidx[sp["feeder_B"]]}
        on = np.array([e not in t.open and t.feeder[t.child_of(e)] in fe for e in range(g.E)])
        on[g.lidx[sp["switch"]]] = True
        for e in np.where(on)[0]:
            lines[e]["r"] = float(lines[e]["r"]) * sp["zfac"]
            lines[e]["x"] = float(lines[e]["x"]) * sp["zfac"]
    if sp["capA"] is not None:
        prov = g.node_ids[t.root[t.child_of(g.lidx[sp["feeder_A"]])]]
        next(n for n in net["nodes"] if n["id"] == prov)["p_gen_max"] = float(sp["capA"])
    return Grid(net, g.start_ids, g.meta, g.consumers, g.path)


def base_loads(grid_name, loadset):
    """Base load set P, Q [8760, consumers] (memory mapped) and the consumer ids."""
    d = LOADS / grid_name
    return (np.load(d / f"{loadset}.P.npy", mmap_mode="r"), np.load(d / f"{loadset}.Q.npy", mmap_mode="r"),
            json.load(open(d / f"{loadset}.consumers.json")))


def type_shape(ty, sp):
    if ty == "res":
        return loads.shape("res-no", contrast=sp["contrast"])
    if ty == "office":
        return loads.shape("office-us", contrast=sp["contrast"], peak_shift=10 - sp["delta"], season_mix=0.0)
    raise ValueError(ty)


def add_layers(X, XQ, lay, cons, m):
    """Electric vehicles, an evening block of height ev times the bus's mean residential load, and heat pumps, a
    heating term adding the share hp of the bus's mean load, with reactive power 0.2 times the added power."""
    X, XQ = X.copy(), XQ.copy()
    mean = X.mean(0)
    if lay.get("ev"):
        res_share = np.array([cons.e_res_mwh[k] / max(cons.e_res_mwh[k] + cons.e_com_mwh[k], 1e-9) for k in m])
        X += loads.ev_block()[:, None] * (lay["ev"] * mean * res_share)[None, :]
    if lay.get("hp"):
        add = loads.hp_term()[:, None] * (lay["hp"] * mean)[None, :]
        X += add
        XQ += add * 0.2
    return X, XQ


def feeder_loads(sp, ty, cons, m, P, Q):
    """Unscaled loads X, XQ [8760, len(m)] of the consumers m of a feeder (step 3 before scaling)."""
    if ty == "asis":
        X, XQ = P[:, m].astype(float), Q[:, m].astype(float)
    else:
        sh = type_shape(ty, sp)
        X, qr = np.zeros((NT, len(m))), np.zeros(len(m))
        for j, k in enumerate(m):
            e = cons.e_res_mwh[k] + cons.e_com_mwh[k]
            # the set name "axes08-<grid>" seeds the noise, as in the earlier project, so the draws stay the same
            rng = loads.rng_for(f"axes08-{sp['grid']}", f"{cons.bus[k]}/{ty}", 1)
            X[:, j] = e / 8760.0 * sh * loads.ar1_noise(rng, NT, 0.08, 0.8)
            qr[j] = loads.mixed_qr(cons, k)
        XQ = X * qr[None, :]
    if sp["layers"]:
        X, XQ = add_layers(X, XQ, sp["layers"], cons, m)
    return X, XQ


def arrays(spec):
    """Grid g (with g.region_nodes, g.region_providers), loads P, Q [8760, consumers] (float32, MW and Mvar), the
    customer's profile s, and per feeder the scale factor and peak (step 1 to 6)."""
    sp = DEFAULTS | spec
    g = grid(sp)
    t = g.tree()
    P0, Q0, ids = base_loads(sp["grid"], sp["loadset"])
    col = [ids.index(b) for b in g.cons_ids] if ids != g.cons_ids else slice(None)
    P, Q = P0[:, col].astype(np.float32), Q0[:, col].astype(np.float32)
    cons = loads.energy_by_type(str(g.path))
    info = {}
    for side in ("A", "B"):
        f, ty, s = sp[f"feeder_{side}"], sp[f"type{side}"], sp[f"s{side}"]
        m = np.where(t.feeder[g.cons_node] == g.lidx[f])[0]
        rating = mva(t.head_rating[g.lidx[f]])
        X, XQ = feeder_loads(sp, ty, cons, m, P, Q)
        S = np.hypot(X.sum(1), XQ.sum(1))
        fac = s * rating / S.max() if s is not None else 1.0
        X, XQ = X * fac, XQ * fac
        rec = {"factor": float(fac), "peak_over_rating": float(S.max() * fac / rating), "rating_mva": rating, "consumers": int(len(m))}
        if side == "A" and sp["pv_A"] > 0:
            pv = loads.pv_shape()
            w = X.sum(0)
            Gk = sp["pv_A"] * rating / pv.max() * w / w.sum()
            X = X - pv[:, None] * Gk[None, :]
            rec["pv_peak_mw"] = float((pv * Gk.sum()).max())
        P[:, m], Q[:, m] = X, XQ
        info[side] = rec
    s = loads.profile(sp["profile"])
    set_region(g, t, sp)
    return g, P.astype(np.float32), Q.astype(np.float32), s, info


def set_region(g, t, sp):
    """The region of step 6, as g.region_nodes (mask) and g.region_providers (node indices)."""
    psub = g.meta["provider_substation"]
    sub = lambda n: psub.get(g.node_ids[t.root[n]])
    e = g.lidx[sp["switch"]]
    subs = {sub(g.nidx[sp["point"]]), sub(g.fr[e]), sub(g.to[e])}
    heads = {h for h in t.heads if sub(t.child_of(h)) in subs}
    for e2 in g.start_open:
        a, b = g.fr[e2], g.to[e2]
        if t.feeder[a] in heads and t.feeder[b] >= 0:
            heads.add(t.feeder[b])
        if t.feeder[b] in heads and t.feeder[a] >= 0:
            heads.add(t.feeder[a])
    roots = {t.root[t.child_of(h)] for h in heads}
    g.region_nodes = np.isin(t.root, list(roots))
    g.region_providers = sorted(roots)


def write(spec, d):
    """Writes the instance of case spec to folder d (which must exist). Returns the feeder information of arrays."""
    sp = DEFAULTS | spec
    g, P, Q, s, info = arrays(sp)
    d = Path(d)
    keep = g.region_nodes
    inside = keep[g.fr] & keep[g.to]
    json.dump(dict(g.net, nodes=[n for i, n in enumerate(g.net["nodes"]) if keep[i]],
                   lines=[l for e, l in enumerate(g.net["lines"]) if inside[e]]), open(d / "network.json", "w"))
    json.dump({"switch_settings": [{"line_id": l, "open": e in g.start_open} for e, l in enumerate(g.line_ids) if g.switchable[e] and inside[e]]},
              open(d / "start.json", "w"))
    cols = np.where(keep[g.cons_node])[0]
    json.dump({"T": int(P.shape[0]), "consumers": [g.cons_ids[k] for k in cols], "dtype": "float32",
               "customer": sp["point"], "profile": [float(x) for x in s]}, open(d / "year.json", "w"))
    with open(d / "year.bin", "wb") as f:
        f.write(np.ascontiguousarray(P[:, cols]).tobytes())
        f.write(np.ascontiguousarray(Q[:, cols]).tobytes())
    c1, c2 = c1c2(g, sp)
    names = lambda c: [g.line_ids[e] for e in sorted(c) if inside[e]]
    json.dump({"region_nodes": [g.node_ids[i] for i in np.where(keep)[0]], "region_providers": [g.node_ids[i] for i in g.region_providers],
               "c1": names(c1), "c2": names(c2), "has_pv": bool(sp["pv_A"] > 0)}, open(d / "case.json", "w"))
    return info
