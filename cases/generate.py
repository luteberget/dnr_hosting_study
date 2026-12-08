"""Stage 4. Writes output/04_cases/cases.json, every case of the study (cases/study.py) at every location of
output/03_locations/locations.json.

    uv run --frozen python -I -m cases.generate [workers]

Each of the 31 locations is calibrated on its own (walls, solar walls, substation peak, cases/walls.py), and every
case is checked to be served by a fixed c1 or c2 over the year. A location's result is kept in
output/04_cases/tmp/<label>.json, so a run that stops goes on where it was. The moved customers (M01 to M12) get the
loading of the reference case at the location they were moved from. At the end the results are joined into
cases.json, with the calibration of every location and the cases left out with the reason.

A case id is label.group or label.group.value, for example R01.offset.0h.
"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor

from . import study, walls
from .paths import CASES, LOCATIONS

TMP = CASES / "tmp"
PLACE = ("grid", "switch", "point", "swap_line", "feeder_A", "feeder_B")


def case_id(label, group, value):
    v = value.replace(", ", "_").replace(" ", "")
    return f"{label}.{group}" + (f".{v}" if v else "")


def checked(cid, group, value, sp):
    """The case, or its entry in the list of cases left out"""
    served = walls.serves(sp)
    if served is None:
        return None, {"id": cid, "group": group, "value": value, "reason": "neither c1 nor c2 serves the existing load over the year"}
    return {"id": cid, "group": group, "value": value} | sp | {"served_by": served}, None


def one_location(loc):
    """Calibration and cases of one ranked or blind location"""
    label = loc["label"]
    f = TMP / f"{label}.json"
    if f.exists():
        return json.load(open(f))
    log = lambda m: print(f"{label} {m}", flush=True)
    ref = {k: loc[k] for k in PLACE} | study.REFERENCE
    cal = {"wall": {}, "solar_wall": {}}
    for z in (1.0,) + study.IMPEDANCE:
        cal["wall"][z] = walls.wall(ref | {"zfac": z})
        log(f"wall at zfac {z:g}: {cal['wall'][z]}")
    cases, left = [], []

    def add(group, value, sp, why=None):
        cid = case_id(label, group, value)
        c, lo = checked(cid, group, value, sp) if why is None else (None, {"id": cid, "group": group, "value": value, "reason": why})
        cases.extend([c] if c else [])
        left.extend([lo] if lo else [])

    w1 = cal["wall"][1.0]
    if w1 is not None:
        s1 = round(study.LOADING * w1, 3)
        cal["substation_peak"] = walls.substation_peak(ref | {"sA": s1, "sB": s1})
    for group, value, ch in study.groups():
        z = ch.get("zfac", 1.0)
        w = cal["wall"][z]
        if w is None:
            add(group, value, None, why=f"no wall, neither c1 nor c2 serves the load at loading {walls.LO}")
            continue
        s = round(ch.get("frac", study.LOADING) * w, 3)
        sp = ref | {"sA": s, "sB": s} | {k: v for k, v in ch.items() if k in ("delta", "contrast", "tau", "zfac") and not (k == "zfac" and v == 1.0)}
        if "cap" in ch:
            sp["capA"] = round(ch["cap"] * cal["substation_peak"], 3)
        if "solar" in ch:
            if z not in cal["solar_wall"]:
                cal["solar_wall"][z] = walls.solar_wall(sp)
                log(f"solar wall at zfac {z:g}: {cal['solar_wall'][z]}")
            sp["pv_A"] = round(ch["solar"] * cal["solar_wall"][z], 3)
        add(group, value, sp)
    for group, value, ld in study.given_loads():
        if ld["loadset"] == "smartds" and loc["grid"] not in study.SMARTDS_GRIDS:
            continue
        add(group, value, {k: loc[k] for k in PLACE} | {"typeA": "asis", "typeB": "asis", "profile": study.REFERENCE["profile"]} | ld)
    log(f"{len(cases)} cases, {len(left)} left out")
    res = {"label": label, "calibration": cal, "cases": cases, "left_out": left}
    TMP.mkdir(parents=True, exist_ok=True)
    json.dump(res, open(f, "w"), indent=1)
    return res


def one_moved(args):
    """The case of a moved customer, with the reference loading of the location it was moved from"""
    loc, s = args
    sp = {k: loc[k] for k in PLACE} | study.REFERENCE | {"sA": s, "sB": s}
    return checked(case_id(loc["label"], "position", ""), "position", f"share {loc['share']:.2f}", sp)


def main():
    workers = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    locs = json.load(open(LOCATIONS / "locations.json"))
    fixed = [l for l in locs if l["kind"] != "moved"]
    with ProcessPoolExecutor(workers) as ex:
        res = {r["label"]: r for r in ex.map(one_location, fixed)}
        ref_s = {lab: next((c["sA"] for c in r["cases"] if c["group"] == "reference"), None) for lab, r in res.items()}
        moved = [(l, ref_s[l["moved_from"]]) for l in locs if l["kind"] == "moved" and ref_s[l["moved_from"]] is not None]
        mres = list(ex.map(one_moved, moved))
    cases = [c for r in res.values() for c in r["cases"]] + [c for c, _ in mres if c]
    left = [x for r in res.values() for x in r["left_out"]] + [x for _, x in mres if x]
    order = [g for g, _, _ in study.groups()] + ["base", "layers", "position"]
    cases.sort(key=lambda c: (order.index(c["group"]), c["id"]))
    head = {"doc": "The cases of the study, written by cases/generate.py (stage 4). See cases/study.py for the design.",
            "calibration": {lab: r["calibration"] for lab, r in res.items()}, "left_out": left}
    with open(CASES / "cases.json", "w") as f:
        f.write(json.dumps(head, indent=1)[:-2] + ',\n "cases": [\n' + ",\n".join("  " + json.dumps(c) for c in cases) + "\n ]\n}\n")
    print(f"stage 4 done, {len(cases)} cases, {len(left)} left out, in {CASES / 'cases.json'}", flush=True)


if __name__ == "__main__":
    main()
