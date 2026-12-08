# instances

The code that builds one problem instance from an entry of `cases/results/cases.json`.

`base/` holds the converted grids and the base load sets, built from `raw_data/`. It is not in git and can be rebuilt.

`<id>/` is one problem instance, the input of the solvers. It exists only while runs use it. It is built under a
temporary name, renamed when complete, and then only read. Its checksum must match the line in `checksums.sha256`, and
a new checksum is written there only by a separate command, so that a changed instance shows as a diff in git.
