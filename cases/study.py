"""The design of the study, the groups of cases and the values they vary.

Every location (cases/locations.py) gets one case per group and value. A case starts from the reference and changes
one thing.

The reference
- Feeder A has residential load and feeder B office load, both the fitted synthetic types (cases/loads.py) with
  their daily swing as fitted (contrast 1). The office peak comes 12 hours before the residential peak (delta 12).
  The office load follows the seasons of the residential type, heating included, so both feeders peak in winter.
  Only the timing within the day differs between them.
- Both feeders are loaded to 0.95 of the wall (cases/walls.py). The wall is the highest equal loading of the two
  feeders at which c1 or c2, held fixed over the whole year, meets every limit without the new customer. c1 is the
  network as given, and c2 moves the customer's block to feeder B. So below the wall a fixed configuration serves the
  existing load, and every case asks how much new load each kind of operation can add.
- The new customer is a datacenter, a load between 0.9 and 1 of its size in every hour.

The groups
- offset, the office peak 0, 4 or 8 hours before the residential peak.
- swing, the daily swing of both types at half its fitted size.
- loading, both feeders at 0.6 or 0.8 of the wall.
- rating, the lines that only c2 uses on the customer's path rated at least tau times feeder A's head rating.
- impedance, the lines of feeders A and B and the switch at 2, 4 or 8 times their impedance. The wall is that of
  the changed network.
- transformer, the capacity of feeder A's substation at 1, 1.1 or 1.25 times its peak active power over the year in
  the start configuration at the reference loading.
- solar, rooftop solar on feeder A with a peak of 0.5 or 0.95 of the solar wall. The solar wall is the highest
  rooftop solar at which c1 or c2, held fixed over the year, meets every limit without the new customer.
- solar_impedance, solar crossed with impedance.
- base, the loads of the network as given, the Norwegian base load set, or the SMART-DS loads where the download has
  them (grids B, C and F).
- layers, the Norwegian base load set with electric vehicle charging (ev) and heat pumps (hp) added on feeders A and
  B. Charging is an evening block (18 to 23) of height ev times the bus's mean residential load. Heat pumps add the
  share hp of the bus's mean load, following the heating degree hours.
- position, the customer moved toward feeder A's substation (cases/positions.py), with the loads of the reference at
  the location it was moved from.

A case whose existing load no fixed configuration (c1 or c2) serves over the year is left out, and listed with the
reason. By the wall this can happen only in the groups base, layers and position, whose loads are not set by a wall.
"""

REFERENCE = {"typeA": "res", "typeB": "office", "delta": 12, "contrast": 1.0, "profile": "datacenter"}
LOADING = 0.95
SOLAR = (0.5, 0.95)
IMPEDANCE = (2.0, 4.0, 8.0)


def groups():
    """(group, value label, changes to the reference) of every case at a location with feeders of synthetic types.
    The changes may hold the keys frac (loading over the wall), zfac (also changes the wall), tau, cap (transformer
    capacity over the substation's peak) and solar (rooftop solar over the solar wall)."""
    out = [("reference", "", {})]
    out += [("offset", f"{d} h", {"delta": d}) for d in (0, 4, 8)]
    out += [("swing", "0.5", {"contrast": 0.5})]
    out += [("loading", f"{x:g}", {"frac": x}) for x in (0.6, 0.8)]
    out += [("rating", f"{x:g}", {"tau": x}) for x in (0.1, 0.25, 0.5, 0.75, 1.0)]
    out += [("impedance", f"{z:g}", {"zfac": z}) for z in IMPEDANCE]
    out += [("transformer", f"{c:g}", {"cap": c}) for c in (1.0, 1.1, 1.25)]
    out += [("solar", f"{x:g}", {"solar": x}) for x in SOLAR]
    out += [("solar_impedance", f"{x:g}, {z:g}", {"solar": x, "zfac": z}) for x in SOLAR for z in IMPEDANCE]
    return out


def given_loads():
    """(group, value label, loads) of every case at a location with the loads as given. loadset is the base load set,
    layers the electric vehicle and heat pump shares."""
    out = [("base", "Norwegian", {"loadset": "cineldi-l060"}), ("base", "SMART-DS", {"loadset": "smartds"})]
    for lay in ({"ev": 0.3}, {"ev": 0.6}, {"hp": 0.2}, {"hp": 0.4}, {"ev": 0.6, "hp": 0.4}):
        label = ", ".join(f"{k} {v:g}" for k, v in lay.items())
        out.append(("layers", label, {"loadset": "cineldi-l060", "layers": lay}))
    return out


SMARTDS_GRIDS = ("gso-us/B", "gso-us/C", "gso-us/F")      # grids whose SMART-DS load shapes are in the download
