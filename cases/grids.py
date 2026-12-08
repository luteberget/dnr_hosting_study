"""The converted grids, SMART-DS OpenDSS models turned into PGO networks.

Reads raw_data/smartds/ (GSO_urban and GSO_industrial) and raw_data/cineldi/standard_underground_cable_types.csv.
Stage 1. Writes output/01_grids/<grid>/ with network.json and start.json in PGO's format, consumers.csv (one row per MV
consumer bus), loads.csv (every load behind every consumer bus) and meta.json, for
  gso-us/A to F   clusters of neighboring GSO urban-suburban substations, each converted as one network
  gso-us-ind/D    cluster D with the industrial substations ihs2 and ihs4, joined by candidate normally open lines
                  across the boundary

Conversion rules
- The MV network is every bus not reachable through lines from a transformer winding below 1 kV. Components
  without a substation transformer are dropped.
- The MV bus of each 69/12.47 kV substation transformer is a provider at 1.03 pu with the transformer rating as
  capacity.
- Three-phase lines get their positive-sequence impedance, single-phase laterals their self impedance. imax is set
  only for three-phase lines (NormAmps times sqrt(3), PGO's current).
- A line with switch=y is switchable, and open if disabled. A chain through intermediate buses named A-Bx or A-Bxx
  (switch, conductor, switch) becomes one switchable line with the summed impedance, open if any part is open.
  Chains that end in a bus of another substation are dropped.
- Buses that no closed line connects to a provider are dropped, then transition buses of degree one. Every consumer
  kept is checked to be energized in an OpenDSS solve of the source model, and every consumer dropped to be dead
  there.
- Feeder regulators of the industrial area (two MV windings) become lines with the transformer's series impedance
  and rating, without tap control.
- Loads behind service transformers are summed onto the transformer's MV bus.

Candidate lines of gso-us-ind/D, between buses of different areas
1. Endpoints are trunk buses. A trunk bus is an MV bus next to a rated three-phase line that is not a busbar
   element, on a feeder of the start configuration.
2. A pair qualifies if the buses lie on different feeders at most 300 m apart.
3. A pair is dropped when an existing open switch joins the same two feeders with both ends within 500 m of the
   pair's ends, or when either side of the loop it closes has fewer than two switchable lines.
4. Of the pairs between the same two feeders the two shortest are kept, and at most three per pair of substations.
5. The line code is the most common code among the rated three-phase conductors within two hops of either end, with
   that code's median impedance per km. The length is the straight distance times 1.3. The rating is the smaller of
   the two ends' largest imax within two hops.
6. The cost is CINELDI's urban underground cable cost per km for the cross section that carries the rating, times
   the length, plus one remote controlled switch at 300,000 NOK.
7. Every candidate is normally open and switchable, has the id `ctie-<bus1>-<bus2>`, and carries `candidate` and
   `capex_nok`, which PGO ignores.
"""
import collections
import json
import math
import os
import re

import networkx as nx
import numpy as np
import opendssdirect as dss
import pandas as pd
from scipy.spatial import cKDTree

from .grid import BUSBAR_A, KV, Grid
from . import paths
from .paths import RAW, ROOT

V_PU_SUBSTATION = 1.03
CLUSTERS = {
    "A": ["uhs3_1247", "uhs4_1247", "uhs13_1247", "uhs14_1247"],
    "B": ["uhs1_1247", "uhs5_1247", "uhs7_1247", "uhs12_1247"],
    "C": ["uhs0_1247", "uhs10_1247", "uhs16_1247", "uhs19_1247"],
    "D": ["uhs8_1247", "uhs9_1247", "uhs15_1247", "uhs18_1247"],
    "E": ["uhs2_1247", "uhs11_1247"],
    "F": ["uhs6_1247", "uhs17_1247", "uhs20_1247"],
}
URBAN = ("smartds/GSO_urban", "urban-suburban", False)        # folder under raw_data, area, feeder regulators
INDUSTRIAL = ("smartds/GSO_industrial", "industrial", True)
# grid name -> (groups of (source, substations), with candidate lines)
GRIDS = {f"gso-us/{part}": ([(URBAN, subs)], False) for part, subs in CLUSTERS.items()}
GRIDS["gso-us-ind/D"] = ([(URBAN, CLUSTERS["D"]), (INDUSTRIAL, ["ihs2_1247", "ihs4_1247"])], True)
FILES = ("network.json", "start.json", "consumers.csv", "loads.csv", "meta.json")
RULES = {"d_boundary_m": 300.0, "existing_m": 500.0, "min_switchable_side": 2, "k_per_pair": 2, "k_total": 3,
         "routing_factor": 1.3, "switch_nok": 300000.0}
CABLES = [(295.0, "TSLE 3x1x95 Al / 25"), (370.0, "TSLE 3x1x150 Al / 25"), (1e9, "TSLE 3x1X240 Al / 35")]


def bus(b):
    return b.split(".")[0].lower()


def read_substation(root):
    """Lines, transformers and bus energization of one substation's OpenDSS model, without loads."""
    skip = re.compile(r"\s*(Solve|Export|Plot|Redirect\s+\S*(LoadShapes|Loads)|new monitor|new energymeter|Buscoords)", re.I)
    dss.Basic.DataPath(str(root))
    for line in (root / "Master.dss").read_text().splitlines():
        if line.strip() and not skip.match(line):
            dss.Text.Command(line)
    dss.Text.Command("Set mode=snapshot")
    dss.Solution.Solve()
    energized = collections.defaultdict(float)
    for name, vm in zip(dss.Circuit.AllNodeNames(), dss.Circuit.AllBusMagPu()):
        energized[bus(name)] = max(energized[bus(name)], vm)
    lines = []
    for name in dss.Lines.AllNames():
        dss.Lines.Name(name)
        dss.Circuit.SetActiveElement(f"Line.{name}")
        n, rm, xm, length = dss.Lines.Phases(), dss.Lines.RMatrix(), dss.Lines.XMatrix(), dss.Lines.Length()
        if n >= 3:
            diag = [i * n + i for i in range(n)]
            off = [i * n + j for i in range(n) for j in range(n) if i != j]
            r = (np.mean([rm[i] for i in diag]) - np.mean([rm[i] for i in off])) * length
            x = (np.mean([xm[i] for i in diag]) - np.mean([xm[i] for i in off])) * length
        else:
            r, x = rm[0] * length, xm[0] * length
        lines.append({"name": name, "b1": bus(dss.Lines.Bus1()), "b2": bus(dss.Lines.Bus2()), "sw": dss.Lines.IsSwitch(),
                      "enabled": dss.CktElement.Enabled(), "r": max(r, 1e-6), "x": max(x, 1e-6), "phases": n, "amps": dss.Lines.NormAmps()})
    trafos = []
    for name in dss.Transformers.AllNames():
        dss.Transformers.Name(name)
        dss.Circuit.SetActiveElement(f"Transformer.{name}")
        kvs, kvas, rpct = [], [], []
        for w in range(1, dss.Transformers.NumWindings() + 1):
            dss.Transformers.Wdg(w)
            kvs.append(dss.Transformers.kV()); kvas.append(dss.Transformers.kVA()); rpct.append(dss.Transformers.R())
        trafos.append({"name": name, "buses": [bus(b) for b in dss.CktElement.BusNames()], "kv": kvs, "kva": kvas,
                       "r_pct": sum(rpct), "xhl_pct": dss.Transformers.Xhl(), "substation": root.name})
    return lines, trafos, energized


def parse_loads(root):
    pat = re.compile(r"New Load\.(\S+).*?bus1=(\S+).*?kV=(\S+).*?kW=(\S+)\s+kvar=(\S+).*?yearly=(\S+)", re.I)
    return [{"name": m.group(1), "bus": bus(m.group(2)), "kw": float(m.group(4)), "kvar": float(m.group(5)), "shape": m.group(6), "root": root}
            for f in sorted(root.glob("*/Loads.dss")) for line in open(f) if (m := pat.search(line))]


def read_buscoords(roots):
    xy = {}
    for root in roots:
        for line in open(root / "Buscoords.dss"):
            parts = line.split()
            if len(parts) == 3:
                xy[parts[0].lower()] = (float(parts[1]), float(parts[2]))
    return xy


def line_codes(roots):
    """Line name -> (length in km, line code) from the source models."""
    pat = re.compile(r"New Line\.(\S+).*?Length=(\S+).*?Linecode=(\S+)", re.I)
    return {m.group(1).lower(): (float(m.group(2)), m.group(3)) for root in roots for d, _, files in os.walk(root)
            if "Lines.dss" in files for line in open(os.path.join(d, "Lines.dss")) if (m := pat.search(line))}


def xy_m(lon, lat, lon0=-79.8, lat0=36.07):
    """Local equirectangular projection in meters (Greensboro)."""
    R = 6371000.0
    return np.radians(np.asarray(lon) - lon0) * R * np.cos(np.radians(lat0)), np.radians(np.asarray(lat) - lat0) * R


def convert(roots, mv_regulators=False):
    """Merges the substations in roots into one PGO network. Their models share the buses of the normally open
    switches between them, so the union of their lines contains every such switch. Returns the network (open
    switches flagged with _open), the consumer buses, the loads behind each and counts."""
    lines, trafos, energized, seen = [], [], collections.defaultdict(float), set()
    for root in roots:
        l, t, e = read_substation(root)
        lines += [rec for rec in l if rec["name"] not in seen]
        seen |= {rec["name"] for rec in l}
        trafos += t
        for b, v in e.items():
            energized[b] = max(energized[b], v)
    if mv_regulators:
        for t in trafos:
            if len(t["buses"]) == 2 and all(1.0 <= kv < 30 for kv in t["kv"]):
                zb = t["kv"][0] ** 2 / (t["kva"][0] / 1000.0)
                lines.append({"name": t["name"], "b1": t["buses"][0], "b2": t["buses"][1], "sw": False, "enabled": True,
                              "r": max(t["r_pct"] / 100 * zb, 1e-6), "x": max(t["xhl_pct"] / 100 * zb, 1e-6), "phases": 3,
                              "amps": t["kva"][0] / (math.sqrt(3) * t["kv"][0])})
    glines = nx.Graph()
    glines.add_edges_from((l["b1"], l["b2"]) for l in lines)
    lv = set()
    for t in trafos:
        for b, kv in zip(t["buses"], t["kv"]):
            if kv < 1.0 and b not in lv:
                lv |= nx.node_connected_component(glines, b) if b in glines else {b}
    providers = {[b for b, kv in zip(t["buses"], t["kv"]) if kv < 30][0]: t for t in trafos if max(t["kv"]) > 30}
    mvlines = [l for l in lines if l["b1"] not in lv and l["b2"] not in lv]
    gmv = nx.Graph()
    gmv.add_edges_from((l["b1"], l["b2"]) for l in mvlines)
    keep = set()
    for p in providers:
        if p in gmv:
            keep |= nx.node_connected_component(gmv, p)
    mvlines = [l for l in mvlines if l["b1"] in keep]

    # loads onto MV buses through service transformers
    mv_of_lv, lvg = {}, glines.subgraph(lv)
    for t in trafos:
        mvb = [b for b, kv in zip(t["buses"], t["kv"]) if kv >= 1.0]
        lvb = [b for b, kv in zip(t["buses"], t["kv"]) if kv < 1.0]
        if max(t["kv"]) <= 30 and mvb and lvb:
            for b in lvb:
                for c in nx.node_connected_component(lvg, b):
                    mv_of_lv.setdefault(c, mvb[0])
    loads = [ld for root in roots for ld in parse_loads(root)]
    agg = collections.defaultdict(list)
    for ld in loads:
        b = ld["bus"] if ld["bus"] in keep else mv_of_lv.get(ld["bus"])
        if b in keep:
            agg[b].append(ld)

    nodes = []
    for b in sorted(keep):
        if b in providers:
            cap = max(providers[b]["kva"]) / 1000.0
            nodes.append({"id": b, "type": "provider", "v_gen": V_PU_SUBSTATION * KV, "p_gen_max": cap, "q_gen_max": cap, "q_gen_min": -cap})
        else:
            nodes.append({"id": b, "type": "consumer" if b in agg else "transition", "v_min": 0.95 * KV, "v_max": 1.05 * KV})
    plines = []
    for l in mvlines:
        rec = {"id": l["name"], "source": l["b1"], "target": l["b2"], "r": round(l["r"], 9), "x": round(l["x"], 9)}
        if l["phases"] >= 3 and l["amps"] > 0:
            rec["imax"] = l["amps"] * math.sqrt(3)
        if l["sw"]:
            rec.update(switchable=True, switching_cost=0.0, _open=not l["enabled"])
        elif not l["enabled"]:
            continue
        plines.append(rec)
    nodes, plines, collapsed = collapse_switch_chains(nodes, plines)
    nodes, plines, pruned = prune_unreachable(nodes, plines)
    kept = {n["id"] for n in nodes if n["type"] == "consumer"}
    dead_kept = sum(1 for b in kept if energized.get(b, 0.0) < 0.5)
    alive_dropped = sum(1 for b in agg if b not in kept and energized.get(b, 0.0) >= 0.5)
    if dead_kept or alive_dropped:
        raise RuntimeError(f"energization differs from OpenDSS, {dead_kept} kept dead, {alive_dropped} dropped alive")
    cons = sorted(kept)
    net = {"@schema_version": 1, "name": "+".join(r.name for r in roots), "nodes": nodes, "lines": plines}
    ids = {n["id"] for n in nodes}
    counts = {"lines": len(plines), "switchable": sum(1 for l in plines if l.get("switchable")), "open": sum(1 for l in plines if l.get("_open")),
              "providers": len(providers), "consumers": len(cons), "loads": len(loads), "chains_collapsed": collapsed, "nodes": len(nodes), **pruned,
              "provider_substation": {b: t["substation"] for b, t in providers.items() if b in ids}}
    return net, cons, {b: agg[b] for b in cons}, counts


def collapse_switch_chains(nodes, plines):
    """Contracts chains through intermediate buses (transition buses named A-Bx or A-Bxx of degree 2) into one
    line. Chains that end in an intermediate bus of degree 1 are dropped."""
    kind = {n["id"]: n["type"] for n in nodes}
    adj = collections.defaultdict(list)
    for i, l in enumerate(plines):
        adj[l["source"]].append(i); adj[l["target"]].append(i)
    pat = re.compile(r"^[^-]+-[^-]+x{1,2}$")
    inter = {b for b in kind if kind[b] == "transition" and pat.match(b) and len(adj[b]) <= 2}
    used, drop, new, collapsed = set(), set(), [], 0
    for b0 in sorted(inter):
        if b0 in drop or any(i in used for i in adj[b0]):
            continue
        chain, ends, buses = [], [], {b0}
        for li in adj[b0]:
            cur = b0
            while True:
                chain.append(li)
                l = plines[li]
                nxt = l["target"] if l["source"] == cur else l["source"]
                if nxt in inter and nxt not in buses:
                    buses.add(nxt)
                    others = [j for j in adj[nxt] if j != li]
                    if not others:
                        ends.append(None); break
                    cur, li = nxt, others[0]
                else:
                    ends.append(nxt); break
        if len(adj[b0]) == 1:
            ends.append(None)
        used.update(chain)
        drop |= buses
        if None in ends or len(ends) != 2 or ends[0] == ends[1]:
            continue
        parts = [plines[i] for i in chain]
        line = {"id": next((q["id"] for q in parts if q.get("switchable")), parts[0]["id"]), "source": ends[0], "target": ends[1],
                "r": round(sum(q["r"] for q in parts), 9), "x": round(sum(q["x"] for q in parts), 9)}
        if imax := [q["imax"] for q in parts if "imax" in q]:
            line["imax"] = min(imax)
        if any(q.get("switchable") for q in parts):
            line.update(switchable=True, switching_cost=0.0, _open=any(q.get("_open") for q in parts))
        new.append(line)
        collapsed += 1
    return [n for n in nodes if n["id"] not in drop], [l for i, l in enumerate(plines) if i not in used] + new, collapsed


def prune_unreachable(nodes, plines):
    """Drops buses that no closed line connects to a provider, then dangling transition buses."""
    kind = {n["id"]: n["type"] for n in nodes}
    g = nx.Graph()
    g.add_nodes_from(kind)
    g.add_edges_from((l["source"], l["target"]) for l in plines if not l.get("_open"))
    drop, stranded = set(), 0
    for comp in nx.connected_components(g):
        if not any(kind[b] == "provider" for b in comp):
            stranded += sum(1 for b in comp if kind[b] == "consumer")
            drop |= comp
    unreachable = len(drop)
    plines = [l for l in plines if l["source"] not in drop and l["target"] not in drop]
    while True:
        deg = collections.Counter([l["source"] for l in plines] + [l["target"] for l in plines])
        leaf = {b for b in kind if b not in drop and kind[b] == "transition" and deg[b] <= 1}
        if not leaf:
            break
        drop |= leaf
        plines = [l for l in plines if l["source"] not in leaf and l["target"] not in leaf]
    stats = {"unreachable_buses_dropped": unreachable, "dangling_buses_dropped": len(drop) - unreachable, "consumers_deenergized_dropped": stranded}
    return [n for n in nodes if n["id"] not in drop], plines, stats


def start_tree(net):
    """The start configuration of a converted network (open lines flagged _open)."""
    return Grid(net, [l["id"] for l in net["lines"] if l.get("_open")]).tree()


def candidates(net, roots, area_of_sub, provider_substation):
    """Candidate normally open lines between buses of different areas (rules in the module doc)."""
    R = RULES
    t = start_tree(net)
    g = t.grid
    ids = [n["id"] for n in net["nodes"]]
    lines = net["lines"]
    xy, codes = read_buscoords(roots), line_codes(roots)
    switchable = np.array([bool(l.get("switchable")) for l in lines])
    start_open = [e for e, l in enumerate(lines) if l.get("_open")]
    sub = [provider_substation.get(ids[t.root[n]]) for n in range(len(ids))]
    adj = collections.defaultdict(list)
    for e in range(len(lines)):
        adj[g.fr[e]].append(e); adj[g.to[e]].append(e)
    rated = ~np.isnan(g.imax) & (np.nan_to_num(g.imax) < BUSBAR_A)
    trunk = [n for n in range(len(ids)) if t.feeder[n] >= 0 and net["nodes"][n]["type"] != "provider" and any(rated[e] for e in adj[n]) and ids[n] in xy]
    X = np.array([xy_m(*xy[ids[n]]) for n in trunk])
    pos = lambda n: np.array(xy_m(*xy[ids[n]]))
    existing = [(frozenset((t.feeder[g.fr[e]], t.feeder[g.to[e]])), pos(g.fr[e]), pos(g.to[e]))
                for e in start_open if ids[g.fr[e]] in xy and ids[g.to[e]] in xy]
    near = lambda p, q: np.linalg.norm(p - q) <= R["existing_m"]
    nswitch = lambda path: sum(1 for e in path if switchable[e] and t.feeder[t.child_of(e)] >= 0)
    cand = []
    for i, j in cKDTree(X).query_pairs(R["d_boundary_m"]):
        u, v = trunk[i], trunk[j]
        fu, fv, su, sv = t.feeder[u], t.feeder[v], sub[u], sub[v]
        if fu == fv or area_of_sub[su] == area_of_sub[sv]:
            continue
        d = float(np.linalg.norm(X[i] - X[j]))
        key = frozenset((fu, fv))
        if any(k == key and ((near(pa, X[i]) and near(pb, X[j])) or (near(pb, X[i]) and near(pa, X[j]))) for k, pa, pb in existing):
            continue
        c = t.lca(u, v) if t.root[u] == t.root[v] else -1
        if min(nswitch(t.path_lines(u, c)), nswitch(t.path_lines(v, c))) < R["min_switchable_side"]:
            continue
        cand.append({"u": u, "v": v, "fu": fu, "fv": fv, "su": su, "sv": sv, "d": d})
    cand.sort(key=lambda c: c["d"])
    per_pair, per_sub, kept = collections.Counter(), collections.Counter(), []
    for c in cand:
        kp, ks = frozenset((c["fu"], c["fv"])), frozenset((c["su"], c["sv"]))
        if per_pair[kp] < R["k_per_pair"] and per_sub[ks] < R["k_total"]:
            per_pair[kp] += 1; per_sub[ks] += 1
            kept.append(c)
    cab = pd.read_csv(RAW / "cineldi" / "standard_underground_cable_types.csv", sep=";", encoding="utf-8-sig")
    cost_km = dict(zip(cab["type"].str.strip(), cab["cost_NOK_per_km_urban"].astype(str).str.replace(" ", "").astype(float)))

    def near_rated(n):
        seen, frontier, out = {n}, [n], set()
        for _ in range(2):
            nxt = []
            for a in frontier:
                for e in adj[a]:
                    if rated[e]:
                        out.add(e)
                    b = g.to[e] if g.fr[e] == a else g.fr[e]
                    if b not in seen:
                        seen.add(b); nxt.append(b)
            frontier = nxt
        return out
    code_of = lambda e: codes.get(lines[e]["id"].lower())
    recs = []
    for c in kept:
        lu, lv = near_rated(c["u"]), near_rated(c["v"])
        cond = [e for e in lu | lv if not switchable[e] and code_of(e) and code_of(e)[0] >= 0.005 and "switch" not in code_of(e)[1].lower()]
        cc = collections.Counter(code_of(e)[1] for e in cond)
        code = cc.most_common(1)[0][0] if cc else None
        same = [e for e in cond if code_of(e)[1] == code]
        rkm = float(np.median([lines[e]["r"] / code_of(e)[0] for e in same])) if same else 0.2
        xkm = float(np.median([lines[e]["x"] / code_of(e)[0] for e in same])) if same else 0.2
        rating = min(max(g.imax[e] for e in lu) if lu else np.inf, max(g.imax[e] for e in lv) if lv else np.inf)
        L = c["d"] * R["routing_factor"] / 1000.0
        cable = next(name for lim, name in CABLES if rating / math.sqrt(3) <= lim)
        bu, bv = ids[c["u"]], ids[c["v"]]
        recs.append({"id": f"ctie-{bu}-{bv}", "source": bu, "target": bv, "r": round(rkm * L, 9), "x": round(xkm * L, 9), "imax": float(rating),
                     "switchable": True, "switching_cost": 0.0, "candidate": True, "capex_nok": round(cost_km[cable] * L + R["switch_nok"]), "_open": True})
    return recs


def between_substations(net, provider_substation):
    """Lines that join the start trees of providers of different substations."""
    t = start_tree(net)
    g = t.grid
    ids = [n["id"] for n in net["nodes"]]
    sub = [provider_substation.get(ids[r]) if r >= 0 else None for r in t.root]
    return [l["id"] for e, l in enumerate(net["lines"]) if sub[g.fr[e]] and sub[g.to[e]] and sub[g.fr[e]] != sub[g.to[e]]]


def tables(net, cons, agg, roots, area_of_root, provider_substation):
    """consumers.csv and loads.csv."""
    xy = read_buscoords(roots)
    t = start_tree(net)
    ids = [n["id"] for n in net["nodes"]]
    nidx = {b: i for i, b in enumerate(ids)}
    rows, lrows = [], []
    for b in cons:
        n, loads = nidx[b], agg[b]
        res = [ld for ld in loads if ld["shape"].startswith("res_")]
        com = [ld for ld in loads if ld["shape"].startswith("com_")]
        lon, lat = xy.get(b, (np.nan, np.nan))
        rows.append({"bus": b, "substation": provider_substation[ids[t.root[n]]], "provider": ids[t.root[n]],
                     "feeder": net["lines"][t.feeder[n]]["id"] if t.feeder[n] >= 0 else None, "area": area_of_root[loads[0]["root"]],
                     "n_loads": len(loads), "kw_res": sum(ld["kw"] for ld in res), "kw_com": sum(ld["kw"] for ld in com),
                     "kvar_res": sum(ld["kvar"] for ld in res), "kvar_com": sum(ld["kvar"] for ld in com),
                     "res_shapes": ";".join(sorted({ld["shape"] for ld in res})), "com_shapes": ";".join(sorted({ld["shape"] for ld in com})),
                     "lon": lon, "lat": lat})
        lrows += [{"bus": b, "load": ld["name"], "kw": ld["kw"], "kvar": ld["kvar"], "shape": ld["shape"],
                   "profile_dir": str((ld["root"].parent / "profiles").relative_to(ROOT))} for ld in loads]
    df = pd.DataFrame(rows)
    df["x_m"], df["y_m"] = xy_m(df.lon.values, df.lat.values)
    return df, pd.DataFrame(lrows)


def build(grid, out):
    """Converts one grid of GRIDS into out/<grid>/. Its groups are converted one by one and then merged. meta.json
    is written last."""
    groups, with_candidates = GRIDS[grid]
    nets, cons, agg, counts, roots, area_of_root = [], [], {}, [], [], {}
    for (folder, area, mv_regulators), subs in groups:
        rs = [RAW / folder / s for s in subs]
        n, c, a, k = convert(rs, mv_regulators)
        nets.append(n); cons += c; agg.update(a); counts.append(k); roots += rs
        area_of_root |= {r: area for r in rs}
    net = {"@schema_version": 1, "name": "+".join(n["name"] for n in nets), "nodes": [x for n in nets for x in n["nodes"]],
           "lines": [x for n in nets for x in n["lines"]]}
    psub = {k: v for c in counts for k, v in c["provider_substation"].items()}
    between = [x for n, c in zip(nets, counts) for x in between_substations(n, c["provider_substation"])]
    area_of_sub = {r.name: a for r, a in area_of_root.items()}
    cdf, ldf = tables(net, cons, agg, roots, area_of_root, psub)
    name, part = grid.split("/")
    meta = {"grid": name, "part": part, "substations": [r.name for r in roots], "roots": [[str(r.parent.relative_to(ROOT)), r.name] for r in roots],
            "area_of_substation": area_of_sub, "switches_between_substations": between, "counts": counts[0] if len(counts) == 1 else counts,
            "provider_substation": psub, "source": {"dataset": "SMART-DS v1.0 2018 GSO", "license": "CC BY 4.0"}}
    if with_candidates:
        recs = candidates(net, roots, area_of_sub, psub)
        net["lines"] += recs
        meta["candidates"] = [r["id"] for r in recs]
    d = out / grid
    d.mkdir(parents=True, exist_ok=True)
    strip = lambda xs: [{k: v for k, v in x.items() if not k.startswith("_")} for x in xs]
    json.dump(dict(net, nodes=strip(net["nodes"]), lines=strip(net["lines"])), open(d / "network.json", "w"), indent=1, allow_nan=False)
    json.dump({"switch_settings": [{"line_id": l["id"], "open": bool(l.get("_open"))} for l in net["lines"] if l.get("switchable")]},
              open(d / "start.json", "w"), indent=1)
    cdf.to_csv(d / "consumers.csv", index=False)
    ldf.to_csv(d / "loads.csv", index=False)
    json.dump(meta, open(d / "meta.json", "w"), indent=1)
    print(f"{grid}: {len(net['nodes'])} nodes, {len(net['lines'])} lines, {len(cons)} consumers, {len(psub)} providers, "
          f"{len(between)} switches between substations, {len(meta.get('candidates', []))} candidates", flush=True)


def main():
    """Stage 1. Converts every grid that is missing (its meta.json is written last) and writes the checksums."""
    for g in GRIDS:
        if not (paths.GRIDS / g / "meta.json").exists():
            build(g, paths.GRIDS)
    paths.write_sums(paths.GRIDS, [paths.GRIDS / g / f for g in GRIDS for f in FILES])
    print(f"stage 1 done, {paths.GRIDS}", flush=True)


if __name__ == "__main__":
    main()
