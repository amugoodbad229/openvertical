"""Whether a newer version of the desktop app has been published. Asks GitHub at most every six hours."""

import json
import os
import re
import sys
import time
from urllib.request import Request, urlopen

FEED = "https://api.github.com/repos/amugoodbad229/openvertical/releases/latest"
PACKAGE = {"win32": "-setup.exe", "darwin": ".dmg"}.get(sys.platform, ".deb")
_SEEN = {"at": -9e9, "release": {}}


def _version(text):
    """(1, 2, 0) for "v1.2.0"; None for a release that is not a version of the app."""
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(text or ""))
    return tuple(map(int, found.groups())) if found else None


def _latest():
    if time.monotonic() - _SEEN["at"] > 6 * 3600:
        _SEEN["at"] = time.monotonic()  # offline is not worth asking again soon either
        try:
            with urlopen(Request(FEED, headers={"User-Agent": "desktop-app"}), timeout=8) as answer:
                _SEEN["release"] = json.load(answer)
        except (OSError, ValueError):
            pass
    return _SEEN["release"]


def newer():
    mine = _version(os.environ.get("OPENVERTICAL_VERSION"))  # set by the desktop app; a checkout updates with git
    if not mine:
        return None
    release = _latest()
    found = _version(release.get("tag_name"))
    if not found or found <= mine:
        return None
    files = [a["browser_download_url"] for a in release.get("assets") or [] if a["name"].endswith(PACKAGE)]
    return {"version": ".".join(map(str, found)), "url": files[0] if files else release["html_url"]}
