# dynamic-topology-benchmark-v2

Hosting capacity of a new load in radially operated distribution grids, with the topology changed by season or by hour.

Code lives in three modules, and data in `raw_data/` (downloads) and `output/` (one folder per stage).

| Module | What it does | Stages |
|---|---|---|
| `cases/` | builds the problems, from the raw data to the cases, and the instance folder of a case | 1 to 4 |
| `solver/` | the primal solver, the search over configurations (PGO with our patches, and pgo-driver) | 5 |
| `seasonal_bound_solver/` | the dual solver, upper bounds on the seasonal capacity (Python and Gurobi) | 6 |

## Stages

A stage reads `raw_data/` and the output of lower-numbered stages only.

| Stage | Output | Command | In git |
|---|---|---|---|
| 1 | `output/01_grids/`, the SMART-DS grids in PGO's format | `cases.grids` | checksums |
| 2 | `output/02_loads/`, the fitted load types and the base load sets | `cases.loads` | checksums |
| 3 | `output/03_locations/locations.json`, the locations of the new customer | `cases.locations` | yes |
| 4 | `output/04_cases/cases.json`, every case of the study, calibrated | `cases.generate` | yes |
| 5 | `output/05_search/<id>.json`, the capacity found by the search, per case | `solver.search` | yes |
| 6 | `output/06_bounds/<id>.json`, the proven bound on the seasonal capacity, per case with H over S2 | `seasonal_bound_solver.bounds` | yes |

pgo-driver, built from `solver/`, runs the power flow of stages 2 and 4 as well as the search of stage 5. Building it
is setup, not a stage.

The solvers read a case through its instance, a folder `output/instances/<id>/` with the network and the loads of
every hour (`cases/instances.py`). An instance is about 170 MB, so it is not a stage. The search and the bound
solver build it when they need it and remove it after use.

## Running the experiment

Needs git, [uv](https://docs.astral.sh/uv/) and the .NET 10 SDK. These are the steps that are ready, in order, from a
fresh clone.

```sh
git clone --recurse-submodules <url> dynamic-topology-benchmark-v2
cd dynamic-topology-benchmark-v2
uv sync --frozen                                  # the Python environment
raw_data/download.sh                              # the raw data, 2.0 GB in about 15 minutes, checksums checked
solver/build.sh                                   # PGO with our patches, and pgo-driver, into solver/build/

uv run --frozen python -I -m cases.grids          # stage 1, about 1 minute
uv run --frozen python -I -m cases.loads          # stage 2, about 3 minutes
(cd output/01_grids && sha256sum -c --quiet SHA256SUMS)
(cd output/02_loads && sha256sum -c --quiet SHA256SUMS)
uv run --frozen python -I -m cases.locations      # stage 3, seconds
uv run --frozen python -I -m cases.generate 6     # stage 4, with 6 workers
uv run --frozen python -I -m solver.search --todo > todo.txt          # stage 5, the cases without a result
xargs -P 6 -n 1 uv run --frozen python -I -m solver.search < todo.txt  # one search per case, 6 at a time
uv run --frozen python -I -m seasonal_bound_solver.bounds --todo > todo6.txt   # stage 6, the cases with H over S2
xargs -P 6 -n 1 uv run --frozen python -I -m seasonal_bound_solver.bounds < todo6.txt
```

Python always runs as `uv run --frozen python -I -m <module>`. A stage builds only what is missing, so delete its
output folder to build it again.

Stages 5 and 6 run one case per command, so the cases can be split between machines and run in any way, for example as
a SLURM job array over a list of ids. The docstring of `solver/search.py` has an example. A search takes about an hour
on one core, and the longest took 10.5 hours in the earlier runs.

## Rules

1. A stage reads `raw_data/` and the output of lower-numbered stages only.
2. A solver program reads only an instance folder (and the bound solver also reads the search results). It never
   reads a case or `raw_data/` directly.
3. An instance folder is built under a temporary name, renamed when complete, and then only read.
4. The search records the checksum of the instance with its result. The bound solver stops if its instance has
   another checksum, so a bound and a capacity always come from the same problem.
5. Anything in `output/` that is not in git can be deleted and rebuilt.
