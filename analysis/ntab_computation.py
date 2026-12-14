"""Table of the computational results of all cases, by the parameter changed from the reference and by grid: how many
cases there are, in how many a time scale increases the hosting capacity and how many of these are proven, how large
the increase is, and what the computation cost.

    uv run --frozen python -m analysis.ntab_computation      # writes paper/ntab_computation.tex

The fields of a case are those of analysis/results.py. The totals of the note (hours, power flows, candidates) are
computed here, so the table and its note always agree with output/.
"""
import statistics
from pathlib import Path

from .results import load

OUT = Path(__file__).resolve().parent.parent / "paper" / "ntab_computation.tex"

# group of cases/study.py, and its name in the paper
SENS_GROUPS = [("reference", "Reference"), ("offset", "Daily offset"), ("swing", "Daily swing"), ("loading", "Loading"),
               ("rating", "Line rating"), ("impedance", "Impedance"), ("transformer", "Transformer capacity"),
               ("solar", "Rooftop solar"), ("solar_impedance", "Solar and impedance"), ("position", "Position")]
LOAD_GROUPS = [("base", "Loads as given"), ("layers", "Charging and heat pumps")]
COLS = 10


def row(name, rs):
    inc = [r for r in rs if r["inc"]]
    ran = [r["bound_s"] / 60 for r in rs if r["ran"]]
    cells = [name, len(rs), sum(r["inc_seasonal"] for r in rs), len(inc), f"{100 * len(inc) / len(rs):.0f}",
             sum(r["dual"] is not None for r in inc),
             f"{100 * statistics.median(r['est'] for r in inc):.0f}" if inc else "--",
             f"{100 * statistics.mean(r['share'] for r in inc):.0f}" if inc else "--",
             f"{statistics.median(r['search_s'] for r in rs) / 60:.0f}",
             f"{statistics.median(ran):.0f}" if ran else "--"]
    return " & ".join(str(c) for c in cells) + r" \\"


def main():
    rs = load()
    grids = sorted({r["grid"] for r in rs})
    locs = {g: len({r["loc"] for r in rs if r["grid"] == g and r["group"] == "reference"}) for g in grids}
    head = lambda s: rf"\multicolumn{{{COLS}}}{{@{{}}l}}{{\emph{{{s}}}}} \\"
    lines = [r"\begin{table}[t]",
             rf"\caption{{Computational results of all {len(rs)} cases, by group of cases and by grid}}\label{{tab:ncomputation}}",
             r"\centering\footnotesize\setlength{\tabcolsep}{5pt}",
             r"\begin{threeparttable}",
             r"\begin{tabular}{@{}lrrrrrrrrr@{}}",
             r"\toprule",
             r" & & \multicolumn{4}{c}{Cases with an increase} & \multicolumn{2}{c}{Size of the increase} & "
             r"\multicolumn{2}{c@{}}{Median time} \\",
             r"\cmidrule(lr){3-6}\cmidrule(lr){7-8}",
             r" & & Seasonal & \multicolumn{3}{c}{Hourly over seasonal} & Median & Proven & \multicolumn{2}{c@{}}{(minutes)} \\",
             r"\cmidrule(lr){4-6}\cmidrule(l){9-10}",
             r" & Cases & over static & Cases & \% & Proven & (\%) & share (\%) & Primal & Dual \\",
             r"\midrule",
             head("Sensitivity study (reference case and parameter variations)")]
    lines += [row(name, [r for r in rs if r["group"] == g]) for g, name in SENS_GROUPS]
    lines += [r"\addlinespace", head("Unmodified and electrified loads")]
    lines += [row(name, [r for r in rs if r["group"] == g]) for g, name in LOAD_GROUPS]
    lines += [r"\addlinespace", head("By grid")]
    lines += [row(f"{g}, {locs[g]} locations", [r for r in rs if r["grid"] == g]) for g in grids]
    lines += [r"\midrule", row("All", rs), r"\bottomrule", r"\end{tabular}"]

    ran = [r for r in rs if r["ran"]]
    cands = [r["cands"] for r in rs]
    note = (r"A time scale increases the hosting capacity of a case when its primal bound is above that of the coarser "
            r"time scale by at least 0.02\,MW and 2\,\%. Proven is the number of cases with a dual bound for seasonal "
            r"reconfiguration below the primal bound for hourly reconfiguration. The size is that of the estimated "
            r"increase from seasonal to hourly reconfiguration, over the cases with such an increase. Median is the "
            r"median increase in percent of the seasonal primal bound. Proven share is the share of the increase in "
            r"megawatts that lies above the dual bound, as the mean over the cases, with zero where there is no dual "
            r"bound. Time is the median "
            r"per case on one thread, of the primal bounds of the three time scales and of the dual bound, which is "
            r"computed for the cases in which the primal bounds show an increase from seasonal to hourly "
            r"reconfiguration. "
            rf"In total, the primal bounds took {sum(r['search_s'] for r in rs) / 3600:,.0f} hours and "
            rf"{sum(r['flows'] for r in rs) / 1e9:.1f} billion power flows, with {min(cands)} to {max(cands)} "
            rf"candidate configurations per case (median {statistics.median(cands):g}), and the {len(ran)} dual bounds "
            rf"took {sum(r['bound_s'] for r in ran) / 3600:.0f} hours.")
    lines += [r"\begin{tablenotes}[flushleft]\scriptsize", r"\item " + note, r"\end{tablenotes}",
              r"\end{threeparttable}", r"\end{table}"]
    OUT.write_text("\n".join(lines) + "\n")
    inc = [r for r in rs if r["inc"]]
    print(len(rs), "cases,", len(inc), "with an increase,", sum(r["dual"] is not None for r in inc), "proven")


if __name__ == "__main__":
    main()
