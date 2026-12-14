"""Figure of the number of hosting nodes, out of 31, at which a time scale increases the hosting capacity, for each
value of each parameter: seasonal over static reconfiguration and hourly over seasonal reconfiguration, with the
increases that the dual bound does not prove hatched.

    uv run --frozen python -m analysis.nfig_params      # writes paper/nfig_params.pdf

The fields of a case are those of analysis/results.py. One panel per parameter, with the reference value in bold. The
two last panels are the impedance factors with rooftop solar, and their first bar is the solar case without a change
of impedance.
"""
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

from . import style
from .results import load

REF = ("reference", "")
# rows of panels: (title, [(group, value of cases/study.py, label)]). The reference is (reference, "")
PANELS = [
    [("Daily offset (h)", [("offset", "0 h", "0"), ("offset", "4 h", "4"), ("offset", "8 h", "8"), REF + ("12",)]),
     ("Daily swing", [("swing", "0.5", "0.5"), REF + ("1",)]),
     ("Loading (\\%)", [("loading", "0.6", "60"), ("loading", "0.8", "80"), REF + ("95",)]),
     ("Line rating", [REF + ("as\ngiven",)] + [("rating", v, v) for v in ("0.1", "0.25", "0.5", "0.75", "1")])],
    [("Impedance", [REF + ("1",)] + [("impedance", v, v) for v in ("2", "4", "8")]),
     ("Transformer", [REF + ("as\ngiven",)] + [("transformer", v, v) for v in ("1", "1.1", "1.25")]),
     ("Solar (\\%)", [REF + ("none",), ("solar", "0.5", "50"), ("solar", "0.95", "95")]),
     ("Impedance, solar 50\\,\\%", [("solar", "0.5", "1")] + [("solar_impedance", f"0.5, {z}", z) for z in "248"]),
     ("Impedance, solar 95\\,\\%", [("solar", "0.95", "1")] + [("solar_impedance", f"0.95, {z}", z) for z in "248"])],
]


def bold(lab):
    return "\n".join(f"\\textbf{{{x}}}" for x in lab.split("\n"))


def main():
    style.setup()
    rs = load()
    by = lambda g, v: [r for r in rs if r["group"] == g and r["value"] == v]
    fig = plt.figure(figsize=(style.TEXTWIDTH, 3.3))
    w = 0.36
    for row, panels in enumerate(PANELS):
        gs = fig.add_gridspec(1, len(panels), width_ratios=[len(vs) + 0.6 for _, vs in panels], wspace=0.12,
                              top=0.89 - 0.45 * row, bottom=0.57 - 0.45 * row, left=0.07, right=0.995)
        for k, (title, vs) in enumerate(panels):
            ax = fig.add_subplot(gs[k])
            for i, (g, v, lab) in enumerate(vs):
                cs = by(g, v)
                assert len(cs) == 31, (g, v, len(cs))
                seasonal, hourly = sum(r["inc_seasonal"] for r in cs), sum(r["inc"] for r in cs)
                proven = sum(r["inc"] and r["dual"] is not None for r in cs)
                ax.bar(i - w / 2 - 0.02, seasonal, w, color=style.STATIC)
                ax.bar(i + w / 2 + 0.02, proven, w, color=style.HOURLY)
                ax.bar(i + w / 2 + 0.02, hourly - proven, w, bottom=proven, **style.hatched())
            ax.set_xticks(range(len(vs)), [bold(lab) if (g, v) == REF else lab for g, v, lab in vs])
            ax.tick_params(axis="x", length=0)
            ax.set_xlim(-0.6, len(vs) - 0.4)
            ax.set_ylim(0, 22)
            ax.set_yticks([0, 5, 10, 15, 20])
            ax.grid(axis="y")
            ax.set_title(title, pad=3)
            if k:
                ax.tick_params(axis="y", length=0, labelleft=False)
                ax.spines["left"].set_visible(False)
            else:
                ax.set_ylabel("Hosting nodes")
    fig.legend(handles=[Patch(color=style.STATIC, label="Seasonal over static"),
                        Patch(color=style.HOURLY, label="Hourly over seasonal, proven"),
                        Patch(label="Hourly over seasonal, not proven", **style.hatched())],
               loc="upper center", ncols=3, bbox_to_anchor=(0.53, 1.02), columnspacing=1.6)
    style.save(fig, "nfig_params")


if __name__ == "__main__":
    main()
