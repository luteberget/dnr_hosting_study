# dnr_hosting_study

Code and results of the paper

> Bjørnar Luteberget, Atle Riise, Oddvar Kloster, Torkel Haufmann. *Scalable Dynamic Network Reconfiguration for
> Hosting Capacity Analysis.* To be published.

For a new load in a radially operated distribution grid, the repository computes the hosting capacity with a static
configuration, with seasonal reconfiguration (two seasons) and with hourly reconfiguration, over the 8,760 hours of a
year. It does so for 919 cases at 31 locations in the SMART-DS synthetic grids.
Stage 5 finds lower bounds on the capacities by local search, using PGO.
Stage 6 finds upper bounds on the seasonal capacity by a mixed-integer conic program.

The experiment's code is organized into the following three modules:

| Module | What it does | Stages |
|---|---|---|
| `cases/` | builds the problems, from the raw data to the cases, and the instance folder of a case | 1 to 4 |
| `solver/` | the primal solver, the search over configurations (PGO with our patches, and pgo-driver) | 5 |
| `seasonal_bound_solver/` | the dual solver, upper bounds on the seasonal capacity (Python and Gurobi) | 6 |

## Stages

The experiment runs in six stages: 

| Stage | Output | Command | Checked-in to git |
|---|---|---|---|
| 1 | `output/01_grids/`, the SMART-DS grids in PGO's format | `cases.grids` | checksums |
| 2 | `output/02_loads/`, the fitted load types and the base load sets | `cases.loads` | checksums |
| 3 | `output/03_locations/locations.json`, the locations of the new customer | `cases.locations` | yes |
| 4 | `output/04_cases/cases.json`, the specification of each case | `cases.generate` | yes |
| 5 | `output/05_search/<id>.json`, the capacity found by the search, per case | `solver.search` | yes |
| 6 | `output/06_bounds/<id>.json`, the proven bound on the seasonal capacity, per case with H over S2 | `seasonal_bound_solver.bounds` | yes |

A case id is `<location>.<group>.<value>`, for example `R01.offset.0h` or `R01.reference`,
see the JSON files in `./output/05_search/`.

The solvers read a case by generating its corresponding problem instance in a folder `output/instances/<id>/` with the network and the loads  (`cases/instances.py`). The search and the bound solver build an instance when they need it and remove
it after use.

## Running the experiment

### Requirements

- A POSIX shell with git, curl, patch, tar and sha256sum
- [uv](https://docs.astral.sh/uv/), which installs Python 3.13 and the Python dependencies
- .NET 10 SDK, to build PGO and pgo-driver
- A Gurobi license (for stage 6)

### Steps

To re-run the experiments, run the following:

```sh
git clone --recurse-submodules <url> dnr_hosting_study
cd dnr_hosting_study
uv sync --frozen
raw_data/download.sh
solver/build.sh

uv run --frozen python -I -m cases.grids
uv run --frozen python -I -m cases.loads
(cd output/01_grids && sha256sum -c --quiet SHA256SUMS)
(cd output/02_loads && sha256sum -c --quiet SHA256SUMS)
uv run --frozen python -I -m cases.locations
uv run --frozen python -I -m cases.generate 6
uv run --frozen python -I -m solver.search <case-id>
uv run --frozen python -I -m seasonal_bound_solver.bounds <case-id>
```

## Use of language models

The LLM model Claude Opus 5.5 was used in developing the code in this repository.
