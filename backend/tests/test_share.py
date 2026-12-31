import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import psutil

from backend import share

BIG = "import time; block = bytearray(400_000_000)\nend = time.monotonic() + {}\nwhile time.monotonic() < end: time.sleep(.01)"


class Share(unittest.TestCase):
    def start(self, seconds, **kwargs):
        proc = subprocess.Popen([sys._base_executable, "-c", BIG.format(seconds)], **kwargs)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        return proc

    def test_part(self):
        def part(before=.5, idle=0, free=8e9, heat=60):
            with patch.object(share, "THERE", .5), patch.object(share, "_idle", lambda: idle), patch.object(share, "_heat", lambda: heat), \
                    patch.object(share.psutil, "virtual_memory", lambda: type("M", (), {"available": free})):
                return share.part(before)
        self.assertEqual(part(), .5)
        self.assertEqual(part(before=1.0), .5)
        self.assertEqual(part(idle=None, heat=None), .5)  # nothing known: be polite
        self.assertEqual(part(idle=9999, free=0, heat=90), 1)  # nobody there
        self.assertEqual(part(free=1e8), share.TIGHT)
        self.assertLess(part(before=.4, heat=80), .4)
        self.assertEqual(part(before=share.TIGHT, heat=99), share.TIGHT)  # slow, never still
        self.assertGreater(part(before=.2), .2)
        self.assertEqual(part(before=.3, heat=share.WARM - 1), .3)

    def test_solver_rests_and_its_limit_waits(self):
        proc, agent = self.start(30), self.start(30)
        watch = share.Watch(lambda: [proc.pid], lambda: [agent.pid])
        with patch.object(share, "part", lambda before=1: .25), patch.object(share, "_behind") as behind:
            time.sleep(1)
            watch.start()
            try:
                seen = set()
                with self.assertRaises(subprocess.TimeoutExpired):
                    began = time.monotonic()
                    while time.monotonic() - began < 3:
                        seen.add((psutil.Process(proc.pid).status(), psutil.Process(agent.pid).status()))
                        time.sleep(.02)
                    watch.wait(proc, 1)
                took = time.monotonic() - began - 3
            finally:
                watch.over.set()
                watch.join()
        self.assertEqual(seen, {("running", "running"), ("stopped", "running")})  # the agent's own is never paused
        self.assertEqual(behind.call_count, 2)
        self.assertGreater(took, 2)  # one second of work at a quarter of the time
        self.assertNotEqual(psutil.Process(proc.pid).status(), "stopped")

    def test_paused_solver_of_a_killed_service_wakes(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            proc = self.start(30, cwd=folder)
            other = self.start(30)
            for p in (proc, other):
                psutil.Process(p.pid).suspend()
            share.free(folder)
            self.assertNotEqual(psutil.Process(proc.pid).status(), "stopped")
            self.assertEqual(psutil.Process(other.pid).status(), "stopped")
            psutil.Process(other.pid).resume()
            proc.kill()
            proc.wait()


if __name__ == "__main__":
    unittest.main()
