"""Export interactive HoloViz plots from the recorded solver outputs."""

import json
from pathlib import Path

import holoviews as hv
import numpy as np
from bokeh.embed import file_html
from bokeh.document import Document
from bokeh.events import DocumentReady
from bokeh.models import ColumnDataSource, CustomJS, Range1d
from bokeh.resources import INLINE

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
OUT = ROOT / "ui/public/engineering-plots"
SURFACE, INK, MUTED, GRID = "#111116", "#efeff5", "#a0a0b2", "#2b2b36"
COLORS = ("#b4a9fa", "#7c9cb5", "#c9a45a")
POINT_LIMIT = 1800


def read_points(path):
    with path.open("rb") as stream:
        if stream.readline().strip() != b"ply" or stream.readline().strip() != b"format binary_little_endian 1.0":
            raise ValueError(f"Unsupported point format: {path}")
        count = None
        for line in stream:
            if line.startswith(b"element vertex "):
                count = int(line.split()[-1])
            if line.strip() == b"end_header":
                break
        if count is None:
            raise ValueError(f"Missing vertex count: {path}")
        return np.frombuffer(stream.read(count * 12), dtype="<f4").reshape(count, 3)


def points_frame(points, labels=None):
    points = np.asarray(points)
    if points.ndim != 2 or points.shape[1] != 3 or not len(points) or not np.isfinite(points).all():
        raise ValueError("Expected finite XYZ coordinates")
    idx = np.linspace(0, len(points) - 1, min(len(points), POINT_LIMIT), dtype=int)
    positions = np.round(points[idx][:, [0, 2]].astype(float), 5)
    groups = np.zeros(len(idx), dtype=int) if labels is None else labels[idx]
    return [positions[:, 0].tolist(), positions[:, 1].tolist(), groups.tolist()]


def write_scene(scene, frames, x, y, *, line=False, outline=None):
    if not frames:
        raise ValueError(f"No frames for {scene}")
    payload = dict(frames=frames, x=x, y=y, line=line, outline=outline)
    (OUT / f"{scene}.json").write_text(json.dumps(payload, separators=(",", ":"), allow_nan=False), encoding="utf-8")


def build_data():
    shapes = {
        "bread-tear": ("tear64", (0.15, 0.85), (0.08, 0.43), None),
        "fluid": ("fluid", (0.16, 0.84), (0.1, 0.76), (0.2, 0.13, 0.8, 0.73)),
        "pour": ("pour", (0.08, 0.32), (0.0, 0.32), (0.12, 0.03, 0.24, 0.15)),
    }
    manifest = json.loads((RUNS / "string_world_ui/index.json").read_text(encoding="utf-8"))
    counts = {row["id"]: row["frames"] for row in manifest["simulations"]}
    for scene, (folder, x, y, outline) in shapes.items():
        root = RUNS / "string_world_mpm" / folder
        paths = sorted(root.glob("sim_*.ply"))
        labels = None
        if scene == "bread-tear":
            with np.load(root / "damage.npz") as damage:
                values = damage["labels"]
                labels = np.where(values < 0, 2, np.where(values == 1, 1, 0))
            paths = paths[::3] + paths[-1:] if (len(paths) - 1) % 3 else paths[::3]
        frames = [points_frame(read_points(path), labels) for path in paths]
        if len(frames) != counts[scene]:
            raise ValueError(f"{scene} frame count changed")
        write_scene(scene, frames, x, y, outline=outline)
    with np.load(RUNS / "string_world_filament/filament_trace.npz") as trace:
        frames = [points_frame(points) for points in trace["positions"]]
    if len(frames) != counts["filament"]:
        raise ValueError("Filament frame count changed")
    write_scene("filament", frames, (-2.4, 3.2), (5.8, 12.3), line=True)


def build_plot():
    hv.extension("bokeh")
    chart = hv.Scatter(([], []), kdims=["x (m)"], vdims=["z (m)"]).opts(
        tools=["pan", "wheel_zoom", "box_zoom", "reset"], toolbar="right",
    )
    plot = hv.render(chart)
    plot.sizing_mode = "stretch_both"
    plot.background_fill_color = plot.border_fill_color = SURFACE
    plot.outline_line_color = GRID
    plot.x_range, plot.y_range = Range1d(0, 1), Range1d(0, 1)
    for axis in plot.axis:
        axis.axis_label_text_color = INK
        axis.major_label_text_color = MUTED
        axis.axis_line_color = axis.major_tick_line_color = MUTED
        axis.minor_tick_line_color = GRID
    for grid in plot.grid:
        grid.grid_line_color = GRID
    data = ColumnDataSource(dict(x=[], y=[], color=[]))
    guides = ColumnDataSource(dict(x=[], y=[]))
    plot.line("x", "y", source=guides, color=COLORS[1], line_width=2)
    plot.scatter("x", "y", source=data, size=3.5, color="color", fill_alpha=0.75, line_alpha=0)
    line = plot.line("x", "y", source=data, color=COLORS[0], line_width=2)
    document = Document()
    document.add_root(plot)
    document.js_on_event(DocumentReady, CustomJS(args=dict(plot=plot, data=data, guides=guides, line=line), code="""
const allowed = ['bread-tear', 'fluid', 'pour', 'filament'];
const colors = ['#b4a9fa', '#7c9cb5', '#c9a45a'];
const scene = new URL(location.href).searchParams.get('scene');
if (!allowed.includes(scene)) return;
let latest = 0;
let recording;
function update() {
    if (!recording) return;
    const [x, y, group] = recording.frames[latest] ?? recording.frames[0];
    data.data = {x, y, color: group.map(index => colors[index])};
}
addEventListener('message', (event) => {
    if (event.source !== parent || event.origin !== location.origin ||
        event.data?.type !== 'openvertical-frame' || !Number.isInteger(event.data.frame)) return;
    latest = event.data.frame;
    update();
});
(async () => {
try {
    const response = await fetch('./' + scene + '.json');
    if (!response.ok) throw new Error('Frame data unavailable');
    recording = await response.json();
    const [xmin, xmax] = recording.x;
    const [ymin, ymax] = recording.y;
    plot.x_range.setv({start: xmin, end: xmax, reset_start: xmin, reset_end: xmax});
    plot.y_range.setv({start: ymin, end: ymax, reset_start: ymin, reset_end: ymax});
    if (recording.outline) {
        const [l, b, r, t] = recording.outline;
        guides.data = {x: [l,r,r,l,l], y: [b,b,t,t,b]};
    }
    line.visible = recording.line;
    update();
    parent.postMessage({type: 'openvertical-chart-ready', scene}, location.origin);
} catch {
    parent.postMessage({type: 'openvertical-chart-error', scene}, location.origin);
}
})();
"""))
    html = file_html(document, INLINE, title="Simulation plot")
    # Rendering plain Bokeh glyphs needs no Panel extension modules.
    html = "\n".join(line for line in html.splitlines() if "es-module-shims.min.js" not in line)
    html = html.replace("</head>", "<style>html,body{margin:0;height:100%;background:#111116;color-scheme:dark}</style></head>", 1)
    (OUT / "viewer.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    build_data()
    build_plot()
