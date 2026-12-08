"""The problem instances, the input of the solvers. Not a stage. The search (stage 5) and the bound solver (stage 6)
build each instance when they need it and remove it after use.

    uv run --frozen python -I -m cases.instances ID ...   # build these instances and keep them, to look at

The instance of case <id> of output/04_cases/cases.json is the folder output/instances/<id>/, built by cases/build.py,
with
    network.json, start.json   the network of the case's region and its start configuration, in PGO's format
    year.json, year.bin        the consumers, the customer's node and profile, and the loads of every consumer in every
                               hour (P then Q, float32, MW and Mvar, hour major)
    case.json                  the region (nodes and providers), the open switches of c1 and c2 and whether the case
                               has rooftop solar, for pgo-driver
    instance.json              the case's entry of cases.json, and the scaling of feeders A and B
    SHA256SUMS                 the sha256 of the files above
The checksum of an instance is the sha256 of its SHA256SUMS. An instance is about 170 MB and the study has about 900,
so they are not kept.

Rules
1. A folder is built under a temporary name (<id>.tmp-<pid>) and renamed when complete, so a folder with an instance's
   name is complete.
2. The search records the checksum with its result, and the bound solver stops if its instance has another checksum.
3. One process at a time uses an instance.
"""
import contextlib
import json
import os
import shutil
import sys

from . import build as builder
from .paths import CASES, INSTANCES, sha256, write_sums

ENTRY = ("id", "group", "value", "served_by")   # keys of a case entry that are not part of the case's spec


def cases():
    """The cases of stage 4, by id"""
    return {c["id"]: c for c in json.load(open(CASES / "cases.json"))["cases"]}


def checksum(d):
    """The checksum of instance folder d, after checking every file against its SHA256SUMS"""
    listed = {f: h for h, f in (line.split("  ") for line in (d / "SHA256SUMS").read_text().splitlines())}
    present = {p.name for p in d.iterdir()} - {"SHA256SUMS"}
    if present != set(listed):
        raise RuntimeError(f"{d}: the files {sorted(present)} are not those of SHA256SUMS {sorted(listed)}")
    for f, h in listed.items():
        if sha256(d / f) != h:
            raise RuntimeError(f"{d}: {f} does not match SHA256SUMS")
    return sha256(d / "SHA256SUMS")


def build(case):
    """Builds the instance of case, if its folder is missing, and returns the folder and its checksum"""
    d = INSTANCES / case["id"]
    if not d.exists():
        tmp = INSTANCES / f"{case['id']}.tmp-{os.getpid()}"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        info = builder.write({k: v for k, v in case.items() if k not in ENTRY}, tmp)
        json.dump({"case": case, "feeders": info}, open(tmp / "instance.json", "w"), indent=1)
        write_sums(tmp, list(tmp.iterdir()))
        tmp.rename(d)
    return d, checksum(d)


@contextlib.contextmanager
def instance(case, expect=None):
    """The folder of the instance of case and its checksum, for a solver. With expect (the checksum the search
    recorded), the run stops if the checksum is another. A folder built here is removed when the context ends, and
    one that was there (kept to look at) stays."""
    there = (INSTANCES / case["id"]).exists()
    d, s = build(case)
    try:
        if expect is not None and s != expect:
            raise RuntimeError(f"{d} has checksum {s}, but the search recorded {expect}")
        yield d, s
    finally:
        if not there:
            shutil.rmtree(d)


def main():
    cs = cases()
    for cid in sys.argv[1:]:
        d, s = build(cs[cid])
        print(f"{d} {s}", flush=True)


if __name__ == "__main__":
    main()
