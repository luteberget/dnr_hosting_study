# seasonal_bound_solver

The dual solver, stage 6, Python and Gurobi. It proves upper bounds on the size a seasonal schedule can host. It
reads an instance folder of `output/instances/` and the result of the search for it, and writes its result to
`output/06_bounds/`. It stops if the instance's checksum is not the one the search recorded.
