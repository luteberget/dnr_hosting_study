"""The proof that no schedule of two seasons hosts the new customer at x MW, on an instance folder.

A schedule of two seasons has one configuration on each of two blocks of whole days, and the year wraps. The proof
(prove) solves the model of model.py over a set of hours. The hours of one day share a configuration. Around the
circle of the model's days a binary per gap allows a change of configuration, and at most two gaps change. With three
days or more, a model without a solution rules out every schedule of two seasons.

The set of hours starts small and grows in a cutting-plane loop:
- Every configuration the solver proposes is checked by pgo-driver's exact flow (Checker) on the days of the model
  where it is used. One that fails on a day is excluded on that day (a no-good cut).
- When every day passes, season_check looks at the whole year. If the configurations form a schedule of two seasons
  that meets every limit, the claim is false and the loop ends without a proof. Otherwise season_check returns the
  hours that rule them out, and these join the model.
- After ADD_AFTER rejected configurations, the worst hour of one that is not yet in the model joins it, and the
  model is solved again with the cuts found so far.
- A final INFEASIBLE is confirmed by a second solve with another seed.
"""
import itertools
import json
import subprocess
import time

import numpy as np

from cases.paths import DRIVER
from .model import Block, Bridges, instance, lateral_bounds

MIPGAP, SOFTMEM = 1e-4, 2.5
ADD_AFTER = 10                                  # rejected configurations before their worst new hour joins the model


class Checker:
    """pgo-driver's check command on a case folder, kept running: exact flows of configurations on given hours"""

    def __init__(self, d):
        self.p = subprocess.Popen(["dotnet", str(DRIVER), "check", str(d)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, bufsize=1)

    def __call__(self, configs, size, hours):
        """Per configuration (open switch names): (fits in every hour, largest violation, hour of it)"""
        self.p.stdin.write(json.dumps({"configs": [sorted(c) for c in configs], "size": size, "hours": [int(h) for h in hours]}) + "\n")
        self.p.stdin.flush()
        r = json.loads(self.p.stdout.readline())
        return list(zip(r["fits"], r["viol"], r["worst"]))

    def hours(self, configs, size, hours):
        """Per configuration and hour: fits [C, T] (bool) and violation [C, T]"""
        self.p.stdin.write(json.dumps({"configs": [sorted(c) for c in configs], "size": size, "hours": [int(h) for h in hours],
                                       "per_hour": True}) + "\n")
        self.p.stdin.flush()
        r = json.loads(self.p.stdout.readline())
        return np.array(r["hour_fits"], bool), np.array(r["hour_viol"], float)

    def close(self):
        self.p.stdin.close()
        self.p.wait()


def season_check(check, configs, mw, n_days):
    """Do the configurations (one or two, open switch names) form a schedule of two seasons that meets the limits in
    every hour of the year at mw? A season is a block of consecutive days, and the year wraps. Returns ("fits", days of
    configs[0]) or ("add", hours), the hours that rule out these configurations at once: a day where none of them
    fits, or for two, four days in turn where only the first fits and only the second, which need four changes."""
    fits, viol = check.hours(configs, mw, range(24 * n_days))
    return season_verdict(fits, viol, n_days)


def season_verdict(fits, viol, n_days):
    """season_check from the exact check of one or two configurations on every hour of the year (fits, viol [C, T])"""
    configs = fits
    day_fits = fits.reshape(len(configs), n_days, 24).all(axis=2)
    dviol = viol.reshape(len(configs), n_days, 24)
    if day_fits[0].all():
        return "fits", list(range(n_days))
    if len(configs) == 2 and day_fits[1].all():
        return "fits", []
    if len(configs) == 1:
        return "add", [int(np.argmax(viol[0]))]
    a, b = day_fits
    neither = np.where(~a & ~b)[0]
    if len(neither):        # the hour of those days where both fail by the most
        both = np.minimum(dviol[0, neither], dviol[1, neither])
        k = int(np.argmax(both))
        return "add", [int(24 * neither[k // 24] + k % 24)]
    lab = np.where(a & ~b, 1, np.where(b & ~a, 2, 0))
    forced = [d for d in range(n_days) if lab[d]]
    runs = []           # runs of equal labels in the cyclic order of the forced days, as lists of days
    for d in forced:
        if runs and lab[runs[-1][0]] == lab[d]:
            runs[-1].append(d)
        else:
            runs.append([d])
    if len(runs) > 1 and lab[runs[0][0]] == lab[runs[-1][0]]:
        runs[0] = runs.pop() + runs[0]
    if len(runs) <= 2:      # the first season runs from the day after the run of the second to the end of its own
        rb = next(r for r in runs if lab[r[0]] == 2)
        ra = next((r for r in runs if lab[r[0]] == 1), None)
        start, end = (rb[-1] + 1) % n_days, ra[-1] if ra else (rb[0] - 1) % n_days
        return "fits", [(start + i) % n_days for i in range((end - start) % n_days + 1)]
    hours = []
    for run in runs[:4]:     # one day of each of four runs, at the hour where the other configuration fails most
        other = 1 if lab[run[0]] == 1 else 0
        d = max(run, key=lambda d: dviol[other, d].max())
        hours.append(int(24 * d + np.argmax(dviol[other, d])))
    return "add", hours


def prove(net, node_loads, check, mw, hours, n_days, tl=300, threads=1, log=print):
    """Is there a schedule of two seasons over the n_days days of the year that meets every limit in every hour with
    the customer at mw? net is the instance's network (PGO dict), node_loads(hours) the node loads [T, N] with the
    customer at mw, check the exact check (Checker). Starts from the given hours. Returns a record whose result is
    INFEASIBLE (the proof that no such schedule exists), "configuration meets the limits" (a schedule of one or two
    configurations that does, in open), or no proof (time limit, or no hour left to add)."""
    import gurobipy as gp
    from gurobipy import GRB
    env = gp.Env(empty=True)
    env.setParam("OutputFlag", 0)
    env.start()
    S = sorted(set(int(h) for h in hours))
    t_start = time.time()
    steps, nogoods, lat_cache = [], [], {}
    exact = {"checks": 0, "year_checks": 0}
    for it in itertools.count():
        remaining = tl - (time.time() - t_start)
        if remaining < 30:
            steps.append({"iter": it, "result": "time limit"})
            break
        P, Q = node_loads(S)
        inst = instance(net, P, Q)
        br = Bridges(inst)
        for t, h in enumerate(S):
            if h not in lat_cache:
                lat_cache[h] = lateral_bounds(inst, br, t)
        m = gp.Model(env=env)
        m.Params.Threads, m.Params.TimeLimit, m.Params.MIPGap, m.Params.Seed = threads, tl - (time.time() - t_start), MIPGAP, 0
        m.Params.SoftMemLimit, m.Params.LazyConstraints = SOFTMEM, 1
        blocks = [Block(m, inst, br, t, lat_cache[h], sos=(t == 0), prefix=f"t{t}_") for t, h in enumerate(S)]
        m.update()
        free = [e for e in range(inst.E) if e not in blocks[0].elim_lines and e not in br.line]
        sw = [e for e in free if inst.switchable[e]]
        # rep[d]: the block of the first hour of model day d, which holds the configuration of the day
        mdays = sorted({h // 24 for h in S})
        rep = {}
        for t, h in enumerate(S):
            rep.setdefault(h // 24, t)
        for t, h in enumerate(S):
            r0 = rep[h // 24]
            if t != r0:
                for e in free:
                    m.addConstr(blocks[t].x[e] == blocks[r0].x[e])
        n_changes = len(mdays) if len(mdays) >= 3 else 0
        if n_changes:
            ch = m.addVars(n_changes, vtype=GRB.BINARY, name="change")
            for i, d in enumerate(mdays):
                xa, xb = blocks[rep[d]].x, blocks[rep[mdays[(i + 1) % len(mdays)]]].x
                for e in sw:
                    m.addConstr(xa[e] - xb[e] <= ch[i])
                    m.addConstr(xb[e] - xa[e] <= ch[i])
            m.addConstr(ch.sum() <= 2)
        betas = {d: [blocks[t].beta[(e, k)] for e in sw for k in (0, 1) if (e, k) in blocks[t].beta] for d, t in rep.items()}
        beta_line = {d: [e for e in sw for k in (0, 1) if (e, k) in blocks[t].beta] for d, t in rep.items()}

        def nogood(cut):
            # cut = (day, open set): the configuration is excluded on that day of the model
            d, open_set = cut
            x = blocks[rep[d]].x
            return gp.quicksum(x[e] for e in sw if e in open_set) + gp.quicksum(1 - x[e] for e in sw if e not in open_set) >= 1

        def open_of(mm, d):
            closed = np.zeros(inst.E)
            for e, v in zip(beta_line[d], mm.cbGetSolution(betas[d])):
                closed[e] += v
            return frozenset(e for e in sw if closed[e] < 0.5)

        names = lambda o: [inst.line_ids[e] for e in o]
        for c in nogoods:
            if c[0] in rep:
                m.addConstr(nogood(c))
        n_before = len(nogoods)
        m.setObjective(gp.quicksum(1000.0 * blk.loss for blk in blocks), GRB.MINIMIZE)
        state = {"new_hours": [], "accepted": None, "rejected": 0, "stopped": False}

        def reject(mm, cut, worst):
            if worst >= 0 and worst not in S and not state["new_hours"]:
                state["new_hours"] = [worst]
            nogoods.append(cut)
            state["rejected"] += 1
            mm.cbLazy(nogood(cut))

        def cb_seasons(mm):
            cfg = {d: open_of(mm, d) for d in mdays}
            distinct = list(dict.fromkeys(cfg.values()))
            failed = False
            for o in distinct:                  # each configuration on the days of the model that have it
                ds = [d for d in mdays if cfg[d] == o]
                fits, viol = check.hours([names(o)], mw, [24 * d + h for d in ds for h in range(24)])
                exact["checks"] += 1
                for j, d in enumerate(ds):
                    if not fits[0, 24 * j:24 * j + 24].all():
                        failed = True
                        reject(mm, (d, o), 24 * d + int(np.argmax(viol[0, 24 * j:24 * j + 24])))
            if failed:
                return
            exact["year_checks"] += 1
            verdict, extra = season_check(check, [names(o) for o in distinct], mw, n_days)
            if verdict == "fits":
                state["accepted"] = distinct
                state["first_season"] = extra
                mm.terminate()
                return
            state["new_hours"] = [h for h in extra if h not in S]
            state["stopped"] = True
            mm.terminate()

        def cb(mm, where):
            if where != GRB.Callback.MIPSOL:
                return
            cb_seasons(mm)
            if state["new_hours"] and state["rejected"] >= ADD_AFTER and not state["stopped"]:
                state["stopped"] = True
                mm.terminate()

        def resolve(seed):
            # again with the no-goods found so far as constraints, NumericFocus 3 and another seed
            for c in nogoods[n_before:]:
                m.addConstr(nogood(c))
            m.reset()
            m.Params.NumericFocus, m.Params.Seed, m.Params.TimeLimit = 3, seed, max(30.0, tl - (time.time() - t_start))
            m.optimize(cb)

        def accepted():
            o = [sorted(inst.line_ids[e] for e in c) for c in state["accepted"]]
            out = {"result": "configuration meets the limits", "open": o}
            if len(o) == 2:
                first = state["first_season"]
                out["first_season"] = [first[0], first[-1]] if first else None
            return out

        m.optimize(cb)
        if m.Status == GRB.NUMERIC and state["accepted"] is None and not state["stopped"]:
            resolve(3)
        rec = {"iter": it, "hours": S, "days": mdays, "status": int(m.Status), "time_s": m.Runtime, "rejected": state["rejected"]}
        if state["accepted"] is not None:
            rec |= accepted()
        elif m.Status == GRB.INFEASIBLE:
            rec["result"] = "INFEASIBLE"
            resolve(7)                     # confirmation
            if m.Status == GRB.NUMERIC and state["accepted"] is None:
                resolve(11)
            rec["confirm_status"] = int(m.Status)
            if state["accepted"] is not None:
                rec |= accepted()
            elif m.Status != GRB.INFEASIBLE:
                rec["result"] = "no proof"
        elif state["stopped"] and not state["new_hours"]:
            rec["result"] = "no proof (no hour to add)"
        elif state["stopped"]:
            rec["result"] = f"hours {state['new_hours']} added"
        elif m.Status in (GRB.TIME_LIMIT, GRB.INTERRUPTED):
            rec["result"] = "no proof"
        else:
            rec["result"] = f"status {m.Status}"
        steps.append(rec)
        log(json.dumps(rec, default=str))
        if (state["stopped"] or rec["result"].startswith("status")) and state["new_hours"]:
            S = sorted(set(S) | set(state["new_hours"]))
            continue
        break
    env.dispose()
    return {"mw": mw, "days": sorted({h // 24 for h in hours}), "start_hours": sorted(set(int(h) for h in hours)),
            "result": steps[-1]["result"] if steps else None, "steps": steps, "exact_checks": exact["checks"],
            "year_checks": exact["year_checks"], "time_s": time.time() - t_start, "threads": threads, "tl": tl}
