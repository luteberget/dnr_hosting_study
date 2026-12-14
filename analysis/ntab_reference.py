"""Table of the 31 locations in the reference case: the primal bounds of the three time scales, the dual bound for
seasonal reconfiguration, and the increase from seasonal to hourly reconfiguration, estimated and proven.

    uv run --frozen python -m analysis.ntab_reference      # writes paper/ntab_reference.tex

The fields of a case are those of analysis/results.py. The locations are in three blocks: those where hourly
reconfiguration increases the hosting capacity over seasonal (largest increase first), those where only seasonal
reconfiguration increases it over static, and those where the three time scales give the same capacity. The cost of
the computation is in analysis/ntab_computation.py.
"""
from pathlib import Path

from .results import load

OUT = Path(__file__).resolve().parent.parent / "paper" / "ntab_reference.tex"
COLS = 8


def line(r):
    mw = lambda x: f"{x:.2f}"
    dual = mw(r["dual"]) if r["dual"] is not None else "--"
    est = f"{100 * r['est']:.0f}" if r["inc"] else ""
    proven = (f"{100 * r['proven']:.0f}" if r["proven"] is not None else "--") if r["inc"] else ""
    return (f"{r['loc']} & {r['grid']} & {mw(r['static'])} & {mw(r['seasonal'])} & {dual if r['inc'] else ''} & "
            f"{mw(r['hourly'])} & {est} & {proven} \\\\")


def main():
    rs = [r for r in load() if r["group"] == "reference"]
    hourly = sorted((r for r in rs if r["inc"]), key=lambda r: -r["est"])
    seasonal = sorted((r for r in rs if not r["inc"] and r["inc_seasonal"]),
                      key=lambda r: -(r["seasonal"] - r["static"]) / r["static"])
    none = sorted((r for r in rs if not r["inc"] and not r["inc_seasonal"]), key=lambda r: (r["loc"][0] != "R", r["loc"]))
    proven = sum(r["dual"] is not None for r in hourly)
    head = lambda s: rf"\multicolumn{{{COLS}}}{{@{{}}l}}{{\emph{{{s}}}}} \\"
    lines = [r"\begin{table}[t]",
             rf"\caption{{Hosting capacity at the {len(rs)} locations in the reference case, with the locations "
             r"ordered by the increase from seasonal to hourly reconfiguration}\label{tab:nreference}",
             r"\centering\footnotesize",
             r"\begin{threeparttable}",
             r"\begin{tabular}{@{}llrrrrrr@{}}",
             r"\toprule",
             r" & & \multicolumn{4}{c}{} & \multicolumn{2}{c@{}}{Increase, hourly} \\",
             r" & & \multicolumn{4}{c}{Hosting capacity (MW)} & \multicolumn{2}{c@{}}{over seasonal (\%)} \\",
             r"\cmidrule(lr){3-6}\cmidrule(l){7-8}",
             r" & & & Seasonal, & Seasonal, & & & \\",
             r"Location & Grid & Static & primal & dual & Hourly & Estimated & Proven \\",
             r"\midrule",
             head(f"Hourly above seasonal, {len(hourly)} locations, {proven} proven")]
    lines += [line(r) for r in hourly]
    lines += [r"\addlinespace", head(f"Seasonal above static only, {len(seasonal)} locations")]
    lines += [line(r) for r in seasonal]
    lines += [r"\addlinespace", head(f"No increase, {len(none)} locations")]
    lines += [line(r) for r in none]
    lines += [r"\bottomrule", r"\end{tabular}"]
    note = (r"Static and Hourly are primal bounds. A time scale increases the hosting capacity when its primal bound "
            r"is above that of the coarser time scale by at least 0.02\,MW and 2\,\%. The estimated increase is the "
            r"hourly primal bound over the seasonal primal bound, and the proven increase is the hourly primal bound "
            r"over the seasonal dual bound, which is computed where the primal bounds show an increase. A dash marks a "
            r"location where no dual bound below the hourly primal bound was found. Locations R01 to R21 were chosen "
            r"by hand from a ranking of the normally open switches, and B01 to B10 are at other switches.")
    lines += [r"\begin{tablenotes}[flushleft]\scriptsize", r"\item " + note, r"\end{tablenotes}",
              r"\end{threeparttable}", r"\end{table}"]
    OUT.write_text("\n".join(lines) + "\n")
    print(len(rs), "locations,", len(hourly), "with an increase,", proven, "proven,", len(seasonal),
          "with seasonal above static only,", len(none), "with no increase")


if __name__ == "__main__":
    main()
