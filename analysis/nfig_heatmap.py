"""Heat map of the increase of the hosting capacity from seasonal to hourly reconfiguration, at every hosting node
(column) in the reference case and in every parameter variation (row).

    uv run --frozen python -m analysis.nfig_heatmap      # writes paper/nfig_heatmap.pdf

The fields of a case are those of analysis/results.py. A cell is colored by the estimated increase in percent of the
seasonal primal bound, in the classes of analysis/style.py, and is gray where there is no increase. A white dot marks
an increase that the dual bound does not prove. The nodes are sorted by the number of rows with an increase.
"""
import matplotlib.pyplot as plt
from matplotlib.patches import Patch, Rectangle

from . import style
from .results import load

# (name of the group of rows, [(group, value of cases/study.py, label of the row)])
ROWS = [
    ("Reference", [("reference", "", "")]),
    ("Daily offset", [("offset", f"{d} h", f"{d}\\,h") for d in (0, 4, 8)]),
    ("Daily swing", [("swing", "0.5", "0.5")]),
    ("Loading", [("loading", "0.6", "60\\,\\%"), ("loading", "0.8", "80\\,\\%")]),
    ("Line rating", [("rating", v, v) for v in ("0.1", "0.25", "0.5", "0.75", "1")]),
    ("Impedance", [("impedance", v, v) for v in ("2", "4", "8")]),
    ("Transformer\ncapacity", [("transformer", v, v) for v in ("1", "1.1", "1.25")]),
    ("Rooftop solar", [("solar", "0.5", "50\\,\\%"), ("solar", "0.95", "95\\,\\%")]),
    ("Solar 50\\,\\%,\nimpedance", [("solar_impedance", f"0.5, {z}", z) for z in ("2", "4", "8")]),
    ("Solar 95\\,\\%,\nimpedance", [("solar_impedance", f"0.95, {z}", z) for z in ("2", "4", "8")]),
]
GAP = 0.4        # between groups of rows, in cells


def color(r):
    if not r["inc"]:
        return style.NONE
    return [c for lo, c in style.CLASSES if 100 * r["est"] >= lo][-1]


def main():
    style.setup()
    rs = {(r["loc"], r["group"], r["value"]): r for r in load()}
    rows = [c for _, cs in ROWS for c in cs]
    locs = sorted({k[0] for k in rs if k[1] == "reference"})
    n_inc = {l: sum(rs[(l, g, v)]["inc"] for g, v, _ in rows) for l in locs}
    locs.sort(key=lambda l: (-n_inc[l], -rs[(l, "reference", "")]["est"]))
    fig, ax = plt.subplots(figsize=(style.TEXTWIDTH, 4.3))
    fig.subplots_adjust(left=0.265, right=0.998, top=0.93, bottom=0.075)
    y, ticks = 0.0, []
    for name, cs in ROWS:
        ax.text(-7.6, y + 0.12, name, ha="left", va="top", linespacing=1.0)
        for g, v, lab in cs:
            for i, l in enumerate(locs):
                r = rs[(l, g, v)]
                ax.add_patch(Rectangle((i + 0.05, y + 0.05), 0.9, 0.9, color=color(r), linewidth=0))
                if r["inc"] and r["dual"] is None:
                    ax.plot(i + 0.5, y + 0.5, "o", color="white", markersize=2.2, markeredgewidth=0)
            ticks.append((y + 0.5, lab))
            y += 1
        y += GAP
    ax.set_xlim(0, len(locs))
    ax.set_ylim(y - GAP, 0)
    ax.set_xticks([i + 0.5 for i in range(len(locs))], locs, rotation=90)
    ax.set_yticks([t for t, _ in ticks], [lab for _, lab in ticks])
    ax.xaxis.tick_top()
    ax.tick_params(length=0, pad=2)
    for sp in ax.spines.values():
        sp.set_visible(False)
    edges = [lo for lo, _ in style.CLASSES]
    labels = [f"{a}--{b}\\,\\%" for a, b in zip(edges, edges[1:])] + [f"{edges[-1]}\\,\\% or more"]
    handles = [Patch(color=style.NONE, label="No increase")]
    handles += [Patch(color=c, label=lab) for (_, c), lab in zip(style.CLASSES, labels)]
    fig.legend(handles=handles, loc="lower right", ncols=len(handles), bbox_to_anchor=(1.0, 0.0),
               columnspacing=1.3, handlelength=1.0, handleheight=1.0, borderaxespad=0)
    style.save(fig, "nfig_heatmap")


if __name__ == "__main__":
    main()
