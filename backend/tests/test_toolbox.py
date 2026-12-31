from compression import zstd
import hashlib
import io
import json
import os
import subprocess
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
import zipfile

from backend import agents, toolbox

PROGRAM = "bin/thing.exe"


class Answer(io.BytesIO):
    def __init__(self, body):
        super().__init__(body)
        self.headers = {"Content-Length": str(len(body))}


class ToolboxTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.box = Path(folder.name) / "toolbox"
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as z:
            z.writestr(PROGRAM, "v1")
        self.web = {"zip": packed.getvalue()}
        self.zip = {"id": "thing", "title": "Thing", "label": "Things", "name": "Thing 1", "disk": 3, "use": "`thing` in {folder}",
                    "downloads": {toolbox.SYSTEM: {"url": "zip", "program": PROGRAM, "sha256": hashlib.sha256(self.web["zip"]).hexdigest()}}}
        self.set(self.zip)
        for name, value in {"BOX": self.box, "OURS": [], "_open": lambda url: Answer(self.web[url])}.items():
            self.enter(patch.object(toolbox, name, value))
        self.addCleanup(toolbox.STOP.clear)

    def enter(self, context):
        context.start()
        self.addCleanup(context.stop)

    def set(self, *rows):
        self.enter(patch.object(toolbox, "ROWS", list(rows)))
        self.enter(patch.object(toolbox, "_SHIPPED", {r["id"]: r for r in rows}))
        self.enter(patch.object(toolbox, "NEWER", {"at": time.time(), "found": {}, "taken": {}, "refused": {}}))
        self.enter(patch.object(toolbox, "STATE", {r["id"]: {"state": "waiting", "done": 0, "total": 0, "note": ""} for r in rows}))

    def test_every_listed_tool_is_pinned_and_says_what_it_is(self):
        rows = json.loads((Path(toolbox.__file__).with_name("toolbox.json")).read_text(encoding="utf-8"))
        self.assertEqual(len({r["id"] for r in rows}), len(rows))
        for row in rows:
            self.assertTrue(row["title"] and row["label"] and row["name"] and row["license"])
            ways = [k for k in ("downloads", "tool", "repo", "libraries") if k in row]
            self.assertEqual(len(set(ways) - {"libraries"} or ways), 1, row["id"])  # files may need libraries beside them
            self.assertTrue({"downloads": lambda: all(len(d["sha256"]) == 64 for d in row["downloads"].values()), "tool": lambda: "==" in row["tool"],
                             "repo": lambda: len(row["commit"]) == 40, "libraries": lambda: True}[ways[0]](), row["id"])

    def test_a_tool_arrives_once_and_agents_hear_of_it_only_then(self):
        self.assertEqual(toolbox.instructions(), "")
        toolbox._keep(self.zip)
        self.assertEqual(toolbox.rows()[0]["state"], "ready")
        self.assertIn((self.box / "thing").as_posix(), toolbox.instructions())
        self.assertEqual(toolbox.environment({"PATH": "x"})["PATH"], os.pathsep.join([str(self.box / "thing/bin"), "x"]))
        with patch.object(toolbox, "OURS", ["ours"]):  # before an older copy of the same program
            self.assertTrue(toolbox.environment({"PATH": "x"})["PATH"].startswith("ours" + os.pathsep))
        self.web.clear()  # nothing may be fetched again
        toolbox.start()
        self.assertEqual(toolbox.rows()[0]["state"], "ready")

    def test_only_the_files_this_computer_needs_leave_the_server(self):
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as z:
            for name in ("front/a.py", "front/tests/a.py", "cpu/run", "card/run", "other/run"):
                z.writestr(name, name)
            z.writestr("huge", os.urandom(3 << 20))
        whole, asked = packed.getvalue(), []

        def serve(url, part=None):
            if not part:
                return Answer(whole)
            low, high = map(int, part.removeprefix("bytes=").split("-"))
            answer = Answer(whole[low:high + 1])
            answer.headers["Content-Range"] = f"bytes {low}-{high}/{len(whole)}"
            asked.append(high + 1 - low)
            return answer

        told = lambda *names: hashlib.sha256(b"".join(n.encode() + b"\0" + n.encode() for n in names)).hexdigest()
        own = {"url": "x.zip", "sha256": hashlib.sha256(whole).hexdigest(), "program": "cpu/run", "pick": ["front/", "cpu/"], "pick_by_gpu": {"nvidia": ["card/"]},
               "parts": {"nvidia": told("front/a.py", "cpu/run", "card/run"), "": told("front/a.py", "cpu/run")}}
        row = self.zip | {"downloads": {toolbox.SYSTEM: own}}
        files = lambda: sorted(p.relative_to(self.box / "thing").as_posix() for p in (self.box / "thing").rglob("*") if p.is_file())
        with patch.object(toolbox, "_open", serve):
            for card, there in (("nvidia", ["card/run", "cpu/run", "front/a.py"]), ("intel", ["cpu/run", "front/a.py"])):
                with patch.object(toolbox, "_gpu_vendor", lambda: card):
                    toolbox._install(row)
                    self.assertTrue(files() == there and toolbox._installed(row))
                    pinned = toolbox._pin(row)
            with patch.object(toolbox, "_gpu_vendor", lambda: "nvidia"):  # another card needs other files
                self.assertNotEqual(toolbox._pin(row), pinned)
                del own["parts"]  # a newer version: the whole is fetched and checked, the same files are kept
                toolbox._install(row)
                self.assertEqual(files(), ["card/run", "cpu/run", "front/a.py"])
                own["parts"] = {"nvidia": told("front/a.py")}
                with self.assertRaises(ValueError):
                    toolbox._install(row)
        self.assertEqual(files(), ["card/run", "cpu/run", "front/a.py"])
        self.assertLessEqual(max(asked), 3 << 20)

    def test_what_a_tool_expects_of_the_system_comes_with_it(self):
        files, package = io.BytesIO(), io.BytesIO()
        with tarfile.open(fileobj=files, mode="w") as t:
            entry = tarfile.TarInfo("lib/libthing.so.0.1")
            entry.size = 4
            t.addfile(entry, io.BytesIO(b"code"))
        with zipfile.ZipFile(package, "w") as z:
            z.writestr("pkg-thing.tar.zst", zstd.compress(files.getvalue()))
        self.web["lib"] = package.getvalue()
        extra = {"url": "lib", "sha256": hashlib.sha256(self.web["lib"]).hexdigest(), "take": {"lib/libthing.so.0.1": "spice/libthing.so"}}
        row = self.zip | {"downloads": {toolbox.SYSTEM: self.zip["downloads"][toolbox.SYSTEM] | {"also": [extra], "ngspice": "spice/libthing.so"}}}
        self.set(row)
        toolbox._install(row)
        library = self.box / "thing/spice/libthing.so"
        self.assertEqual(library.read_bytes(), b"code")
        self.assertEqual(toolbox.environment({})["KELVIN_NGSPICE"], str(library))
        self.assertFalse((self.box / "thing/.download").exists())

    def test_conda_leaves_nothing_in_the_home_folder(self):
        folder, asked = self.box / "thing", {}
        folder.mkdir(parents=True)
        (folder / "conda.exe").write_bytes(b"")
        with patch.object(toolbox.subprocess, "run", lambda *a, **k: asked.update(k["env"]) or type("Done", (), {"returncode": 0})()):
            toolbox._conda({"id": "thing"}, folder, folder / "conda.exe", ["thing=1"])
        self.assertEqual({asked[k] for k in ("HOME", "USERPROFILE", "LOCALAPPDATA", "XDG_CACHE_HOME")}, {str(toolbox.CACHE / "conda")})
        self.assertFalse((toolbox.CACHE / "conda").exists())

    def test_a_conda_tool_is_set_up_from_its_download(self):
        def run(command, **_):
            program = Path(command[command.index("-p") + 1]) / PROGRAM
            program.parent.mkdir(parents=True)
            program.write_text("v1")
            return type("Done", (), {"returncode": 0})()

        row = self.zip | {"downloads": {toolbox.SYSTEM: self.zip["downloads"][toolbox.SYSTEM] | {"program": f"env/{PROGRAM}", "conda": ["thing=1"]}}}
        self.set(row)
        with patch.object(toolbox.subprocess, "run", run):
            toolbox._install(row)
        self.assertTrue(toolbox._installed(row))
        self.assertEqual([p.name for p in (self.box / "thing").iterdir()], ["env"])

    def test_a_tool_with_libraries_of_its_own_is_named_instead_of_put_on_the_path(self):
        row = self.zip | {"home": "THING", "downloads": {toolbox.SYSTEM: self.zip["downloads"][toolbox.SYSTEM] | {"root": "bin"}}}
        self.set(row)
        toolbox._install(row)
        self.assertEqual({k: toolbox.environment({"PATH": "x"})[k] for k in ("PATH", "THING")}, {"PATH": "x", "THING": str(self.box / "thing" / "bin")})

    @unittest.skipUnless(os.name == "nt", "Windows' own tar")
    def test_folders_come_out_of_a_setup_program_without_running_it(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "a/b/bin").mkdir(parents=True)
            (Path(folder) / "a/b" / PROGRAM).write_text("v1")
            (Path(folder) / "a/b/other").write_text("not wanted")
            subprocess.run([Path(os.environ["SystemRoot"]) / "System32/tar.exe", "-cf", "x.7z", "--format=7zip", "a"], cwd=folder, check=True)
            self.web["zip"] = b"MZ setup" * 9 + (Path(folder) / "x.7z").read_bytes() + b"signature"
        row = self.zip | {"downloads": {toolbox.SYSTEM: {"url": "zip", "sha256": hashlib.sha256(self.web["zip"]).hexdigest(), "program": PROGRAM, "inside": "a/b", "keep": ["bin"]}}}
        self.set(row)
        toolbox._install(row)
        self.assertTrue(toolbox._installed(row))
        self.assertEqual([p.name for p in (self.box / "thing").iterdir()], ["bin"])

    def test_a_new_version_replaces_the_old_one(self):
        toolbox._install(self.zip)
        newer = self.zip | {"commit": "2"}
        self.assertFalse(toolbox._installed(newer))
        toolbox._install(newer)
        self.assertTrue(toolbox._installed(newer))
        self.assertEqual(sorted(p.name for p in self.box.iterdir()), ["thing", "thing.pin"])

    def test_a_newer_version_is_offered_tested_and_kept(self):
        toolbox._install(self.zip)
        found = {"commit": "2", "version": "2"}
        toolbox.NEWER["found"]["thing"] = found
        self.assertEqual(toolbox.rows()[0]["newer"], "2")
        toolbox.UPDATING.acquire()
        with patch.object(toolbox, "_test", side_effect=ValueError("It did not pass its test: 1 is not 2")):
            toolbox._update(lambda: True)
        row = toolbox.rows()[0]
        self.assertEqual((row["newer"], row["state"], toolbox._installed(self.zip)), ("", "ready", True))
        self.assertIn("the old version stays", row["note"])
        toolbox.NEWER["found"]["thing"] = found
        toolbox.UPDATING.acquire()
        with patch.object(toolbox, "_test"):
            toolbox._update(lambda: True)
        self.assertEqual(toolbox.ROWS[0]["commit"], "2")
        toolbox.ROWS[0] = self.zip  # the app is started again
        with patch.object(toolbox, "_look"):
            toolbox.start()
        self.assertEqual((toolbox.ROWS[0]["commit"], toolbox.rows()[0]["state"]), ("2", "ready"))
        toolbox.ROWS[0] = self.zip | {"commit": "3"}  # an updated app brings its own
        with patch.object(toolbox, "_look"), patch.object(toolbox, "_keep"):
            toolbox.start()
        self.assertEqual(toolbox.ROWS[0]["commit"], "3")

    def test_a_newer_version_is_found_beside_other_things_its_makers_publish(self):
        url = "https://github.com/a/b/releases/download/{0}/b-{0}-x.zip"
        row = {"id": "s", "name": "B 1-1", "downloads": {toolbox.SYSTEM: {"url": url.format("1-1"), "sha256": "0", "root": "b-1-1-x", "program": "b-1-1-x/run", "pick": ["run"], "parts": {"": "0"}}}}
        file = lambda tag, name: {"tag_name": tag, "prerelease": False, "assets": [{"name": name, "digest": "sha256:9", "browser_download_url": url.format(tag)}]}
        api = "https://api.github.com/repos/a/b/releases"
        self.web = {api + "/latest": json.dumps(file("addon-3", "addon.zip")).encode(), api + "?per_page=20": json.dumps([file("addon-3", "addon.zip"), file("1-2", "b-1-2-x.zip"), file("1-1", "b-1-1-x.zip")]).encode()}
        self.assertEqual(toolbox._newest(row), {"downloads": {toolbox.SYSTEM: {"url": url.format("1-2"), "sha256": "9", "root": "b-1-2-x", "program": "b-1-2-x/run", "pick": ["run"]}}, "name": "B 1-2", "version": "1-2"})

    def test_a_rewritten_history_is_only_news_when_something_in_it_changed(self):
        row = {"id": "s", "repo": "a/b", "commit": "old", "keep": ["World/", "LICENSE"]}
        tree = lambda sha: json.dumps({"tree": [{"type": "tree", "path": "World", "sha": sha}, {"type": "blob", "path": "README.md", "sha": sha}]}).encode()
        api = "https://api.github.com/repos/a/b/"
        self.web = {api + "commits/HEAD": json.dumps({"sha": "new", "commit": {"committer": {"date": "2026-12-25T01:00:00Z"}}}).encode(), api + "git/trees/new": tree("1"), api + "git/trees/old": tree("1")}
        self.assertIsNone(toolbox._newest(row))
        self.web[api + "git/trees/old"] = tree("0")
        self.assertEqual(toolbox._newest(row), {"commit": "new", "version": "2026-12-25"})
        del self.web[api + "git/trees/old"]
        open_ = toolbox._open
        with patch.object(toolbox, "_open", lambda url: open_(url) if url in self.web else (_ for _ in ()).throw(HTTPError(url, 404, "gone", {}, None))):
            self.assertEqual(toolbox._newest(row)["commit"], "new")

    def test_a_wrong_download_is_refused_and_the_old_tool_stays(self):
        toolbox._install(self.zip)
        self.web["zip"] += b"x"
        with self.assertRaises(ValueError):
            toolbox._install(self.zip | {"commit": "2"})
        self.assertTrue((self.box / "thing" / PROGRAM).is_file())
        self.assertEqual(sorted(p.name for p in self.box.iterdir()), ["thing", "thing.pin"])

    def test_skills_are_checked_file_by_file(self):
        body = b"---\nname: beams\n---"
        sha = hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest()
        row = {"id": "s", "title": "S", "label": "S", "name": "S", "repo": "a/b", "commit": "c", "keep": ["skills/"], "largest": 100, "skills": "skills"}
        self.set(row)
        path = "skills/beams/SKILL.md"
        self.web = {"https://raw.githubusercontent.com/a/b/c/" + path: body}
        listing = lambda sha: json.dumps({"tree": [{"type": "blob", "path": path, "size": len(body), "sha": sha}, {"type": "blob", "path": "film.mp4", "size": 5, "sha": ""}]}).encode()
        self.web["https://api.github.com/repos/a/b/git/trees/c?recursive=1"] = listing("0" * 40)
        with self.assertRaises(ValueError):
            toolbox._install(row)
        self.web["https://api.github.com/repos/a/b/git/trees/c?recursive=1"] = listing(sha)
        hiccups, open_ = [OSError("503")], toolbox._open
        self.enter(patch.object(toolbox, "_open", lambda url: (_ for _ in ()).throw(hiccups.pop()) if "raw." in url and hiccups else open_(url)))
        toolbox._install(row)
        self.assertEqual(hiccups, [])
        self.assertIn("SKILL.md: beams", toolbox.instructions())

    def test_skills_we_wrote_are_offered_once_their_tool_is_here(self):
        rows = json.loads((Path(toolbox.__file__).with_name("toolbox.json")).read_text(encoding="utf-8"))
        ours = [r for r in rows if "when" in r and "skills" not in r]
        self.assertEqual([r["id"] for r in ours], ["string", "su2", "kelvin", "opentac"])
        shipped = Path(toolbox.__file__).parents[1].joinpath("desktop", "Cargo.toml").read_text(encoding="utf-8")
        for name in {n for row in ours for stage in row["when"].values() for n in stage}:
            self.assertIn(f"service/backend/agent_kit/skills/{name}/SKILL.md", shipped)
            text = (toolbox.KIT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            self.assertTrue(text.startswith(f"---\nname: {name}\n"), name)
        row = self.zip | {"when": {"design": {"kelvin-layout": "a board"}}}
        self.set(row)
        self.assertEqual(toolbox.skills("design"), "")
        toolbox._install(row)
        self.assertIn("agent_kit/skills/kelvin-layout/SKILL.md: a board", toolbox.skills("design"))
        self.assertEqual(agents._SKILL.search(toolbox.skills("design"))[1], "kelvin-layout")

    def test_a_computer_a_tool_was_not_made_for_is_told_so(self):
        self.set(self.zip | {"downloads": {"other-x64": {}}})
        toolbox.start()
        self.assertEqual(toolbox.rows()[0]["state"], "unsupported")
        self.assertEqual(toolbox.instructions(), "")

    def test_every_tool_is_shown_under_its_own_name(self):
        self.set(self.zip, self.zip | {"id": "other", "title": "Other"})
        toolbox.STATE["thing"].update(state="working", done=5, total=10)
        toolbox.STATE["other"].update(state="unsupported")
        first, second = toolbox.rows()
        self.assertEqual((first["title"], first["disk"], first["state"], first["done"], first["total"]), ("Thing", 3, "working", 5, 10))
        self.assertEqual((second["title"], second["disk"]), ("Other", 0))  # takes no room on this computer

    def test_os_and_gpu_select_matching_tools_and_libraries(self):
        nv_only = self.zip | {"id": "nv", "downloads": {"win32-x64": {}}, "only": {"os": ["win32-x64"], "gpu": ["nvidia"]}}
        ml = {
            "id": "ml", "title": "ML", "label": "ML", "name": "ML", "disk": 10, "python": "3.14",
            "libraries": ["numpy"],
            "libraries_by_system": {"darwin-arm64": ["pyobjc-framework-Metal"]},
            "libraries_by_gpu": {"win32-x64+gpu": ["onnxruntime-directml"], "linux-x64+nvidia": ["onnxruntime-gpu"], "default": ["onnxruntime"]},
        }
        with patch.object(toolbox, "SYSTEM", "win32-x64"), patch.object(toolbox, "_gpu_vendor", lambda: "amd"):
            self.assertFalse(toolbox._supported(nv_only)[0])
            self.assertEqual(toolbox._libraries(ml), ["numpy", "onnxruntime-directml"])
        with patch.object(toolbox, "SYSTEM", "win32-x64"), patch.object(toolbox, "_gpu_vendor", lambda: "nvidia"):
            self.assertTrue(toolbox._supported(nv_only)[0])
            self.assertEqual(toolbox._libraries(ml), ["numpy", "onnxruntime-directml"])
        with patch.object(toolbox, "SYSTEM", "darwin-arm64"), patch.object(toolbox, "_gpu_vendor", lambda: "apple"):
            self.assertFalse(toolbox._supported(nv_only)[0])
            self.assertEqual(toolbox._libraries(ml), ["numpy", "pyobjc-framework-Metal", "onnxruntime"])
        with patch.object(toolbox, "SYSTEM", "linux-x64"), patch.object(toolbox, "_gpu_vendor", lambda: "none"):
            self.assertEqual(toolbox._libraries(ml), ["numpy", "onnxruntime"])

    def test_xlb_is_first_class_cuda_tool_with_modal_routing(self):
        rows = {r["id"]: r for r in json.loads((Path(toolbox.__file__).with_name("toolbox.json")).read_text(encoding="utf-8"))}
        self.assertIn("xlb", rows)
        xlb_row = rows["xlb"]
        self.assertEqual(xlb_row["python"], "3.12")
        self.assertEqual(xlb_row["test"], "ovxlb.py")
        with patch.object(toolbox, "SYSTEM", "win32-x64"), patch.object(toolbox, "_gpu_vendor", lambda: "nvidia"):
            self.assertTrue(toolbox._supported(xlb_row)[0])
        with patch.object(toolbox, "SYSTEM", "win32-x64"), patch.object(toolbox, "_gpu_vendor", lambda: "amd"):
            self.assertFalse(toolbox._supported(xlb_row)[0])
        with patch.object(toolbox, "SYSTEM", "darwin-arm64"), patch.object(toolbox, "_gpu_vendor", lambda: "apple"):
            self.assertFalse(toolbox._supported(xlb_row)[0])

        import sys as _sys
        kit = str(toolbox.KIT)
        if kit not in _sys.path:
            _sys.path.insert(0, kit)
        import ovxlb

        with patch.object(ovxlb, "available", return_value={"cuda": True, "xlb_installed": True, "vram_free_gb": 5.5, "max_local_cells": 10_000_000, "modal_ready": True}):
            self.assertEqual(ovxlb.recommend_backend(4_000_000)[0], "local_cuda")
            self.assertEqual(ovxlb.recommend_backend(20_000_000)[0], "modal_cloud")
        with patch.object(ovxlb, "available", return_value={"cuda": False, "xlb_installed": False, "vram_free_gb": 0.0, "max_local_cells": 0, "modal_ready": False}):
            self.assertEqual(ovxlb.recommend_backend(4_000_000)[0], "fallback_ovair")

    def test_ovflow_gpu_is_cross_vendor_native_tool(self):
        rows = {r["id"]: r for r in json.loads((Path(toolbox.__file__).with_name("toolbox.json")).read_text(encoding="utf-8"))}
        self.assertIn("ovflow", rows)
        ovf = rows["ovflow"]
        self.assertEqual(ovf["test"], "ovflow_gpu.py")
        # Native Rust/wgpu solver supports Windows, macOS, and Linux across all GPU vendors (NVIDIA, AMD, Intel, Apple)
        for sys_id, vendor in [("win32-x64", "nvidia"), ("win32-x64", "amd"), ("win32-x64", "intel"), ("darwin-arm64", "apple"), ("linux-x64", "amd")]:
            with patch.object(toolbox, "SYSTEM", sys_id), patch.object(toolbox, "_gpu_vendor", lambda v=vendor: v):
                self.assertTrue(toolbox._supported(ovf)[0], (sys_id, vendor))


if __name__ == "__main__":
    unittest.main()
