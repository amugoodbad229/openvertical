# /// script
# requires-python = ">=3.11"
# dependencies = ["opencv-python-headless>=5.1", "cv2-enumerate-cameras>=1.4"]
# ///
"""USB cameras of a robot: one thread each, the newest picture of each, opened again when a cable comes loose.

The app starts this while somebody looks at the cameras and ends it afterwards, so that no camera stays on. On stdin come lines
of JSON that say which camera is where: {"left": {"device": ID, "rotate": 90, "fixed": {...}}, ...}. On stdout go packets, each
with HEAD in front: words as JSON (place 0), or a JPEG with the place it shows and the moment it was taken (time.monotonic).
"""

import json
import os
from pathlib import Path
import struct
import sys
import threading
import time

HEAD = struct.Struct("<BdI")  # place, moment, length
PLACES = ("left", "overhead", "right")
SIZE, RATE = (640, 480), 30
OUT = threading.Lock()


def packet(place, at, data):
    return HEAD.pack(place, at, len(data)) + data


def packets(stream):
    """(place, moment, data) until the other side ends."""
    while len(head := stream.read(HEAD.size)) == HEAD.size:
        place, at, length = HEAD.unpack(head)
        data = stream.read(length)
        if len(data) < length:
            return
        yield place, at, data


def tell(place, at, data):
    with OUT:
        sys.stdout.buffer.write(packet(place, at, data))
        sys.stdout.buffer.flush()


def say(**words):
    tell(0, time.monotonic(), json.dumps(words).encode())


def way():
    import cv2
    return {"win32": cv2.CAP_DSHOW, "darwin": cv2.CAP_AVFOUNDATION}.get(sys.platform, cv2.CAP_V4L2)


def devices():
    """The cameras by their USB port, which stays the same when others are plugged in: [(id, name, number)]."""
    from cv2_enumerate_cameras import enumerate_cameras
    ports = {os.path.realpath(p): str(p) for p in Path("/dev/v4l/by-path").glob("*-video-index0")} if sys.platform == "linux" else {}
    found = {}
    for c in enumerate_cameras(way()):
        path = c.path or c.name
        if ports and path not in ports:
            continue  # the second entry that Linux makes for a camera has no pictures
        found.setdefault(ports.get(path, path), (c.name, c.index))
    return [(key, *told) for key, told in found.items()]


def fix(cap, fixed):
    """Holds exposure, gain and white balance still. `True`: at what they are now. Returns what they are held at."""
    import cv2
    on, off = (3, 1) if sys.platform == "linux" else (1, 0)  # the numbers of V4L2, and those of DirectShow
    own = {"exposure": cv2.CAP_PROP_EXPOSURE, "gain": cv2.CAP_PROP_GAIN, "white": cv2.CAP_PROP_WB_TEMPERATURE}
    if not fixed:
        cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, on), cap.set(cv2.CAP_PROP_AUTO_WB, 1), cap.set(cv2.CAP_PROP_AUTOFOCUS, 1)
        return None
    want = {k: cap.get(p) for k, p in own.items()} if fixed is True else fixed
    if not cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, off):
        raise ValueError("This camera does not let its exposure be fixed.")
    cap.set(cv2.CAP_PROP_AUTO_WB, 0), cap.set(cv2.CAP_PROP_AUTOFOCUS, 0)
    for name, value in want.items():
        cap.set(own[name], value)
    if abs(cap.get(cv2.CAP_PROP_EXPOSURE) - want["exposure"]) > max(1, abs(want["exposure"]) * 0.05):
        raise ValueError("This camera did not keep the exposure it was given.")
    return want


def start(device):
    import cv2
    number = next((n for key, _, n in devices() if key == device), None)
    if number is None:
        return None
    cap = cv2.VideoCapture(number, way())
    for what, value in ((cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG")), (cv2.CAP_PROP_FRAME_WIDTH, SIZE[0]), (cv2.CAP_PROP_FRAME_HEIGHT, SIZE[1]), (cv2.CAP_PROP_FPS, RATE)):
        cap.set(what, value)  # three cameras on one USB port fit only when each one packs its pictures
    return cap if cap.isOpened() else cap.release()


def follow(place, wanted):
    """The pictures of one place, whichever camera is chosen for it."""
    import cv2
    cap = device = held = None
    while True:
        want = wanted.get(PLACES[place - 1]) or {}
        if cap and want.get("device") != device:
            cap = cap.release()
        device = want.get("device")
        if not device:
            time.sleep(0.1)
            continue
        if not cap:
            cap, held = start(device), None
            if not cap:
                time.sleep(1)
                continue
        ok, picture = cap.read()
        at = time.monotonic()
        if not ok:
            cap = cap.release()  # the cable came loose: try again
            continue
        if want.get("fixed") != held:  # after the first picture, as some cameras forget it when they start
            held = want.get("fixed")
            try:
                got = fix(cap, held)
                if held is True:
                    say(fixed=got, place=PLACES[place - 1])
            except ValueError as e:
                say(fixed=None, place=PLACES[place - 1], error=str(e))
        if turn := want.get("rotate"):
            picture = cv2.rotate(picture, {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}[turn])
        # shortcut: every picture is packed once more; hand on the camera's own JPEG when someone needs more than 100 a second.
        tell(place, at, cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes())


def main():
    wanted, said = {}, None

    def listen():
        for line in sys.stdin:
            wanted.update(json.loads(line))
        os._exit(0)  # the app is gone, or nobody looks any more
    threading.Thread(target=listen, daemon=True).start()
    for place in range(1, len(PLACES) + 1):
        threading.Thread(target=follow, args=(place, wanted), daemon=True).start()
    while True:
        if (found := [{"id": key, "name": name} for key, name, _ in devices()]) != said:
            say(devices=found)
            said = found
        time.sleep(2)


if __name__ == "__main__":
    main()
