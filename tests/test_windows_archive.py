"""End-to-end archive tests on Windows, through the Windows backend.

Slice 4 of the port: creating, verifying and publishing parts must hold the
same guarantees as on POSIX. Run by the `check-windows` job.
"""

# The Windows-only names are defined under a platform guard.
# pyright: reportPossiblyUnboundVariable=false

from __future__ import annotations

import io
import os
import stat
import sys
from pathlib import Path

import pytest
from helpers import archive, args_for, collect_for, extract, leftovers
from stream_unzip import stream_unzip

from zipseal.errors import WriteError
from zipseal.passwords import Password
from zipseal.pipeline import write_archive

if sys.platform == "win32":
    from zipseal.fs_windows import WindowsBackend

pytestmark = [
    pytest.mark.windows,
    pytest.mark.skipif(sys.platform != "win32", reason="Windows only"),
]


@pytest.fixture(autouse=True)
def out_dir(tmp_path: Path) -> Path:
    out = tmp_path / "out"
    out.mkdir()
    return out


@pytest.fixture
def src(tmp_path: Path) -> Path:
    source = tmp_path / "src"
    (source / "sub").mkdir(parents=True)
    (source / "a.txt").write_bytes(b"hello\n")
    (source / "sub" / "big.bin").write_bytes(os.urandom(120_000))
    (source / "sub" / "more.bin").write_bytes(os.urandom(50_000))
    (source / "sub" / "empty").mkdir()
    return source


def _inner(part: Path) -> dict[str, bytes]:
    outer = extract(part)
    assert list(outer) == ["payload.zip"]
    found: dict[str, bytes] = {}
    for name, _, chunks in stream_unzip([outer["payload.zip"]]):
        found[name.decode()] = b"".join(chunks)
    return found


def _expected(src: Path) -> dict[str, bytes]:
    return {
        f"src/{p.relative_to(src).as_posix()}": p.read_bytes()
        for p in src.rglob("*")
        if p.is_file()
    }


def _files(extracted: dict[str, bytes]) -> dict[str, bytes]:
    return {name: data for name, data in extracted.items() if not name.endswith("/")}


def test_basic_archive(src: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/b.zip"
    archive([src], out)
    assert _files(extract(out)) == _expected(src)
    assert leftovers(out.parent) == []


def test_split_archive(src: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/b.zip"
    # Every entry must fit an empty part, so the cap exceeds the 120 KB file.
    parts = archive([src], out, "--max-size", "140000")
    assert len(parts) > 1
    merged: dict[str, bytes] = {}
    for part in sorted(out.parent.iterdir()):
        merged.update(_files(extract(part)))
    assert merged == _expected(src)


def test_hide_names_archive(src: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/b.zip"
    archive([src], out, "--hide-names")
    assert _files(_inner(out)) == _expected(src)


def test_no_clobber(src: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/b.zip"
    archive([src], out)
    before = out.read_bytes()
    with pytest.raises(WriteError):
        archive([src], out)
    assert out.read_bytes() == before


def test_force_replaces_and_keeps_no_backup(src: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/b.zip"
    archive([src], out)
    (src / "a.txt").write_bytes(b"changed\n")
    archive([src], out, "--force")
    assert _files(extract(out))["src/a.txt"] == b"changed\n"
    assert [p.name for p in out.parent.iterdir() if "zipseal-backup" in p.name] == []


def test_force_over_a_read_only_part(src: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/b.zip"
    archive([src], out)
    os.chmod(out, stat.S_IREAD)
    archive([src], out, "--force")
    assert _files(extract(out)) == _expected(src)
    assert [p.name for p in out.parent.iterdir() if "zipseal-backup" in p.name] == []


def test_force_rollback_restores_the_old_parts(
    src: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure while publishing the second part restores the old ones."""
    out = tmp_path / "out/b.zip"
    archive([src], out, "--max-size", "140000")
    old = {p.name: p.read_bytes() for p in out.parent.iterdir()}
    assert len(old) > 1

    real_link = WindowsBackend.link
    calls = {"n": 0}

    def failing(self, source, target):  # type: ignore[no-untyped-def]
        if Path(target).name.startswith("b"):  # a final part, not the probe
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError(28, "No space left on device")
        real_link(self, source, target)

    monkeypatch.setattr(WindowsBackend, "link", failing)
    with pytest.raises(WriteError):
        archive([src], out, "--max-size", "140000", "--force")
    assert {p.name: p.read_bytes() for p in out.parent.iterdir()} == old


def test_publication_is_a_hardlink(
    src: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The final name is the same file as the temp, not a copy."""
    recorded: list[tuple[int, int]] = []
    real_link = WindowsBackend.link
    out = tmp_path / "out/b.zip"

    def record(self, source, target):  # type: ignore[no-untyped-def]
        real_link(self, source, target)
        # The preflight hardlink probe links too, so only count the final part.
        if Path(target).name == out.name:
            recorded.append((os.stat(source).st_ino, os.stat(target).st_ino))

    monkeypatch.setattr(WindowsBackend, "link", record)
    options = args_for([src], out)
    with collect_for(options) as c:
        write_archive(options, c, lambda _: Password("generated-password"), err=io.StringIO())
    assert recorded, "publish never linked"
    assert all(temp == final for temp, final in recorded)


def test_output_inside_input_is_skipped(src: Path) -> None:
    out = src / "bundle.zip"
    archive([src], out)
    assert "src/bundle.zip" not in extract(out)


def test_long_output_path(src: Path, tmp_path: Path) -> None:
    deep = tmp_path
    for i in range(12):
        deep = deep / f"output-part-{i:02d}"
        deep.mkdir()
    out = deep / "b.zip"
    assert len(str(out)) > 260
    archive([src], out)
    assert _files(extract(out)) == _expected(src)


def test_published_part_has_the_owner_only_dacl(src: Path, tmp_path: Path) -> None:
    import msvcrt

    from zipseal._winapi import _create_file, _wrap
    from zipseal.fs_windows import _check_dacl, _user_sid

    out = tmp_path / "out/b.zip"
    archive([src], out)
    _sid_buffer, sid = _user_sid()
    raw = _create_file(out, 0x00020000 | 0x00100000, 0x02000000)
    fd = _wrap(raw, binary=False)
    try:
        _check_dacl(msvcrt.get_osfhandle(fd), sid)  # raises unless protected and owner-only
    finally:
        os.close(fd)
