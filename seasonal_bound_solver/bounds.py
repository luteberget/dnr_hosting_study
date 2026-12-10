"""Stage 6, the seasonal bound. For a case where the search found that hourly switching hosts more than two seasons
do, a proof of how much of that increase is real.

    uv run --frozen python -I -m seasonal_bound_solver.bounds ID       # case ID, write output/06_bounds/ID.json
    uv run --frozen python -I -m seasonal_bound_solver.bounds --todo   # the ids still to do, one per line

The search (stage 5) gives S2, the largest size a schedule of two seasons was found to host, and H, the same for one
configuration per hour. Both are lower bounds. The case is studied here if H is above S2 by at least 0.02 MW and 2 %.

What it does for one case
1. Reads the search result output/05_search/ID.json and builds the case's instance, which must have the checksum the
   search recorded.
2. Tries the claims "no schedule of two seasons hosts x MW" at x = H - p (H - S2), for p = 0.998, 0.9, 0.75, 0.5, 0.25
   and 0.002, largest first, and stops at the first proof. A proof at x shows that the seasonal capacity is below x,
   so at least the share p of the increase from S2 to H is real. A claim without a proof goes on to the next share.
   A schedule of two seasons that hosts x (from the search, or found by the claim) shows the claim is false, and
   shares at or below x are skipped.
3. Bisects between the first proof and the claim before it with the time the case has left. A proof at the middle
   moves the proven end there. A claim that fails, because a schedule hosts the size or because the claim ran out of
   time, moves the other end there. It stops when the two ends are within 0.5 % of H - S2.
4. Writes output/06_bounds/ID.json with S2, H, the largest size lo a schedule of two seasons was found to host, the
   smallest proven bound hi, the size failed where the bisection stopped below hi, the share proven
   (H - hi) / (H - S2), the claims, and the git commit of the code (with changed true if the code differed from it).
   A claim that ran out of time proves nothing either way, so failed can be below the true seasonal capacity. Only lo
   and hi are bounds.

A claim (proof.py) starts from the hours where the configurations of the searched seasonal schedule fail, and from
the day where the best of the searched configurations fails worst. A claim may use 300 s and a case 1800 s, on one
thread. A case is done when its result exists, and the result is written under a temporary name and renamed. Give each
case to one process at a time. Running many cases works as in stage 5 (see solver/search.py).
"""
import itertools
import json
import os
import sys
import time

import numpy as np

from cases.instances import cases, instance
from cases.paths import BOUNDS, SEARCH, code
from .proof import Checker, prove, season_check, season_verdict

SHARES = (0.998, 0.9, 0.75, 0.5, 0.25, 0.002)  # shares of H - S2 to prove, in the order tried
TOL = 0.005                                    # the bisection stops when hi - failed is below TOL (H - S2)
CLAIM_TL, CASE_TL = 300, 1800                  # time limit of one claim and of all the claims of one case (s)


def gain(hi, lo):
    """The paper's increase: at least 0.02 MW and 2 %"""
    return hi - lo >= 0.02 and hi - lo >= 0.02 * lo


def studied(cid):
    """The search result of case cid, if the case has one with H over S2, else None"""
    f = SEARCH / f"{cid}.json"
    if not f.exists():
        return None
    r = json.load(open(f))
    return r if gain(r["levels"]["H"]["size"], r["levels"]["S2"]["size"]) else None


def year(d):
    """The network (PGO dict) of instance folder d, a function giving the node loads [T, N] of some hours with the
    customer at mw, and the number of days"""
    net = json.load(open(d / "network.json"))
    y = json.load(open(d / "year.json"))
    T, C = y["T"], len(y["consumers"])
    a = np.fromfile(d / "year.bin", dtype=np.float32)
    P, Q = a[:T * C].reshape(T, C), a[T * C:].reshape(T, C)
    nidx = {n["id"]: i for i, n in enumerate(net["nodes"])}
    at = np.array([nidx[c] for c in y["consumers"]])
    cust, s = nidx[y["customer"]], np.asarray(y["profile"], float)

    def node_loads(hours, mw):
        Pn, Qn = np.zeros((len(hours), len(nidx))), np.zeros((len(hours), len(nidx)))
        np.add.at(Pn.T, at, P[hours].T.astype(float))
        np.add.at(Qn.T, at, Q[hours].T.astype(float))
        Pn[:, cust] += mw * s[hours]
        return Pn, Qn
    return net, node_loads, T // 24


def claim(d, r, mw, tl, log=print):
    """The claim S2 < mw on instance folder d with search result r. It starts from the hours where the configurations
    of the searched seasonal schedule fail (season_check), and from the day where the best of the configurations of
    all searched levels fails worst, at the worst hour of each of them. If every day has one of those configurations
    that fits it, the start is instead the hours season_check gives for each pair of them. If the searched seasonal
    schedule or such a pair hosts mw, there is no claim."""
    net, node_loads, n_days = year(d)
    s2 = [r["configs"][i] for i in dict.fromkeys(run[1] for run in r["levels"]["S2"]["runs"])]
    every = [r["configs"][i] for i in dict.fromkeys(run[1] for L in ("F", "S2", "H") for run in r["levels"][L]["runs"])]
    check = Checker(d)
    try:
        verdict, hours = season_check(check, s2, mw, n_days)
        msg = "the seasonal schedule of the search fits"
        if verdict != "fits":
            fits, viol = check.hours(every, mw, range(24 * n_days))
            per_day = viol.reshape(len(every), n_days, 24)
            best = per_day.max(axis=2).min(axis=0)          # per day, the worst violation of its best configuration
            d1 = int(np.argmax(best))
            if best[d1] > 0:
                hours = hours + [24 * d1 + int(np.argmax(per_day[c, d1])) for c in range(len(every))]
            else:
                for a, b in itertools.combinations(range(len(every)), 2):
                    v, h = season_verdict(fits[[a, b]], viol[[a, b]], n_days)
                    if v == "fits":
                        verdict, msg = v, "a seasonal schedule of two searched configurations fits"
                        break
                    hours = hours + h
        if verdict == "fits":
            return {"mw": mw, "result": msg}
        return prove(net, lambda h: node_loads(h, mw), check, mw, sorted(set(hours)), n_days, tl, log=log)
    finally:
        check.close()


def bounds(cid, log=print):
    """Writes the result of case cid, unless it exists"""
    out = BOUNDS / f"{cid}.json"
    if out.exists():
        print(f"{cid} is done", flush=True)
        return
    r = studied(cid)
    if r is None:
        sys.exit(f"{cid} has no search result with H over S2")
    S2, H = r["levels"]["S2"]["size"], r["levels"]["H"]["size"]
    share = lambda x: round((H - x) / (H - S2), 4)
    lo, hi, failed, claims, t0 = S2, None, S2, [], time.time()
    left = lambda: CASE_TL - (time.time() - t0)
    with instance(cases()[cid], expect=r["checksum"]) as (d, checksum):

        def attempt(x, step):
            """The claim S2 < x, recorded. True if proven, and lo and failed move up if not"""
            nonlocal lo, failed
            rec = claim(d, r, x, min(CLAIM_TL, left()), log=log)
            steps = rec.pop("steps", [])
            claims.append(rec | {"step": step, "share": share(x), "iters": len(steps), "last": steps[-1] if steps else {}})
            log(f"{cid} S2 < {x:.4f} ({step}, share {share(x)}): {rec['result']}")
            if rec["result"] == "INFEASIBLE":
                return True
            if "fits" in rec["result"] or "meets" in rec["result"]:
                lo = max(lo, x)
            failed = max(failed, x)
            return False

        for p in SHARES:
            x = H - p * (H - S2)
            if x <= lo:
                continue
            if left() < 60:
                break
            if attempt(x, "share"):
                hi = x
                break
        while hi is not None and hi - failed > TOL * (H - S2) and left() >= 60:
            x = (failed + hi) / 2
            if attempt(x, "bisect"):
                hi = x
    res = {"id": cid, "checksum": checksum, "code": code(), "S2": S2, "H": H, "lo": lo, "hi": hi, "failed": failed,
           "proven": None if hi is None else share(hi), "time_s": round(time.time() - t0, 1), "claims": claims}
    BOUNDS.mkdir(parents=True, exist_ok=True)
    tmp = BOUNDS / f"{cid}.json.tmp-{os.getpid()}"
    json.dump(res, open(tmp, "w"), indent=1, default=str)
    tmp.rename(out)
    print(f"{cid} done in {res['time_s']:.0f} s, S2 {S2:.3f}, H {H:.3f}, proven below {hi}", flush=True)


def main():
    args = sys.argv[1:]
    if args == ["--todo"]:
        for cid in cases():
            if not (BOUNDS / f"{cid}.json").exists() and studied(cid) is not None:
                print(cid)
        return
    if len(args) != 1:
        sys.exit(__doc__)
    bounds(args[0], log=lambda m: print(m, flush=True))


if __name__ == "__main__":
    main()
