# dynamic-topology-benchmark-v2

Hosting capacity of a new load in radially operated distribution grids, with the topology changed by season or by hour.

Code lives in three modules, and data in `raw_data/` (downloads) and `output/` (one folder per stage).

| Module | What it does | Stages |
|---|---|---|
| `cases/` | builds the problems, from the raw data to one folder per problem instance | 1 to 5 |
| `solver/` | the primal solver, the search over configurations (PGO with our patches, and pgo-driver) | 6 |
| `seasonal_bound_solver/` | the dual solver, upper bounds on the seasonal capacity (Python and Gurobi) | 7 |

## Stages

A stage reads `raw_data/` and the output of lower-numbered stages only.

| Stage | Output | Command | In git |
|---|---|---|---|
| 1 | `output/01_grids/`, the SMART-DS grids in PGO's format | `cases.grids` | checksums |
| 2 | `output/02_loads/`, the fitted load types and the base load sets | `cases.loads` | checksums |
| 3 | `output/03_locations/locations.json`, the locations of the new customer | `cases.locations` | yes |
| 4 | `output/04_cases/cases.json`, every case of the study, calibrated | `cases.generate` | yes |
| 5 | `output/05_instances/<id>/`, the problem files of one case, temporary | `cases.instances` (to come) | checksums |
| 6 | `output/06_search/`, the capacity found by the search, per instance | to come | yes |
| 7 | `output/07_bounds/`, the proven bounds, per instance | to come | yes |

pgo-driver, built from `solver/`, runs the power flow of stages 2 and 4 as well as the search of stage 6. Building it
is setup, not a stage.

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
```

Python always runs as `uv run --frozen python -I -m <module>`. A stage builds only what is missing, so delete its
output folder to build it again.

## Rules

1. A stage reads `raw_data/` and the output of lower-numbered stages only.
2. A solver reads only an instance folder (and the bound solver also reads the search results). It never reads a case
   or `raw_data/` directly.
3. An instance folder is built under a temporary name, renamed when complete, and then only read. Its checksum must
   match the recorded one, or the run stops.
4. Every result records the checksum of the instance it was computed on.
5. Anything in `output/` that is not in git can be deleted and rebuilt.
