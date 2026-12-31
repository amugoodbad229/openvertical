"""The engineering tools every goal can use. toolbox.json lists them; a new tool is a new entry there.

They come from their makers on the first start, pinned and checked, into ~/.openvertical/toolbox. Uninstalling the app
empties that folder (desktop/src/setup.rs), so nothing here may write anywhere else.

What the app ships with is pinned and tested. A newer version is offered when its makers have one, and takes the old one's place
only after it has passed the same tool's test on this computer.
"""

from compression import zstd
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
import hashlib
from http.client import HTTPException
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from threading import Event, Lock, Semaphore, Thread
import time
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen
import zipfile

from backend import hardware

KIT = Path(__file__).with_name("agent_kit")
# Our own solvers: beside uv in a package, where cargo leaves them in a checkout.
OURS = [str(p) for p in (KIT.parents[1] / "bin", *(KIT.parents[1] / "solvers" / name / "target" / "release" for name in ("ovair", "ovfem", "ovem", "ovflow"))) if p.is_dir()]
ROWS = json.loads(Path(__file__).with_name("toolbox.json").read_text(encoding="utf-8"))
_SHIPPED = {row["id"]: row for row in ROWS}
OWN = Path.home() / ".openvertical"
BOX = OWN / "toolbox"
CACHE = OWN / "cache"
SYSTEM = hardware.system_id()
ROOM = 7 * 10**9  # what everything takes while it is being unpacked, with a margin
STATE = {row["id"]: {"state": "waiting", "done": 0, "total": 0, "note": ""} for row in ROWS}
NEWER = {"at": 0.0, "found": {}, "taken": {}, "refused": {}}  # by tool: what its makers have, what replaced ours, what failed its test
UPDATING = Lock()
STOP = Event()
SLOTS = Semaphore(3)


def _gpu_vendor():
    """Primary GPU vendor detected on this computer: nvidia, amd, intel, apple, or none."""
    return hardware.gpu_vendor()


def _supported(row):
    """Whether a tool applies to this computer's OS and GPU, and why not when it does not."""
    only = row.get("only") or {}
    if only.get("os") and SYSTEM not in only["os"]:
        return False, f"Not needed on {SYSTEM}."
    if only.get("gpu"):
        vendor = _gpu_vendor()
        if vendor not in only["gpu"]:
            need = "/".join(v.upper() for v in only["gpu"])
            return False, f"Requires an {need} GPU."
    if "downloads" in row and SYSTEM not in row["downloads"]:
        return False, "Its makers have no version for this computer."
    return True, ""


def _libraries(row):
    """Python libraries to prepare for a tool, tailored to this computer's OS and GPU vendor."""
    libs = list(row.get("libraries") or ())
    by_sys = row.get("libraries_by_system") or {}
    if SYSTEM in by_sys:
        libs.extend(by_sys[SYSTEM])
    by_gpu = row.get("libraries_by_gpu") or {}
    if by_gpu:
        vendor = _gpu_vendor()
        picked = None
        for key in (f"{SYSTEM}+{vendor}", f"{SYSTEM}+gpu" if vendor != "none" else None, vendor, "default"):
            if key and key in by_gpu:
                picked = by_gpu[key]
                break
        if picked:
            libs.extend(picked)
    return list(dict.fromkeys(libs))


def _pin(row):
    """What was installed. It changes with the version, OS or GPU-specific libraries, so an updated app fetches the new one."""
    own = row.get("downloads", {}).get(SYSTEM)
    return json.dumps({"downloads": own, "libraries": _libraries(row) or None} | ({"gpu": _picked(own)[0]} if own and "pick" in own else {}) | {key: row.get(key) for key in ("tool", "python", "repo", "commit", "keep", "largest", "files")}, sort_keys=True)


def _program(row):
    """The program a tool brings, or None."""
    if "downloads" in row and SYSTEM in row["downloads"]:
        return BOX / row["id"] / row["downloads"][SYSTEM]["program"]
    return BOX / "bin" / (row["program"] + (".exe" if os.name == "nt" else "")) if "tool" in row else None


def _installed(row):
    if not _supported(row)[0]:
        return False
    try:
        same = (BOX / f"{row['id']}.pin").read_text(encoding="utf-8") == _pin(row)
    except OSError:
        return False
    return same and (_program(row) or (BOX / row["id"] if "repo" in row else BOX)).exists()


def _open(url, part=None):
    return urlopen(Request(url, headers={"User-Agent": "desktop-app"} | ({"Range": part} if part else {})), timeout=60)


def _count(row, more):
    if STOP.is_set():
        raise InterruptedError
    STATE[row["id"]]["done"] += more


def _fetch(row, want, packed):
    """One download from its maker's own release page, refused unless it is exactly the file that was tested."""
    digest = hashlib.sha256()
    with _open(want["url"]) as answer, packed.open("wb") as out:
        STATE[row["id"]]["total"] += int(answer.headers.get("Content-Length") or 0)
        while part := answer.read(1 << 18):
            digest.update(part)
            out.write(part)
            _count(row, len(part))
    if digest.hexdigest() != want["sha256"]:
        raise ValueError("The download was not the expected file.")


class _Far(io.RawIOBase):
    """A file on a server, read where it is needed: a few megabytes out of hundreds."""

    def __init__(self, row, url):
        self.row, self.url, self.at = row, url, 0
        with _open(url, "bytes=0-0") as answer:  # a server that does not do this has no such line
            self.size = int(answer.headers["Content-Range"].rsplit("/", 1)[1])

    def readable(self):
        return True

    seekable = readable

    def tell(self):
        return self.at

    def seek(self, to, start=0):
        self.at = to + (0, self.at, self.size)[start]
        return self.at

    def readinto(self, room):
        end = min(self.size, self.at + len(room))
        if end <= self.at:
            return 0
        with _open(self.url, f"bytes={self.at}-{end - 1}") as answer:
            part = answer.read(len(room))
        room[:len(part)] = part
        self.at += len(part)
        _count(self.row, 0)
        return len(part)


def _picked(own):
    """Which files out of a large package this computer needs: its processor's, and those for the make of its graphics card."""
    cards = own.get("pick_by_gpu", {})
    make = _gpu_vendor() if cards else ""
    make = make if make in cards else ""
    root = own["root"] + "/" if own.get("root") else ""
    return make, tuple(root + name for name in [*own["pick"], *cards.get(make, ())])


def _pick(row, folder, want, packed):
    """Only those files. Out of a zip they are read where they lie on the server, and their own checksum was taken when they were tested."""
    make, names = _picked(want)
    wanted = lambda name: name.startswith(names) and not re.search("/(tests|__pycache__)/|/$", name)
    if want["url"].endswith(".tar.gz"):  # shortcut: this can only be read from the start, so Linux downloads all of it and keeps little
        _fetch(row, want, packed)
        with tarfile.open(packed) as files:
            for item in files:
                _count(row, 0)
                if wanted(item.name):
                    files.extract(item, folder, filter="data")
        return
    parts = want.get("parts", {}).get(make)
    if not parts:  # a newer version, of which only the checksum of the whole is known
        _fetch(row, want, packed)
    digest = hashlib.sha256()
    with zipfile.ZipFile(io.BufferedReader(_Far(row, want["url"]), 1 << 20) if parts else packed) as archive:
        chosen = [i for i in archive.infolist() if wanted(i.filename)]
        STATE[row["id"]]["total"] += sum(i.compress_size for i in chosen) if parts else 0
        for item in chosen:
            path = Path(archive.extract(item, folder))
            if item.external_attr >> 16 & 0o111:
                os.chmod(path, 0o755)
            digest.update(item.filename.encode() + b"\0" + path.read_bytes())
            _count(row, item.compress_size if parts else 0)
    if parts and digest.hexdigest() != parts:
        raise ValueError("The download was not the expected file.")


def _unzip(row, folder):
    want, packed = row["downloads"][SYSTEM], folder / ".download"
    if "pick" in want:
        _pick(row, folder, want, packed)
        packed.unlink(missing_ok=True)
        return
    _fetch(row, want, packed)
    if want.get("binary"):
        target = folder / want["program"]
        target.parent.mkdir(parents=True, exist_ok=True)
        packed.replace(target)
        if os.name != "nt":
            os.chmod(target, 0o755)
    elif "conda" in want:
        _conda(row, folder, packed, want["conda"])
        for name, to in want.get("links", {}).items():  # conda's OpenFOAM looks for its MPI library in a folder that its package calls something else
            (folder / name).symlink_to(to)
    elif want["url"].endswith((".tgz", ".tar.gz")):
        with tarfile.open(packed) as files:
            files.extractall(folder, filter="data")
    elif "inside" in want:
        _setup(folder, packed, want["inside"], want["keep"])
    else:
        with zipfile.ZipFile(packed) as archive:
            for item in archive.infolist():
                _count(row, 0)
                if not Path(item.filename).name.startswith("._"):  # macOS leftovers, half of the Mac download
                    path = archive.extract(item, folder)
                    if item.external_attr >> 16 & 0o111 and not item.is_dir():
                        os.chmod(path, 0o755)
    for extra in want.get("also", ()):  # single binaries or files out of conda packages
        _fetch(row, extra, packed)
        if "to" in extra:
            target = folder / extra["to"]
            target.parent.mkdir(parents=True, exist_ok=True)
            packed.replace(target)
            if os.name != "nt":
                os.chmod(target, 0o755)
            continue
        inner = packed
        if zipfile.is_zipfile(packed):  # a conda package
            with zipfile.ZipFile(packed) as archive:
                inner = io.BytesIO(zstd.decompress(archive.read(next(name for name in archive.namelist() if name.startswith("pkg-")))))
        with tarfile.open(**{"name" if inner is packed else "fileobj": inner}) as files:
            for source, target in extra["take"].items():
                (folder / target).parent.mkdir(parents=True, exist_ok=True)
                (folder / target).write_bytes(files.extractfile(source).read())
                if os.name != "nt" and files.getmember(source).mode & 0o111:
                    os.chmod(folder / target, 0o755)
    packed.unlink(missing_ok=True)  # _conda has used its own up


def _setup(folder, packed, inside, keep):
    """Folders out of a Windows setup program that carries one 7z archive, without running it: Windows' own tar reads those."""
    with packed.open("rb") as whole, (folder / ".7z").open("wb") as archive:
        before = b""
        while part := whole.read(1 << 24):
            at = (before + part).find(b"7z\xbc\xaf\x27\x1c")
            if at >= 0:
                archive.write((before + part)[at:])
                shutil.copyfileobj(whole, archive)
                break
            before = part[-5:]
    # It ends with an error because the setup's own last bytes follow the archive. What matters is that everything is there, which _installed checks.
    subprocess.run([Path(os.environ["SystemRoot"]) / "System32" / "tar.exe", "-xf", ".7z", f"--strip-components={inside.count('/') + 1}", *(f"{inside}/{name}" for name in keep)],
                   cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    (folder / ".7z").unlink()


def _conda(row, folder, program, packages):
    """conda packages with everything they need, for a tool that has no build of its own that runs on every Linux."""
    program = program.rename(folder / "micromamba")  # the scripts in its packages look for it by this name
    program.chmod(0o755)
    # It keeps lists and downloads in the home folder, where uninstalling would leave them behind. This one goes with the cache.
    home = {name: str(CACHE / "conda") for name in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME")}
    (CACHE / "conda").mkdir(parents=True, exist_ok=True)
    make = lambda: subprocess.run([program, "create", "-y", "-q", "--no-rc", "-r", CACHE / "conda", "-p", folder / "env", "--relocate-prefix", BOX / row["id"] / "env", "-c", "conda-forge", "--override-channels", *packages],
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", env=dict(os.environ) | home)
    made = make()
    if made.returncode:  # it can end without a word while other tools are set up beside it; the same again then works
        shutil.rmtree(folder / "env", ignore_errors=True)
        made = make()
    shutil.rmtree(CACHE / "conda", ignore_errors=True)
    program.unlink()
    if made.returncode:
        raise ValueError((made.stderr or made.stdout).strip()[-200:] or f"Its setup ended with {made.returncode}")
    for file in (folder / "env" / "Library" / "mingw-w64" / "bin").glob("*.dll"):  # Windows looks beside the program, and conda would need its own shell
        shutil.copy(file, folder / "env" / "Library" / "bin")
    for unused in ("include", "tutorials"):
        shutil.rmtree(folder / "env" / unused, ignore_errors=True)


def _files(row, folder):
    """The wanted files of a repository at one commit, each checked against the hash git has for it."""
    with _open(f"https://api.github.com/repos/{row['repo']}/git/trees/{row['commit']}?recursive=1") as answer:
        listed = json.load(answer)
    if listed.get("truncated"):
        raise ValueError("The list of files was cut short.")
    wanted = [f for f in listed["tree"] if f["type"] == "blob" and f["path"].startswith(tuple(row["keep"])) and f["size"] < row["largest"]]
    STATE[row["id"]]["total"] = sum(f["size"] for f in wanted)

    def one(file):
        path = folder / file["path"]
        if ".." in path.parts or not path.is_relative_to(folder):
            raise ValueError("A file wanted to be outside its folder.")
        for wait in (1, 5, None):  # one hiccup among hundreds of files must not cost the whole tool
            _count(row, 0)
            try:
                with _open(f"https://raw.githubusercontent.com/{row['repo']}/{row['commit']}/{quote(file['path'])}") as answer:
                    body = answer.read()
                break
            except (OSError, HTTPException):
                if wait is None:
                    raise
                STOP.wait(wait)
        if hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest() != file["sha"]:
            raise ValueError("A download was not the expected file.")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        _count(row, len(body))

    pool = ThreadPoolExecutor(12)
    try:
        list(pool.map(one, wanted))
    finally:
        pool.shutdown(cancel_futures=True)


def _uv(*arguments):
    uv = shutil.which("uv")
    if not uv:
        raise ValueError("uv was not found.")
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONPATH", "UV_PROJECT_ENVIRONMENT")}
    env |= {"UV_TOOL_DIR": str(BOX / "python"), "UV_TOOL_BIN_DIR": str(BOX / "bin"), "UV_NO_PROGRESS": "1"}
    proc = subprocess.Popen([uv, *arguments], env=env, cwd=BOX, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    said = proc.communicate()[1]
    if proc.returncode:
        reason = next((line for line in said.splitlines() if line.strip().startswith(("error", "×", "x "))), said.strip()[-200:])
        raise ValueError(reason.strip()[:200] or "uv could not install it.")


def _test(row, place):
    """Whether a new version still does here what goals use it for: its skills are there, its program starts, our helper gets its known answer."""
    gone = {n for names in row.get("when", {}).values() for n in names if "skills" in row and not (place / row["skills"] / n / "SKILL.md").is_file()}
    if gone:
        raise ValueError(f"It no longer has {', '.join(sorted(gone))}.")
    env = environment(dict(os.environ)) | {"OPENVERTICAL_TOOL": str(place), "PYTHONIOENCODING": "utf-8"}
    if "downloads" in row:
        own = row["downloads"][SYSTEM]
        if not (place / own["program"]).is_file():
            raise ValueError("Its program is no longer where it was.")
        env["PATH"] = os.pathsep.join([str((place / own["program"]).parent), env["PATH"]])  # not the version that is in use
        if "home" in row:
            env[row["home"]] = str(place / own.get("root", ""))
    if "test" in row:
        command = ["uv", "run", "--no-project", "--python", row["python"], *(p for name in _libraries(row) for p in ("--with", name)), "python", str(KIT / row["test"])]
    elif program := _program(row):
        command = [str(place / program.relative_to(BOX / row["id"])) if "downloads" in row else str(program), "--help"]
    else:
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        try:
            done = subprocess.run(command, cwd=folder, env=env, stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise ValueError("Its test did not finish.") from None
    if done.returncode:
        raise ValueError("It did not pass its test: " + ((done.stderr or done.stdout).strip().splitlines() or ["no reason given"])[-1][:200])


def _install(row, test=False):
    BOX.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(BOX).free < ROOM:
        raise ValueError(f"Needs {ROOM // 10**9} GB of free disk space.")
    if "tool" in row:
        _uv("tool", "install", "--force", "--python", row["python"], row["tool"])
        if test:
            _test(row, BOX)
    if libs := _libraries(row):
        # Goals ask for these themselves. Having them here already saves the first one minutes.
        _uv("run", "--no-project", "--python", row["python"], *(part for name in libs for part in ("--with", name)), "python", "-c", "pass")
    if "downloads" in row or "repo" in row:
        # Built beside the old one, so a download that breaks off never leaves half a tool.
        new, old, place = BOX / f".{row['id']}-new-{os.getpid()}", BOX / f".{row['id']}-old-{os.getpid()}", BOX / row["id"]
        try:
            new.mkdir()
            (_unzip if "downloads" in row else _files)(row, new)
            for file in row.get("files", ()):  # trained models, which are not kept in repositories
                _fetch(row, file, new / file["to"])
            if test:
                _test(row, new)
            if place.exists():
                place.rename(old)
            new.rename(place)
        finally:
            for rest in (new, old):
                shutil.rmtree(rest, ignore_errors=True)
    (BOX / f"{row['id']}.pin").write_text(_pin(row), encoding="utf-8")


def _keep(row):
    """Bring one tool in, and try again later when that did not work, for example without a connection."""
    mine, found = STATE[row["id"]], None
    while not STOP.is_set():
        with SLOTS:
            if STOP.is_set():
                return
            mine.update(state="working", done=0, total=0, note="")
            try:
                _install(row | (found or {}), test=bool(found))
                if found:
                    _take(row, found)
                mine.update(state="ready")
                return
            except InterruptedError:
                return
            except Exception as error:  # whatever it was, the other tools and the goals go on without this one
                if isinstance(error, HTTPError) and error.code in (404, 422) and "repo" in row:
                    with suppress(OSError, ValueError, KeyError):  # what was tested is gone; what its makers have now has to pass the test
                        found = _newest(row)
                mine.update(state="failed", note=(str(error) or type(error).__name__).rstrip(".") + ".")
        STOP.wait(300)


def _ask(address):
    with _open(address) as answer:
        return json.load(answer)


def _number(text):
    return tuple(map(int, re.findall(r"\d+", text)))


def _newest(row):
    """What changes in a tool's row when it moves to the newest version of its makers, or None. Libraries are not asked about: every goal gets the current ones."""
    if "tool" in row:
        name, mine = row["tool"].split("==")
        last = _ask(f"https://pypi.org/pypi/{name.split('[')[0]}/json")["info"]["version"]
        return {"tool": f"{name}=={last}", "name": row["name"].replace(mine, last), "version": last} if _number(last) > _number(mine) else None
    if "downloads" in row:
        own = row["downloads"].get(SYSTEM)
        if own and "conda" in own:
            name, mine = own["conda"][0].split("=")[:2]
            last = _ask(f"https://api.anaconda.org/package/conda-forge/{name}")["latest_version"]
            return {"downloads": {SYSTEM: own | {"conda": [f"{name}={last}", *own["conda"][1:]]}}, "name": row["name"].replace(mine, last), "version": last} if _number(last) > _number(mine) else None
        page = re.fullmatch(r"https://github\.com/([^/]+/[^/]+)/releases/download/([^/]+)/.*", own["url"]) if own else None
        if not page:
            return None  # shortcut: OpenFOAM publishes no checksums, so its new versions come with the app
        home, mine = page.groups()
        release = _ask(f"https://api.github.com/repos/{home}/releases/latest")
        last, old = release["tag_name"], mine.lstrip("v")
        plain = lambda name, version: re.sub(r"[\W_]", "", name.replace(version, ""))  # SU2-v8.5.0-win64.zip became SU2_v8.6.0_win64.zip
        file = plain(own["url"].rsplit("/", 1)[1], old)
        fits = lambda r: next((a for a in r["assets"] if plain(a["name"], r["tag_name"].lstrip("v")) == file and str(a.get("digest")).startswith("sha256:")), None)
        found = fits(release)
        if not found and "pick" in own:  # its makers publish something else beside it, and that can be the latest
            release = next((r for r in _ask(f"https://api.github.com/repos/{home}/releases?per_page=20") if not r["prerelease"] and fits(r)), release)
            last, found = release["tag_name"], fits(release)
        if not found or _number(last) <= _number(mine):
            return None
        moved = {key: own[key].replace(old, last.lstrip("v")) for key in ("root", "program") if "pick" in own and key in own}
        return {"downloads": {SYSTEM: {k: v for k, v in own.items() if k != "parts"} | moved | {"url": found["browser_download_url"], "sha256": found["digest"][7:]}}, "name": row["name"].replace(old, last.lstrip("v")), "version": last.lstrip("v")}
    if "repo" in row and "files" not in row:  # trained models belong to the version they were tested with
        api = f"https://api.github.com/repos/{row['repo']}"
        last = _ask(f"{api}/commits/HEAD")
        # Only the folders we use count. Their hashes stay the same when nothing in them changed, even in a rewritten history.
        def folders(commit):
            try:
                return {f["path"]: f["sha"] for f in _ask(f"{api}/git/trees/{commit}")["tree"] if f["type"] == "tree" and any(k.split("/")[0] == f["path"] for k in row["keep"])}
            except HTTPError as error:
                if error.code in (404, 422):
                    return None  # it was taken away
                raise

        if last["sha"] != row["commit"] and folders(last["sha"]) != folders(row["commit"]):
            return {"commit": last["sha"], "version": last["commit"]["committer"]["date"][:10]}
    return None


def _remember():
    BOX.mkdir(parents=True, exist_ok=True)
    (BOX / "newer.json").write_text(json.dumps(NEWER), encoding="utf-8")


def _take(row, found):
    """The newer version is the one goals use from now on."""
    ROWS[next(i for i, r in enumerate(ROWS) if r["id"] == row["id"])] = row | found
    NEWER["taken"][row["id"]] = {"instead": _pin(_SHIPPED[row["id"]]), "row": found}
    _remember()


def _look():
    """Ask the makers of every tool, a few times a day and not at every start."""
    while not STOP.is_set():
        if time.time() - NEWER["at"] > 6 * 3600 and UPDATING.acquire(blocking=False):
            try:
                for row in ROWS:
                    try:
                        found = _newest(row)
                    except (OSError, ValueError, KeyError, HTTPException):
                        continue  # offline, or asked too often: what was known stays
                    NEWER["found"].pop(row["id"], None)
                    if found and found != NEWER["refused"].get(row["id"]):
                        NEWER["found"][row["id"]] = found
                NEWER["at"] = time.time()
                _remember()
            finally:
                UPDATING.release()
        STOP.wait(600)


def update(idle):
    """Bring every newer version in, one after the other, once `idle()` says that no goal is using the old ones."""
    if UPDATING.acquire(blocking=False):
        Thread(target=_update, args=(idle,), daemon=True).start()


def _update(idle):
    try:
        while not idle():
            if STOP.wait(3):
                return
        for row in list(ROWS):
            found, mine = NEWER["found"].get(row["id"]), STATE[row["id"]]
            if not found or not _installed(row):
                continue
            mine.update(state="working", done=0, total=0, note="")
            try:
                _install(row | found, test=True)
            except InterruptedError:
                return
            except Exception as error:
                NEWER["refused"][row["id"]] = found
                mine.update(state="ready", note=f"{found['version']} was tried and the old version stays. {error}")
                if "tool" in row:  # these are replaced where they are
                    try:
                        _install(row)
                    except ValueError as trouble:
                        mine.update(state="failed", note=str(trouble))
            else:
                _take(row, found)
                mine.update(state="ready")
            del NEWER["found"][row["id"]]
            _remember()
    finally:
        UPDATING.release()


def start():
    """Fetch what is missing, three at a time, while the app is already in use."""
    STOP.clear()
    try:
        NEWER.update(json.loads((BOX / "newer.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    for i, row in enumerate(ROWS):
        taken = NEWER["taken"].get(row["id"])
        if taken and taken["instead"] == _pin(row):  # an updated app brings its own, newer than this
            ROWS[i] = row | taken["row"]
    for rest in BOX.glob(".*-*-*"):
        if time.time() - rest.stat().st_mtime > 3600:  # left by a service that was stopped in the middle
            shutil.rmtree(rest, ignore_errors=True)
    for row in ROWS:
        ok, why = _supported(row)
        if not ok:
            STATE[row["id"]].update(state="unsupported", note=why)
        elif _installed(row):
            STATE[row["id"]].update(state="ready")
        else:
            Thread(target=_keep, args=(row,), daemon=True).start()
    Thread(target=_look, daemon=True).start()


def rows():
    """What people see: every tool under its own name, with what it is for."""
    out = [{k: row[k] for k in ("id", "title", "label", "name", "disk")} | STATE[row["id"]] | {"newer": NEWER["found"].get(row["id"], {}).get("version", "")} for row in ROWS]
    return [r | {"disk": 0} if r["state"] == "unsupported" else r for r in out]


def environment(env):
    """The same environment with the tools on PATH, and with their caches where uninstalling finds them."""
    folders = dict.fromkeys(str(program.parent) for row in ROWS if "home" not in row and _installed(row) and (program := _program(row)))
    for row in ROWS:
        if "home" in row and _installed(row):  # it brings libraries that would get in the way of other programs, so it is named here instead of on PATH
            env = env | {row["home"]: str(BOX / row["id"] / row["downloads"][SYSTEM].get("root", ""))}
        if (extra := row.get("downloads", {}).get(SYSTEM, {}).get("beside")) and _installed(row):  # what gmsh expects of a Linux desktop and some lack
            env = env | {"LD_LIBRARY_PATH": os.pathsep.join(filter(None, [env.get("LD_LIBRARY_PATH"), str(BOX / row["id"] / extra)]))}
    spice = next((BOX / row["id"] / row["downloads"][SYSTEM]["ngspice"] for row in ROWS if "ngspice" in row.get("downloads", {}).get(SYSTEM, {}) and _installed(row)), None)
    if spice:
        env = env | {"KELVIN_NGSPICE": str(spice)}  # ovspice.py uses it too
    return env | {"PATH": os.pathsep.join([*OURS, *folders, env.get("PATH", "")]), "KELVIN_CACHE_DIR": str(CACHE / "kelvin"), "KICAD_CACHE_HOME": str(CACHE / "kicad"),
                  "WARP_CACHE_PATH": str(CACHE / "warp"), "MPLCONFIGDIR": str(CACHE / "matplotlib")}


def instructions():
    """What an agent is told about the tools that are ready now."""
    lines, others = [], []
    for row in filter(_installed, ROWS):
        folder = BOX / row["id"]
        if "use" in row:
            lines.append("- " + row["use"].replace("{kit}", KIT.as_posix()).replace("{folder}", folder.as_posix()))
        if "skills" in row:
            offered = {name for stage in row.get("when", {}).values() for name in stage}
            names = sorted(p.parent.name for p in _skills(row).glob("*/SKILL.md") if p.parent.name not in offered)
            if names:
                others.append(f"  {_skills(row).as_posix()}/NAME/SKILL.md: {', '.join(names)}")
    if others:
        lines.append("- Every turn names the skills that suit it. These are for special goals; most need a trained model, a machine or an account:\n" + "\n".join(others))
    return "".join(line + "\n" for line in lines)


def _skills(row):
    """Where a tool's skills are: in what its makers publish, or written by us when they have none."""
    return BOX / row["id"] / row["skills"] if "skills" in row else KIT / "skills"


def skills(stage):
    """The skills worth opening in one stage, each with what it is for. A bare list of names was never opened by any agent."""
    found = [f"- {path.as_posix()}: {when}" for row in filter(_installed, ROWS) for name, when in row.get("when", {}).get(stage, {}).items()
             if (path := _skills(row) / name / "SKILL.md").is_file()]
    return "" if not found else """

Skills for this turn: tested procedures with scripts, written by engineers. Go through this list before you start. Open the file of
each one that fits a part of this work and follow it, unless it contradicts your rules (uv, never pip; write only in this folder).
Leave the others closed.
""" + "\n".join(found)
