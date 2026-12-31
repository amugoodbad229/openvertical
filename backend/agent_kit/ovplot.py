"""Graphs for the app and for papers.

`ovplot.graph(name, title, x, y, lines)` is the one for curves and measured points: a few KB for the app, which draws it
itself, and a PDF, SVG, PNG and CSV to download. Needs matplotlib and numpy.
`ovplot.save(figure, "name.html")` is only for what that cannot show, such as a map: it takes a Bokeh plot or layout, needs
bokeh, and every page carries that whole library with it (1.4 MB or more).
"""

import csv
import json
from pathlib import Path

SURFACE, INK, MUTED, GRID = "#111116", "#efeff5", "#a0a0b2", "#2b2b36"
COLORS = ["#b4a9fa", "#78cb9b", "#e2bd75", "#f18d8b", "#7c9cb5"]
PAPER = ["#2a5bd7", "#b06a00", "#0b7f68", "#7d3fc4", "#5f6b12", "#b3365c"]     # the app's order of colours, darker for white paper


def _miss(line, points):
    """How far a line is from the points measured for it: the root mean square, in % of the largest of them."""
    import numpy as np

    order = np.argsort(line["x"])
    x, y = np.array(line["x"])[order], np.array(line["y"])[order]
    a, b = np.array(points["x"]), np.array(points["y"])
    seen = (a >= x[0]) & (a <= x[-1])
    if not seen.any() or not b.any():
        return None
    return {"percent": float(100 * np.sqrt(np.mean((np.interp(a[seen], x, y) - b[seen]) ** 2)) / np.abs(b).max()), "points": int(seen.sum()), "all": len(a)}


def graph(name, title, x, y, lines, log="", folder="graphs"):
    """One graph: x and y are the names of the axes with their units, "Angle of attack (deg)"; log is "", "x", "y" or "xy".

    Each line is a dict: name, x, y, and if there is one the error (one number per point, the half width). Measured data has
    points=True and is drawn as points, never joined; of="name of a computed line" gives it that line's colour and works out
    how far the line is from it. Writes graphs/NAME.json for the app and, to download, .pdf, .svg and .png (85 mm wide, 600 dpi)
    and .csv with every number."""
    import matplotlib
    import numpy as np
    from matplotlib.figure import Figure

    rows = []
    for one in lines:
        row = {"name": str(one["name"]), "points": bool(one.get("points")), "of": one.get("of")}
        for key in ("x", "y", "error"):
            if one.get(key) is not None:
                row[key] = np.asarray(one[key], float).ravel().tolist()
        if len({len(row[k]) for k in ("x", "y", "error") if k in row}) != 1 or not row["x"] or not all(np.isfinite(row[k]).all() for k in ("x", "y", "error") if k in row):
            raise ValueError(f"{row['name']}: as many finite x as y are needed, and one error for each if there are errors.")
        if ("x" in log and min(row["x"]) <= 0) or ("y" in log and min(row["y"]) <= 0):
            raise ValueError(f"{row['name']}: a logarithmic axis shows only values above zero.")
        rows.append(row)
    known = {row["name"]: row for row in rows}
    if len(known) != len(rows):
        raise ValueError("Two lines have the same name.")
    own = [row for row in rows if not row["of"]]
    for row in rows:
        if row["of"] and (row["of"] not in known or known[row["of"]]["of"]):
            raise ValueError(f"{row['name']}: there is no line {row['of']}.")
        row["color"] = own.index(known[row["of"]] if row["of"] else row)
        if row["of"]:
            row["miss"] = _miss(known[row["of"]], row)
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    with matplotlib.rc_context({"font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"], "font.size": 8, "pdf.fonttype": 42, "svg.fonttype": "none",
                                "axes.linewidth": .5, "xtick.major.width": .5, "ytick.major.width": .5, "axes.spines.top": False, "axes.spines.right": False}):
        f = Figure((85 / 25.4, 64 / 25.4), facecolor="white", layout="constrained")
        ax = f.add_subplot()
        for row in rows:
            color, turn = PAPER[row["color"] % len(PAPER)], row["color"] % 4
            style = {"ls": "", "marker": "osD^"[turn], "ms": 3.6, "mfc": "white", "mew": .9} if row["points"] else {"ls": ["-", "--", "-.", ":"][turn], "lw": 1.2}
            ax.errorbar(row["x"], row["y"], row.get("error"), color=color, elinewidth=.6, capsize=1.5, label=row["name"], zorder=3 if row["points"] else 2, **style)
        ax.set(xlabel=x, ylabel=y)
        if "x" in log:
            ax.set_xscale("log")
        if "y" in log:
            ax.set_yscale("log")
        if len(rows) > 1:
            ax.legend(frameon=False, fontsize=7)
        f.savefig(out / f"{name}.pdf")
        f.savefig(out / f"{name}.svg")
        f.savefig(out / f"{name}.png", dpi=600)
    with (out / f"{name}.csv").open("w", encoding="utf-8-sig", newline="") as file:  # the mark at its start tells Excel that it is UTF-8
        table = csv.writer(file)
        table.writerow(["line", x, y, "error"])
        table.writerows([row["name"], *point] for row in rows for point in zip(row["x"], row["y"], row.get("error") or [""] * len(row["x"])))
    part = out / f"{name}.part"                                                 # the app may read it at any time, so it is never half there
    part.write_text(json.dumps({"title": title, "x": x, "y": y, "log": log, "lines": rows}), encoding="utf-8")
    part.replace(out / f"{name}.json")


def save(figure, path):
    from bokeh.embed import file_html
    from bokeh.models import Plot, SaveTool, Toolbar
    from bokeh.resources import INLINE
    from bokeh.themes import Theme

    text = {"text_color": INK}
    theme = Theme(json={"attrs": {
        "Plot": {"background_fill_color": SURFACE, "border_fill_color": SURFACE, "outline_line_color": GRID},
        "Axis": {"axis_label_text_color": INK, "major_label_text_color": MUTED, "axis_line_color": MUTED,
                 "major_tick_line_color": MUTED, "minor_tick_line_color": GRID},
        "Grid": {"grid_line_color": GRID},
        "Title": text,
        "Legend": {"background_fill_color": SURFACE, "border_line_color": GRID, "label_text_color": INK},
        "ColorBar": {"background_fill_color": SURFACE, "major_label_text_color": MUTED, "title_text_color": INK},
    }})
    for plot in figure.select({"type": Plot}):
        if not plot.select_one({"type": SaveTool}):
            plot.add_tools(SaveTool())
        plot.output_backend = "canvas"  # the only one that button can turn into a picture
    for part in figure.references():  # a grid of plots has a toolbar of its own
        if isinstance(part, SaveTool):
            part.filename = Path(path).stem  # without a name it asks for one, which pages may not do here
        elif isinstance(part, Toolbar):
            part.logo = None
    html = file_html(figure, INLINE, title=Path(path).stem, theme=theme)
    html = html.replace("</head>", f"<style>html,body{{margin:0;background:{SURFACE};color-scheme:dark}}</style></head>", 1)
    Path(path).write_text(html, encoding="utf-8")
