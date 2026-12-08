# seasonal_bound_solver

The dual solver, stage 7, Python and Gurobi. It proves upper bounds on the size a seasonal schedule can host. It
reads an instance folder of `output/05_instances/` and the result of the search for it, and writes its result to
`output/07_bounds/`, with the checksum of the instance.
