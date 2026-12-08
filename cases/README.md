# cases

Builds the problems, stages 1 to 4 (see the README of the repository). Every module starts with a docstring that
gives its rules.

| File | Stage | Content |
|---|---|---|
| `paths.py` | | where the output of every stage lives |
| `grid.py` | | grids and radial configurations (topology) |
| `flow.py` | | calls of pgo-driver, the power flow and the exact check |
| `grids.py` | 1 | the SMART-DS grids converted to PGO's format |
| `loadtypes.py`, `loads.py` | 2 | the fitted load types, the load model and the base load sets |
| `locations.py`, `positions.py` | 3 | the locations, a list stated by hand with how it was picked, the rule for feeders and swap line, and the moved customers |
| `study.py`, `walls.py`, `build.py`, `generate.py` | 4 | the design, the calibration by the power flow, the build of a case, and the cases |
| `instances.py` | | the instance folder of a case with its checksum, built for a solver and removed after use |
