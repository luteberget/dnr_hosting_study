"""Stage 5, the search. For one case, the largest size of the new customer that each kind of schedule can host.

    uv run --frozen python -I -m solver.search ID       # search case ID, write output/05_search/ID.json
    uv run --frozen python -I -m solver.search --todo   # the ids of the cases without a result, one per line

What it does for one case
1. Builds the case's instance (cases/instances.py), the network of the region and the loads of every hour of 2018.
2. Runs pgo-driver search on it. A schedule says which switches are open in every hour of the year, and it hosts a
   size if it meets every limit in every hour with the new customer at that size and without it. The levels are
       F    static, one configuration all year
       S2   seasonal, two configurations, each on one block of whole days (the year wraps)
       H    hourly, one configuration per hour
   For each level the driver bisects on the size, from the start configuration's capacity until the gap is 0.4 %
   (at most 16 sizes). At each size it searches for a schedule of that level among radial configurations reached by
   swapping switches, starting from the start configuration. The levels are searched from H down to F, and each
   starts from the configurations found for the level before. The schedule it reports is checked again on every hour
   of the year.
3. Writes output/05_search/ID.json with the checksum of the instance and the git commit of the code (with
   changed true if the code differed from it), and removes the instance.

A size the search reports is hosted by the schedule it reports, so it is a lower bound on the level's capacity. The
upper end is where the search failed, which proves nothing. Stage 6 proves upper bounds.

A case is done when its result exists. The result is written under a temporary name and renamed, so a run that is
stopped leaves no result, and running a case that is done does nothing. The driver's log goes to
output/05_search/logs/ID.log (not in git). Give each case to one process at a time.

Running many cases. Each case is one command, so each machine decides which cases it runs and how, for example
    uv run --frozen python -I -m solver.search --todo > todo.txt
    awk 'NR % 2 == 1' todo.txt > mine.txt            # odd lines here, even lines on the other machine
    xargs -P 12 -n 1 uv run --frozen python -I -m solver.search < mine.txt
"""
import json
import os
import subprocess
import sys
import time

from cases.instances import cases, instance
from cases.paths import DRIVER, SEARCH, code

LOGS = SEARCH / "logs"


def done(cid):
    return (SEARCH / f"{cid}.json").exists()


def search(cid):
    """Searches case cid and writes its result, unless it exists"""
    out = SEARCH / f"{cid}.json"
    if out.exists():
        print(f"{cid} is done", flush=True)
        return
    LOGS.mkdir(parents=True, exist_ok=True)
    t = time.time()
    tmp = SEARCH / f"{cid}.json.tmp-{os.getpid()}"
    try:
        with instance(cases()[cid]) as (d, checksum), open(LOGS / f"{cid}.log", "w") as log:
            subprocess.run(["dotnet", str(DRIVER), "search", str(d), "--out", str(tmp)], stderr=log, check=True)
            r = json.load(open(tmp))
            feeders = json.load(open(d / "instance.json"))["feeders"]
        r = {"id": cid, "checksum": checksum, "code": code(), "time_s": round(time.time() - t, 1), "feeders": feeders} | r
        json.dump(r, open(tmp, "w"))
        tmp.rename(out)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"{cid} done in {r['time_s']:.0f} s, " + ", ".join(f"{k} {v['size']:.3f}" for k, v in r["levels"].items()), flush=True)


def main():
    args = sys.argv[1:]
    if args == ["--todo"]:
        for cid in cases():
            if not done(cid):
                print(cid)
        return
    if len(args) != 1:
        sys.exit(__doc__)
    search(args[0])


if __name__ == "__main__":
    main()
