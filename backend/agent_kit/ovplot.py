"""One dark theme for every figure. `ovplot.save(figure, "name.html")` takes a Bokeh plot or layout.

A button in the corner of every plot saves it as a PNG picture. Reports and pages show the live plot itself.
"""

from pathlib import Path

from bokeh.embed import file_html
from bokeh.models import Plot, SaveTool, Toolbar
from bokeh.resources import INLINE
from bokeh.themes import Theme

SURFACE, INK, MUTED, GRID = "#111116", "#efeff5", "#a0a0b2", "#2b2b36"
COLORS = ["#b4a9fa", "#78cb9b", "#e2bd75", "#f18d8b", "#7c9cb5"]

_text = {"text_color": INK}
THEME = Theme(json={"attrs": {
    "Plot": {"background_fill_color": SURFACE, "border_fill_color": SURFACE, "outline_line_color": GRID},
    "Axis": {"axis_label_text_color": INK, "major_label_text_color": MUTED, "axis_line_color": MUTED,
             "major_tick_line_color": MUTED, "minor_tick_line_color": GRID},
    "Grid": {"grid_line_color": GRID},
    "Title": _text,
    "Legend": {"background_fill_color": SURFACE, "border_line_color": GRID, "label_text_color": INK},
    "ColorBar": {"background_fill_color": SURFACE, "major_label_text_color": MUTED, "title_text_color": INK},
}})


def save(figure, path):
    for plot in figure.select({"type": Plot}):
        if not plot.select_one({"type": SaveTool}):
            plot.add_tools(SaveTool())
        plot.output_backend = "canvas"  # the only one that button can turn into a picture
    for part in figure.references():  # a grid of plots has a toolbar of its own
        if isinstance(part, SaveTool):
            part.filename = Path(path).stem  # without a name it asks for one, which pages may not do here
        elif isinstance(part, Toolbar):
            part.logo = None
    html = file_html(figure, INLINE, title=Path(path).stem, theme=THEME)
    html = html.replace("</head>", f"<style>html,body{{margin:0;background:{SURFACE};color-scheme:dark}}</style></head>", 1)
    Path(path).write_text(html, encoding="utf-8")
