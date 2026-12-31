"""Leaves the computer to its owner while solvers run.

A solver takes all of the graphics card it can get, and a browser needs that card too. So while somebody is at the computer
(or a film plays) solvers stand at the back of its queue and rest part of the time, longer when the card gets hot, because a hot
laptop slows everything on it. When nobody is there they get everything. With little memory left they nearly stand still.

    uv run --project backend python -m backend.share COMMAND ...     run anything that way
"""

import ctypes
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

# How much of the time solvers work while the owner is there, in percent. 100 turns it off.
THERE = min(max(float(os.environ.get("OPENVERTICAL_SHARE") or 50) / 100, 0.05), 1.0)
TIGHT = 0.1
LEAVE = min(2.0e9, psutil.virtual_memory().total / 8)  # bytes that stay free for everything else
WARM = 75  # degrees the card may reach while the owner is there; laptops slow down at 85 to 87
AWAY = 300  # seconds without a key or the mouse
BEAT = 0.5
GONE = (psutil.Error, OSError)


def _idle():
    """Seconds since the last key or mouse move, 0 while something keeps the screen on, such as a film, or None if unknown."""
    try:
        if os.name == "nt":
            state, last = ctypes.c_ulong(), (ctypes.c_uint * 2)(8, 0)
            if ctypes.windll.powrprof.CallNtPowerInformation(16, None, 0, ctypes.byref(state), 4) == 0 and state.value & 2:
                return 0.0
            if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last)):
                return None
            return ((ctypes.windll.kernel32.GetTickCount() - last[1]) & 0xFFFFFFFF) / 1000
        if sys.platform == "darwin":
            say = lambda *a: subprocess.run(a, capture_output=True, text=True, timeout=5).stdout
            if any(line.split()[-1] == "1" for line in say("pmset", "-g", "assertions").splitlines() if "PreventUserIdleDisplaySleep" in line and len(line.split()) == 2):
                return 0.0
            return min(int(line.split("=")[-1]) for line in say("ioreg", "-c", "IOHIDSystem", "-r", "-d", "1").splitlines() if '"HIDIdleTime"' in line) / 1e9
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        pass
    return None  # shortcut: Linux counts as somebody being there, ask logind once somebody misses the speed


def _heat():
    """Degrees of the hottest NVIDIA card, or None. shortcut: other makers' cards are not read, add theirs when one runs hot."""
    try:
        nvml = ctypes.CDLL("nvml.dll" if os.name == "nt" else "libnvidia-ml.so.1")
        if nvml.nvmlInit_v2():
            return None
        count, card, value, found = ctypes.c_uint(), ctypes.c_void_p(), ctypes.c_uint(), []
        nvml.nvmlDeviceGetCount_v2(ctypes.byref(count))
        for i in range(count.value):
            if not nvml.nvmlDeviceGetHandleByIndex_v2(i, ctypes.byref(card)) and not nvml.nvmlDeviceGetTemperature(card, 0, ctypes.byref(value)):
                found.append(value.value)
        nvml.nvmlShutdown()
        return max(found, default=None)
    except (OSError, AttributeError):
        return None


def part(before=THERE):
    """The part of the time solvers may work now, given the part they had until now."""
    idle = _idle()
    if THERE >= 1 or idle is not None and idle > AWAY:
        return 1.0
    if psutil.virtual_memory().available < LEAVE:
        return TIGHT
    heat = _heat()
    if heat is not None and heat > WARM:
        return max(TIGHT, min(before, THERE) * 0.85)
    return min(THERE, before * 1.1) if heat is None or heat < WARM - 4 else min(THERE, before)


def free(folder):
    """Wake solvers that a service left paused when it was killed. Their folder tells whose they are."""
    folder = Path(folder).resolve()  # a Mac names its folders in two ways
    for proc in psutil.process_iter():
        try:
            if proc.status() == psutil.STATUS_STOPPED and Path(proc.cwd()).resolve().is_relative_to(folder):
                proc.resume()
        except GONE:
            pass


def _behind(proc):
    """Behind every other program: on the graphics card, and the first to give memory back. Other systems have no such switch."""
    if os.name != "nt":
        return
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(kernel.OpenProcess(0x0600, False, proc.pid))  # set and query information
    if handle:
        ctypes.WinDLL("gdi32").D3DKMTSetProcessSchedulingPriorityClass(handle, 0)  # idle
        kernel.SetProcessInformation(handle, 0, ctypes.byref(ctypes.c_ulong(1)), 4)  # memory priority: very low
        kernel.CloseHandle(handle)


class Watch(threading.Thread):
    """Paces the solvers under the processes that `roots()` names. Those under `others()` only go to the back of the queue: an agent
    waits for them and would take a pause for a hang."""

    def __init__(self, roots, others=tuple):
        super().__init__(daemon=True, name="share")
        self.others, self.queued = others, set()
        self.roots, self.known, self.rested, self.over = roots, {}, 0.0, threading.Event()

    def _solvers(self):
        """Whatever under the roots is big. The rest is not worth a pause."""
        found, seen, paced = {}, set(), list(self.roots())
        for root in dict.fromkeys([*paced, *self.others()]):
            try:
                tree = [psutil.Process(root)]
                tree += tree[0].children(recursive=True)
            except GONE:
                continue
            for proc in tree:
                try:
                    proc = self.known.get(proc, proc)
                    memory = proc.memory_info()
                    if proc not in self.queued and getattr(memory, "private", memory.rss) < 3e8:
                        continue
                    if proc not in self.queued:
                        _behind(proc)
                    seen.add(proc)
                    if root in paced:
                        found[proc] = proc
                except GONE:
                    continue
        self.known, self.queued = found, seen

    def _all(self, what):
        for proc in self.known:
            try:
                getattr(proc, what)()
            except GONE:
                pass

    def run(self):
        looked, now = -9.0, 1.0
        while not self.over.is_set():
            if time.monotonic() - looked > 3:
                self._solvers()
                looked, now = time.monotonic(), part(now) if self.known else 1.0
            if now >= 1:
                self.over.wait(1)
                continue
            self.over.wait(BEAT * now)
            began = time.monotonic()
            try:
                self._all("suspend")
                self.over.wait(BEAT * (1 - now))
            finally:
                self._all("resume")
            self.rested += time.monotonic() - began

    def wait(self, proc, seconds):
        """proc.wait, but the time it had to rest does not count."""
        until, before = time.monotonic() + seconds, self.rested
        while True:
            left = until + self.rested - before - time.monotonic()
            if left <= 0:
                raise subprocess.TimeoutExpired(proc.args, seconds)
            try:
                return proc.wait(timeout=min(left, 2))
            except subprocess.TimeoutExpired:
                continue


if __name__ == "__main__":
    low = {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS} if os.name == "nt" else {"preexec_fn": lambda: os.nice(10)}
    child = subprocess.Popen(sys.argv[1:], **low)
    watch = Watch(lambda: [child.pid])
    watch.start()
    try:
        code = child.wait()
    finally:
        watch.over.set()
        watch.join()
    sys.exit(code)
