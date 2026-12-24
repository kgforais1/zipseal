#!/usr/bin/env bash
# Smoke the built wheel through its installed entry point: version, the
# headless self-test, then a real CLI create + reopen round trip.
# Usage: scripts/smoke_wheel.sh dist/zipseal-X.Y.Z-py3-none-any.whl
set -euo pipefail

wheel=${1:?usage: smoke_wheel.sh WHEEL}
wheel=$(cd "$(dirname "$wheel")" && pwd)/$(basename "$wheel")
name=$(basename "$wheel")
echo "zipseal: wheel smoke: $name"
uvx --from "$wheel" zipseal --version
uvx --from "$wheel" zipseal --self-test

work=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/zipseal-wheel.XXXXXX")
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/input" "$work/out"
printf 'hello\r\n' > "$work/input/hello.txt"
head -c 256 /dev/urandom > "$work/input/binary.bin"
printf 'unicode' > "$work/input/café.txt"

# It is a synthetic test password, never in argv or logs (the CLI reads it from
# the environment). The reopen helper reads the same variable.
ZIPSEAL_WHEEL_TEST_PASSWORD="test-password-long"
export ZIPSEAL_WHEEL_TEST_PASSWORD
uvx --from "$wheel" zipseal "$work/input" \
  -o "$work/out/bundle.zip" --password-env ZIPSEAL_WHEEL_TEST_PASSWORD

uv run --no-project --with "$wheel" python - "$work" <<'PY'
import os
import sys
import zipfile
from pathlib import Path

from stream_unzip import stream_unzip

root = Path(sys.argv[1])
parts = sorted((root / "out").glob("bundle*.zip"))
if len(parts) != 1:
    raise SystemExit(f"wheel round trip: expected one part, got {len(parts)}")
with zipfile.ZipFile(parts[0]) as archive:
    infos = archive.infolist()
if not infos or not all(info.flag_bits & 0x01 and info.compress_type == 99 for info in infos):
    raise SystemExit("wheel round trip: archive is not AES encrypted")
found = {}
password = os.environ["ZIPSEAL_WHEEL_TEST_PASSWORD"].encode()
for name, _, chunks in stream_unzip([parts[0].read_bytes()], password=password):
    found[name.decode()] = b"".join(chunks)
expected = {
    f"input/{path.name}": path.read_bytes()
    for path in sorted((root / "input").iterdir())
}
if found != expected:
    raise SystemExit(
        f"wheel round trip differs: {sorted(found)} != {sorted(expected)}"
    )
print(f"zipseal: wheel round trip ok: {len(found)} entries")
PY
echo "zipseal: wheel smoke ok: $name (version, self-test, 3-entry round trip)"
