# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Evolve a solver: change it, measure it against a fixed reference, keep it only when it is better. The rules are those of String World's
self-evolution (String_World/harness/self_evolution), for any physics instead of strings alone.

Write evolve/NAME/judge.py first. It never changes after the first trial:

    WHAT = "Temperature in a rod that starts hot and is cooled at both ends"      one line, without names from the goal
    SOURCE = "Exact series, Carslaw and Jaeger 1959, section 3.4"                 where the reference comes from: never the solver itself
    TARGET = 0.01                                                                 largest allowed error, 0.01 = 1 % of the reference
    CASES = [{"name": "steel", "alpha": 1.2e-5, "nodes": 41}, {"name": "copper", "alpha": 1.1e-4, "nodes": 41, "control": True}]
    def exact(case): ...                       the reference answer: a number, an array, or a dict of them
    def check(case, answer): return []         optional: laws the answer breaks, in words, such as "Energy grows by 3 %"
    def error(case, answer, reference): ...    optional: another measure of the error, with UNIT = "mm"

A solver is a file with `solve(case)`, which returns the same shape as exact(). Its own libraries stand in its PEP 723 header.
A case marked "control" must pass too, but its result steers nothing: a solver that only fits the other cases fails there.

    uv run ovevolve.py try NAME solver.py --why "Halve the time step"      one trial, measured in a process of its own
    uv run ovevolve.py show NAME                                           every trial so far
    uv run ovevolve.py check methods/NAME                                  measure a finished one again on this computer

    solver = ovevolve.load("evolve/NAME")      in a simulation: the solver that passed, and only that one
"""

import argparse
import difflib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib

TRIES = 16
HOME = Path("evolve")
_LOAD = """import importlib.util, json, sys, time
import numpy as np
def load(name):
    spec = importlib.util.spec_from_file_location(name, name + ".py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
plain = lambda case: {k: v for k, v in case.items() if k not in ("name", "control")}
parts = lambda a: {str(k): np.asarray(v, dtype=float) for k, v in (a if isinstance(a, dict) else {"": a}).items()}
whole = lambda a: a[""] if set(a) == {""} else a
"""
_SOLVE = _LOAD + """
solver, out = load("solver"), {}
for i, case in enumerate(json.load(open("cases.json", encoding="utf-8"))):
    began = time.perf_counter()
    answer = solver.solve(case)
    out[f"{i}|seconds"] = time.perf_counter() - began
    out |= {f"{i}|={k}": v for k, v in parts(answer).items()}
np.savez("answers.npz", **out)
"""
_JUDGE = _LOAD + """
judge = load("judge")
cases = [dict(c) for c in judge.CASES]
told = {"what": str(judge.WHAT).strip(), "source": str(judge.SOURCE).strip(), "target": float(judge.TARGET), "unit": str(getattr(judge, "UNIT", "")),
        "names": [str(c.get("name") or i + 1) for i, c in enumerate(cases)], "cases": [plain(c) for c in cases], "control": [bool(c.get("control")) for c in cases]}
rms = lambda a: float(np.sqrt(np.mean(np.square(a)))) if np.size(a) else 0.0
if sys.argv[1] == "measure":
    got, rows = np.load("answers.npz"), []
    for i, case in enumerate(told["cases"]):
        reference = parts(judge.exact(dict(case)))
        answer = {k.split("|=", 1)[1]: got[k] for k in got.files if k.startswith(f"{i}|=")}
        size, error, broken = lambda a: {k: list(v.shape) for k, v in a.items()}, None, []
        if size(answer) != size(reference):
            broken = [f"It returns the shape {whole(size(answer))} instead of {whole(size(reference))}"]
        elif not all(np.isfinite(v).all() for v in answer.values()):
            broken = ["It returns numbers that are not finite"]
        else:
            error = float(judge.error(dict(case), whole(answer), whole(reference))) if hasattr(judge, "error") else max(rms(answer[k] - reference[k]) / (rms(reference[k]) or 1.0) for k in reference)
            broken = [str(x)[:300] for x in (judge.check(dict(case), whole(answer)) or [])] if hasattr(judge, "check") else []
            if not np.isfinite(error):
                error, broken = None, ["Its error is not a finite number", *broken]
        rows.append({"name": told["names"][i], "control": told["control"][i], "error": error, "broken": broken, "seconds": round(float(got[f"{i}|seconds"]), 3)})
    told["rows"] = rows
else:
    for case in told["cases"]:
        if not all(np.isfinite(v).all() for v in parts(judge.exact(dict(case))).values()):
            raise ValueError("The reference is not finite")
json.dump(told, open("told.json", "w", encoding="utf-8"), allow_nan=False)
"""


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _run(folder, script, words, header, seconds):
    """A script in its own process, with the libraries that the file it loads names. Returns why it did not end well."""
    block = re.search(r"(?m)^# /// script\s*$\n((?:^#.*$\n)+?)^# ///\s*$", header)
    needs = tomllib.loads("\n".join(line[2:] for line in block[1].splitlines())).get("dependencies", []) if block else []
    (folder / "run.py").write_text(script, encoding="utf-8")
    uv = os.environ.get("UV") or shutil.which("uv") or "uv"
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"} | {"PYTHONIOENCODING": "utf-8"}
    try:
        done = subprocess.run([uv, "run", "--no-project", *(p for n in ["numpy", *needs] for p in ("--with", n)), "python", "run.py", *words], cwd=folder, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=seconds)
    except subprocess.TimeoutExpired:
        return f"Stopped after {seconds:g} seconds"
    return "" if done.returncode == 0 else (done.stderr.strip() or f"Ended with {done.returncode}")[-1500:]


def measure(judge, solver, seconds=120):
    """One solver against one judge, each in a process of its own, away from the files of the goal."""
    judge, solver = Path(judge), Path(solver)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
        place = Path(place)
        apart, own = place / "judge", place / "solver"
        apart.mkdir(), own.mkdir()
        shutil.copy(judge, apart / "judge.py")
        shutil.copy(solver, own / "solver.py")
        header = judge.read_text(encoding="utf-8")
        if why := _run(apart, _JUDGE, ["cases"], header, seconds):
            raise SystemExit(f"judge.py does not work: {why}")
        told = _json(apart / "told.json")
        if not told["what"] or not told["source"] or told["target"] <= 0 or not any(told["control"]) or all(told["control"]):
            raise SystemExit('judge.py needs WHAT, SOURCE, a TARGET above 0, and in CASES at least one case with "control": True and one without')
        (own / "cases.json").write_text(json.dumps(told["cases"]), encoding="utf-8")
        crash = _run(own, _SOLVE, [], solver.read_text(encoding="utf-8"), seconds)
        if not crash:
            shutil.copy(own / "answers.npz", apart / "answers.npz")
            if why := _run(apart, _JUDGE, ["measure"], header, seconds):
                raise SystemExit(f"judge.py does not work: {why}")
            told = _json(apart / "told.json")
    rows = told.pop("rows", [])
    worst = lambda control: max((r["error"] for r in rows if r["control"] == control and r["error"] is not None), default=None)
    broken = [f"{r['name']}: {b}" for r in rows for b in r["broken"]]
    error, control = worst(False), worst(True)
    return {k: told[k] for k in ("what", "source", "target", "unit")} | {"error": error, "control": control, "broken": broken, "crash": crash, "rows": rows, "seconds": round(sum(r["seconds"] for r in rows), 3),
            "passed": bool(rows) and not broken and max(error, control) <= told["target"]}


def _rank(row):
    """The control case does not count here, or the search would fit that one too."""
    return (bool(row["crash"]), len(row["broken"]), row["error"] if row["error"] is not None else float("inf"))


def history(folder):
    return [row for path in sorted(Path(folder).glob("round-*/score.json")) if (row := _json(path))]


def best(rows):
    return min((r for r in rows if not r["crash"]), key=_rank, default=None)


def _said(value, unit):
    return "none" if value is None else f"{value:.4g} {'µm' if unit == 'um' else unit}" if unit else f"{100 * value:.4g} %"


def _line(row):
    end = "passes" if row["passed"] else "crashed: " + row["crash"].splitlines()[-1][:200] if row["crash"] else "; ".join(row["broken"])[:300] or ("fails the control" if row["error"] <= row["target"] else "above the target")
    return f"{row['round']:>3}  error {_said(row['error'], row['unit']):>12}  control {_said(row['control'], row['unit']):>12}  {row['seconds']:>8} s  {end}  | {row['why']}"


def trial(name, solver, why, seconds=120):
    """Measure one changed solver and write down what came out, whatever it was."""
    folder, solver = HOME / name, Path(solver)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,39}", name):
        raise SystemExit("Give it a short name in small letters, digits and hyphens")
    if not (folder / "judge.py").is_file():
        raise SystemExit(f"Write {(folder / 'judge.py').as_posix()} first; the top of ovevolve.py shows how")
    rows, judge, source = history(folder), _sha(folder / "judge.py"), solver.read_text(encoding="utf-8")
    if rows and rows[0]["judge"] != judge:
        raise SystemExit("judge.py changed after the first trial. Put it back, or start under a new name.")
    if (folder / "solver.py").is_file():
        raise SystemExit("The target is met. For a tighter one start under a new name.")
    if len(rows) >= TRIES:
        raise SystemExit(f"{TRIES} trials did not reach the target. Say so in the result, or start again with another idea under a new name.")
    if any(r["solver"] == _sha(solver) for r in rows):
        raise SystemExit("This solver was measured already")
    if re.search(r"judge\.py|answers\.npz|ovevolve", source):
        raise SystemExit("A solver may not know who measures it")
    before = best(rows)
    row = measure(folder / "judge.py", solver, seconds)
    row = {"round": len(rows) + 1, "why": why, "better": before is None or _rank(row) < _rank(before), "judge": judge, "solver": _sha(solver), "at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()), **row}
    here = folder / f"round-{row['round']:02d}"
    here.mkdir()
    old = (folder / f"round-{before['round']:02d}" / "solver.py").read_text(encoding="utf-8") if before else ""
    (here / "solver.py").write_text(source, encoding="utf-8")
    (here / "change.diff").write_text("".join(difflib.unified_diff(old.splitlines(True), source.splitlines(True), f"round {before['round']}" if before else "nothing", f"round {row['round']}")), encoding="utf-8")
    (here / "score.json").write_text(json.dumps(row, indent=1), encoding="utf-8")
    if row["passed"]:
        shutil.copy(here / "solver.py", folder / "solver.py")
    (folder / "NEXT.md").write_text(brief(name), encoding="utf-8")
    return row


def brief(name):
    """What the next trial needs to know, for this agent or another one."""
    folder, rows = HOME / name, history(HOME / name)
    top, last = best(rows), rows[-1]
    text = f"{last['what']}\nReference: {last['source']}\nTarget: {_said(last['target'], last['unit'])}\n\n" + "\n".join(map(_line, rows)) + "\n\n"
    if last["passed"]:
        return text + f"Done: {(folder / 'solver.py').as_posix()} meets the target and the control.\n"
    text += f"Best so far: round {top['round']}, {(folder / f'round-{top['round']:02d}' / 'solver.py').as_posix()}. " if top else "Nothing has run to its end yet. "
    if top and not last["better"]:
        text += "The last change did not help: go back to the best one. "
    if top and not top["broken"] and top["error"] <= top["target"]:
        text += "It fits the cases but not the control, so it is not general yet: look for what differs there. "
    return text + "Find the largest cause of the error, change that one thing, and say in --why what you expect.\n"


def load(folder):
    """The solver that passed, as a module. Refuses one that was changed since."""
    folder = Path(folder)
    proof = next((r for r in history(folder) if r["passed"]), None) or _json(folder / "method.json")
    if not proof or not proof["passed"] or proof["solver"] != _sha(folder / "solver.py") or proof["judge"] != _sha(folder / "judge.py"):
        raise RuntimeError(f"{folder} has no solver that passed as it is now")
    spec = importlib.util.spec_from_file_location("solver_" + re.sub(r"\W", "_", folder.name), folder / "solver.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ask = argparse.ArgumentParser(description="Evolve a solver against a fixed reference")
    todo = ask.add_subparsers(dest="do", required=True)
    one = todo.add_parser("try")
    one.add_argument("name")
    one.add_argument("solver")
    one.add_argument("--why", required=True, help="What this change should do")
    one.add_argument("--seconds", type=float, default=120)
    todo.add_parser("show").add_argument("name")
    again = todo.add_parser("check")
    again.add_argument("folder", type=Path)
    again.add_argument("--solver", type=Path, help="Measure this one instead of its own")
    again.add_argument("--json", action="store_true")
    said = ask.parse_args()
    if said.do == "try":
        done = trial(said.name, said.solver, said.why, said.seconds)
        print(brief(said.name))
        sys.exit(1 if done["crash"] else 0)
    if said.do == "show":
        print(brief(said.name) if history(HOME / said.name) else "No trials yet")
    else:
        done = measure(said.folder / "judge.py", said.solver or said.folder / "solver.py")
        print(json.dumps(done) if said.json else _line(done | {"round": 0, "why": done["what"]}))
        sys.exit(0 if done["passed"] else 1)
