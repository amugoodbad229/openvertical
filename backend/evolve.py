"""Solvers that a goal evolved with ovevolve.py. What passed is measured once more by the service and kept for every later goal."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from backend import agents
from backend.agent_kit import ovevolve

METHODS = Path(os.environ.get("OPENVERTICAL_METHODS") or Path.home() / ".openvertical" / "methods")
OFFERED = 20


def _again(folder):
    """The solver of a folder against its judge, measured here and now. None when that did not work."""
    try:
        done = subprocess.run([sys.executable, agents.KIT / "ovevolve.py", "check", folder, "--json"], env=agents.environment(), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=400)
        return json.loads(done.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def keep(folder):
    """Keep what this goal evolved, once its audit had nothing against it. Returns the names it got."""
    kept = []
    for place in sorted(path.parent for path in (folder / "evolve").glob("*/solver.py")):
        name, judge, solver = place.name, place / "judge.py", place / "solver.py"
        known = {path.parent: ovevolve._json(path) or {} for path in METHODS.glob("*/method.json")}
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,39}", name) or not judge.is_file() or any(m.get("solver") == ovevolve._sha(solver) for m in known.values()):
            continue
        row = _again(place)
        if not row or not row["passed"]:
            continue
        same = next((path for path, m in known.items() if m.get("judge") == ovevolve._sha(judge)), None)
        if same and known[same]["error"] <= row["error"]:
            continue
        target = same or next(path for n in range(1, 10**6) if not (path := METHODS / (name if n == 1 else f"{name}-{n}")).exists())
        ready = METHODS / f".{target.name}"
        shutil.rmtree(ready, ignore_errors=True)
        ready.mkdir(parents=True)
        shutil.copy(judge, ready), shutil.copy(solver, ready)
        rounds = [{"why": r["why"], "error": r["error"]} for r in ovevolve.history(place)]
        (ready / "method.json").write_text(json.dumps(row | {"judge": ovevolve._sha(judge), "solver": ovevolve._sha(solver), "rounds": rounds}, indent=1), encoding="utf-8")
        shutil.rmtree(target, ignore_errors=True)
        ready.rename(target)
        kept.append(target.name)
    return kept


def offer(folder):
    """Put the kept solvers into a goal, and say what each of them is for."""
    shutil.rmtree(folder / "methods", ignore_errors=True)
    said = []
    for path in sorted(METHODS.glob("*/method.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:OFFERED]:
        if not (row := ovevolve._json(path)):
            continue
        shutil.copytree(path.parent, folder / "methods" / path.parent.name)
        said.append(f"  methods/{path.parent.name}: {row['what']}. Off by {ovevolve._said(max(row['error'], row['control']), row['unit'])} at most, {row['seconds']:g} s. Reference: {row['source']}\n")
    return "" if not said else ("- Solvers that earlier goals evolved on this computer. When one computes the physics you need, take it with\n"
                                "  `ovevolve.load(\"methods/NAME\")` after `uv run ovevolve.py check methods/NAME`; its judge.py shows the input and the range it was tested in:\n" + "".join(said))


def shown(folder):
    """Every solver this goal evolves, trial by trial and in words, for the workflow."""
    out = []
    for path in sorted((folder / "evolve").glob("*/judge.py")):
        if not (rows := ovevolve.history(path.parent)):
            continue
        last, best = rows[-1], ovevolve.best(rows)
        said, first = lambda value: ovevolve._said(value, last["unit"]), next((r["error"] for r in rows if r["error"] is not None), None)
        now = best["error"] if best else None
        out.append({"name": path.parent.name, "what": last["what"], "source": last["source"], "target": said(last["target"]), "passed": last["passed"], "best": best["round"] if best else None,
                    "error": said(now) if now == first else f"{said(first).split()[0]} → {said(now)}", "control": said(best["control"] if best else None),
                    "rounds": [{"n": r["round"], "why": str(r["why"])[:300], "error": said(r["error"]), "control": said(r["control"]), "passed": r["passed"], "better": r["better"],
                                "note": (r["crash"].splitlines() or r["broken"] or [""])[-1][:200]} for r in rows]})
    return out
