import json
import sqlite3
import tempfile
import unittest
from compression import zstd
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from backend import usage


def _varint(n):
    out = b""
    while n > 127:
        out, n = out + bytes([n & 127 | 128]), n >> 7
    return out + bytes([n])


def _message(**fields):
    """A protobuf message; `f4=...` is field 4."""
    out = b""
    for name, value in fields.items():
        tag = int(name[1:]) << 3
        out += _varint(tag) + _varint(value) if isinstance(value, int) else _varint(tag | 2) + _varint(len(value)) + value
    return out


class UsageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        prices = {"model-a": {"input_cost_per_token": 1e-6, "output_cost_per_token": 5e-6, "cache_read_input_token_cost": 1e-7,
                              "cache_creation_input_token_cost": 2e-6, "cache_creation_input_token_cost_above_1hr": 4e-6}}
        for p in (patch.object(Path, "home", lambda: self.home), patch.object(usage, "CACHE", self.home / "cache"), patch.object(usage, "_prices", lambda: prices),
                  patch.object(usage.agents, "HOMES", self.home / "homes"), patch.dict(usage._STATE, {"scanned": float("inf")}), patch.dict("os.environ")):
            p.start()
            self.addCleanup(p.stop)
        for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "PI_CODING_AGENT_DIR"):
            usage.os.environ.pop(name, None)
        self.at = datetime.now().astimezone() - timedelta(minutes=5)

    def write(self, name, *lines, after=0):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as log:
            for i, line in enumerate(lines):
                log.write(json.dumps({"timestamp": (self.at + timedelta(seconds=after + i)).isoformat()} | line) + "\n")
        return path

    def agent(self, name):
        usage.scan()
        return next(a for a in usage.summary(7)["agents"] if a["id"] == name)

    def claude(self, message, output, **more):
        return {"type": "assistant", "requestId": "r", "sessionId": "s", "message": {"id": message, "model": "model-a", "usage": {"input_tokens": 1000, "output_tokens": output} | more}}

    def test_a_message_repeated_for_its_blocks_counts_once_with_its_final_size(self):
        log = self.write(".claude/projects/p/a.jsonl", self.claude("m", 1), self.claude("m", 100), {"type": "user", "message": {"usage": 5}})
        self.assertEqual(self.agent("claude")["tokens"], 1100)
        # A line that is still being written is read when it is whole, and a copy in another file is the same message.
        with log.open("a", encoding="utf-8", newline="\n") as f:
            f.write('{"type": "assistant", "usage"')
        self.write(".claude/projects/p/b.jsonl", self.claude("m", 100), self.claude("n", 10))
        self.assertEqual(self.agent("claude")["tokens"], 2110)
        log.write_text("", encoding="utf-8")
        self.write(".claude/projects/p/a.jsonl", self.claude("o", 0))
        self.assertEqual(self.agent("claude")["tokens"], 3110)

    def test_cost_by_type(self):
        self.write(".claude/projects/p/a.jsonl", self.claude("m", 1000, cache_read_input_tokens=10_000, cache_creation_input_tokens=1000, cache_creation={"ephemeral_1h_input_tokens": 500}))
        usage.scan()
        told = usage.summary(7)
        for name, dollars in {"fresh": 1e-3, "cached": 1e-3, "written": 3e-3, "output": 5e-3}.items():
            self.assertAlmostEqual(told["types"][name], dollars)
        self.assertAlmostEqual(told["cost"], 0.01)
        self.assertAlmostEqual(told["saved"], 0.009)
        self.assertAlmostEqual(sum(told["agents"][0]["cost_line"]), 0.01)
        self.assertEqual(len(told["times"]), 7)

    def codex(self, total, size=100):
        return {"type": "event_msg", "payload": {"type": "token_count", "info": {"last_token_usage": {"input_tokens": size, "cached_input_tokens": 40, "output_tokens": 10}, "total_token_usage": {"input_tokens": total}}}}

    def test_codex_repeats_and_forks_count_once(self):
        turn = {"type": "turn_context", "payload": {"model": "model-a"}}
        self.write(".codex/sessions/a.jsonl", {"type": "session_meta", "payload": {"id": "a"}}, turn, self.codex(100), self.codex(100), self.codex(200))
        self.assertEqual(self.agent("codex")["tokens"], 220)
        # A fork begins with its parent's history, written at one moment, and then works on its own.
        now = {"timestamp": (self.at + timedelta(seconds=50)).isoformat()}
        self.write(".codex/sessions/b.jsonl", {"type": "session_meta", "payload": {"id": "b", "forked_from_id": "a"}} | now, turn | now, self.codex(100) | now, self.codex(200) | now, self.codex(300, 50), after=60)
        self.assertEqual(self.agent("codex")["tokens"], 280)
        # Newer versions keep a record for every request; the running count beside it says the same again.
        exact = {"type": "token_usage_record", "payload": {"response_id": "x", "usage": {"input_tokens": 7, "output_tokens": 3}}}
        self.write(".codex/sessions/c.jsonl", {"type": "session_meta", "payload": {"id": "c"}}, turn, exact, self.codex(7))
        self.assertEqual(self.agent("codex")["tokens"], 290)

    def test_the_other_agents(self):
        self.write(".pi/agent/sessions/a.jsonl", {"type": "session", "id": "s"}, {"type": "message", "id": "1", "message": {"role": "assistant", "model": "x", "usage": {"input": 5, "cacheRead": 5, "output": 5, "cost": {"total": 0.5}}}})
        self.assertEqual((self.agent("pi")["tokens"], self.agent("pi")["cost"]), (15, 0.5))
        session = self.home / ".dsh/sessions/s/session.zstd"
        session.parent.mkdir(parents=True)
        session.write_bytes(zstd.compress(json.dumps({"type": "assistant/message", "time": self.at.timestamp() * 1000, "data": {"usage": {"inputTokens": 3, "outputTokens": 4}, "message": {"source": {"model": "model-a"}}}}).encode()))
        self.assertEqual(self.agent("dsh")["tokens"], 7)
        now = int(self.at.timestamp())
        base = self.home / ".local/share/opencode/opencode.db"
        base.parent.mkdir(parents=True)
        with sqlite3.connect(base) as db:
            db.execute("CREATE TABLE message (id, session_id, time_created, time_updated, data)")
            db.execute("INSERT INTO message VALUES ('1', 's', ?, ?, ?)", (now * 1000, now * 1000, json.dumps({"role": "assistant", "modelID": "model-a", "cost": 0, "tokens": {"input": 1, "output": 2, "reasoning": 3, "cache": {"read": 4}}})))
        db.close()
        self.assertEqual(self.agent("opencode")["tokens"], 10)
        base = self.home / ".gemini/antigravity-cli/conversations/c.db"
        base.parent.mkdir(parents=True)
        used = _message(f2=1000, f3=20, f5=300, f11=b"id")
        row = _message(f1=_message(f4=used, f9=_message(f4=_message(f1=now)), f17=_message(f2=used), f19=b"model-a"))
        with sqlite3.connect(base) as db:
            db.execute("CREATE TABLE gen_metadata (idx, data)")
            db.execute("INSERT INTO gen_metadata VALUES (0, ?)", (row,))
        db.close()
        self.assertEqual(self.agent("agy")["tokens"], 1320)

    def test_prices(self):
        row = {"input_cost_per_token": 1, "output_cost_per_token": 2, "cache_read_input_token_cost": 0.1, "input_cost_per_token_above_200k_tokens": 2, "output_cost_per_token_above_200k_tokens": 3, "input_cost_per_token_priority": 4, "output_cost_per_token_priority": 8}
        self.assertEqual(usage._rates(row, 10, ""), [1, 0.1, 1, 1, 2])
        self.assertEqual(usage._rates(row, 200_001, ""), [2, 0.2, 2, 2, 3])
        self.assertEqual(usage._rates(row, 10, "fast"), [4, 0.4, 4, 4, 8])
        self.assertEqual(usage._rates({"input_cost_per_token": 1, "output_cost_per_token": 2, "provider_specific_entry": {"fast": 2}}, 10, "fast")[::4], [2, 4])
        self.assertEqual([usage._plain(m) for m in ("claude-opus-5-6[1m]", "anthropic/claude-opus-5-6", "gemini-4-neon-high", "gpt-6-sol")], ["claude-opus-5-6", "claude-opus-5-6", "gemini-4-neon", "gpt-6-sol"])


if __name__ == "__main__":
    unittest.main()
