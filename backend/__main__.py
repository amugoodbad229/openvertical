"""Starts OpenVertical in a terminal:  uv run --project backend python -m backend [--port 8000]

In a terminal it draws one screen: the four workers, the toolbox, and every goal at work. Into a file it writes plain log lines."""
import argparse
import logging
import os
import re
import shutil
import socket
import sys
import threading
import time
import unicodedata
from collections import deque
from datetime import datetime, timezone

import uvicorn

from backend import agents, goal_runs, toolbox
from backend.cli_kit import SPINNERS, waves

# The bots' colours from the app, as the nearest of the 256 every terminal knows.
STAGES = {"design": ("Design", 75, "connecting"), "simulate": ("Simulate", 215, "streaming"), "verify": ("Verify", 79, "runningTests"), "audit": ("Audit", 141, "reviewing")}
ENDS = {"verified": ("✔", 114, "Verified"), "partial": ("✔", 180, "Partly verified"), "answered": ("✔", 114, "Answered"), "failed": ("✘", 210, "Fails"), "error": ("✘", 210, "Error"), "stopped": ("■", 245, "Stopped")}
SHADES = {75: (111, 75, 75, 68), 215: (222, 215, 215, 173), 79: (122, 79, 79, 72), 141: (183, 141, 141, 98)}  # lit from above
# Two pixels to a character, one above the other. Eyes are holes, so the bots suit a light terminal too.
BODY = ("...######...", "..########..", ".##########.", "############", "############", "############", ".##########.", "..##....##..")
EYES = {"idle": {3: "3489", 4: "3489"}, "blink": {4: "3489"}, "left": {3: "2378", 4: "2378"}, "right": {3: "459a", 4: "459a"}, "done": {3: "38", 4: "2479"}}
SGR = re.compile(r"\x1b\[[0-9;]*m")


def ink(words, code):
    return f"\x1b[38;5;{code}m{words}\x1b[39m"


def dim(words):
    return ink(words, 245)


def wide(words):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in SGR.sub("", words))


def pad(words, width):
    return words + " " * (width - wide(words))


def fit(words, width):
    """One line of at most `width` cells. A title comes from an agent, so nothing in it may steer the terminal."""
    words = "".join(c if c.isprintable() else " " for c in str(words))
    if wide(words) <= width:
        return words
    while wide(words) > width - 1:
        words = words[:-1]
    return words.rstrip() + "…"


def spinner(name, t):
    _, ms, frames = SPINNERS[name]
    return frames[int(t * 1000 / ms) % len(frames)]


def clock(since):
    try:
        gone = int((datetime.now(timezone.utc) - datetime.fromisoformat(since)).total_seconds())
    except (TypeError, ValueError):
        return ""
    return f"{gone // 3600}:{gone // 60 % 60:02}:{gone % 60:02}" if gone >= 3600 else f"{gone // 60}:{gone % 60:02}"


def bot(color, look, step):
    """One worker, four lines tall. `step` lifts one foot, then the other."""
    dots = [["." if format(x, "x") in EYES[look].get(y, "") else dot for x, dot in enumerate(line)] for y, line in enumerate(BODY)]
    if step is not None:
        for x in ((2, 3), (8, 9))[step]:
            dots[7][x] = "."
    return [ink("".join({"##": "█", "#.": "▀", ".#": "▄", "..": " "}[a + b] for a, b in zip(dots[2 * n], dots[2 * n + 1])), SHADES[color][n]) for n in range(4)]


def team(goals, t, width):
    """The four workers with what each is doing below."""
    at_work = {g["stage"] for g in goals if g["status"] == "running"}
    done = not at_work and any(g["status"] in ("verified", "partial") for g in goals)
    rows = [""] * 5
    for n, (stage, (label, color, busy)) in enumerate(STAGES.items()):
        works = stage in at_work
        look = "blink" if (t + n * 1.3) % 5 < 0.2 else ("left", "right")[int(t / 0.8) % 2] if works else "done" if done else "idle"
        name = ink(f"{spinner(busy, t)} {label}", color) if works else dim(label)
        shape = [*bot(color, look, int(t * 4) % 2 if works else None), " " * max(0, (12 - wide(name)) // 2) + name]
        rows = [row + pad("  " + part, min(19, width // 4)) for row, part in zip(rows, shape)]
    return rows


def goal(g, t, width):
    """One goal on one line: how it goes, what it is, where it stands."""
    if g["status"] in ENDS:
        mark, color, words = ENDS[g["status"]]
    elif g["status"] == "waiting":
        mark, color, words = spinner("waitingForYou", t), 180, "Question" if g.get("asks") else "Approve?"
    elif g["stage"] in STAGES and g["status"] == "running":
        words, color, name = STAGES[g["stage"]]
        mark = spinner(name, t)
    else:
        mark, color, words = spinner("planning", t), 252, "Planning" if g["status"] == "running" else "Queued"
    turn = (g.get("loop") or [{}])[-1]
    if g["status"] == "running":
        parts = turn.get("parts") or []
        busy = sum(p.get("status") == "running" for p in parts)
        words += f" · {busy} of {len(parts)} running" if busy > 1 else f" · round {turn['attempt']}" if turn.get("attempt", 1) > 1 else ""
        words += f" · {clock(turn.get('at'))}" if turn.get("at") else ""
    room = max(10, width - wide(words) - 12)
    return "  " + pad(ink(mark, color), 5) + pad(fit(g.get("title") or g["goal"], room), room) + "  " + ink(words, color)


def tools(rows, width, t):
    """While tools arrive: the water rises. After that: one line."""
    rows = [r for r in rows if r["state"] != "unsupported"]
    failed = [r["title"] for r in rows if r["state"] == "failed"]
    if failed:
        return ["  " + ink("✘", 210) + "    " + fit(f"Could not set up: {', '.join(failed)}. Start again to retry; the app shows why.", width - 8)]
    if all(r["state"] == "ready" for r in rows):
        return [f"  {ink('✔', 114)}    {len(rows)} tools ready {dim(f'{sum(r["disk"] for r in rows) / 1000:.1f} GB')}"]
    total = sum(r["disk"] for r in rows) or 1
    part = sum(r["disk"] * (1 if r["state"] == "ready" else r["done"] / r["total"] if r["state"] == "working" and r["total"] else 0) for r in rows) / total
    now = ", ".join(r["title"] for r in rows if r["state"] == "working") or "the next one"
    return [""] + ["  " + line for line in waves(part, int(t * 30), 0, min(60, width - 4), 6)] + [f"  {spinner('installing', t)} {fit('Setting up ' + now, width - 30)} {dim(f'{part * total / 1000:.1f} of {total / 1000:.1f} GB')}"]


def screen(state, t, width):
    ready = [a["label"] for a in state["agents"] or [] if a["state"] == "ready"]
    if state["agents"] is None:
        found = f"  {pad(spinner('searching', t), 5)}Looking for your agents"
    elif ready:
        found = f"  {ink('✔', 114)}    " + fit(", ".join(ready), width - 8)
    else:
        found = f"  {ink('○', 180)}    " + fit("No signed-in agent yet. Open the page below to connect one.", width - 8)
    lines = ["", *team(state["goals"], t, width), "", f"  \x1b[1mOpenVertical\x1b[22m  {dim('an AI engineer by your side')}", "", found, *tools(state["tools"], width, t), "",
             *([goal(g, t, width) for g in state["goals"]] or [f"  {dim('No goal at work. Type one on the page below.')}"]), "",
             f"  {ink(state['url'], 75)}  {dim('Ctrl+C stops')}", ""]
    return [SGR.sub("", line) for line in lines] if os.environ.get("NO_COLOR") else lines


class Screen(logging.Handler):
    """Redraws the screen in place. Log lines scroll away above it."""

    def __init__(self, url, out):
        super().__init__(logging.WARNING)
        self.out, self.said, self.up, self.last = out, deque(), 0, None
        self.state = {"url": url, "agents": None, "tools": toolbox.rows(), "goals": []}
        self.began, self.over = datetime.now(timezone.utc).isoformat(), threading.Event()
        self.threads = [threading.Thread(target=work, daemon=True) for work in (self.look, self.find, self.draw)]

    def emit(self, record):
        self.said.extend(self.format(record).splitlines())

    def find(self):
        agents.detect()  # `look` reads what it remembers, and so also sees a sign-in made in the app

    def look(self):
        while not self.over.wait(1):
            try:
                rows = [r for r in goal_runs._all() if r["status"] in ("running", "queued", "waiting") or (r.get("stage_at") or r["created_at"]) >= self.began]
                self.state.update(agents=agents._CACHE["rows"] or None, tools=toolbox.rows(), goals=[{**r, "title": (plan := goal_runs._plan(goal_runs.OUTPUT / r["id"]))["title"], "asks": bool(plan["questions"])} for r in rows[:6]])
            except Exception as error:  # the screen must not go dark because one file was half written
                logging.getLogger(__name__).debug("%s", error)

    def show(self):
        size = shutil.get_terminal_size()
        lines = screen(self.state, time.monotonic(), size.columns)
        if len(lines) > size.lines - 1:
            lines = lines[6:][-(size.lines - 1):]  # a low window goes without the bots
        if lines == self.last and not self.said:
            return
        said = [self.said.popleft() for _ in range(len(self.said))]
        self.out.write((f"\x1b[{self.up}A\r" if self.up else "") + "".join(line + "\x1b[K\n" for line in said + lines) + "\x1b[J")
        self.out.flush()
        self.up, self.last = len(lines), lines

    def draw(self):
        while not self.over.wait(0.1):
            self.show()

    def __enter__(self):
        os.system("")  # turns on colours in an older Windows console
        self.out.write("\x1b[?25l\x1b[?7l")  # no cursor, no wrapping
        for thread in self.threads:
            thread.start()
        return self

    def __exit__(self, *_):
        self.over.set()
        self.threads[-1].join(2)
        self.show()
        self.out.write("\x1b[?7h\x1b[?25h  ✔    Stopped. Your goals are saved.\n")
        self.out.flush()


def main():
    parser = argparse.ArgumentParser(prog="python -m backend", description="Starts OpenVertical on this computer.")
    parser.add_argument("--port", type=int, default=8000)
    port = parser.parse_args().port
    url = f"http://127.0.0.1:{port}"
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            sys.exit(f"Port {port} is in use. If OpenVertical already runs, open {url}. Otherwise start it with --port {port + 1}.")
    if not sys.stdout.isatty() or os.environ.get("TERM") == "dumb":
        return uvicorn.run("backend.server:app", host="127.0.0.1", port=port)
    sys.stdout.reconfigure(encoding="utf-8")
    view = Screen(url, sys.stdout)
    logging.getLogger().addHandler(view)
    server = uvicorn.Server(uvicorn.Config("backend.server:app", host="127.0.0.1", port=port, log_config=None, access_log=False, timeout_graceful_shutdown=3))
    with view:
        try:
            server.run()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
