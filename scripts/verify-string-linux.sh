#!/bin/sh
# Invoked inside the uv Linux container. Keep test fixtures on the native
# filesystem; copy only completed receipts onto the Windows bind mount.
set -eu
apt-get update -qq
apt-get install -y -qq git >/dev/null
git config --global --add safe.directory /vendor/String
work=$(mktemp -d)
git -c core.autocrlf=false clone --shared /vendor/String "$work/source"
cd "$work/source"
git rev-parse HEAD > /out/source-commit.txt

uv run --no-project --python 3.11 python -B tasks/validate_repository.py > /out/repository.log 2>&1
uv run --no-project --python 3.11 python -B -m unittest discover -s tasks > /out/tasks.log 2>&1

# Make the existing same-size rewrite test independent of filesystem clock
# resolution. This edits only the disposable test fixture, not STRING code.
uv run --no-project --python 3.11 python -B - <<'PY'
from pathlib import Path

test = Path("String_Agent/tests/test_event_log.py")
source = test.read_text()
before = '            original = self.source.read_bytes()\n            self.source.write_bytes(b"x" * len(original))\n'
after = ('            import os\n'
         '            stamp = self.source.stat()\n'
         + before
         + '            os.utime(self.source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000_000))\n')
if source.count(before) != 1:
    raise SystemExit("STRING test fixture changed; review the timestamp correction.")
test.write_text(source.replace(before, after))
PY

set +e
uv run --no-project --python 3.11 --with mujoco==3.7.0 --with scipy --with pyyaml \
    python -B String_Agent/scripts/validate.py --out "$work/validation" > /out/agent.log 2>&1
status=$?
set -e
cp "$work/validation/validation.json" "$work/validation/tests.txt" /out/
exit "$status"
