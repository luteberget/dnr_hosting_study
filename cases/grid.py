"""Grids and radial configurations. Topology only, the power flow runs in pgo-driver (cases/flow.py).

- `Grid` holds a network in index arrays. Units are those of PGO. kV line to line, MW, Mvar, ohm, and A of PGO's
  current (sqrt(3) times the phase current).
- `Tree` orients one radial configuration away from the providers. Euler tour intervals make "is node n below
  line e" an interval test. It gives the feeder of every node and the path of every node.

Feeders. Every SMART-DS provider feeds a substation busbar through lines rated 2078 A (busbar switches). A feeder
head is the first line below the provider that is not such a busbar element (imax below BUSBAR_A), and a feeder is
the subtree below its head. The feeder rating is the head's imax. If the head has none, it is the imax of the first
rated line below it along the branch with the most consumers.
"""
import collections
import json
from pathlib import Path

import numpy as np
import pandas as pd

BUSBAR_A = 2000.0
KV = 12.47


class NotRadial(Exception):
    pass


class Grid:
    def __init__(self, net, start_open, meta=None, consumers=None, path=None):
        """net is a PGO network dict, start_open the ids of the lines open in the start configuration."""
        self.net, self.meta, self.consumers, self.path = net, meta or {}, consumers, path
        nodes, lines = net["nodes"], net["lines"]
        self.node_ids = [n["id"] for n in nodes]
        self.nidx = {k: i for i, k in enumerate(self.node_ids)}
        self.node_type = [n["type"] for n in nodes]
        self.providers = [i for i, t in enumerate(self.node_type) if t == "provider"]
        self.line_ids = [l["id"] for l in lines]
        self.lidx = {k: i for i, k in enumerate(self.line_ids)}
        self.fr = np.array([self.nidx[l["source"]] for l in lines])
        self.to = np.array([self.nidx[l["target"]] for l in lines])
        self.r = np.array([float(l["r"]) for l in lines])
        self.x = np.array([float(l["x"]) for l in lines])
        self.imax = np.array([float(l["imax"]) if l.get("imax") is not None else np.nan for l in lines])
        self.switchable = np.array([bool(l.get("switchable")) for l in lines])
        self.vgen = {i: float(nodes[i]["v_gen"]) for i in self.providers}
        self.pgen_max = {i: nodes[i].get("p_gen_max") for i in self.providers}
        self.vmin = np.array([n.get("v_min", np.nan) if n["type"] != "provider" else np.nan for n in nodes])
        self.vmax = np.array([n.get("v_max", np.nan) if n["type"] != "provider" else np.nan for n in nodes])
        self.start_ids = list(start_open)
        self.start_open = {self.lidx[k] for k in start_open}
        self.cons_ids = list(consumers.bus) if consumers is not None else [b for b, t in zip(self.node_ids, self.node_type) if t == "consumer"]
        self.cons_node = np.array([self.nidx[b] for b in self.cons_ids])

    @classmethod
    def load(cls, path):
        """A grid folder (network.json, start.json, meta.json, consumers.csv)."""
        p = Path(path)
        start = json.load(open(p / "start.json"))
        return cls(json.load(open(p / "network.json")), [s["line_id"] for s in start["switch_settings"] if s["open"]],
                   json.load(open(p / "meta.json")), pd.read_csv(p / "consumers.csv", float_precision="round_trip"), p)

    @property
    def N(self):
        return len(self.node_ids)

    @property
    def E(self):
        return len(self.line_ids)

    def tree(self, open_set=None):
        return Tree(self, self.start_open if open_set is None else open_set)


class Tree:
    """One radial configuration. Raises NotRadial if the configuration is not radial."""

    def __init__(self, grid, open_set):
        g = self.grid = grid
        self.open = set(open_set)
        N = g.N
        adj = [[] for _ in range(N)]
        closed = [e for e in range(g.E) if e not in self.open]
        for e in closed:
            adj[g.fr[e]].append((e, g.to[e])); adj[g.to[e]].append((e, g.fr[e]))
        pl, pn = np.full(N, -1), np.full(N, -1)
        seen = np.zeros(N, bool)
        order, used = [], set()
        for p in g.providers:
            if seen[p]:
                raise NotRadial("providers connected")
            seen[p] = True
            q = collections.deque([p])
            while q:
                i = q.popleft()
                order.append(i)
                for e, j in adj[i]:
                    if e in used:
                        continue
                    used.add(e)
                    if seen[j]:
                        raise NotRadial(f"cycle or provider path at line {g.line_ids[e]}")
                    seen[j] = True
                    pl[j], pn[j] = e, i
                    q.append(j)
        if not seen.all():
            raise NotRadial(f"{(~seen).sum()} nodes unreachable")
        if len(used) != len(closed):
            raise NotRadial("closed line outside the trees")
        self.order, self.pline, self.pnode = np.asarray(order), pl, pn
        children = [[] for _ in range(N)]
        for j in order:
            if pn[j] >= 0:
                children[pn[j]].append(j)
        tin, tout, root, depth = np.zeros(N, int), np.zeros(N, int), np.full(N, -1), np.zeros(N, int)
        t = 0
        for p in g.providers:
            stack = [(p, 0)]
            root[p] = p
            while stack:
                n, k = stack.pop()
                if k == 0:
                    tin[n] = t; t += 1
                if k < len(children[n]):
                    stack.append((n, k + 1))
                    c = children[n][k]
                    root[c] = p; depth[c] = depth[n] + 1
                    stack.append((c, 0))
                else:
                    tout[n] = t
        self.tin, self.tout, self.root, self.depth = tin, tout, root, depth
        size = np.array([tp == "consumer" for tp in g.node_type], int)
        for j in order[::-1]:
            if pn[j] >= 0:
                size[pn[j]] += size[j]
        self.feeder = np.full(N, -1)                 # head line of every node, -1 on busbar nodes
        self.heads = []
        for j in order:
            e = pl[j]
            if e < 0:
                continue
            if self.feeder[pn[j]] >= 0:
                self.feeder[j] = self.feeder[pn[j]]
            elif not (g.imax[e] >= BUSBAR_A):
                self.feeder[j] = e
                self.heads.append(e)
        self.head_rating = {}
        for e in self.heads:
            j, rating = self.child_of(e), g.imax[e]
            while np.isnan(rating) and children[j]:
                j = max(children[j], key=lambda c: size[c])
                rating = g.imax[pl[j]]
            self.head_rating[e] = rating

    def child_of(self, e):
        a, b = self.grid.fr[e], self.grid.to[e]
        return a if self.pline[a] == e else b

    def below(self, e, nodes):
        """Boolean mask of which of `nodes` lie in the subtree below the closed line e."""
        c = self.child_of(e)
        t = self.tin[nodes]
        return (t >= self.tin[c]) & (t < self.tout[c])

    def path_lines(self, n, stop=-1):
        """Closed lines from node n up to node stop or to its provider, nearest first."""
        out = []
        while n != stop and self.pline[n] >= 0:
            out.append(self.pline[n]); n = self.pnode[n]
        return out

    def lca(self, a, b):
        """The lowest common ancestor of nodes a and b, or -1 if they lie in different trees."""
        while a != b:
            if self.depth[a] >= self.depth[b]:
                if self.pnode[a] < 0:
                    return -1
                a = self.pnode[a]
            else:
                if self.pnode[b] < 0:
                    return -1
                b = self.pnode[b]
        return a
