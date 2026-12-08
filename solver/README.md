# solver

The primal solver, stage 5. PGO is a submodule at the official commit, and `pgo-patches/` holds our changes.
`build.sh` copies PGO to `build/`, applies the patches there and builds pgo-driver into `build/bin/`. pgo-driver
also gives the power flow and the exact check that stages 2 and 4 use. The search reads an instance folder of
`output/instances/` and writes its result to `output/05_search/`, with the checksum of the instance.
