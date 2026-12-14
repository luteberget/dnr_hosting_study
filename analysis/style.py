"""The look of the figures of the paper: colors, fonts and sizes shared by analysis/nfig_*.py.

The three time scales are an ordered set, so they take three steps of one blue, light to dark. A hatched area is an
increase that the primal bounds show and the dual bound does not prove.
"""
from pathlib import Path

import matplotlib

matplotlib.use("pdf")
import matplotlib.pyplot as plt

PAPER = Path(__file__).resolve().parent.parent / "paper"
TEXTWIDTH = 6.30          # inches, the text width of the paper (A4 with 2.5 cm margins)

STATIC, SEASONAL, HOURLY = "#84b9f3", "#257de0", "#0e3d7e"
NONE = "#ececec"          # no increase
INK, MUTED, GRID = "#191919", "#666666", "#dddddd"
# increase in percent, the lower edges of the classes of the heat map and their colors
CLASSES = ((2, "#84b9f3"), (5, "#519ced"), (10, "#257de0"), (20, "#1757ac"), (50, "#0e3d7e"))


def setup():
    plt.rcParams.update({
        "text.usetex": True, "font.family": "serif", "text.latex.preamble": r"\usepackage[T1]{fontenc}",
        "font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8, "xtick.labelsize": 7, "ytick.labelsize": 7,
        "legend.fontsize": 7.5, "legend.frameon": False, "legend.handlelength": 1.4, "legend.handleheight": 0.8,
        "axes.linewidth": 0.5, "axes.edgecolor": MUTED, "axes.labelcolor": INK, "text.color": INK,
        "xtick.color": MUTED, "ytick.color": MUTED, "xtick.labelcolor": INK, "ytick.labelcolor": INK,
        "xtick.major.width": 0.5, "ytick.major.width": 0.5, "xtick.major.size": 2.5, "ytick.major.size": 2.5,
        "axes.spines.top": False, "axes.spines.right": False, "axes.axisbelow": True,
        "grid.color": GRID, "grid.linewidth": 0.5, "hatch.linewidth": 0.6, "pdf.fonttype": 42,
    })


def hatched(color=HOURLY):
    """Keyword arguments of a bar that is an increase not proven by the dual bound"""
    return {"facecolor": "white", "edgecolor": color, "hatch": "//////", "linewidth": 0.0}


def save(fig, name):
    fig.savefig(PAPER / f"{name}.pdf", bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)
    print("wrote", PAPER / f"{name}.pdf")
