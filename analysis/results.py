"""The results of every case, read from output/05_search/ and output/06_bounds/, as the tables and figures use them.

Of one case
- static, seasonal, hourly: the primal bounds in MW. The seasonal one is the larger of the search's seasonal size (S2)
  and the largest size at which the dual solver found a schedule of two seasons (lo).
- dual: the dual bound for seasonal reconfiguration in MW, None if the bound was not run or gave no proof. ran says
  whether it was run.
- inc: hourly is above seasonal, and inc_seasonal: seasonal is above static. An increase counts when the primal
  bounds differ by at least 0.02 MW and 2 % (the rule of cases/gain in seasonal_bound_solver/bounds.py).
- est: the estimated increase from seasonal to hourly, over the seasonal primal bound.
- proven: the proven increase, over the dual bound (the seasonal capacity is below the dual bound, so this is a lower
  bound on the relative increase). None without a dual bound.
- share: the share of the estimated increase in MW that lies above the dual bound, 0 without a dual bound.
- value: the value of the parameter that the case changes (the label of cases/study.py), "" in the reference.
- days, nsw: of the hourly schedule, the number of days with a change of configuration within the day and the number
  of switching operations over the year.
- cands, flows, search_s, bound_s: the candidate configurations and power flows of the search, and the time of the
  search and of the bound in seconds (bound_s is None if the bound was not run).
"""
import json

from cases.paths import BOUNDS, CASES, SEARCH


def gain(hi, lo):
    return hi - lo >= 0.02 and hi - lo >= 0.02 * lo


def load():
    """The results of all cases of stage 4 that have a search result, in the order of cases.json"""
    out = []
    for c in json.load(open(CASES / "cases.json"))["cases"]:
        f = SEARCH / f"{c['id']}.json"
        if not f.exists():
            continue
        s = json.load(open(f))
        b = BOUNDS / f"{c['id']}.json"
        d = json.load(open(b)) if b.exists() else None
        lv = s["levels"]
        static, hourly = lv["F"]["size"], lv["H"]["size"]
        seasonal = max(lv["S2"]["size"], d["lo"]) if d else lv["S2"]["size"]
        dual = d["hi"] if d else None
        out.append({"id": c["id"], "loc": c["id"].split(".")[0], "group": c["group"], "value": c["value"],
                    "grid": c["grid"].split("/")[-1], "days": lv["H"]["days_switching_within"], "nsw": lv["H"]["actions"],
                    "static": static, "seasonal": seasonal, "hourly": hourly, "dual": dual, "ran": d is not None,
                    "inc": gain(hourly, seasonal), "inc_seasonal": gain(seasonal, static),
                    "est": (hourly - seasonal) / seasonal,
                    "proven": (hourly - dual) / dual if dual is not None else None,
                    "share": (hourly - dual) / (hourly - seasonal) if dual is not None else 0.0,
                    "cands": len(s["configs"]), "flows": s["flows"], "search_s": s["time_s"],
                    "bound_s": d["time_s"] if d else None})
    return out
