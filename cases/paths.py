"""Where the data of every stage lives, and which code made it. Code is in cases/, solver/ and
seasonal_bound_solver/, data in output/.

A stage reads raw_data/ and the output of lower-numbered stages only.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "raw_data"
OUTPUT = ROOT / "output"
GRIDS = OUTPUT / "01_grids"            # stage 1, cases/grids.py
LOADS = OUTPUT / "02_loads"            # stage 2, cases/loads.py
LOCATIONS = OUTPUT / "03_locations"    # stage 3, cases/locations.py
CASES = OUTPUT / "04_cases"            # stage 4, cases/generate.py
SEARCH = OUTPUT / "05_search"         # stage 5, solver/
BOUNDS = OUTPUT / "06_bounds"         # stage 6, seasonal_bound_solver/
INSTANCES = OUTPUT / "instances"      # the instances, built by cases/instances.py for a solver and removed after use
TMP = OUTPUT / "tmp"                   # scratch case folders of pgo-driver runs, removed after use
DRIVER = ROOT / "solver" / "build" / "bin" / "pgo-driver.dll"


CODE = ("cases", "solver", "seasonal_bound_solver", "pyproject.toml", "uv.lock")


def code():
    """The git commit of the code, and whether the code differs from it (changed or new files in CODE, the PGO
    submodule included). None if this is not a git checkout."""
    import subprocess
    try:
        run = lambda *a: subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, check=True).stdout
        return {"commit": run("rev-parse", "HEAD").strip(), "changed": bool(run("status", "--porcelain", "--", *CODE).strip())}
    except (OSError, subprocess.CalledProcessError):
        return None


def sha256(p):
    """The sha256 of file p, as sha256sum prints it"""
    import hashlib
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def write_sums(folder, files):
    """Writes folder/SHA256SUMS, the sha256 of the files (relative to folder, sorted), in the format of sha256sum, so
    that `cd folder && sha256sum -c SHA256SUMS` checks them."""
    rel = sorted(str(p.relative_to(folder)) for p in files)
    (folder / "SHA256SUMS").write_text("".join(f"{sha256(folder / r)}  {r}\n" for r in rel))
