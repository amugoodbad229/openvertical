"""PreToolUse hook: an agent may stop only its own processes, by PID, never every process with some name."""

import json
import re
import sys

# A guard against accidents, not a security boundary.
BY_NAME = re.compile(
    r"taskkill\b[^|&;\n]*?\s/{1,2}(im|fi)\b"
    r"|\b(pkill|killall)\b"
    r"|\b(stop-process|spps|kill)\b[^|;&\n]*?\s-(name|processname)\b"
    r"|\b(get-process|gps)\b[^;\n]*\|\s*(stop-process|spps|kill)\b"
    r"|\bwmic\b[^\n]*\b(delete|terminate)\b"
    r"|\bwin32_process\b[^\n]*\b(terminate|stop-process)\b",
    re.IGNORECASE,
)

if __name__ == "__main__":
    command = str((json.load(sys.stdin).get("tool_input") or {}).get("command", ""))
    if BY_NAME.search(command):
        print("Blocked: that stops processes by name, including ones that are not yours. "
              "Stop only a process you started, using its PID.", file=sys.stderr)
        sys.exit(2)
