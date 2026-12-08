"""The position group, the customer moved from a location toward feeder A's substation.

For a location of locations.MOVED_FROM, take the path from the customer's node up to feeder A's head and the
switchable lines on it. The share of a switchable line is the part of feeder A's annual energy (SMART-DS, residential
and commercial) below it. For each target share 0.2, 0.5 and 1, pick the switchable line whose share is closest, the
one nearer the substation if two are as close. Skip the target if that share is within 0.1 of the share of the
location's own swap line or of a share already taken. The moved customer goes to the consumer nearest to the picked
line (fewest lines) in the segment between it and the next switchable line below it, off the path and without
crossing a switchable line. The picked line is the swap line of the moved customer. Opening it and closing the
normally open switch moves the customer's block, now larger, to feeder B.
"""
import collections

import numpy as np

from . import loads
from .grid import Grid
from .paths import GRIDS

TARGETS = (0.2, 0.5, 1.0)


def moved(loc):
    """The moved customers of a completed location (locations.complete), as copies of it with point and swap_line
    changed and the share of feeder A's energy that c2 moves (share)."""
    g = Grid.load(GRIDS / loc["grid"])
    t = g.tree()
    cons = loads.energy_by_type(str(g.path))
    en = np.zeros(g.N)
    en[g.cons_node] = (cons.e_res_mwh + cons.e_com_mwh).to_numpy()
    cum = np.r_[0, np.cumsum(en[np.argsort(t.tin)])]
    below = lambda e: cum[t.tout[t.child_of(e)]] - cum[t.tin[t.child_of(e)]]
    n, fA = g.nidx[loc["point"]], g.lidx[loc["feeder_A"]]
    path = [x for x in t.path_lines(n) if t.feeder[t.child_of(x)] == fA]
    sws = [k for k, x in enumerate(path) if g.switchable[x]]
    share = {k: below(path[k]) / below(fA) for k in sws}
    used = [share[path.index(g.lidx[loc["swap_line"]])]]
    children = collections.defaultdict(list)
    for j in range(g.N):
        if t.pnode[j] >= 0:
            children[t.pnode[j]].append(j)
    is_cons = np.zeros(g.N, bool)
    is_cons[g.cons_node] = True
    on_path = {t.child_of(x) for x in path} | {n}
    out = []
    for target in TARGETS:
        k = min(sws, key=lambda k: (abs(share[k] - target), -k))
        if any(abs(share[k] - x) < 0.1 for x in used):
            continue
        used.append(share[k])
        lower = max((j for j in sws if j < k), default=-1)
        front = [t.child_of(path[j]) for j in range(k, lower, -1)]      # nodes of the segment on the path, nearest the line first
        seen, pick = set(), None
        while front and pick is None:
            nxt = []
            for v in front:
                if is_cons[v]:
                    pick = v
                    break
                seen.add(v)
                nxt += [c for c in children[v] if c not in on_path and c not in seen and not g.switchable[t.pline[c]]]
            front = nxt
        if pick is not None:
            out.append(loc | {"point": g.node_ids[pick], "swap_line": g.line_ids[path[k]], "share": float(share[k])})
    return out
