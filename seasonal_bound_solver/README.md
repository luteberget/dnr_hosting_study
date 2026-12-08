# seasonal_bound_solver

The dual solver, Python and Gurobi. It proves upper bounds on the size a seasonal schedule can host. It reads an
instance folder and the result of the primal solver for that instance, and writes a compact result per instance to
`results/<id>/`, with the checksum of the instance. Scratch files and logs go to `tmp/`.
