# solver

The primal solver, stage 5, the search (`search.py`). For each case it finds the largest size of the new customer
that a schedule of each level hosts (static, one configuration all year; seasonal, two blocks of days; hourly).
`search.py` says in plain words what it does and how to run many cases.

| File | Content |
|---|---|
| `search.py` | stage 5, one case per command, and the list of cases still to do |
| `pgo-driver/` | our C# program on PGO. `Levels.cs`, `Search.cs` and `Capacity.cs` are the search, `BatchFlow.cs` the power flow over many hours, `Grid.cs` the grid and radial trees, `Program.cs` the commands |
| `pgo/` | PGO, a submodule at the official commit |
| `pgo-patches/` | our changes to PGO |
| `build.sh` | copies PGO to `build/`, applies the patches there and builds pgo-driver into `build/bin/` |

pgo-driver also gives the power flow and the exact check that stages 2 and 4 use. The search reads an instance folder
of `output/instances/` and writes its result to `output/05_search/`, with the checksum of the instance.
