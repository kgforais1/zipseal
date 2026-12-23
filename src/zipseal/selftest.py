"""A headless end-to-end check of this installation (`--self-test`).

Creates a small synthetic tree, archives it in four shapes (plain, split,
hidden names, manifest), reopens every part and compares the decrypted bytes
in memory, all inside a temporary folder that is removed afterwards. Nothing is
written outside it, and the password is random and never printed.

Run by the command line (`zipseal --self-test`) and by the frozen window
(`zipseal-gui --self-test`, which also proves Tk is bundled).
"""

from __future__ import annotations

import io
import os
import secrets
import sys
import tempfile
from pathlib import Path

from stream_unzip import stream_unzip

from zipseal import plan
from zipseal.errors import EXIT_WRITE
from zipseal.job import run_job
from zipseal.options import Options
from zipseal.passwords import Password
from zipseal.pipeline import MANIFEST_NAME

OK_LINE = "zipseal: self-test ok"
FAIL_LINE = "zipseal: self-test failed: {reason}"

# Full of bytes a text-mode read would mangle.
BINARY = bytes(range(256))
# Incompressible, so the part written is about the entry's size and the cap
# below really forces a split; the check compares what it wrote either way.
BIG = os.urandom(100_000)
BIGGER = os.urandom(76_800)
CAP = 150_000  # above the biggest entry, below the biggest two together


def _write_tree(root: Path) -> dict[str, bytes]:
    files = {
        "hello.txt": b"hello\r\n",
        "binary.bin": BINARY,
        "big.bin": BIG,
        "bigger.bin": BIGGER,
        "café/日本.txt": b"unicode",
    }
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (root / "empty").mkdir()
    return files


def _variants(work: Path) -> list[tuple[str, Options]]:
    def options(label: str, **extra) -> Options:
        return Options(
            paths=[work / "input"],
            output=work / "out" / label / "bundle.zip",
            **extra,
        )

    return [
        ("plain", options("plain")),
        ("split", options("split", max_size=CAP)),
        ("hide-names", options("hide-names", hide_names=True)),
        ("manifest", options("manifest", manifest=True)),
    ]


def _parts(output: Path) -> list[Path]:
    return sorted(p for p in output.parent.iterdir() if p.suffix == ".zip")


def _members(parts: list[Path], password: str, hide_names: bool) -> dict[str, bytes]:
    """Every member, decrypted in memory; the inner zip for hidden names."""
    found: dict[str, bytes] = {}
    for part in parts:
        for name, _, chunks in stream_unzip([part.read_bytes()], password=password.encode()):
            payload = b"".join(chunks)
            if hide_names:
                if name.decode() != plan.OUTER_NAME:
                    raise RuntimeError("the hidden-names part is not one payload")
                for inner, _, inner_chunks in stream_unzip([payload]):
                    found[inner.decode()] = b"".join(inner_chunks)
            else:
                found[name.decode()] = payload
    return found


def _check_variant(label: str, options: Options, password: str, expected: dict) -> None:
    options.output.parent.mkdir(parents=True, exist_ok=True)
    code = run_job(
        options,
        lambda _options: Password(password),
        warn=io.StringIO(),
        password_out=io.StringIO(),
    )
    if code != 0:
        raise RuntimeError(f"{label}: exit {code}")
    parts = _parts(options.output)
    if not parts:  # every shape ends in .zip, single part included
        raise RuntimeError(f"{label}: no output")
    if label == "split":
        if len(parts) <= 1:
            raise RuntimeError("split produced one part")
    found = _members(parts or [options.output], password, options.hide_names)
    files = {
        name: data
        for name, data in found.items()
        if not name.endswith("/") and name != MANIFEST_NAME
    }
    # The input folder's name is the archive root, so it prefixes every entry.
    want = {f"input/{name}": data for name, data in expected.items()}
    if files != want:
        raise RuntimeError(f"{label}: contents differ")
    if "input/empty/" not in found:
        raise RuntimeError(f"{label}: no empty folder entry")
    if label == "manifest":
        manifest = found[MANIFEST_NAME].decode()
        for name in want:
            if name not in manifest:
                raise RuntimeError(f"manifest misses {name}")


def check(*, check_tk: bool) -> None:
    """Raise on the first failure."""
    password = secrets.token_urlsafe(24)
    with tempfile.TemporaryDirectory(prefix="zipseal-selftest-") as folder:
        work = Path(folder)
        expected = _write_tree(work / "input")
        for label, options in _variants(work):
            _check_variant(label, options, password, expected)
    if check_tk:
        import tkinter

        if tkinter.TkVersion < 8.6:
            raise RuntimeError(f"Tk {tkinter.TkVersion} is too old")


def main(*, check_tk: bool = False) -> int:
    """Run the check, print one line, and return the exit code."""
    try:
        check(check_tk=check_tk)
    except Exception as exc:  # no traceback: one line and an exit code
        reason = " ".join(str(exc).split()) or type(exc).__name__
        print(FAIL_LINE.format(reason=reason), file=sys.stderr)
        return EXIT_WRITE
    print(OK_LINE)
    return 0
