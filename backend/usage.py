"""What the agents used: their plans' limits, and tokens and cost counted from the logs they keep on this computer.

The counting rules follow T3 Code (MIT, see THIRD_PARTY_NOTICES.md). Only counts are kept, never what was written.
"""

import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from collections import defaultdict
from compression import zstd
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock, Thread, Timer
from urllib.request import Request, urlopen

from backend import agents

CACHE = agents.OWN / "cache"
PRICE_LIST = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
# Newer than the list above, from platform.claude.com/docs/en/about-claude/pricing on 25 December 2026. The list wins once it has them.
_M = 1e-6
NEW_PRICES = {name: {"input_cost_per_token": i * _M, "output_cost_per_token": o * _M, "cache_read_input_token_cost": r * _M,
                     "cache_creation_input_token_cost": i * 1.25 * _M, "cache_creation_input_token_cost_above_1hr": i * 2 * _M,
                     "provider_specific_entry": {"fast": 2}}
              for name, i, o, r in [("claude-fable-5-2", 8, 40, 0.2), ("claude-opus-5-6", 4, 20, 0.2), ("claude-sonnet-5-6", 2, 10, 0.1), ("claude-haiku-5-5", 0.1, 0.5, 0.01)]}
NEW_PRICES["claude-haiku-5-5"] |= {k + "_above_100k_tokens": v * 5 for k, v in NEW_PRICES["claude-haiku-5-5"].items() if isinstance(v, float)}
_FIRST_PARTY = ("openai", "anthropic", "gemini", "deepseek", "zai", "moonshot", "minimax", "mistral", "xai", "meta")

COUNTS = ("fresh", "cached", "written", "written_1h", "output", "thinking")  # written includes written_1h, output includes thinking
_COLUMNS = ("agent", "at", "model", "session", *COUNTS, "cost", "speed")
_SCAN, _STATE = Lock(), {"scanned": 0.0, "first": True}
_ASK, _LIMITS = Lock(), {}


# ---------------------------------------------------------------- Reading the logs

def _n(value):
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else 0


def _at(text):
    try:
        return datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError):
        return None


def _claude(line, _state):
    """Claude Code repeats a message for each of its blocks, so the key is the message's and the largest counts stay."""
    message = line.get("message") or {}
    usage, at = message.get("usage"), _at(line.get("timestamp"))
    if line.get("type") != "assistant" or not usage or not at:
        return
    key = f"claude:{message.get('id')}:{line.get('requestId')}"
    # An advisor is another model asked on the way. It is listed only inside the message.
    asked = [(f"{key}:{i}", part, part.get("model")) for i, part in enumerate(usage.get("iterations") or []) if part.get("type") == "advisor_message"]
    for key, one, model in [(key, usage, message.get("model")), *asked]:
        if model and model != "<synthetic>":
            yield key, (at, model, line.get("sessionId") or "", _n(one.get("input_tokens")), _n(one.get("cache_read_input_tokens")), _n(one.get("cache_creation_input_tokens")),
                        _n((one.get("cache_creation") or {}).get("ephemeral_1h_input_tokens")), _n(one.get("output_tokens")),
                        _n((one.get("output_tokens_details") or {}).get("thinking_tokens")), None, "fast" if usage.get("speed") == "fast" else "")


def _codex(line, state):
    """The model and the speed are said once and hold until they change. A fork starts with a copy of what its parent already paid for."""
    body, kind, at = line.get("payload") or {}, line.get("type"), _at(line.get("timestamp"))
    if kind == "session_meta":
        if "session" not in state:
            source = body.get("source") if isinstance(body.get("source"), dict) else {}
            spawned = source.get("subagent") if isinstance(source.get("subagent"), dict) else {}
            state["session"] = body.get("id") or body.get("session_id") or ""
            if body.get("forked_from_id") or (spawned.get("thread_spawn") or {}).get("parent_thread_id"):
                state["copied"] = at
        return
    if kind == "turn_context":
        state["model"], state["exact"] = body.get("model") or state.get("model"), False
        return
    if body.get("type") == "thread_settings_applied":
        tier = (body.get("thread_settings") or {}).get("service_tier")
        state["speed"] = {"priority": "fast", "fast": "fast", "ultrafast": "ultrafast"}.get(tier, "")
        return
    exact = kind == "token_usage_record"
    if not (exact or body.get("type") == "token_count") or not at or not state.get("model"):
        return
    info = body.get("info") or {}
    usage, total = (body.get("usage"), None) if exact else (info.get("last_token_usage"), info.get("total_token_usage"))
    if not usage:
        return
    if state.get("copied"):  # the copy is written in one burst; the fork's own work comes seconds later
        if at - state["copied"] < 1:
            state["copied"], state["total"] = at, total or state.get("total")
            return
        state["copied"] = None
    if exact:
        if not body.get("response_id"):
            return
        state["exact"], key = True, body["response_id"]
    else:
        seen, state["total"] = state.get("total"), total
        if state.get("exact") or total and total == seen:
            return  # counted already
        key = f"{at}:{usage.get('input_tokens')}:{usage.get('output_tokens')}"
    cached, written = _n(usage.get("cached_input_tokens")), _n(usage.get("cache_write_input_tokens"))
    yield f"codex:{state.get('session')}:{key}", (at, state["model"], state.get("session") or "", max(0, _n(usage.get("input_tokens")) - cached - written), cached, written, 0,
                                                  _n(usage.get("output_tokens")), _n(usage.get("reasoning_output_tokens")), None, state.get("speed", ""))


def _pi(line, state):
    if line.get("type") == "session":
        state["session"] = line.get("id")
    source = line["message"] if line.get("type") == "message" else line
    usage, at = source.get("usage"), _at(line.get("timestamp"))
    if not isinstance(usage, dict) or not at:
        return
    cost = (usage.get("cost") or {}).get("total")
    yield f"pi:{line.get('id')}:{line['timestamp']}", (at, source.get("responseModel") or source.get("model") or "", state.get("session") or "", _n(usage.get("input")), _n(usage.get("cacheRead")), _n(usage.get("cacheWrite")), 0,
                                                       _n(usage.get("output")), _n(usage.get("reasoning")), cost if _n(cost and cost * 1e9) else None, "")


def _dsh(path, _since):
    for number, text in enumerate(zstd.decompress(path.read_bytes()).splitlines()):
        if b'"usage"' not in text:
            continue
        line = json.loads(text)
        data = line.get("data") or {}
        usage, at = data.get("usage"), _n(line.get("time")) / 1000
        if line.get("type") == "assistant/message" and usage and at:
            source = (data.get("message") or {}).get("source") or {}
            yield f"dsh:{path.parent.name}:{number}", (at, source.get("model") or "", path.parent.name, _n(usage.get("inputTokens")), _n(usage.get("cacheReadTokens")), _n(usage.get("cacheWriteTokens")), 0,
                                                       _n(usage.get("outputTokens")), _n(usage.get("reasoningTokens")), None, "")


def _reading(path):
    base = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=5)
    return base, {name for name, in base.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _opencode(path, since):
    base, tables = _reading(path)
    try:
        # Newer versions write the same messages, with the same ids, to a second table.
        for table, own in ("message", "json_extract(data, '$.role') = 'assistant'"), ("session_message", "type = 'assistant'"):
            if table not in tables:
                continue
            for key, session, at, model, tokens, cost in base.execute(
                    f"SELECT id, session_id, time_created, coalesce(data ->> '$.modelID', data ->> '$.model.id', data ->> '$.model.modelID'), data -> '$.tokens', data ->> '$.cost' "
                    f"FROM {table} WHERE time_updated >= ? AND {own}", (since * 1000,)):
                usage = json.loads(tokens or "{}") or {}
                cache, thinking = usage.get("cache") or {}, _n(usage.get("reasoning"))
                yield f"opencode:{key}", (at / 1000, model or "", session, _n(usage.get("input")), _n(cache.get("read")), _n(cache.get("write")), 0,
                                          _n(usage.get("output")) + thinking, thinking, cost if cost or (model or "").endswith("-free") else None, "")
    finally:
        base.close()


def _fields(data):
    """The fields of one protobuf message, by number."""
    found, i = defaultdict(list), 0

    def number():
        nonlocal i
        value = shift = 0
        while True:
            byte = data[i]
            i += 1
            value |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                return value
    while i < len(data):
        tag = number()
        if tag & 7 == 0:
            found[tag >> 3].append(number())
            continue
        size = {1: lambda: 8, 2: number, 5: lambda: 4}[tag & 7]()
        found[tag >> 3].append(data[i:i + size])
        i += size
    return found


def _agy(path, _since):
    base, tables = _reading(path)
    try:
        rows = [row for row, in base.execute("SELECT data FROM gen_metadata ORDER BY idx") if row] if "gen_metadata" in tables else []
    finally:
        base.close()

    def inside(message, *numbers):
        for n in numbers:
            message = _fields(message[n][0]) if message.get(n) else {}
        return message
    for number, row in enumerate(rows):
        one = inside(_fields(row), 1)
        at = (inside(one, 9, 4).get(1) or [0])[0] or path.stat().st_mtime
        model = (one.get(19) or [b""])[0].decode("utf-8", "replace")
        # A request that was tried again was paid for each time.
        for i, usage in enumerate([inside(one, 4), *(inside(_fields(again), 2) for again in one.get(17, []))]):
            count = lambda n: (usage.get(n) or [0])[0]
            key = next((usage[n][0].decode("utf-8", "replace") for n in (11, 12, 7) if usage.get(n)), f"{path.stem}:{number}:{i}")
            yield f"agy:{key}", (at, model, path.stem, count(2), count(5), count(4), 0, max(count(3), count(9) + count(10)), count(9), None, "")


def _sources():
    """Every log on this computer, as (agent, file, how to read it)."""
    home, env = Path.home(), os.environ.get
    claude, codex = Path(env("CLAUDE_CONFIG_DIR") or home / ".claude"), Path(env("CODEX_HOME") or home / ".codex")
    lines = [("claude", claude / "projects", _claude), ("codex", codex / "sessions", _codex), ("codex", codex / "archived_sessions", _codex),
             ("pi", Path(env("PI_CODING_AGENT_DIR") or home / ".pi/agent") / "sessions", _pi)]
    for agent, folder, read in lines:
        yield from ((agent, path, read) for path in folder.rglob("*.jsonl"))
    yield from (("dsh", path, _dsh) for path in (home / ".dsh/sessions").rglob("*.zstd"))
    yield from (("opencode", path, _opencode) for path in (home / ".local/share/opencode").glob("opencode*.db"))
    for folder in (home / ".gemini/antigravity-cli", home / ".gemini/antigravity-acp", agents.HOMES / "agy/.gemini/antigravity-cli"):
        yield from (("agy", path, _agy) for path in (folder / "conversations").glob("*.db"))


_MARKS = re.compile(rb'"usage"|"token_count"|"token_usage_record"|"turn_context"|"session_meta"|"thread_settings_applied"|"type":\s*"session"')


def _lines(path, start, read, state):
    """What is new in a log that only grows. A line that is still being written waits for the next time."""
    found = []
    with path.open("rb") as log:
        log.seek(start)
        for text in log:
            if not text.endswith(b"\n"):
                break
            start += len(text)
            if _MARKS.search(text):
                try:
                    line = json.loads(text)
                    found += read(line, state) if isinstance(line, dict) else []
                except (ValueError, KeyError, TypeError, AttributeError):
                    pass  # not a line this version knows
    return found, start


def _open():
    CACHE.mkdir(parents=True, exist_ok=True)
    base = sqlite3.connect(CACHE / "usage.db", timeout=30)
    base.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, stamp TEXT, start INTEGER, state TEXT) WITHOUT ROWID")
    base.execute(f"CREATE TABLE IF NOT EXISTS calls (key TEXT PRIMARY KEY, {', '.join(_COLUMNS)}) WITHOUT ROWID")
    base.execute("CREATE INDEX IF NOT EXISTS calls_at ON calls (at)")
    return base


_KEEP = f"INSERT INTO calls VALUES ({', '.join('?' * (len(_COLUMNS) + 1))}) ON CONFLICT (key) DO UPDATE SET " \
    + ", ".join(f"{c} = max({c}, excluded.{c})" for c in COUNTS) + ", cost = coalesce(excluded.cost, cost)"


def scan():
    """Reads what the agents wrote since the last time. Only one at a time."""
    with _SCAN:
        base = _open()
        try:
            known = {path: rest for path, *rest in base.execute("SELECT path, stamp, start, state FROM files")}
            for agent, path, read in _sources():
                try:
                    about = path.stat()
                    log = path.with_name(path.name + "-wal")
                    stamp = f"{about.st_size}:{about.st_mtime_ns}" + (f":{log.stat().st_mtime_ns}" if path.suffix == ".db" and log.exists() else "")
                    seen, start, state = known.get(str(path), ("", 0, "{}"))
                    if seen == stamp:
                        continue
                    began = int(time.time())
                    if path.suffix == ".jsonl":
                        state = json.loads(state)
                        if about.st_size < start:  # written anew
                            start, state = 0, {}
                        found, start = _lines(path, start, read, state)
                    else:
                        found, start, state = list(read(path, start)), began - 60, {}
                except (OSError, sqlite3.Error, zstd.ZstdError, ValueError, KeyError, IndexError, TypeError, AttributeError):
                    continue  # busy, or of a version this one does not know; it is tried again when it changes
                with base:
                    base.executemany(_KEEP, [(key, agent, *row) for key, row in found if sum(row[3:6]) + row[7]])
                    base.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?)", (str(path), stamp, start, json.dumps(state)))
        finally:
            base.close()
        _STATE.update(scanned=time.monotonic(), first=False)


# ---------------------------------------------------------------- Prices

def _prices():
    """The public price list, fetched once a day. The last one is used while there is no connection."""
    path = CACHE / "prices.json"
    if not path.is_file() or time.time() - path.stat().st_mtime > 86_400:
        try:
            with urlopen(Request(PRICE_LIST, headers={"User-Agent": "desktop-app"}), timeout=20) as answer:
                rows = json.load(answer)
            kept = {name: {k: v for k, v in row.items() if k == "provider_specific_entry" or "token" in k and "cost" in k and isinstance(v, (int, float))}
                    for name, row in rows.items() if isinstance(row, dict) and row.get("input_cost_per_token") is not None and row.get("output_cost_per_token") is not None}
            CACHE.mkdir(parents=True, exist_ok=True)
            path.with_suffix(".new").write_text(json.dumps(kept), encoding="utf-8")
            path.with_suffix(".new").replace(path)
        except (OSError, ValueError, AttributeError):
            if path.is_file():
                os.utime(path)
    try:
        return NEW_PRICES | json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return NEW_PRICES


def _plain(model):
    """A model's name as price lists write it: no maker in front, no window size and no level behind."""
    name = re.sub(r"\[.*", "", model.strip().lower()).rsplit("/", 1)[-1]
    return re.sub(r"-(extra-low|low|medium|high|tiered|thinking|free)$", "", name) if re.match(r"gemini|.*-free$|claude.*-thinking$", name) else name


def _listed(prices, model):
    name = _plain(model)
    return next((prices[key] for key in (name, *(f"{maker}/{name}" for maker in _FIRST_PARTY)) if key in prices), None)


def _rates(row, prompt, speed):
    """Dollars per token for one request: (fresh, cached, written, written for an hour, output)."""
    steps = sorted((int(k) for key in row for k in re.findall(r"^input_cost_per_token_above_(\d+)k_tokens$", key)), reverse=True)
    tier = next((f"_above_{k}k_tokens" for k in steps if prompt > k * 1000), "")
    times = (row.get("provider_specific_entry") or {}).get("fast") if speed == "fast" else None
    quick = "" if times or not speed else {"fast": "_priority", "ultrafast": "_ultrafast"}[speed]
    ends = (tier + quick, tier, quick, "")

    def price(name, usual):
        # Where only the plain price is listed, it moves with the price of input.
        for end in ends:
            if name + end in row:
                return row[name + end] * (1 if end or fresh is None or not row["input_cost_per_token"] else fresh / row["input_cost_per_token"])
        return usual
    fresh = None
    fresh = price("input_cost_per_token", 0)
    written = price("cache_creation_input_token_cost", fresh)
    all_ = (fresh, price("cache_read_input_token_cost", fresh), written, price("cache_creation_input_token_cost_above_1hr", written),
            next((row["output_cost_per_token" + end] for end in ends if "output_cost_per_token" + end in row), 0))
    return [p * (times or 1) for p in all_]


def spent(used):
    """The least a turn without a result has cost, from its (model, usage) counts. The last words of each message are not in them."""
    prices, total = _prices(), 0
    for model, u in used:
        fresh, cached, written, output = (_n(u.get(k)) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"))
        hour = _n((u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens"))
        if row := _listed(prices, model):
            f, c, w, h, o = _rates(row, fresh + cached + written, "")
            total += fresh * f + cached * c + (written - hour) * w + hour * h + output * o
    return total


# ---------------------------------------------------------------- The page

def summary(days=30):
    """Tokens and cost of the last `days`, by agent, by model and over time. Cost is what the same work costs at API prices."""
    if time.monotonic() - _STATE["scanned"] > 20 and not _SCAN.locked():
        Thread(target=scan, daemon=True).start()
    now, hourly = datetime.now(), days == 1
    step = timedelta(hours=1) if hourly else timedelta(days=1)
    top = now.replace(minute=0, second=0, microsecond=0) if hourly else now.replace(hour=0, minute=0, second=0, microsecond=0)
    times = [top - step * i for i in range((24 if hourly else days) - 1, -1, -1)]
    shape = "%Y-%m-%dT%H" if hourly else "%Y-%m-%d"
    place = {t.strftime(shape): i for i, t in enumerate(times)}
    prices, known = _prices(), {}
    by_agent, by_model, types, unlisted = {}, {}, dict.fromkeys(("fresh", "cached", "written", "output"), 0.0), set()
    tokens, saved = dict.fromkeys(COUNTS, 0), 0.0
    base = _open()
    try:
        rows = base.execute(f"SELECT {', '.join(_COLUMNS)} FROM calls WHERE at >= ?", (times[0].timestamp(),)).fetchall()
    finally:
        base.close()
    for agent, at, model, session, fresh, cached, written, hour, output, thinking, cost, speed in rows:
        i = place.get(datetime.fromtimestamp(at).strftime(shape))
        if i is None:
            continue  # its clock was ahead of ours
        count = fresh + cached + written + output
        if model not in known:
            known[model] = _listed(prices, model)
        price = 0.0 if cost is None else float(cost)
        if row := known[model]:
            f, c, w, h, o = _rates(row, fresh + cached + written, speed)
            parts = {"fresh": fresh * f, "cached": cached * c, "written": (written - hour) * w + hour * h, "output": output * o}
            whole = sum(parts.values())
            price = whole if cost is None else price  # what the agent itself was charged counts more
            for name, part in parts.items():
                types[name] += part * (price / whole if whole else 0)
            saved += cached * (f - c)
        elif cost is None:
            unlisted.add(agents.named(agent, model)["label"])
        for name, value in zip(COUNTS, (fresh, cached, written, hour, output, thinking)):
            tokens[name] += value
        a = by_agent.setdefault(agent, {"id": agent, "label": agents.AGENTS[agent]["label"], "sessions": set(), "tokens": 0, "cost": 0.0,
                                        "token_line": [0] * len(times), "cost_line": [0.0] * len(times)})
        a["sessions"].add(session)
        a["tokens"] += count
        a["cost"] += price
        a["token_line"][i] += count
        a["cost_line"][i] += price
        by = agents.named(agent, model)
        m = by_model.setdefault((agent, by["label"]), {"agent": agent, "by": by, "tokens": 0, "cost": 0.0, "listed": False})
        m["tokens"] += count
        m["cost"] += price
        m["listed"] |= known[model] is not None or cost is not None
    listed = sorted(by_agent.values(), key=lambda a: (-a["cost"], -a["tokens"]))
    for a in listed:
        a["sessions"] = len(a["sessions"])
    return {"reading": _STATE["first"], "days": days, "times": [t.strftime(shape) for t in times], "agents": listed,
            "models": sorted(by_model.values(), key=lambda m: (-m["cost"], -m["tokens"])), "tokens": tokens, "types": types,
            "cost": sum(a["cost"] for a in listed), "saved": saved, "unlisted": sorted(unlisted)}


# ---------------------------------------------------------------- Limits

def _asked(name, arguments, *messages, seconds=30):
    """Talks to an agent's own program in lines of JSON and gives what it answers, one by one."""
    process = subprocess.Popen([shutil.which(name), *arguments], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               text=True, encoding="utf-8", errors="replace", env=agents.run_environment(name))
    late = Timer(seconds, process.kill)
    late.start()
    try:
        process.stdin.write("".join(json.dumps(m) + "\n" for m in messages))
        process.stdin.flush()
        for line in process.stdout:
            if line.startswith("{"):
                yield json.loads(line)
    finally:
        late.cancel()
        process.kill()
        process.wait()


def _window(name, used, resets, minutes):
    return {"name": name, "left": max(0, min(100, round(100 - used))), "resets": resets, "minutes": minutes}


def _iso(seconds):
    return datetime.fromtimestamp(seconds).astimezone().isoformat() if seconds else None


def _span(minutes):
    return "Session" if minutes < 7 * 1440 else "Weekly" if minutes < 28 * 1440 else "Monthly"


def _claude_limits():
    ask = {"type": "control_request", "request_id": "usage", "request": {"subtype": "get_usage"}}
    for line in _asked("claude", ["-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence"], ask):
        if line.get("type") == "control_response":
            limits = (line["response"].get("response") or {}).get("rate_limits") or {}
            rows = [("Session", limits.get("five_hour"), 300), ("Weekly", limits.get("seven_day"), 10_080),
                    *((f"Weekly, {one['display_name']}", one, 10_080) for one in limits.get("model_scoped") or [])]
            return [_window(name, one["utilization"], one.get("resets_at"), minutes) for name, one, minutes in rows if one and one.get("utilization") is not None]
    return []


def _codex_limits():
    hello = {"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "desktop-app", "version": "1"}}}
    for line in _asked("codex", ["app-server"], hello, {"method": "initialized"}, {"id": 2, "method": "account/rateLimits/read"}):
        if line.get("id") == 2:
            limits = (line.get("result") or {}).get("rateLimits") or {}
            free = limits.get("planType") in ("free", "go")
            found = [(one, one.get("windowDurationMins") or usual) for one, usual in ((limits.get("primary"), 43_200 if free else 300), (limits.get("secondary"), 10_080)) if one]
            return [_window(_span(minutes), one["usedPercent"], _iso(one.get("resetsAt")), minutes) for one, minutes in found]
    return []


def _agy_limits():
    done = subprocess.run([shutil.which("agy"), "usage", "--json"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40,
                          stdin=subprocess.DEVNULL, env=agents.run_environment("agy"))
    found = []
    for group in json.loads(done.stdout)["command"]["data"]["groups"]:
        family = re.sub(r" models$", "", group.get("name") or "", flags=re.I)
        for one in group.get("buckets") or []:
            name, minutes = {"5h": ("session", 300), "weekly": ("weekly", 10_080)}.get(one.get("window"), ("limit", 0))
            if one.get("remaining_fraction") is not None and not one.get("disabled"):
                resets = one.get("reset_time")
                found.append(_window(f"{family} {name}".strip(), 100 - one["remaining_fraction"] * 100, resets if (_at(resets) or 0) > 0 else None, minutes))
    return sorted(found, key=lambda w: (w["name"].rsplit(" ", 1)[0], w["minutes"]))


ASK = {"claude": _claude_limits, "codex": _codex_limits, "agy": _agy_limits}


def _limit(name):
    windows, note = [], ""
    try:
        windows = ASK[name]()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        pass
    if not windows:
        windows, note = _LIMITS.get(name, {}).get("windows", []), "Could not be read just now."
    return {"id": name, "label": agents.AGENTS[name]["label"], "windows": windows, "note": note}


def back(name):
    """When the used up plan of this agent is there again (seconds since 1970), if that can be read."""
    return max((_at(w["resets"]) or 0 for w in (_limit(name)["windows"] if name in ASK else []) if w["left"] == 0), default=0) or None


def limits():
    """What is left of each signed-in plan, asked at most once a minute. Agents paid by the token have no such limit."""
    with _ASK:
        if not _LIMITS or time.monotonic() - _LIMITS["at"] > 60:
            names = [a["id"] for a in agents.detect() if a["state"] == "ready" and a["id"] in ASK]
            with ThreadPoolExecutor(len(ASK)) as pool:
                rows = list(pool.map(_limit, names))
            _LIMITS.clear()
            _LIMITS.update({row["id"]: row for row in rows}, at=time.monotonic(), names=names)
        return {"agents": [_LIMITS[name] for name in _LIMITS["names"]]}
