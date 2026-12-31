# /// script
# requires-python = ">=3.11"
# dependencies = ["opencv-python-headless>=5.1", "cv2-enumerate-cameras>=1.4"]
# ///
"""USB cameras that are not there, for tests and pictures of the app: `fake_cameras.py FOLDER`, one folder of JPEGs for each
camera, played again and again. A camera is unplugged for as long as its folder holds a file named "unplugged"."""

from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).parents[1] / "agent_kit"))
import cv2
import ovcamera

ROOT = Path(sys.argv[1])


class Camera:
    def __init__(self, folder):
        self.folder, self.files, self.set_, self.next = folder, sorted(folder.glob("*.jpg")), {cv2.CAP_PROP_EXPOSURE: -6.0}, time.monotonic()

    def read(self):
        self.next = max(self.next + 1 / ovcamera.RATE, time.monotonic())
        time.sleep(max(0, self.next - time.monotonic()))
        if (self.folder / "unplugged").exists():
            return False, None
        return True, cv2.imread(str(self.files[int(time.monotonic() * 10) % len(self.files)]))

    def get(self, what):
        return self.set_.get(what, 0.0)

    def set(self, what, value):
        self.set_[what] = value
        return "no exposure" not in self.folder.name

    def release(self):
        return None


here = lambda: [d for d in sorted(ROOT.iterdir()) if d.is_dir() and not (d / "unplugged").exists()]
ovcamera.devices = lambda: [(d.name, d.name.split(" at ")[0], i) for i, d in enumerate(here())]
ovcamera.start = lambda device: next((Camera(d) for d in here() if d.name == device), None)
ovcamera.main()
