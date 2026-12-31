"""The agent CLIs on this machine: which are installed, which are signed in, and how to run one headless.

Sign-in always happens in the CLI's own login flow. This service never sees a password or token.
"""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import cache
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from threading import Lock
import time
import tomllib

import psutil

from backend import hardware, toolbox

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "backend" / "agent_kit"
OWN = Path.home() / ".openvertical"
# Codex may write only inside its sandbox, and opening the user's whole uv cache to it is slow and too broad.
UV_CACHE = OWN / "uv-cache"
# Codex's Windows sandbox resets permissions on the whole temp folder, which takes minutes on the user's own.
TEMP = OWN / "tmp"
# OpenCode and Antigravity read add-ons from the home folder and have no switch for it. With an empty one a first
# prompt is 7,000 tokens instead of 147,000. Their sign-in is kept elsewhere and still counts.
HOMES = OWN / "home"

AGENTS = {
    "claude": {"label": "Claude Code", "probe": ["auth", "status", "--json"], "login": ["auth", "login"],
               "install": "https://code.claude.com/docs/en/setup"},
    "codex": {"label": "Codex", "probe": ["login", "status"], "login": ["login"],
              "install": "https://developers.openai.com/codex/cli"},
    "opencode": {"label": "OpenCode", "login": ["auth", "login"], "install": "https://opencode.ai/docs/"},
    "pi": {"label": "Pi", "login": [], "install": "https://pi.dev"},
    "agy": {"label": "Antigravity", "probe": ["models"], "login": ["login"], "install": "https://antigravity.google/cli"},
    "dsh": {"label": "DeepSeek", "login": [], "install": "https://github.com/deepseek-ai/deepseek-harness"},
}
_CACHE, _LOCK = {"at": 0.0, "rows": []}, Lock()
_MODELS, _ASKING = {}, defaultdict(Lock)

# Who makes a model, read from its name. The logos are in ui/public/makers.
MAKERS = {"anthropic": "claude", "openai": r"gpt|codex|chatgpt|o[134](?![a-z0-9])", "google": "gemini|gemma|orchestrator", "deepseek": "deepseek",
          "qwen": "qwen|qwq", "zai": "glm", "moonshot": "kimi", "minimax": "minimax", "mistral": "mistral|mixtral|codestral|devstral|magistral|ministral",
          "meta": "llama", "xai": "grok", "xiaomi": "mimo", "nvidia": "nemotron", "amazon": "amazon|nova"}
OWN_MAKER = {"claude": "anthropic", "codex": "openai", "agy": "google", "dsh": "deepseek"}
# shortcut: these two cannot list their models, so new ones are added here with an app update.
# How hard a model may think, lightest first. Every agent spells them the same way.
LEVELS = ["minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent"]
# What an agent offers beside the level. fast: quicker answers for more of the plan. ultracode: Claude Code splits the work over
# several agents, always at xhigh.
MODES = ["fast", "ultracode"]
_AGY_LEVEL = re.compile(r"-(low|medium|high|xhigh)$")  # Antigravity writes the level into the model's name
FIXED = {"claude": ["claude-opus-5-6", "claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-6", "claude-haiku-5-5"], "dsh": ["deepseek-flash", "deepseek-v4-pro"]}
_SPELLED = {"gpt": "GPT", "glm": "GLM", "oss": "OSS", "deepseek": "DeepSeek", "minimax": "MiniMax", "mimo": "MiMo", "vl": "VL"}


def environment():
    env = dict(os.environ)
    # OpenCode trusts PWD over the folder it was really started in, and would work outside the run.
    for name in ("VIRTUAL_ENV", "PYTHONPATH", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "PWD", "OLDPWD"):
        env.pop(name, None)
    return toolbox.environment(env)


def _state(name, code, output):
    """Whether one probe says signed in. Account details in the output are never passed on."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", output)
    if name == "claude":
        try:
            return "ready" if json.loads(text[text.index("{"):]).get("loggedIn") else "signed_out"
        except ValueError:
            return "unknown"
    return "ready" if code == 0 and not re.search(r"not (logged|signed) in|please (log|sign) in", text, re.I) else "signed_out"


def _has_key(name):
    """Pi and DeepSeek have no command that says it: look for a saved sign-in or an API key, without reading its value out."""
    home = Path.home()
    saved = [home / ".pi/agent/auth.json"] if name == "pi" else [home / ".dsh/.credentials.yaml", home / ".dsh/settings.yaml"]
    for path in saved:
        try:
            if len(path.read_text(encoding="utf-8").strip()) > 2:  # more than "{}"
                return True
        except (OSError, ValueError):
            pass
    return any(value for key, value in os.environ.items() if key.endswith("_API_KEY" if name == "pi" else "DEEPSEEK_API_KEY"))


def _probe(name):
    spec, path = AGENTS[name], shutil.which(name)
    row = {"id": name, "label": spec["label"], "state": "missing", "install": spec["install"],
           "command": " ".join([name, *spec["login"]])}
    if not path:
        return row
    if "probe" not in spec:
        # OpenCode has free models that need no sign-in.
        return row | {"state": "ready" if name == "opencode" or _has_key(name) else "signed_out"}
    try:
        done = subprocess.run([path, *spec["probe"]], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=30, env=run_environment(name), stdin=subprocess.DEVNULL)
        return row | {"state": _state(name, done.returncode, done.stdout + done.stderr)}
    except (OSError, subprocess.TimeoutExpired):
        return row | {"state": "unknown"}


def detect(fresh=False):
    """Every known agent CLI, probed side by side and remembered for a minute, or a few seconds when `fresh`."""
    with _LOCK:  # whoever waited here shares the answer; otherwise slow checks would pile up
        if not _CACHE["rows"] or time.monotonic() - _CACHE["at"] > (3 if fresh else 60):
            with ThreadPoolExecutor(len(AGENTS)) as pool:
                _CACHE.update(rows=list(pool.map(_probe, AGENTS)), at=time.monotonic())
        return _CACHE["rows"]


@cache
def graphics():
    """The primary GPU as (short_name, GB) for any vendor (NVIDIA, AMD, Intel, Apple), or None."""
    gpu = hardware.detect()["gpu"]
    if not gpu["found"]:
        return None
    return gpu["short"], round(gpu["vram_gb"])


def bench():
    """What this computer is and computes with, as {id, label, detail, full, found}."""
    m = hardware.detect()
    os_info, cpu, gpu, ram = m["os"], m["cpu"], m["gpu"], m["ram"]
    os_full = f"{os_info['name']} {os_info['version']} ({os_info['system']})".strip() if os_info["version"] else os_info["short"]
    cpu_full = f"{cpu['model']} — {cpu['cores']} cores, {cpu['threads']} threads"
    gpu_full = (
        f"{gpu['model']} — {hardware.format_vram(gpu['vram_gb'])} ({gpu['backend']})"
        if gpu["found"] and gpu["vram_gb"] > 0
        else (f"{gpu['model']} ({gpu['backend']})" if gpu["found"] else "No dedicated GPU detected — runs on processor")
    )
    ram_full = f"{ram['gb']} GB RAM ({ram['gib']} GiB usable)" if ram["gb"] else ""
    rows = [
        {"id": "os", "label": "System", "detail": os_info["short"], "full": os_full, "found": True},
        {"id": "cpu", "label": "Processor", "detail": cpu["summary"], "full": cpu_full, "found": True},
        {"id": "gpu", "label": "Graphics", "detail": gpu["summary"], "full": gpu_full, "found": gpu["found"],
         "vendor": gpu["vendor"], "backend": gpu["backend"]},
    ]
    if ram["short"]:
        rows.append({"id": "ram", "label": "Memory", "detail": ram["short"], "full": ram_full, "found": True})
    return rows


def machine():
    """The same for the agent's instructions, with programs that are used only where they happen to be installed."""
    m = hardware.detect()
    os_info, cpu, gpu, ram = m["os"], m["cpu"], m["gpu"], m["ram"]
    gpu_desc = (
        f"a {gpu['model']} ({hardware.format_vram(gpu['vram_gb']) or 'shared'}, {gpu['backend']})"
        if gpu["found"] else "no dedicated graphics card, so simulations run on the processor"
    )
    lines = [
        f"This machine runs {os_info['short']} with {cpu['model']} ({cpu['cores']} cores / {cpu['threads']} threads), "
        f"{ram['gb'] or round(psutil.virtual_memory().total / 1e9)} GB of memory shared by everything that runs at once, and {gpu_desc}."
    ]
    if gpu["found"]:
        lines.append("Prefer GPU-accelerated solvers (ovair.py on Vulkan/Metal/DX12, ovpyfr.py on OpenCL/Metal/CUDA/HIP, ovfoam.py GPU where available) over CPU fallbacks.")
    # KiCad's installer does not put its tools on PATH.
    kicad = shutil.which("kicad-cli") or next((str(p) for p in [
        *Path(os.environ.get("ProgramFiles", "/")).glob("KiCad/*/bin/kicad-cli.exe"),
        Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")] if p.is_file()), None)
    lines.append(f"KiCad's own DRC and ERC are at {kicad}." if kicad else "KiCad is not installed: check board rules with "
                 "the tools listed below and your own clearance and connectivity tests.")
    if shutil.which("matlab"):
        lines.append("`matlab -batch` is installed; use it only when the goal asks for MATLAB or Simulink.")
    return " ".join(lines)


def named(name, model=None):
    """How people know a model: {label, maker}. Never the agent's own name: that is not a model."""
    if not model:
        return {"label": "Default model", "maker": OWN_MAKER.get(name)}
    if name == "agy":
        model = _AGY_LEVEL.sub("", model)
    text = re.sub(r"-20\d{6}$", "", model.rsplit("/", 1)[-1].lower())
    maker = next((who for who, words in MAKERS.items() if re.match(rf"({words})", text)), None)
    text = re.sub(r"(?<=[-.]\d)-(?=\d(?:[-:]|$))", ".", text)  # 5-6 is 5.6
    words = [_SPELLED.get(w) or (w.upper() if re.fullmatch(r"\d+(\.\d+)?[bkm]|v\d.*", w) else w[:1].upper() + w[1:]) for w in re.split(r"[-_: ]+", text) if w]
    return {"label": re.sub(r"^GPT (?=\d|OSS)", "GPT-", " ".join(words)), "maker": maker}


def _saved(path, *keys):
    """One value from a settings file, or None."""
    try:
        value = json.loads((Path.home() / path).read_text(encoding="utf-8"))
        for key in keys:
            value = value[key]
        return value
    except (OSError, ValueError, LookupError, TypeError):
        return None


def _printed(name, *arguments):
    try:
        return subprocess.run([shutil.which(name), *arguments], capture_output=True, text=True, timeout=45, encoding="utf-8",
                              errors="replace", env=run_environment(name), stdin=subprocess.DEVNULL).stdout.splitlines()
    except (OSError, TypeError, subprocess.TimeoutExpired):
        return []


def _models(name):
    """({model id: (its thinking levels, the usual one, its modes)}, the model this person uses by default) for one agent."""
    if name == "claude":
        return {m: (LEVELS[1:6], "high" if "sonnet" in m else "medium", MODES if m in ("claude-fable-5-2", "claude-opus-5-5") else MODES[1:]) for m in FIXED[name]}, \
            _saved(".claude/settings.json", "model")
    if name == "codex":
        own = _codex_config()
        return {m["slug"]: ([level.get("effort") for level in m.get("supported_reasoning_levels") or []],
                            own.get("model_reasoning_effort") or m.get("default_reasoning_level"), MODES[:1] if m.get("service_tiers") else [])
                for m in _saved(".codex/models_cache.json", "models") or [] if m.get("visibility") == "list"}, own.get("model")
    if name == "opencode":
        return _opencode_levels("\n".join(_printed(name, "models", "--verbose"))), _opencode_config().get("model") or _opencode_model()
    if name == "pi":
        rows = [line.split() for line in _printed(name, "--list-models", "--no-extensions", "--no-skills", "--offline")[1:]]
        usual = _saved(".pi/agent/settings.json", "defaultThinkingLevel") or "medium"
        return {f"{r[0]}/{r[1]}": (LEVELS[:6] if r[4] == "yes" else [], usual, []) for r in rows if len(r) > 5}, \
            "/".join(filter(None, (_saved(".pi/agent/settings.json", key) for key in ("defaultProvider", "defaultModel"))))
    if name == "agy":
        own = _saved(".gemini/antigravity-cli/settings.json", "model") or ""
        return _agy_levels([line.split("\t")[0] for line in _printed(name, "models") if "\t" in line], own), own
    return dict.fromkeys(FIXED[name], ([], None, [])), None


def _opencode_levels(text):
    """`opencode models --verbose`: each model's name on a line, then its details as JSON."""
    found = {}
    for part in re.split(r"^(?=[^\s{}\"]+/\S+$)", text, flags=re.M):
        model, _, details = part.partition("\n")
        try:
            found[model.strip()] = (list(json.loads(details).get("variants") or {}), None, [])
        except ValueError:
            if "/" in model:
                found[model.strip()] = ([], None, [])
    return found


def _agy_levels(ids, own):
    """One entry for a model that is listed once for every level. The usual one is the person's own, or the first."""
    groups = defaultdict(dict)
    for i in ids:
        level = _AGY_LEVEL.search(i)
        groups[_AGY_LEVEL.sub("", i)][level[1] if level else None] = i
    found = {}
    for levels in groups.values():
        usual = next((level for level, i in levels.items() if i == own), next(iter(levels)))
        found[levels[usual]] = ([level for level in levels if level], usual, [])
    return found


def _choices(name):
    """One agent's models as {agent, id, label, maker, from, efforts, effort, modes, default, top}. `effort` is the usual one of the
    `efforts`, or empty when the agent does not say. `top` models are listed before anything is searched for."""
    listed, default = _models(name)
    listed = {i: levels for i, levels in listed.items() if MODEL_ID.fullmatch(i)}
    if default not in listed:
        default = next((i for i in listed if i.endswith("-free")), next(iter(listed), ""))
    rows = []
    for i, (levels, usual, modes) in (listed or {"": ([], None, [])}).items():
        efforts = [level for level in LEVELS if level in levels]
        rows.append({"agent": name, "id": i, "from": i.split("/")[0] if name in ("pi", "opencode") else "", **named(name, i),
                     "efforts": efforts, "effort": usual if usual in efforts else "", "modes": modes})
    newest = {}
    for row in rows:  # hundreds of models: show the newest of each maker, and find the others by name
        version = [float(n) for n in re.findall(r"\d+(?:\.\d+)?(?![\d.]*b)", row["label"].lower())[:1]] or [0.0]
        if row["maker"] and version > newest.get(row["maker"], ([-1.0],))[0]:
            newest[row["maker"]] = (version, row["id"])
    best = {i for _, i in newest.values()}
    for row in rows:
        row["default"] = row["id"] == default
        row["top"] = row["default"] or name not in ("pi", "opencode") or row["id"] in best
    return sorted(rows, key=lambda row: not row["default"])


def models(name):
    """Every model one agent offers. Some need ten seconds to say, so an answer is kept for ten minutes."""
    if name not in AGENTS:
        raise ValueError("Pick one of the listed agents.")
    with _ASKING[name]:
        if time.monotonic() - _MODELS.get(name, (-9e9,))[0] > 600:
            _MODELS[name] = (time.monotonic(), _choices(name))
        return _MODELS[name][1]


def login(name):
    """Open the CLI's own sign-in in a terminal window; elsewhere the person runs the command shown."""
    spec, path = AGENTS.get(name), shutil.which(name)
    if not spec or not path:
        raise ValueError("That agent is not installed.")
    if os.name != "nt":
        return {"opened": False}
    subprocess.Popen([path, *spec["login"]], env=environment(), creationflags=subprocess.CREATE_NEW_CONSOLE)
    return {"opened": True}


MODEL_ID = re.compile(r"[\w@][\w@./:+-]{0,199}")  # goes on a command line, so nothing a shell would read


def _claude(session, model, effort, modes):
    # shortcut: no OS sandbox, the agent runs commands as this user; containerise before serving other people.
    command = ["-p", "--output-format", "stream-json", "--verbose", "--permission-mode", "acceptEdits",
               "--allowedTools", "Bash", "PowerShell", "Read", "Write", "Edit", "Glob", "Grep", "Agent",
               "WebSearch", "WebFetch",
               # The person's own hooks and tool servers slow every command and are not meant for this work.
               "--setting-sources", "project", "--strict-mcp-config"]
    guard = f'"{shutil.which("uv") or "uv"}" run --no-project "{KIT / "guard.py"}"'
    hooks = {"PreToolUse": [{"matcher": "Bash|PowerShell",
                             "hooks": [{"type": "command", "command": guard.replace("\\", "/")}]}]}
    settings = {"hooks": hooks} | ({"fastMode": True} if "fast" in modes else {}) | ({"ultracode": True} if "ultracode" in modes else {})
    if "ultracode" in modes:
        effort = "xhigh"
    return command + ["--settings", json.dumps(settings)] + (["--model", model] if model else []) \
        + (["--effort", effort] if effort else []) + (["--resume", session] if session else [])


def _uv_folders():
    """For agents with a sandbox: where uv must be able to write. The packaged app keeps its own Python as well."""
    folders = [UV_CACHE, toolbox.CACHE, *([Path(own)] if (own := os.environ.get("UV_PYTHON_INSTALL_DIR")) else [])]
    for folder in (*folders, TEMP):
        folder.mkdir(parents=True, exist_ok=True)
    return [part for folder in folders for part in ("--add-dir", str(folder))]


def _codex_config():
    try:
        return tomllib.loads((Path.home() / ".codex" / "config.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _codex(session, model, effort, modes):
    own = _codex_config()
    # Without the person's hooks, plugins and tool servers each command takes seconds instead of half a minute.
    # Their choice of model and sandbox still counts; Windows needs one named, and "unelevated" needs no admin.
    keep = {key: own[key] for key in ("model", "model_reasoning_effort", "service_tier") if isinstance(own.get(key), str)}
    if model:
        keep["model"] = model
    if effort:
        keep["model_reasoning_effort"] = effort
    if model:  # picked in the app, and so is its speed
        keep.pop("service_tier", None)
    if "fast" in modes:
        keep["service_tier"] = "fast"
    if os.name == "nt":
        keep["windows.sandbox"] = (own.get("windows") or {}).get("sandbox") or "unelevated"
    command = ["exec", "--json", "--skip-git-repo-check", "--sandbox", "workspace-write", *_uv_folders(),
               "--ignore-user-config", "--disable", "hooks", "--disable", "plugins",
               "-c", 'approval_policy="never"', "-c", "sandbox_workspace_write.network_access=true",
               "-c", 'web_search="live"']
    for key, value in keep.items():
        command += ["-c", f"{key}={json.dumps(value)}"]
    return command + (["resume", session] if session else []) + ["-"]


def _opencode(session, model, effort, modes):
    command = ["run", "--format", "json", "--auto", "--pure"]
    model = model or _opencode_model()
    return command + (["-m", model] if model else []) + (["--variant", effort] if effort else []) + (["--session", session] if session else [])


def _opencode_config():
    """The person's own providers and model, without their add-ons."""
    config = {}
    for name in ("opencode.json", "opencode.jsonc"):
        try:
            text = (Path.home() / ".config" / "opencode" / name).read_text(encoding="utf-8")
            own = json.loads(re.sub(r"^\s*//.*$|,(?=\s*[}\]])", "", text, flags=re.M))
        except (OSError, ValueError):
            continue
        config |= {key: own[key] for key in ("provider", "model", "small_model", "disabled_providers", "enabled_providers") if key in own}
    return config


@cache
def _opencode_model():
    """The model last used in OpenCode, if it can still be reached. OpenCode's own default may be one that cannot."""
    if _opencode_config().get("model"):
        return None
    try:
        last = json.loads((Path.home() / ".local/state/opencode/model.json").read_text(encoding="utf-8"))["recent"][0]
        name = f"{last['providerID']}/{last['modelID']}"
        listed = subprocess.run([shutil.which("opencode"), "models"], capture_output=True, text=True, timeout=30,
                                encoding="utf-8", errors="replace", env=run_environment("opencode"), stdin=subprocess.DEVNULL)
    except (OSError, ValueError, LookupError, TypeError, subprocess.TimeoutExpired):
        return None
    return name if name in listed.stdout.split() else None


def _pi(session, model, effort, modes):
    return ["--mode", "json", "--no-extensions", "--no-mcp", "--no-skills", "--no-prompt-templates", "--no-context-files",
            "-e", str(KIT / "guard.ts")] + (["--model", model] if model else []) \
        + (["--thinking", effort] if effort else []) + (["--session", session] if session else [])


def _agy(session, model, effort, modes):
    model = model or _saved(".gemini/antigravity-cli/settings.json", "model")
    if model and effort:
        model = _AGY_LEVEL.sub("-" + effort, model)
    # It takes the prompt only as an argument, and Windows allows 32,000 characters there.
    return ["--output-format", "stream-json", "--dangerously-skip-permissions", *(["--model", model] if model else []),
            *(["--conversation", session] if session else []), f"--print=Read the file {PROMPT_FILE} here and do what it says."]


def _dsh(session, model, effort, modes):
    patch = []
    if model:  # it has no switch for the model, only a patch over its profile
        path = HOMES / f"dsh-{model}.yml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'- id: agent-default-model\n  name: "@deepseek-ai/dsh-agent-default-model"\n  config:\n    provider: deepseek\n    model: {model}\n', encoding="utf-8")
        patch = ["--patch", str(path)]
    return ["--profile", "headless", *patch, "--json", "--permission-mode", "workspace-write", "--approval-policy", "never",
            *_uv_folders()] + (["--session-id", session] if session else [])


PROMPT_FILE = ".prompt.md"  # written for every turn; only Antigravity has to read it from there
COMMANDS = {"claude": _claude, "codex": _codex, "opencode": _opencode, "pi": _pi, "agy": _agy, "dsh": _dsh}


def command(name, session=None, model=None, effort=None, modes=()):
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"{AGENTS[name]['label']} is not installed or not on PATH.")
    return [path, *COMMANDS[name](session, model, effort, modes or ())]


def run_environment(name):
    env, home, own = environment(), Path.home(), HOMES / name
    if name in ("codex", "dsh"):
        env |= {"UV_CACHE_DIR": str(UV_CACHE), "TEMP": str(TEMP), "TMP": str(TEMP), "TMPDIR": str(TEMP)}
    if name == "opencode" or name == "agy" and sys.platform != "darwin":  # a Mac's keychain is found through the home folder
        # uv must keep finding its Python and cache under the real home.
        env = {"UV_CACHE_DIR": str(UV_CACHE), "UV_PYTHON_INSTALL_DIR": str(OWN / "python")} | env \
            | {"USERPROFILE": str(own), "HOME": str(own)}
        own.mkdir(parents=True, exist_ok=True)
    if name == "opencode":
        # Agents may stop only their own processes, by PID.
        by_name = ("taskkill*/IM*", "taskkill*/im*", "pkill*", "killall*", "Stop-Process*-Name*", "Get-Process*Stop-Process*")
        config = _opencode_config() | {"permission": {"bash": {"*": "allow"} | dict.fromkeys(by_name, "deny")}}
        env |= {"XDG_CONFIG_HOME": str(own / ".config"), "XDG_DATA_HOME": str(home / ".local/share"),
                "XDG_STATE_HOME": str(home / ".local/state"), "XDG_CACHE_HOME": str(home / ".cache"),
                "OPENCODE_CONFIG_CONTENT": json.dumps(config), "OPENCODE_ENABLE_EXA": "1",
                # It also looks for add-ons in every folder above the run, and runs live under the person's home.
                "OPENCODE_DISABLE_PROJECT_CONFIG": "1", "OPENCODE_DISABLE_EXTERNAL_SKILLS": "1", "OPENCODE_DISABLE_CLAUDE_CODE": "1"}
    if name == "agy" and own.is_dir():
        servers = own / ".gemini" / "config" / "mcp_config.json"
        servers.parent.mkdir(parents=True, exist_ok=True)
        servers.write_text('{"mcpServers": {}}', encoding="utf-8")
    return env


# A file of one of the toolbox's skills, however the agent opens it.
_SKILL = re.compile(r"(?:toolbox[/\\]+[\w-]+[/\\]+(?:[\w.-]+[/\\]+)*?|agent_kit[/\\]+)skills[/\\]+([\w-]+)[/\\]")
SKILL = "Skill: "


def _tool_text(data):
    if skill := _SKILL.search(str(data)):
        return SKILL + skill[1]
    data = data if isinstance(data, dict) else {}
    keys = ("description", "command", "CommandLine", "file_path", "filePath", "path", "AbsolutePath", "TargetFile", "pattern", "query", "url")
    return next((str(data[k]) for k in keys if data.get(k)), "")[:600]


def _say(text, tool=None, parallel=False):
    return {"tool": tool, "text": str(text or "")[:600 if tool else 4000], "parallel": parallel}


def _dict(value):
    return value if isinstance(value, dict) else {}


def _limit(error, resets):
    """Whether the subscription is used up, and when it is back (seconds since 1970) where the agent says so."""
    if not re.search(r"hit your .{0,30}limit|usage limit|quota (reached|exceeded)|out of (quota|usage)", error, re.I):
        return {"limit": False, "resets": None}
    span = re.search(r"\bin ((?:\d+ ?(?:days?|d|hours?|h|minutes?|min|m)\b,? ?)+)", re.sub(r"(?<=[dhm])(?=\d)", " ", error))
    if not resets and span:
        resets = time.time() + sum(int(n) * {"d": 86400, "h": 3600, "m": 60}[unit] for n, unit in re.findall(r"(\d+) ?([dhm])", span[1]))
    return {"limit": True, "resets": resets}


class Stream:
    """Reads one agent turn: what it says and does, its session, and how it ended ({error, signed_out, cost})."""

    def __init__(self, name):
        self._read = getattr(self, f"_{name}")
        self.session, self.result = None, None
        self._cost, self._text, self._error, self._resets = 0, "", None, None
        self.used = {}  # Claude's counts so far, by message: what a turn that is cut off has cost

    def read(self, event):
        """The {tool, text, parallel} items in one event."""
        return [item for item in self._read(event) or [] if item["tool"] or item["text"].strip()]

    def _end(self, error=None, signed_out=False):
        if error is not None:
            error = str(error).strip() or "The agent stopped without a result."
            signed_out = signed_out or bool(re.search(
                r"\b401\b|failed to authenticate|not logged in|please run /login|unauthorized|authentication required|no api key", error, re.I))
        self.result = {"error": error, "signed_out": signed_out, "cost": self._cost, **_limit(error or "", self._resets)}

    def _claude(self, event):
        self.session = event.get("session_id") or self.session
        window = _dict(event.get("rate_limit_info"))
        if window.get("status") == "rejected":
            self._resets = window.get("resetsAt")
        if event.get("type") == "result":
            self._cost = event.get("total_cost_usd") or 0
            return self._end(event.get("result") or "" if event.get("is_error") else None, event.get("api_error_status") == 401)
        message = _dict(event.get("message"))
        if message.get("id") and message.get("usage"):
            self.used[message["id"]] = (message.get("model") or "", message["usage"])
        parts = message.get("content")
        # A refused login is told as text too; the run itself reports it.
        if event.get("type") != "assistant" or event.get("error") or not isinstance(parts, list):
            return None
        parallel = bool(event.get("parent_tool_use_id"))
        return [_say(p.get("text"), None, parallel) if p.get("type") == "text" else _say(_tool_text(p.get("input")), p.get("name"), parallel)
                for p in parts if isinstance(p, dict) and p.get("type") in ("text", "tool_use")]

    def _codex(self, event):
        self.session, kind, item = event.get("thread_id") or self.session, event.get("type"), _dict(event.get("item"))
        if kind == "turn.completed":
            return self._end()
        if kind == "turn.failed":
            detail = event.get("error")
            return self._end((detail.get("message") if isinstance(detail, dict) else detail) or "The agent's turn failed.")
        if kind != "item.completed":
            return None
        if item.get("type") == "agent_message":
            return [_say(item.get("text"))]
        if item.get("type") == "command_execution":
            # The shell that Codex starts for it says nothing about the work: "C:\\...\\pwsh.exe" -Command '...'
            command = re.sub(r"""^("[^"]*"|\S+)( -\w+)*? (-Command|-l?c|/c) (["']?)(.*?)\4$""", r"\5", str(item.get("command") or ""), flags=re.S | re.I)
            return [_say(_tool_text(command) or command, "Shell")]
        if item.get("type") == "file_change":
            return [_say(", ".join(str(c.get("path")) for c in item.get("changes") or [] if isinstance(c, dict)), "Edit")]
        if item.get("type") in ("web_search", "mcp_tool_call"):
            return [_say(item.get("query"), str(item.get("tool") or "Search"))]
        return None

    def _opencode(self, event):
        self.session, kind, part = event.get("sessionID") or self.session, event.get("type"), _dict(event.get("part"))
        if kind == "text":
            return [_say(part.get("text"))]
        if kind == "tool_use":
            return [_say(_tool_text(_dict(part.get("state")).get("input")), str(part.get("tool")))]
        if kind == "step_finish":
            self._cost += part.get("cost") or 0
            if part.get("reason") != "tool-calls":
                self._end()
        if kind == "error":
            error = _dict(event.get("error"))
            data = _dict(error.get("data"))
            self._end(data.get("message") or error.get("name") or "", data.get("statusCode") == 401)
        return None

    def _pi(self, event):
        kind, message = event.get("type"), _dict(event.get("message"))
        if kind == "session":
            self.session = event.get("id")
        if kind == "agent_settled":
            return self._end("The agent's turn was aborted." if event.get("aborted") else self._error)
        if kind != "message_end" or message.get("role") != "assistant":
            return None
        self._cost += _dict(_dict(message.get("usage")).get("cost")).get("total") or 0
        # Only the last answer counts: Pi retries a failed request by itself.
        self._error = message.get("errorMessage") or "The model's answer failed." if message.get("stopReason") == "error" else None
        return [_say(p.get("text")) if p.get("type") == "text" else _say(_tool_text(p.get("arguments")), str(p.get("name")))
                for p in message.get("content") or [] if isinstance(p, dict) and p.get("type") in ("text", "toolCall")]

    def _agy(self, event):
        kind, step = event.get("event"), _dict(event.get("step_update"))
        if kind == "init":
            self.session = event.get("conversation_id") or self.session
        if kind == "result":
            result = _dict(event.get("result"))
            return self._end(None if result.get("status") == "SUCCESS" else result.get("error") or "")
        if step.get("step_type") == "agent_response":
            self._text += step.get("text_delta") or ""
            if step.get("state") == "DONE":
                text, self._text = self._text, ""
                return [_say(text)]
        elif step.get("step_type") == "tool" and step.get("state") == "DONE":
            return [_say(_tool_text(_dict(step.get("tool_info")).get("parameters")), str(step.get("tool_name")))]
        return None

    def _dsh(self, event):
        kind = event.get("type")
        if kind == "session":
            self.session = event.get("sessionId")
        elif kind == "text":
            return [_say(event.get("text"))]
        elif kind == "tool_call":
            return [_say(_tool_text(event.get("input")), str(event.get("tool")))]
        elif kind == "final":
            reason = _dict(event.get("reason"))
            self._end(None if reason.get("kind") in (None, "completed") else _dict(reason.get("error")).get("message") or reason.get("kind"))
        return None
