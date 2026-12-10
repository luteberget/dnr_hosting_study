# seasonal_bound_solver

The dual solver, stage 6 (`bounds.py`), Python and Gurobi. For each case where the search found that hourly switching
hosts more than two seasons do, it proves that no schedule of two seasons hosts the customer at a size between the
two, as close to the searched seasonal value as it can. It tries a fixed list of sizes until the first
proof and then bisects toward the searched seasonal value with the time the case has left. `bounds.py` says in plain words what it does.

| File | Content |
|---|---|
| `bounds.py` | stage 6, one case per command, the sizes tried, and the list of cases still to do |
| `proof.py` | the proof at one size, a cutting-plane loop that checks every configuration of the solver exactly with pgo-driver |
| `model.py` | the model of one hour, a mixed-integer second-order cone relaxation of the power flow with radial configurations |

It reads an instance folder of `output/instances/` and the result of the search for it, and writes its result to
`output/06_bounds/`. It stops if the instance's checksum is not the one the search recorded. Gurobi needs a license.
