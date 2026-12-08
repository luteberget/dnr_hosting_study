# solver

The primal solver, PGO with our patches and pgo-driver. It reads an instance folder and writes a compact result per
instance to `results/<id>/`, with the checksum of the instance. Scratch files and logs go to `tmp/`.
