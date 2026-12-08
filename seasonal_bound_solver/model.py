"""The model of the seasonal bound: the network of an instance in one hour as a mixed-integer second-order cone
program (MISOCP), for Gurobi.

The model is a relaxation of the exact power flow, so if no configuration satisfies it, none meets the limits. It is
the branch flow (DistFlow) model in its second-order cone relaxation, with constraints that make the configuration
radial. To be sound and small it has these parts.
- Limits are widened to the tolerances of the exact evaluation (voltage 1e-5, current and providers 1e-4, plus 1e-7).
- Bridges (lines every radial configuration closes) are closed with a fixed orientation.
- Laterals, the subtrees below bridges with no cycle, are replaced by their net load and losses at the attachment
  node. Per lateral and hour, the exact DistFlow of the lateral on 801 attachment voltages, with derivative bounds per
  cell (no monotonicity assumed), gives the range of attachment voltages where every limit inside holds, a cap on its
  losses, and a lower bound on losses times voltage (a cone cut).
- Total losses are bounded by the provider ratings minus the net load.

Used by proof.py, which ties the hours of the model together and checks every configuration it proposes exactly.
"""
import math
from dataclasses import dataclass

import numpy as np

VTOL, ITOL, EXTRA = 1e-5, 1e-4, 1e-7           # tolerances of the exact evaluation, plus a small extra
GRID = 801                                      # attachment voltages per lateral


# ---------------------------------------------------------------- instance
@dataclass
class Inst:
    """The region's network as arrays (kV, MW, Mvar, ohm, A) with the node loads of the model's hours [T, N]"""
    node_ids: list
    providers: list
    vgen: dict
    pgen_max: dict
    vmin: np.ndarray
    vmax: np.ndarray
    line_ids: list
    fr: np.ndarray
    to: np.ndarray
    r: np.ndarray
    x: np.ndarray
    imax: np.ndarray
    switchable: np.ndarray
    P: np.ndarray
    Q: np.ndarray

    N = property(lambda s: len(s.node_ids))
    E = property(lambda s: len(s.line_ids))
    T = property(lambda s: s.P.shape[0])

    def vref(self):
        return float(np.mean([self.vgen[p] for p in self.providers]))


def instance(net, P, Q):
    """Inst from a PGO network dict and node loads [T, N] in its node order, with the limits widened to the
    evaluation's tolerances"""
    nodes, lines = net["nodes"], net["lines"]
    nidx = {n["id"]: i for i, n in enumerate(nodes)}
    providers = [i for i, n in enumerate(nodes) if n["type"] == "provider"]
    f = 1 + ITOL + EXTRA
    lim = lambda k: np.array([n.get(k, np.nan) if n["type"] != "provider" else np.nan for n in nodes], float)
    return Inst(node_ids=[n["id"] for n in nodes], providers=providers,
                vgen={i: float(nodes[i]["v_gen"]) for i in providers},
                pgen_max={i: (None if nodes[i].get("p_gen_max") is None else float(nodes[i]["p_gen_max"]) * f) for i in providers},
                vmin=lim("v_min") * (1 - VTOL - EXTRA), vmax=lim("v_max") * (1 + VTOL + EXTRA),
                line_ids=[l["id"] for l in lines], fr=np.array([nidx[l["source"]] for l in lines]),
                to=np.array([nidx[l["target"]] for l in lines]), r=np.array([float(l["r"]) for l in lines]),
                x=np.array([float(l["x"]) for l in lines]),
                imax=np.array([float(l["imax"]) * f if l.get("imax") is not None else np.nan for l in lines]),
                switchable=np.array([bool(l.get("switchable", False)) for l in lines]), P=np.asarray(P, float), Q=np.asarray(Q, float))


def vbounds(inst):
    """Squared voltage bounds per node (kV^2), providers fixed, 0.5 to 1.5 times the reference where a node has none"""
    vref = inst.vref()
    lo = np.where(np.isnan(inst.vmin), 0.5 * vref, inst.vmin) ** 2
    hi = np.where(np.isnan(inst.vmax), 1.5 * vref, inst.vmax) ** 2
    for p in inst.providers:
        lo[p] = hi[p] = inst.vgen[p] ** 2
    return lo, hi


def loss_bound(inst, t):
    """Losses of a configuration that meets the limits: the providers' output, at most their ratings, minus the net
    load (1e9 if a provider has no rating)"""
    caps = [inst.pgen_max[p] for p in inst.providers]
    if any(c is None for c in caps):
        return 1e9
    nonprov = np.ones(inst.N, bool)
    nonprov[inst.providers] = False
    return float(sum(caps) - inst.P[t][nonprov].sum()) * (1 + 1e-6) + 1e-6


# ---------------------------------------------------------------- bridges and laterals
class Bridges:
    """Bridges of the network with all providers merged into one root. Every radial configuration closes a bridge,
    oriented away from the root, and the nodes below it are the same in every configuration. line[e] = (parent end,
    child end). pure() gives the laterals (bridges with no cycle below), chains the series paths on cycles."""

    def __init__(self, inst):
        N, R = inst.N, inst.N
        rep = np.arange(N + 1)
        rep[inst.providers] = R
        adj = [[] for _ in range(N + 1)]
        for e in range(inst.E):
            a, b = rep[inst.fr[e]], rep[inst.to[e]]
            if a != b:
                adj[a].append((b, e))
                adj[b].append((a, e))
        tin, tout, low, pe = np.full(N + 1, -1), np.zeros(N + 1, int), np.zeros(N + 1, int), np.full(N + 1, -1)
        tin[R] = 0
        timer, seq, stack, found = 1, [R], [(R, iter(adj[R]))], []
        while stack:     # iterative DFS with low links
            u, it = stack[-1]
            for w, e in it:
                if e == pe[u]:
                    continue
                if tin[w] < 0:
                    pe[w] = e
                    tin[w] = low[w] = timer
                    timer += 1
                    seq.append(w)
                    stack.append((w, iter(adj[w])))
                    break
                low[u] = min(low[u], tin[w])
            else:
                stack.pop()
                tout[u] = timer
                if stack:
                    p = stack[-1][0]
                    low[p] = min(low[p], low[u])
                    if low[u] > tin[p]:
                        found.append((pe[u], p, u))
        reached = tin[:N] >= 0
        reached[inst.providers] = True
        if not reached.all():
            raise ValueError("network not connected")
        self.seq = np.array(seq)
        self.line, self.span = {}, {}
        for e, p, u in found:
            if p == R:
                p = inst.fr[e] if inst.fr[e] in inst.providers else inst.to[e]
            self.line[e] = (int(p), int(u))
            self.span[e] = (int(tin[u]), int(tout[u]))
        self._chains(inst)
        self._pure(inst)

    def _chains(self, inst):
        """Maximal chains of lines on cycles (series paths through nodes that touch two such lines). At most one line of
        a chain can be open."""
        cyc = [e for e in range(inst.E) if e not in self.line and inst.fr[e] != inst.to[e]
               and not (inst.fr[e] in inst.providers and inst.to[e] in inst.providers)]
        inc = {}
        for e in cyc:
            for n in (inst.fr[e], inst.to[e]):
                inc.setdefault(n, []).append(e)
        prov = set(inst.providers)
        interior = {n for n, es in inc.items() if len(es) == 2 and n not in prov}
        self.cycle_nodes = [n for n in inc if n not in prov]
        seen, self.chains = set(), []
        for e0 in cyc:
            if e0 in seen:
                continue
            chain = [e0]
            seen.add(e0)
            for end in (inst.fr[e0], inst.to[e0]):
                n, e = end, e0
                while n in interior:
                    e = inc[n][0] if inc[n][1] == e else inc[n][1]
                    if e in seen:
                        break
                    seen.add(e)
                    chain.append(e)
                    n = inst.to[e] if inst.fr[e] == n else inst.fr[e]
            self.chains.append(chain)

    def _pure(self, inst):
        """Laterals: {top bridge: (attachment node, nodes in preorder)}, and pure_parent (node -> its parent line)"""
        mark = np.zeros(inst.N)
        mark[self.cycle_nodes] = 1.0
        cb = self.below(mark)
        pure = {e for e in self.line if cb[e] == 0}
        into = {j: e for e, (i, j) in self.line.items()}
        top = [e for e in pure if not (self.line[e][0] in into and into[self.line[e][0]] in pure)]
        self.pure, self.pure_parent = {}, {}
        for e in sorted(top):
            a, b = self.span[e]
            nodes = [int(n) for n in self.seq[a:b]]
            self.pure[e] = (self.line[e][0], nodes)
            for n in nodes:
                self.pure_parent[n] = into[n]

    def below(self, y):
        """Sum of a node vector over the nodes below each bridge"""
        cs = np.concatenate([[0.0], np.cumsum(np.concatenate([np.asarray(y, float), [0.0]])[self.seq])])
        return {e: float(cs[b] - cs[a]) for e, (a, b) in self.span.items()}


def _seg(sub):
    return np.r_[0, np.flatnonzero(np.diff(sub)) + 1]


def lateral_solve(inst, br, t, G=GRID, tol=1e-12, maxit=300):
    """Exact DistFlow of every lateral for G attachment voltages over the attachment node's band. Returns the solution
    per node and grid point and which grid points converged."""
    keys = list(br.pure)
    vlo, vhi = vbounds(inst)
    nodes = [n for e in keys for n in br.pure[e][1]]
    pos = {n: i for i, n in enumerate(nodes)}
    line = np.array([br.pure_parent[n] for n in nodes], int)
    ppos = np.array([pos.get(br.line[e][0], -1) for e in line], int)
    sub = np.repeat(np.arange(len(keys)), [len(br.pure[e][1]) for e in keys])
    ra = np.array([br.pure[e][0] for e in keys], int)
    grid = vlo[ra][:, None] + np.linspace(0.0, 1.0, G)[None, :] * (vhi[ra] - vlo[ra])[:, None]
    v0 = grid[sub]
    r, x = inst.r[line][:, None], inst.x[line][:, None]
    z2 = r ** 2 + x ** 2
    p, q = np.repeat(inst.P[t, nodes][:, None], G, 1), np.repeat(inst.Q[t, nodes][:, None], G, 1)
    n = len(nodes)
    v, l = v0.copy(), np.zeros_like(v0)
    coldiff = np.full(G, np.inf)

    def flows(l):
        Pf, Qf = p + r * l, q + x * l
        for i in range(n - 1, -1, -1):
            if ppos[i] >= 0:
                Pf[ppos[i]] += Pf[i]
                Qf[ppos[i]] += Qf[i]
        return Pf, Qf

    with np.errstate(all="ignore"):
        for _ in range(maxit):
            Pf, Qf = flows(l)
            vp = np.where(ppos[:, None] >= 0, v[np.maximum(ppos, 0)], v0)
            lnew = (Pf ** 2 + Qf ** 2) / vp
            vnew = np.empty_like(v)
            for i in range(n):
                vpar = v0[i] if ppos[i] < 0 else vnew[ppos[i]]
                vnew[i] = vpar - 2 * (r[i] * Pf[i] + x[i] * Qf[i]) + z2[i] * lnew[i]
            d = np.maximum(np.abs(lnew - l), np.abs(vnew - v))
            coldiff = np.where(np.isfinite(d).all(0), d.max(0) if n else np.zeros(G), np.inf)
            l, v = lnew, vnew
            if np.isfinite(coldiff).all() and coldiff.max() < tol:
                break
        Pf, Qf = flows(l)
        vp = np.where(ppos[:, None] >= 0, v[np.maximum(ppos, 0)], v0)
    fin = np.isfinite(Pf) & np.isfinite(Qf) & np.isfinite(l) & np.isfinite(v) & (v > 0) & (vp > 0)
    ok = (coldiff < max(tol * 100, 1e-10))[None, :] & np.logical_and.reduceat(fin, _seg(sub), axis=0)
    return dict(keys=keys, nodes=nodes, ppos=ppos, sub=sub, line=line, ra=ra, grid=grid, r=r, x=x, z2=z2,
                P=Pf, Q=Qf, l=l, v=v, ok=ok)


def cell_bounds(S, iters=6):
    """Derivative bounds of the exact lateral solution over every grid cell of attachment voltages u.

    Differentiating the DistFlow equations of a lateral by u gives, with A = sum r |l'| and B = sum x |l'| over its
    lines and W = max(1, max |v'|), a linear system (A, B, W) <= M (A, B, W) + (0, 0, 1) whose coefficients are bounded
    on a box around the cell's two end solutions. If I - M has positive leading minors, (A, B, W) <= (I - M)^-1 (0, 0, 1),
    and the box is valid if the cell width times every derivative bound is below the box margin (the solution cannot
    leave the box within the cell). Every quantity is then Lipschitz on the cell with the derived constant. Returns per
    lateral and cell whether this was verified, and the constants."""
    ppos, sub, r, x, z2, grid = S["ppos"], S["sub"], S["r"], S["x"], S["z2"], S["grid"]
    nL, G = grid.shape
    n = len(S["nodes"])
    h = grid[:, 1:] - grid[:, :-1]
    hn = h[sub]
    seg = _seg(sub)
    ends = {k: (S[k][:, :-1], S[k][:, 1:]) for k in ("P", "Q", "l", "v")}
    fin = S["ok"][:, :-1] & S["ok"][:, 1:]
    rho = {k: np.abs(b - a) + 1e-9 * (1 + np.maximum(np.abs(a), np.abs(b))) for k, (a, b) in ends.items()}
    rho = {k: np.where(np.isfinite(v), v, 0.0) for k, v in rho.items()}
    ua = grid[:, :-1]
    out = None
    with np.errstate(all="ignore"):
        for it in range(iters):
            (Pa, Pb), (Qa, Qb), (la, lb), (va, vb) = ends["P"], ends["Q"], ends["l"], ends["v"]
            supP = np.maximum(np.abs(Pa), np.abs(Pb)) + rho["P"]
            supQ = np.maximum(np.abs(Qa), np.abs(Qb)) + rho["Q"]
            supl = np.maximum(la, lb) + rho["l"]
            vlo_box = np.minimum(va, vb) - rho["v"]
            infvp = np.where(ppos[:, None] >= 0, vlo_box[np.maximum(ppos, 0)], ua[sub])
            good = infvp > 0
            iv = np.where(good, 1.0 / np.where(good, infvp, 1.0), np.inf)
            terms = {"a11": 2 * r * supP * iv, "a12": 2 * r * supQ * iv, "c1": r * supl * iv,
                     "a21": 2 * x * supP * iv, "a22": 2 * x * supQ * iv, "c2": x * supl * iv}
            sums = {k: np.add.reduceat(tv, seg, axis=0) for k, tv in terms.items()}
            pe = [2 * r + 2 * z2 * supP * iv, 2 * x + 2 * z2 * supQ * iv, z2 * supl * iv]
            ps = [np.empty_like(pe[0]) for _ in range(3)]
            for i in range(n):           # path sums from the attachment node, parents before children
                for k in range(3):
                    ps[k][i] = pe[k][i] + (ps[k][ppos[i]] if ppos[i] >= 0 else 0.0)
            em = [np.maximum.reduceat(ps[k], seg, axis=0) for k in range(3)]
            M = np.zeros((nL, G - 1, 3, 3))
            M[..., 0, 0], M[..., 0, 1], M[..., 0, 2] = sums["a11"], sums["a12"], sums["c1"]
            M[..., 1, 0], M[..., 1, 1], M[..., 1, 2] = sums["a21"], sums["a22"], sums["c2"]
            M[..., 2, 0], M[..., 2, 1], M[..., 2, 2] = em
            IM = np.eye(3)[None, None] - M
            d2 = IM[..., 0, 0] * IM[..., 1, 1] - IM[..., 0, 1] * IM[..., 1, 0]
            d3 = np.linalg.det(np.where(np.isfinite(IM), IM, 0.0))
            mok = np.isfinite(M).all((-1, -2)) & (IM[..., 0, 0] > 0) & (d2 > 0) & (d3 > 0)
            rhs = np.zeros((nL, G - 1, 3, 1))
            rhs[..., 2, 0] = 1.0
            sol = np.linalg.solve(np.where(mok[..., None, None], IM, np.eye(3)[None, None]), rhs)[..., 0]
            A = np.where(mok, np.maximum(sol[..., 0], 0), np.inf)
            B = np.where(mok, np.maximum(sol[..., 1], 0), np.inf)
            W = np.where(mok, np.maximum(sol[..., 2], 1), np.inf)
            An, Bn, Wn = A[sub], B[sub], W[sub]
            D = {"P": An, "Q": Bn, "v": Wn, "l": (2 * supP * An + 2 * supQ * Bn + supl * Wn) * iv}
            fail = np.zeros((nL, G - 1), bool)
            for k in D:
                fail |= np.logical_or.reduceat(~(hn * D[k] < rho[k]), seg, axis=0)
            out = dict(verified=fin & mok & ~fail, A=A, B=B, Dv=D["v"], Dl=D["l"], h=h)
            if not (fin & mok & fail).any():
                break
            for k in D:
                need = 2 * hn * D[k] + 1e-9 * (1 + rho[k])
                rho[k] = np.where(np.isfinite(need), np.maximum(rho[k], need), rho[k])
    return out


def lateral_bounds(inst, br, t):
    """Per lateral (top bridge e): (attachment node, attachment v range [kV^2], loss cap lam, mu or None, ok, Cp, Cq).
    A cell is excluded if a limit inside is violated on all of it by the Lipschitz bound; the range is the hull of the
    other cells. Cp, Cq (lam u >= Cp) are the smallest Lipschitz lower bounds over those cells. A cell that is not
    verified is never excluded and switches the cap and the cut of its lateral off. ok False: every cell is excluded."""
    S = lateral_solve(inst, br, t)
    cb = cell_bounds(S)
    keys, sub, grid, ra, nodes = S["keys"], S["sub"], S["grid"], S["ra"], S["nodes"]
    h, ver = cb["h"], cb["verified"]
    hn = h[sub]
    seg = _seg(sub)
    vmx = np.where(np.isnan(inst.vmax[nodes]), np.inf, inst.vmax[nodes] ** 2)[:, None]
    vmn = np.where(np.isnan(inst.vmin[nodes]), -np.inf, inst.vmin[nodes] ** 2)[:, None]
    imx = np.where(np.isnan(inst.imax[S["line"]]), np.inf, (inst.imax[S["line"]] / 1000.0) ** 2)[:, None]
    with np.errstate(all="ignore"):
        va, vb, la, lb = S["v"][:, :-1], S["v"][:, 1:], S["l"][:, :-1], S["l"][:, 1:]
        v_lo = (va + vb) / 2 - cb["Dv"] * hn / 2
        v_hi = (va + vb) / 2 + cb["Dv"] * hn / 2
        l_lo = (la + lb) / 2 - cb["Dl"] * hn / 2
        bad = ((v_lo > vmx) | (v_hi < vmn) | (l_lo > imx)) & np.isfinite(v_lo) & np.isfinite(v_hi) & np.isfinite(l_lo)
        lam = np.add.reduceat(S["r"] * S["l"], seg, axis=0)
        mu = np.add.reduceat(S["x"] * S["l"], seg, axis=0)
        lam_hi = (lam[:, :-1] + lam[:, 1:]) / 2 + cb["A"] * h / 2
        mu_hi = (mu[:, :-1] + mu[:, 1:]) / 2 + cb["B"] * h / 2
        ua, ub = grid[:, :-1], grid[:, 1:]
        fP_lo = (lam[:, :-1] * ua + lam[:, 1:] * ub) / 2 - (cb["A"] * ub + lam_hi) * h / 2
        fQ_lo = (mu[:, :-1] * ua + mu[:, 1:] * ub) / 2 - (cb["B"] * ub + mu_hi) * h / 2
    excl = np.logical_or.reduceat(bad, seg, axis=0) & ver
    out = {}
    for k, e in enumerate(keys):
        cand = np.where(~excl[k])[0]
        if len(cand) == 0:
            out[e] = (int(ra[k]), float(grid[k, 0]), float(grid[k, -1]), None, None, False, 0.0, 0.0)
            continue
        lcap = mcap = None
        Cp = Cq = 0.0
        if ver[k, cand].all():
            lv, mv = lam_hi[k, cand].max(), mu_hi[k, cand].max()
            if np.isfinite(lv) and np.isfinite(mv):
                lcap, mcap = float(lv * (1 + 1e-9) + 1e-12), float(mv * (1 + 1e-9) + 1e-12)
            fp, fq = fP_lo[k, cand].min(), fQ_lo[k, cand].min()
            if np.isfinite(fp) and np.isfinite(fq):
                Cp, Cq = max(0.0, float(fp)) * (1 - 1e-9), max(0.0, float(fq)) * (1 - 1e-9)
        out[e] = (int(ra[k]), float(grid[k, cand.min()]), float(grid[k, cand.max() + 1]), lcap, mcap, True, Cp, Cq)
    return out


# ---------------------------------------------------------------- the model of one hour
def arc_limits(inst, t, L, arcs, signed, br):
    """Flow bounds per arc: the net load below plus losses in [0, L] (reactive [0, max(x/r) L]), fixed below a bridge.
    The squared current is bounded by L / r, the flow over the lowest voltage, and the rating."""
    xr = float(np.max(inst.x / inst.r))
    nonprov = np.ones(inst.N, bool)
    nonprov[inst.providers] = False
    p, q = inst.P[t] * nonprov, inst.Q[t] * nonprov
    if signed:
        P0, P1 = float(np.minimum(p, 0).sum()), float(np.maximum(p, 0).sum()) + L
        Q0, Q1 = float(np.minimum(q, 0).sum()), float(np.maximum(q, 0).sum()) + xr * L
    else:
        P0, P1, Q0, Q1 = 0.0, float(p.sum()) + L, 0.0, float(q.sum()) + xr * L
    sub_p, sub_q = br.below(p), br.below(q)
    lo, _ = vbounds(inst)
    out = {}
    for e, k, i, j in arcs:
        if e in sub_p:
            b = (sub_p[e], sub_p[e] + L, sub_q[e], sub_q[e] + xr * L)
            if not signed:
                b = (max(b[0], 0.0), b[1], max(b[2], 0.0), b[3])
        else:
            b = (P0, P1, Q0, Q1)
        s2 = max(abs(b[0]), abs(b[1])) ** 2 + max(abs(b[2]), abs(b[3])) ** 2
        lm = min(L / inst.r[e], s2 / lo[i])
        if not math.isnan(inst.imax[e]):
            lm = min(lm, (inst.imax[e] / 1000.0) ** 2)
        out[(e, k)] = b + (lm,)
    return out


class Block:
    """Variables and constraints of one hour t, in per unit (voltage base the mean provider voltage, 1 MVA).

    Per line two arcs with a binary beta (the arc is its head's parent arc, the line closed and oriented away from the
    providers). One parent per node, no arc into a provider, and a commodity from the providers to every node on a cycle
    make the configuration radial. Bridges are closed with fixed orientation, at most one line per chain is open.
    DistFlow per arc: v_j = v_i - 2 (r P + x Q) + z^2 l when beta = 1 (big-M otherwise), P^2 + Q^2 <= l v_i in
    perspective form, power balance at every node. Laterals are replaced by their net load and losses at the
    attachment node (see lateral_bounds). sos: branch first on whether a chain has an open line, then where."""

    def __init__(self, m, inst, br, t, lat, sos=False, prefix=""):
        import gurobipy as gp
        from gurobipy import GRB
        N, E = inst.N, inst.E
        L = loss_bound(inst, t)
        isprov = np.zeros(N, bool)
        isprov[inst.providers] = True
        signed = bool((inst.P[t][~isprov] < 0).any() or (inst.Q[t][~isprov] < 0).any())
        vlo, vhi = vbounds(inst)
        fixed = br.line
        elim_nodes, attach = set(), {}
        for e, (ra, nodes) in br.pure.items():
            elim_nodes.update(nodes)
            attach.setdefault(ra, []).append(e)
        self.elim_lines = {br.pure_parent[n] for n in elim_nodes}
        keep = [n for n in range(N) if n not in elim_nodes]
        Vb2 = inst.vref() ** 2
        vlo, vhi = vlo / Vb2, vhi / Vb2
        r, xx = inst.r / Vb2, inst.x / Vb2
        vl, vu = vlo.copy(), vhi.copy()     # the attachment range of each lateral narrows its node's band
        for e, (ra, _) in br.pure.items():
            if lat[e][5]:
                vl[ra], vu[ra] = max(vl[ra], lat[e][1] / Vb2), min(vu[ra], lat[e][2] / Vb2)
        self.v = m.addVars(keep, lb=[vl[n] for n in keep], ub=[vu[n] for n in keep], name=f"{prefix}v")
        arcs = []
        for e in range(E):
            if e in self.elim_lines:
                continue
            ends = (inst.fr[e], inst.to[e])
            for k in (0, 1):
                i, j = ends[k], ends[1 - k]
                if isprov[j] or (e in fixed and fixed[e] != (i, j)):
                    continue
                arcs.append((e, k, i, j))
        self.arcs = arcs
        lim = arc_limits(inst, t, L, arcs, signed, br)
        isfix = {(e, k): e in fixed for e, k, i, j in arcs}
        self.beta = {(e, k): m.addVar(vtype=GRB.BINARY, lb=1.0 if isfix[(e, k)] else 0.0, ub=1.0, name=f"{prefix}b[{e},{k}]") for e, k, i, j in arcs}
        self.P, self.Q, self.l = {}, {}, {}
        for e, k, i, j in arcs:
            a = (e, k)
            P0, P1, Q0, Q1, lm = lim[a]
            if not isfix[a]:
                P0, Q0, P1, Q1 = min(P0, 0.0), min(Q0, 0.0), max(P1, 0.0), max(Q1, 0.0)
            self.P[a] = m.addVar(lb=P0, ub=P1, name=f"{prefix}P[{e},{k}]")
            self.Q[a] = m.addVar(lb=Q0, ub=Q1, name=f"{prefix}Q[{e},{k}]")
            self.l[a] = m.addVar(ub=lm * Vb2, name=f"{prefix}l[{e},{k}]")
        self.x = {}
        for e in range(E):
            if e in self.elim_lines:
                self.x[e] = gp.LinExpr(1.0)
                continue
            terms = [self.beta[(e, k)] for k in (0, 1) if (e, k) in self.beta]
            self.x[e] = gp.quicksum(terms)
            if e in fixed:
                continue
            if not inst.switchable[e]:
                m.addConstr(self.x[e] == 1)
            elif terms:
                m.addConstr(self.x[e] <= 1)
        into, out = [[] for _ in range(N)], [[] for _ in range(N)]
        for e, k, i, j in arcs:
            into[j].append((e, k))
            out[i].append((e, k))
        nonprov = [j for j in keep if not isprov[j]]
        for j in nonprov:
            m.addConstr(gp.quicksum(self.beta[a] for a in into[j]) == 1)
        m.addConstr(gp.quicksum(self.x[e] for e in range(E)) == N - len(inst.providers))
        # single commodity flow to the nodes on cycles
        dem = np.zeros(N)
        dem[br.cycle_nodes] = 1.0
        K = float(dem.sum())
        cnt = br.below(dem)
        f = {}
        for a in self.beta:
            if isfix[a]:
                f[a] = m.addVar(lb=cnt[a[0]], ub=cnt[a[0]])
            else:
                f[a] = m.addVar(ub=K)
                m.addConstr(f[a] <= K * self.beta[a])
        for j in nonprov:
            m.addConstr(gp.quicksum(f[a] for a in into[j]) - gp.quicksum(f[a] for a in out[j]) == dem[j])
        for ch in br.chains:
            if len(ch) > 1:
                m.addConstr(gp.quicksum(1 - self.x[e] for e in ch) <= 1)
        if sos:
            for ch in br.chains:
                sw = [e for e in ch if inst.switchable[e]]
                if len(sw) < 2:
                    continue
                y = m.addVar(vtype=GRB.BINARY)
                y.BranchPriority = 10
                o = [m.addVar(ub=1.0) for _ in sw]
                for e, oe in zip(sw, o):
                    m.addConstr(oe == 1 - self.x[e])
                m.addConstr(gp.quicksum(o) == y)
                m.addSOS(GRB.SOS_TYPE1, o, list(range(1, len(o) + 1)))
        for e, k, i, j in arcs:
            a = (e, k)
            b = self.beta[a]
            z2 = r[e] ** 2 + xx[e] ** 2
            drop = self.v[j] - self.v[i] + 2 * (r[e] * self.P[a] + xx[e] * self.Q[a]) - z2 * self.l[a]
            if isfix[a]:
                m.addConstr(drop == 0)
                m.addConstr(self.P[a] * self.P[a] + self.Q[a] * self.Q[a] <= self.l[a] * self.v[i])
                continue
            P0, P1, Q0, Q1, lm = lim[a]
            m.addConstr(self.P[a] <= max(P1, 0.0) * b)
            m.addConstr(self.Q[a] <= max(Q1, 0.0) * b)
            if P0 < 0:
                m.addConstr(self.P[a] >= P0 * b)
            if Q0 < 0:
                m.addConstr(self.Q[a] >= Q0 * b)
            m.addConstr(self.l[a] <= lm * Vb2 * b)
            m.addConstr(drop <= (vhi[j] - vlo[i]) * (1 - b))
            m.addConstr(drop >= -(vhi[i] - vlo[j]) * (1 - b))
            w = m.addVar(ub=vhi[i])          # perspective cone: w = v_i beta
            m.addConstr(w <= self.v[i])
            m.addConstr(w <= vhi[i] * b)
            m.addConstr(self.P[a] * self.P[a] + self.Q[a] * self.Q[a] <= self.l[a] * w)
        # laterals: net load plus losses lam, mu at the attachment node, lam u >= Cp and mu u >= Cq as cones
        sub_p, sub_q, lam_terms = {}, {}, []
        for ra, es in attach.items():
            for e in es:
                nodes = br.pure[e][1]
                _, _, _, lcap, mcap, _, Cp, Cq = lat[e]
                lam_v = m.addVar(ub=L if lcap is None else min(L, lcap))
                mu_v = m.addVar(ub=GRB.INFINITY if mcap is None else mcap)
                for expr, C in ((lam_v, Cp), (mu_v, Cq)):
                    if C > 0:
                        sv = m.addVar(lb=math.sqrt(C / Vb2), ub=math.sqrt(C / Vb2))
                        m.addConstr(sv * sv <= expr * self.v[ra])
                sub_p[ra] = sub_p.get(ra, 0.0) + float(inst.P[t, nodes].sum()) + lam_v
                sub_q[ra] = sub_q.get(ra, 0.0) + float(inst.Q[t, nodes].sum()) + mu_v
                lam_terms.append(lam_v)
        for j in keep:
            pin = gp.quicksum(self.P[a] - r[a[0]] * self.l[a] for a in into[j])
            qin = gp.quicksum(self.Q[a] - xx[a[0]] * self.l[a] for a in into[j])
            pout = gp.quicksum(self.P[a] for a in out[j]) + sub_p.get(j, 0.0)
            qout = gp.quicksum(self.Q[a] for a in out[j]) + sub_q.get(j, 0.0)
            if isprov[j]:
                g = m.addVar(lb=-GRB.INFINITY if signed else 0.0, ub=inst.pgen_max[j] if inst.pgen_max[j] is not None else GRB.INFINITY)
                m.addConstr(pout - pin == g)
            else:
                m.addConstr(pin - pout == inst.P[t, j])
                m.addConstr(qin - qout == inst.Q[t, j])
        self.loss = gp.quicksum(r[a[0]] * self.l[a] for a in self.beta) + gp.quicksum(lam_terms)
        m.addConstr(self.loss <= L)
