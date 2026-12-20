"""Project-local footprint library and strict Kelvin board routing."""

import json
import re
import subprocess
from pathlib import Path

POWER_NETS = ("GND", "VIN", "U", "V", "W")


def write_project(board: Path, text: str, signal_width: float, power_width: float) -> None:
    library = board.parent / "openvertical.pretty"
    library.mkdir(exist_ok=True)
    modules = {}
    # Blocks below are emitted by our own board writer, not arbitrary KiCad input.
    for block in re.findall(r'^\t\(footprint .*?^\t\)', text, re.M | re.S):
        name = re.match(r'^\t\(footprint "openvertical:([\w.]+)"', block)
        if name is None:
            raise ValueError("Expected an OpenVertical footprint")
        key = name[1]
        block = re.sub(r'^(\t\(footprint )"[^"]+"(.*?)(?: \(at [^)]+\))$', rf'\1"{key}"\2', block, count=1, flags=re.M)
        block = re.sub(r' \(net [^)]+\)| \(uuid "[^"]+"\)', '', block)
        block = re.sub(r'\(property "Reference" "[^"]+"', '(property "Reference" "REF**"', block)
        if key in modules and modules[key] != block:
            raise ValueError(f"Inconsistent geometry for footprint {key}")
        modules[key] = block
    if not modules:
        raise ValueError("Board has no footprints")
    for name, block in modules.items():
        (library / f"{name}.kicad_mod").write_text(block.strip() + "\n", encoding="utf-8")
    (board.parent / "fp-lib-table").write_text(
        '(fp_lib_table (version 7) (lib (name "openvertical") (type "KiCad") '
        '(uri "${KIPRJMOD}/openvertical.pretty") (options "") (descr "Reference study footprints")))\n',
        encoding="utf-8",
    )
    classes = [
        {"name": name, "track_width": width, "clearance": 0.2, "via_diameter": 0.8, "via_drill": 0.4}
        for name, width in (("Default", signal_width), ("Power", power_width))
    ]
    settings = {"net_settings": {
        "meta": {"version": 4},
        "classes": classes,
        "netclass_patterns": [{"netclass": "Power", "pattern": net} for net in POWER_NETS],
    }}
    board.with_suffix(".kicad_pro").write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")


def read_routes(board: Path) -> tuple[list[dict], list[dict]]:
    """Read the segment and through-via records written by Kelvin's PCB serializer."""
    traces, vias = [], []
    text = board.read_text(encoding="utf-8")
    for kind, body in re.findall(r'^\t\((segment|via)\s*\n(.*?)^\t\)', text, re.M | re.S):
        fields = dict(re.findall(r'\((\w+) ([^()]+)\)', body))
        net = fields["net"].strip('"')
        if kind == "segment":
            traces.append({
                "net": net, "layer": fields["layer"].strip('"'), "width": float(fields["width"]),
                "points": [tuple(map(float, fields[key].split())) for key in ("start", "end")],
            })
        else:
            x, y = map(float, fields["at"].split())
            vias.append({"net": net, "x": x, "y": y, "size": float(fields["size"]), "drill": float(fields["drill"])})
    if not traces or not vias:
        raise ValueError("Kelvin output did not contain readable copper and vias")
    return traces, vias


def run_drc(kelvin: str, board: Path, report: Path) -> dict:
    report.unlink(missing_ok=True)
    process = subprocess.run(
        [kelvin, "pcb", "drc", "--severity-all", "--exit-code-violations", "--format", "json",
         "-o", str(report), str(board)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
    )
    if not report.is_file():
        raise RuntimeError(f"Kelvin DRC could not audit {board.name}: {process.stderr[-1000:]}")
    payload = json.loads(report.read_text(encoding="utf-8"))
    violations, opens = payload.get("violations"), payload.get("unconnected_items")
    if not isinstance(violations, list) or not isinstance(opens, list):
        raise RuntimeError("Kelvin DRC report is missing findings or connectivity data")
    return {"violations": len(violations), "unconnected_items": len(opens), "exit_code": process.returncode}


def route(kelvin: str, board: Path) -> dict:
    process = subprocess.run(
        [kelvin, "pcb", "autoroute", str(board), "--max-seconds", "35", "--retry", "--shove",
         "--check", "full", "--require-complete", "--json"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=70,
    )
    if process.returncode:
        raise RuntimeError(f"Kelvin could not complete {board.parent.name} routing: {process.stderr[-600:]} {process.stdout[-1400:]}")
    result = run_drc(kelvin, board, board.parent / "kelvin_drc.json")
    if any(result.values()):
        raise RuntimeError(f"Kelvin DRC failed for {board.parent.name}: {result}")
    return result
