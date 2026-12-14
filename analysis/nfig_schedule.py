"""Figure of the hourly schedules. (a) The schedule of one case, by day and hour of the day, colored by the
substation that supplies the hosting node. (b) For every case with an increase from seasonal to hourly
reconfiguration, the increase against the number of days on which the hourly schedule changes the configuration
within the day.

    uv run --frozen python -m analysis.nfig_schedule      # writes paper/nfig_schedule.pdf

The fields of a case are those of analysis/results.py. The case of (a) is EXAMPLE. Its schedule uses two
configurations, the given one (index 0), in which substation A supplies the node, and the one with the switch closed
and the swap line open, in which B supplies it. This is checked. The days shown are December to March with December
first, as the year is cyclic, and the schedule does not change in the other months, which is checked as well.
"""
import json
from datetime import date, timedelta

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import ListedColormap
from matplotlib.patches import Patch

from cases.paths import CASES, SEARCH

from . import style
from .results import load

EXAMPLE = "R11.reference"
MONTHS = (12, 1, 2, 3)


def schedule(case_id):
    """[day of 2018, hour] 1 where substation B supplies the hosting node and 0 where A does"""
    s = json.load(open(SEARCH / f"{case_id}.json"))
    c = next(c for c in json.load(open(CASES / "cases.json"))["cases"] if c["id"] == case_id)
    runs = s["levels"]["H"]["runs"]
    x0, xB = set(s["configs"][0]), (set(s["configs"][0]) - {c["switch"]}) | {c["swap_line"]}
    used = sorted({k for _, k in runs})
    assert used == [0, 1] and set(s["configs"][1]) == xB and c["switch"] in x0, case_id
    b = np.zeros(8760, int)
    for (t, k), (t2, _) in zip(runs, runs[1:] + [[8760, None]]):
        b[t:t2] = k
    return b.reshape(365, 24)


def main():
    style.setup()
    fig, (a, bx) = plt.subplots(1, 2, figsize=(style.TEXTWIDTH, 2.25), width_ratios=[1.75, 1])
    fig.subplots_adjust(wspace=0.27)

    sch = schedule(EXAMPLE)
    days = [date(2018, 1, 1) + timedelta(d) for d in range(365)]
    shown = [d for m in MONTHS for d in range(365) if days[d].month == m]
    assert not sch[[d for d in range(365) if d not in shown]].any()
    a.imshow(sch[shown].T, origin="lower", aspect="auto", interpolation="nearest",
             cmap=ListedColormap([style.STATIC, style.HOURLY]), vmin=0, vmax=1, extent=(0, len(shown), 0, 24))
    first = [k for k, d in enumerate(shown) if days[d].day == 1]
    a.set_xticks(first, [days[shown[k]].strftime("1 %b") for k in first])
    a.set_yticks([0, 6, 12, 18, 24])
    a.set_ylabel("Hour of the day")
    a.set_title("(a)", loc="left", pad=4)
    a.legend(handles=[Patch(color=style.STATIC, label="$n$ supplied by $A$"),
                      Patch(color=style.HOURLY, label="$n$ supplied by $B$")],
             loc="lower right", bbox_to_anchor=(1.0, 1.0), ncols=2, columnspacing=1.2, borderaxespad=0.2)

    inc = [r for r in load() if r["inc"]]
    for proven in (True, False):
        rs = [r for r in inc if (r["dual"] is not None) == proven]
        bx.scatter([r["days"] for r in rs], [100 * r["est"] for r in rs], s=9, linewidths=0.6,
                   facecolors=style.SEASONAL if proven else "white", edgecolors="white" if proven else style.SEASONAL,
                   alpha=0.75 if proven else 1.0, zorder=2 if proven else 3,
                   label="Proven" if proven else "Not proven")
    bx.set_yscale("log")
    bx.set_yticks([2, 5, 10, 20, 50, 100, 200], ["2", "5", "10", "20", "50", "100", "200"])
    bx.minorticks_off()
    bx.set_xlim(-1.5, 51)
    bx.set_xlabel("Days with a change within the day")
    bx.set_ylabel("Increase (\\%)")
    bx.grid(axis="y")
    bx.set_title("(b)", loc="left", pad=4)
    bx.legend(loc="lower right", bbox_to_anchor=(1.03, 1.0), ncols=2, columnspacing=0.8, handletextpad=0.1,
              borderaxespad=0.2)
    style.save(fig, "nfig_schedule")


if __name__ == "__main__":
    main()
