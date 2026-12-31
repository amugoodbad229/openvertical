"""The 3D printers the engineer has connected in the app: how they are doing, and a finished program put on one of them.

    uv run ovprinter.py status                                       every connected printer: idle or printing, percent, temperatures, problems
    uv run ovprinter.py send print.gcode "Prusa MK4S 0.4 nozzle"      puts the program on that printer. It does not start

Only a person starts a print, in the app: somebody has to look whether the plate is empty. A program fits only the printer it was sliced for.

Runs mcp-3d-printer-server (GPL-2.0, https://github.com/DMontgomery40/mcp-3D-printer-server) as a program of its own, from the app's toolbox.
"""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from threading import Timer

OWN = Path.home() / ".openvertical"
KNOWN = OWN / "printers.json"  # with the access keys, so it stays on this computer and is never printed
MODELS = {"P1S": "p1s", "P1P": "p1p", "X1 Carbon": "x1c", "X1E": "x1e", "A1": "a1", "A1 mini": "a1mini", "H2D": "h2d"}  # the Bambu printers it can start


class Refused(ValueError):
    """The reason, in words for the person."""


def home():
    for place in (os.environ.get("OPENVERTICAL_TOOL"), os.environ.get("PRINTER_LINK"), OWN / "toolbox" / "printerlink"):
        if place and (Path(place) / "package" / "dist" / "index.js").is_file():
            return Path(place)
    raise Refused("The printer connection is still being set up.")


def printers():
    """What the engineer connected, by the name of the printer."""
    try:
        return json.loads(KNOWN.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def call(printer, tool, seconds=30, **words):
    """One question to a printer. Its key goes along in the environment, where no list of programs shows it."""
    root = home()
    keep = {k: v for k, v in os.environ.items() if k.upper() in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "LANG")}
    env = keep | {"MCP_TRANSPORT": "stdio", "PRINTER_TYPE": printer["kind"], "PRINTER_HOST": printer["host"], "PRINTER_PORT": str(printer.get("port") or "80")}
    env |= {"BAMBU_TOKEN": printer.get("key", ""), "BAMBU_SERIAL": printer.get("serial", ""), "BAMBU_MODEL": printer.get("model", "")} if printer["kind"] == "bambu" else {"API_KEY": printer.get("key", "")}
    ask = [{"id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "openvertical", "version": "1"}}},
           {"method": "notifications/initialized"}, {"id": 1, "method": "tools/call", "params": {"name": tool, "arguments": words}}]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        # Its log is thrown away unread: after an error the key stands in it.
        program = subprocess.Popen([root / ("node.exe" if os.name == "nt" else "node"), root / "package" / "dist" / "index.js"], cwd=folder, env=env | {"TEMP_DIR": folder}, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        clock = Timer(seconds, program.kill)
        clock.start()
        try:
            for one in ask:
                program.stdin.write(json.dumps({"jsonrpc": "2.0", **one}) + "\n")
            program.stdin.flush()
            told = next((m for line in program.stdout if line.startswith("{") and (m := json.loads(line)).get("id") == 1), None)
        except (OSError, ValueError):
            told = None
        finally:
            clock.cancel()
            program.kill()
            program.stdin.close()
            program.stdout.close()
            program.wait()
    if told is None:
        raise Refused("The printer did not answer in time.")
    said = told.get("result") or {"isError": True, "content": [{"text": told.get("error", {}).get("message", "")}]}
    text = said.get("content", [{}])[0].get("text", "")
    if said.get("isError"):
        raise Refused(_plain((said.get("structuredContent") or {}).get("message") or text, printer))
    if "structuredContent" in said:
        return said["structuredContent"]
    try:
        return json.loads(text)
    except ValueError:
        return {"text": text}


def _plain(why, printer):
    if re.search(r"status code 40[13]|unauthori|not authori|bad user name or password", why, re.I):
        return "The printer does not accept this key."
    if re.search(r"ECONN|ETIMEDOUT|ENOTFOUND|EHOST|ENETUNREACH|EAI_AGAIN|timeout|timed out", why, re.I):
        return "No printer answers at this address. Is it on, and in the same network?"
    if "status code 409" in why:
        return "The printer cannot do that now. Is it on and connected, and is something printing?"
    if "status code 404" in why:
        return "Something else answers at this address, not this kind of printer."
    why = re.sub(r"^(Error|Print safety): ", "", why.split("\nSuggestion:")[0]).strip()
    return (why.replace(printer["key"], "…") if printer.get("key") else why)[:300] or "The printer refused without a reason."


def state(printer):
    """{state, percent, left_s, file, nozzle, bed, problems}. state: idle, printing, paused, finished, cancelled, failed, offline and what else it reports."""
    told = call(printer, "counterpart_print_progress")
    job, temps = told.get("job") or {}, told.get("temps") or {}
    return {"state": told.get("state", "unknown"), "percent": job.get("progress"), "left_s": job.get("remainingSec"), "file": job.get("name"),
            "nozzle": (temps.get("nozzle") or {}).get("actual"), "bed": (temps.get("bed") or {}).get("actual"), "problems": [p["message"] for p in told.get("problems", ()) if p.get("message")]}


def _self_test():
    """Asks a printer that is not there, and one that is only a few lines of Python."""
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread

    class Octo(BaseHTTPRequestHandler):
        def do_GET(self):
            good = self.headers.get("X-Api-Key") == "right"
            body = json.dumps({"job": {"file": {"name": "a.gcode", "path": "a.gcode", "origin": "local"}}, "progress": {"completion": 40.0, "printTime": 60, "printTimeLeft": 90}, "state": "Printing",
                               "temperature": {"tool0": {"actual": 210.0, "target": 210.0}, "bed": {"actual": 60.0, "target": 60.0}}}).encode()
            self.send_response(200 if good else 403)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass
    with HTTPServer(("127.0.0.1", 0), Octo) as there:
        Thread(target=there.serve_forever, daemon=True).start()
        one = {"kind": "octoprint", "host": "127.0.0.1", "port": there.server_port, "key": "right"}
        told = state(one)
        assert (told["state"], told["percent"], told["left_s"], told["nozzle"]) == ("printing", 40, 90, 210), told
        assert state(one | {"port": 9})["state"] == "offline"
        try:
            told = state(one | {"key": "wrong"})
            raise AssertionError(told)
        except Refused as problem:
            assert "does not accept this key" in str(problem), problem
        there.shutdown()
    print("printer connection ok")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        if sys.argv[1:] == ["status"]:
            print(json.dumps({name: state(p) for name, p in printers().items()} or "No printer is connected. The engineer connects one in the app, under Print.", indent=1, ensure_ascii=False))
        elif len(sys.argv) == 4 and sys.argv[1] == "send":
            if sys.argv[3] not in printers():
                raise Refused(f"{sys.argv[3]} is not connected. Connected: {', '.join(printers()) or 'none'}.")
            call(printers()[sys.argv[3]], "upload_gcode", 300, gcode_path=str(Path(sys.argv[2]).resolve()), filename=Path(sys.argv[2]).name, print=False)
            print("It is on the printer. The engineer starts it.")
        elif len(sys.argv) == 1:
            _self_test()
        else:
            sys.exit(__doc__)
    except Refused as problem:
        sys.exit(str(problem))
