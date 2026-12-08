# dynamic-topology-benchmark-v2

Hosting capacity of a new load in radially operated distribution grids, with the topology changed by season or by hour.
The pipeline runs in stages, and each stage is a folder that holds its code and its compact results.

| Folder | Stage | In git |
|---|---|---|
| `raw_data/` | downloads, never edited | `SHA256SUMS` and `download.sh` only |
| `cases/` | the case generator | code and `cases/results/` |
| `instances/` | the code that builds one problem instance from a case | code and `checksums.sha256` |
| `instances/base/` | grids and base load sets built from `raw_data/` | no |
| `instances/<id>/` | one problem instance, temporary and read-only | no |
| `solver/` | the primal solver, PGO with patches and pgo-driver | code and `solver/results/` |
| `seasonal_bound_solver/` | the dual solver, Python and Gurobi | code and `seasonal_bound_solver/results/` |
| `analysis/` | figures and tables from both results folders | code |

## Rules

1. Data flows one way, from `raw_data/` to `cases/results/`, to `instances/<id>/`, to the results of the solvers.
2. A solver reads only an instance folder (and the bound solver also reads `solver/results/`). It never reads a case or
   `raw_data/` directly.
3. An instance folder is built under a temporary name, renamed when complete, and then only read. Its checksum must
   match the line in `instances/checksums.sha256`, or the run stops.
4. Scratch files and logs of a solver go to its own `tmp/`, never into an instance folder.
5. Every result file records the checksum of the instance it was computed on.
6. Anything not in git can be deleted and rebuilt.

## Dependencies between stages

The case generator uses the power flow of `solver/` to compute walls, solar walls and transformer capacities. The
seasonal bound solver starts from the sizes and configurations in `solver/results/`.
