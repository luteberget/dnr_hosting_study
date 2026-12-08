"""The locations of the cases, a list stated by hand.

A location is a normally open switch between two feeders and the consumer node at one end of it, where the new
customer connects. Feeder A is the feeder of that node and feeder B the feeder at the other end of the switch. The
swap line is the first switchable line on the path from the node toward feeder A's substation. Opening it and closing
the switch moves the customer's block to feeder B. Feeders and swap line follow from the grid and are not listed here.

How the locations were picked

The switches were first ranked by a rule (to be ported to cases/, it reads only the converted grids). For every
normally open switch between two feeders, and for each of its ends that is a consumer node, the main route is the
smaller of the lowest rating on the path from the node to its substation and the lowest rating on the path through
the switch to the other substation. The alternatives of a feeder are the summed route ratings of the other normally
open switches that leave it. The score is the main route minus the larger alternative of feeders A and B, in MVA at
12.47 kV. A high score means a strong route through the switch and weak alternatives.

From that ranking the locations below were chosen by hand, in the earlier project (pgopaper2026,
pgo_multiperiod_paper, plans 08 to 12). No rule reproduces the choice.

- RANKED, 21 locations on 19 switches. Chosen to span the strength of the main route (2.5 to 6.4 MVA) and of the
  alternatives (0 to 15.7 MVA), not as the top of the ranking. Two switches appear with both of their ends.
- BLIND, 10 locations. Switches that no case of the earlier plans 08 to 11 used at either end, spread over the seven
  grids, written down on 2026-11-03 before any run on them. In grids A, C, D and F the pick is the first unused switch
  of the ranking. In B, E and the industrial D grid it is not, and the reason was not recorded.
- MOVED_FROM, 6 of the ranked locations. The customer is moved from them toward feeder A's substation by a rule (to be
  ported). The six were picked by eye among the locations with the largest gains of dynamic reconfiguration in a
  screen of earlier runs.

The comments give the rank in the earlier ranking (0 is the highest score), the main route and the alternatives of
feeders A and B in MVA, as that ranking computed them.
"""

# (grid, normally open switch, customer node)
RANKED = [
    ("gso-us/C", "padswitch(r:udt19283-udt19731)u_82709", "udt19731"),       # rank 0, route 2.48, alternatives 0.00 and 0.00
    ("gso-us/C", "padswitch(r:udt19283-udt19731)u_82709", "udt19283"),       # rank 1, route 2.48, alternatives 0.00 and 0.00
    ("gso-us/B", "padswitch(r:udt20472-udt20541)u_82903", "udt20541"),       # rank 2, route 6.37, alternatives 0.00 and 6.37
    ("gso-us/B", "padswitch(r:udt1223-udt18001)u_82750", "udt1223"),         # rank 4, route 6.37, alternatives 0.00 and 6.37
    ("gso-us/F", "elbswitch(r:udt1638-udt1639)u_82772", "udt1639"),          # rank 5, route 4.43, alternatives 4.43 and 3.26
    ("gso-us-ind/D", "padswitch(r:idt1656-idt1659)i_18382", "idt1659"),      # rank 6, route 6.37, alternatives 6.37 and 0.00
    ("gso-us-ind/D", "padswitch(r:idt1456-idt1621)i_18343", "idt1456"),      # rank 7, route 2.48, alternatives 0.00 and 2.48
    ("gso-us/F", "elbswitch(r:udt1638-udt1639)u_82772", "udt1638"),          # rank 10, route 4.43, alternatives 3.26 and 4.43
    ("gso-us/F", "elbswitch(r:udt10668-udt3160)u_82748", "udt10668"),        # rank 13, route 4.43, alternatives 0.00 and 5.03
    ("gso-us/B", "elbswitch(r:udt16455-udt18008)u_82895", "udt16455"),       # rank 15, route 3.56, alternatives 4.43 and 0.00
    ("gso-us/C", "elbswitch(r:udt18822-udt19052)u_82740", "udt19052"),       # rank 17, route 2.48, alternatives 0.00 and 4.43
    ("gso-us/E", "elbswitch(r:udt10679-udt14091)u_82766", "udt10679"),       # rank 22, route 5.03, alternatives 0.00 and 7.02
    ("gso-us/A", "elbswitch(r:udt11760-udt14629)u_82843", "udt14629"),       # rank 23, route 4.43, alternatives 4.43 and 6.50
    ("gso-us/F", "elbswitch(r:udt8894-udt9916)u_82773", "udt8894"),          # rank 26, route 3.56, alternatives 0.00 and 6.83
    ("gso-us-ind/D", "elbswitch(r:idt1601-idt1682)i_18359", "idt1682"),      # rank 30, route 2.48, alternatives 2.48 and 6.37
    ("gso-us/A", "padswitch(r:udt10041-udt10056)u_82788", "udt10056"),       # rank 33, route 3.26, alternatives 8.86 and 0.00
    ("gso-us-ind/D", "elbswitch(r:idt354-idt357)i_18376", "idt357"),         # rank 41, route 6.37, alternatives 13.02 and 6.37
    ("gso-us/F", "padswitch(r:udt4618-udt4627)u_82755", "udt4618"),          # rank 43, route 3.56, alternatives 10.28 and 0.00
    ("gso-us/C", "padswitch(r:udt15259-udt17841)u_82846", "udt15259"),       # rank 47, route 3.26, alternatives 10.80 and 2.48
    ("gso-us-ind/D", "padswitch(r:idt485-idt486)i_18363", "idt485"),         # rank 49, route 5.03, alternatives 6.37 and 12.74
    ("gso-us/C", "padswitch(r:udt11141-udt18265)u_82775", "udt11141"),       # rank 61, route 4.43, alternatives 15.68 and 4.97
]

BLIND = [
    ("gso-us/B", "elbswitch(r:udt20608-udt2241)u_82774", "udt20608"),        # rank 11, route 4.43, alternatives 2.48 and 4.97
    ("gso-us/B", "padswitch(r:udt16427-udt18847)u_82736", "udt18847"),       # rank 16, route 2.48, alternatives 3.26 and 4.43
    ("gso-us/E", "padswitch(r:udt4867-udt9370)u_82837", "udt9370"),          # rank 28, route 4.43, alternatives 6.91 and 8.29
    ("gso-us/E", "elbswitch(r:udt4375-udt4384)u_82907", "udt4375"),          # rank 32, route 5.03, alternatives 7.02 and 9.63
    ("gso-us/F", "padswitch(r:udt4007-udt9897)u_82763", "udt4007"),          # rank 45, route 3.26, alternatives 10.58 and 4.43
    ("gso-us/E", "elbswitch(r:udt6358-udt8843)u_82721", "udt6358"),          # rank 51, route 3.26, alternatives 6.91 and 11.40
    ("gso-us/D", "elbswitch(r:udt5190-udt5197)u_82731", "udt5190"),          # rank 53, route 4.43, alternatives 0.00 and 12.74
    ("gso-us/A", "elbswitch(r:udt12288-udt13484)u_82771", "udt13484"),       # rank 63, route 4.43, alternatives 15.77 and 9.63
    ("gso-us/C", "padswitch(r:udt13410-udt16717)u_82804", "udt16717"),       # rank 65, route 4.43, alternatives 2.48 and 16.33
    ("gso-us-ind/D", "padswitch(r:idt425-idt429)i_18331", "idt429"),         # rank 95, route 5.03, alternatives 19.11 and 14.36
]

MOVED_FROM = [
    ("gso-us/C", "padswitch(r:udt19283-udt19731)u_82709", "udt19283"),       # rank 1
    ("gso-us/C", "elbswitch(r:udt18822-udt19052)u_82740", "udt19052"),       # rank 17
    ("gso-us/B", "padswitch(r:udt20472-udt20541)u_82903", "udt20541"),       # rank 2
    ("gso-us/F", "elbswitch(r:udt1638-udt1639)u_82772", "udt1639"),          # rank 5
    ("gso-us/A", "padswitch(r:udt10041-udt10056)u_82788", "udt10056"),       # rank 33
    ("gso-us-ind/D", "elbswitch(r:idt354-idt357)i_18376", "idt357"),         # rank 41
]

LOCATIONS = RANKED + BLIND

assert len(set(LOCATIONS)) == 31
assert set(MOVED_FROM) <= set(RANKED)


def complete(loc):
    """The location loc (grid, switch, node) with its feeders and swap line, as a dict of the case fields grid,
    switch, point, swap_line, feeder_A and feeder_B. Feeder A feeds the node and feeder B the other end of the switch
    in the start configuration, and the swap line is the first switchable line below a feeder head on the path from
    the node toward its substation."""
    from .grid import Grid
    from .paths import GRIDS
    grid, switch, point = loc
    g = Grid.load(GRIDS / grid)
    t = g.tree()
    e, n = g.lidx[switch], g.nidx[point]
    far = g.to[e] if g.fr[e] == n else g.fr[e]
    assert n in (g.fr[e], g.to[e]) and t.feeder[n] >= 0 and t.feeder[far] >= 0 and t.feeder[n] != t.feeder[far]
    swap = next(x for x in t.path_lines(n) if g.switchable[x] and t.feeder[t.child_of(x)] >= 0)
    return {"grid": grid, "switch": switch, "point": point, "swap_line": g.line_ids[swap],
            "feeder_A": g.line_ids[t.feeder[n]], "feeder_B": g.line_ids[t.feeder[far]]}


def main():
    """Stage 3. Writes output/03_locations/locations.json, every location with its label, feeders and swap line. Ranked
    locations are R01 to R21 and blind ones B01 to B10, in the order of the lists above. Moved customers are M01 to M12,
    in the order of MOVED_FROM and of the target shares (cases/positions.py), with the label they were moved from."""
    import json
    from . import positions
    from .paths import LOCATIONS
    out = [{"label": f"R{i + 1:02d}", "kind": "ranked"} | complete(l) for i, l in enumerate(RANKED)]
    out += [{"label": f"B{i + 1:02d}", "kind": "blind"} | complete(l) for i, l in enumerate(BLIND)]
    label = {(o["grid"], o["switch"], o["point"]): o["label"] for o in out}
    moved = [m | {"moved_from": label[l]} for l in MOVED_FROM for m in positions.moved(complete(l))]
    out += [{"label": f"M{i + 1:02d}", "kind": "moved"} | m for i, m in enumerate(moved)]
    LOCATIONS.mkdir(parents=True, exist_ok=True)
    (LOCATIONS / "locations.json").write_text("[\n" + ",\n".join(" " + json.dumps(o) for o in out) + "\n]\n")
    print(f"stage 3 done, {len(out)} locations in {LOCATIONS / 'locations.json'}", flush=True)


if __name__ == "__main__":
    main()
