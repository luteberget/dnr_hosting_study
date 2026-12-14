"""Figure of the hosting capacity at the 31 hosting nodes in the reference case, one bar per node: the primal bounds
of the three time scales stacked, with the part of the hourly increase above the seasonal dual bound in the darkest
color and the part below it hatched.

    uv run --frozen python -m analysis.nfig_locations      # writes paper/nfig_locations.pdf

The fields of a case are those of analysis/results.py. The nodes are sorted by the hourly capacity.
"""
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

from . import style
from .results import load


def main():
    style.setup()
    rs = sorted((r for r in load() if r["group"] == "reference"), key=lambda r: -r["hourly"])
    fig, ax = plt.subplots(figsize=(style.TEXTWIDTH, 2.3))
    w = 0.72
    for k, r in enumerate(rs):
        # the proven part starts at the dual bound. Without a dual bound nothing above the seasonal bound is proven
        proven_from = min(r["dual"], r["hourly"]) if r["dual"] is not None else r["hourly"]
        ax.bar(k, r["static"], w, color=style.STATIC)
        ax.bar(k, r["seasonal"] - r["static"], w, bottom=r["static"], color=style.SEASONAL)
        ax.bar(k, proven_from - r["seasonal"], w, bottom=r["seasonal"], **style.hatched())
        ax.bar(k, r["hourly"] - proven_from, w, bottom=proven_from, color=style.HOURLY)
    ax.set_xticks(range(len(rs)), [r["loc"] for r in rs], rotation=90)
    ax.tick_params(axis="x", length=0)
    ax.set_xlim(-0.7, len(rs) - 0.3)
    ax.set_ylabel("Hosting capacity (MW)")
    ax.grid(axis="y")
    ax.legend(handles=[Patch(color=style.STATIC, label="Static"), Patch(color=style.SEASONAL, label="Seasonal"),
                       Patch(color=style.HOURLY, label="Hourly, proven"),
                       Patch(label="Hourly, not proven", **style.hatched())],
              loc="lower left", bbox_to_anchor=(0, 1.0), ncols=4, columnspacing=1.4, borderaxespad=0.3)
    style.save(fig, "nfig_locations")


if __name__ == "__main__":
    main()
