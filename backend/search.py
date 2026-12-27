"""Trying many sizes of one design at once: which ones to try, how good each one is, and which one wins."""

import json
import random
import re
from math import floor, isfinite, log10


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def read(wish, params):
    """search.json as the design turn wrote it, or None when there is nothing in it to search."""
    vary = {}
    for name, span in (wish.get("vary") if isinstance(wish.get("vary"), dict) else {}).items():
        if _number(params.get(name)) and isinstance(span, list) and len(span) in (2, 3) and all(map(_number, span)) and span[0] < span[1] and (len(span) == 2 or span[2] > 0):
            vary[str(name)] = span
    if not vary:
        return None
    aim = wish.get("aim") if isinstance(wish.get("aim"), dict) else {}
    aim = {"name": str(aim["name"])[:120], "want": aim["want"]} if aim.get("name") and aim.get("want") in ("least", "most") else None
    count = wish.get("designs")
    return {"vary": vary, "aim": aim, "designs": min(max(count, 4), 24) if isinstance(count, int) else 8}


def _round(value, span):
    low, high, *step = span
    if step:
        value = low + round((value - low) / step[0]) * step[0]
    elif value:
        value = round(value, 2 - floor(log10(max(abs(value), abs(high - low)))))
    value = min(max(value, low), high)
    value = round(value, 9)
    return int(value) if value == int(value) else value


def spread(vary, count, around=None, taken=()):
    """`count` designs spread evenly over every range at once (a Latin hypercube). With `around`, over a quarter of each range near that design."""
    chance, spans = random.Random(count), {}
    for name, span in vary.items():
        low, high = span[:2]
        if around:
            half = (high - low) / 8
            low, high = max(low, around[name] - half), min(high, around[name] + half)
        slots = list(range(count))
        chance.shuffle(slots)
        spans[name] = [_round(low + (slot + chance.random()) / count * (high - low), span) for slot in slots]
    seen, out = [dict(t) for t in taken], []
    for values in zip(*spans.values(), strict=True):
        design = dict(zip(spans, values, strict=True))
        if design not in seen:
            seen.append(design)
            out.append(design)
    return out


def room(row):
    """How far a result is inside its limit, as a part of that limit. Negative outside it, None when the limit is only words."""
    found = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", str(row.get("limit")), re.I)]
    kind, value = re.match(r"\s*(<=|>=|<|>|≤|≥|between)", str(row.get("limit")), re.I), row.get("measured")
    if not kind or not found or not _number(value):
        return None
    size = lambda x: abs(x) or 1.0
    if kind[1].lower() == "between":
        return min((value - found[0]) / size(found[0]), (found[1] - value) / size(found[1])) if len(found) > 1 else None
    return ((found[0] - value) if kind[1] in ("<=", "<", "≤") else (value - found[0])) / size(found[0])


def judge(rows, params, aim):
    """What a design is worth: how much it misses its limits, how much room it has left, and the number to improve. Rows about the
    simulation itself, such as its mesh, say nothing about the design: a search uses coarse settings."""
    product = [r for r in rows if r.get("fix") not in ("simulate", "verify")]
    failed = [r for r in product if r.get("pass") not in (True, None)]
    left = [x for r in product if (x := room(r)) is not None]
    value = None
    if aim:
        same = lambda name: str(name).strip().lower() == aim["name"].strip().lower()
        value = next((r["measured"] for r in rows if same(r.get("name")) and _number(r.get("measured"))), next((v for k, v in params.items() if same(k) and _number(v)), None))
    return {"pass": not failed, "miss": sum(1 if (x := room(r)) is None else max(-x, 0.001) for r in failed), "room": min(left, default=0), "aim": value}


def best(designs, aim):
    """The one to build: it holds every limit and is best at what the goal wants more or less of. When none holds them all, the nearest.
    A design on the very edge of a limit fails on the next mesh, so one that stays 1 % away from all of them goes first."""
    def rank(d):
        if not d["pass"]:
            return (1, d["miss"])
        if aim and d["aim"] is not None:
            return (0 if d["room"] >= 0.01 else 0.25, d["aim"] if aim["want"] == "least" else -d["aim"])
        return (0.5, 0) if aim else (0, -d["room"])
    done = [d for d in designs if d.get("status") in ("passed", "failed")]
    return min(done, key=rank, default=None)


def table(designs):
    """sweep.json: every design in one flat row, for the plots and for whoever works on this next."""
    return [{"design": d["id"], **d["params"], **d.get("results", {}), "pass": d["pass"]} for d in designs if d.get("status") in ("passed", "failed")]


def text(done):
    """The search in one line, as the agents read it."""
    name = lambda p: ", ".join(f"{k} {json.dumps(v)}" for k, v in p.items())
    tried = [d for d in done["designs"] if d.get("status") in ("passed", "failed")]
    won = next((d for d in tried if d["id"] == done.get("best")), None)
    ranges = ", ".join(f"{k} {v[0]} to {v[1]}" for k, v in done["vary"].items())
    return f"the service tried {len(tried)} designs over {ranges}; {sum(d['pass'] for d in tried)} held every limit" + (f"; built {name(won['params'])}" if won else "")
