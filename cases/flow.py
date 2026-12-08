"""The power flow of pgo-driver (solver/pgo-driver/Program.cs) through a temporary case folder.

A case folder holds network.json and start.json in PGO's format, and year.json (T, consumers, dtype) with year.bin
(P then Q, hours by consumers, MW and Mvar). Case folders are made under output/tmp/ and removed after use.
The driver is built by solver/build.sh.
"""
import contextlib
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from .paths import DRIVER as DLL, ROOT, TMP


@contextlib.contextmanager
def case_dir():
    """A temporary case folder, removed with tmp/ (if then empty) when the context ends."""
    TMP.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=TMP) as d:
            yield Path(d)
    finally:
        with contextlib.suppress(OSError):
            TMP.rmdir()


def write_case(d, g, P, Q):
    """Writes grid g in its start configuration with loads P, Q [hours, consumers in g.cons_ids order] to folder d."""
    json.dump(g.net, open(d / "network.json", "w"))
    json.dump({"switch_settings": [{"line_id": l, "open": e in g.start_open} for e, l in enumerate(g.line_ids) if g.switchable[e]]},
              open(d / "start.json", "w"))
    dtype = "float64" if P.dtype == np.float64 else "float32"
    json.dump({"T": int(P.shape[0]), "consumers": list(g.cons_ids), "dtype": dtype}, open(d / "year.json", "w"))
    with open(d / "year.bin", "wb") as f:
        f.write(np.ascontiguousarray(P, dtype=dtype).tobytes())
        f.write(np.ascontiguousarray(Q, dtype=dtype).tobytes())


def flow(d, g, hours=None, factors=None, lines=()):
    """Flow of grid g (written to d) in the start configuration over the hours (default all), with loads scaled per
    consumer by factors. Returns the peak current per line [E] in g's line order, the current [len(lines), hours] of
    the given lines and the active power [providers, hours] out of g's providers."""
    opts = {"lines": [g.line_ids[e] for e in lines]}
    if hours is not None:
        opts["hours"] = [int(h) for h in hours]
    if factors is not None:
        opts["factors"] = [float(x) for x in factors]
    args = ["dotnet", str(DLL), "flow", str(d)]
    for k, v in opts.items():
        json.dump(v, open(d / f"opt_{k}.json", "w"))
        args += [f"--{k}", str(d / f"opt_{k}.json")]
    out = d / "flow.out.json"
    subprocess.run(args + ["--out", str(out)], check=True, stderr=subprocess.DEVNULL)
    r = json.load(open(out))
    peak = dict(zip(r["line_names"], r["line_peak"]))
    return {"I_peak": np.array([peak[l] for l in g.line_ids]),
            "lines_I": np.array([r["series"][g.line_ids[e]] for e in lines]).reshape(len(lines), -1),
            "gen": np.array([r["provider_p"][g.node_ids[p]] for p in g.providers])}


def check(d, configs, size=0.0, hours=None):
    """Exact check (pgo-driver check) of a written case folder d. configs is a list of lists of open switches. Returns
    per configuration whether it meets every limit of the region in every hour (default all) with the customer at
    size MW, and its largest violation."""
    hours = list(range(8760)) if hours is None else [int(h) for h in hours]
    q = json.dumps({"configs": [list(c) for c in configs], "size": float(size), "hours": hours})
    r = subprocess.run(["dotnet", str(DLL), "check", str(d)], input=q + "\n", capture_output=True, text=True, check=True)
    a = json.loads(r.stdout)
    return a["fits"], a["viol"]
