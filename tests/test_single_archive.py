import io
import os
import stat
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

import pytest
from helpers import BSDTAR, PASSWORD, archive, args_for, collect_for, extract, leftovers, make_tree

from zipseal.errors import VerifyError, WriteError
from zipseal.passwords import Password
from zipseal.pipeline import write_archive
from zipseal.sources import read_chunks
from zipseal.verify import verify_part
from zipseal.write import EntryRecord


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    make_tree(
        src,
        {
            "a.txt": "hello\n",
            "sub/r.bin": os.urandom(200_000),
            "sub/text.txt": "line\n" * 5000,
            "empty/": "",
            "zero.txt": "",
            "café/日本.txt": "unicode",
        },
    )
    (tmp_path / "out").mkdir()
    return src


def records_of(path: Path, password: str = PASSWORD) -> list[EntryRecord]:
    import hashlib

    recs = []
    for name, data in extract(path, password).items():
        recs.append(EntryRecord(name, len(data), name.endswith("/"), hashlib.sha256(data).digest()))
    return recs


def test_round_trip(tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/bundle.zip"
    [result] = archive([tree], out)
    assert result.path == out
    files = extract(out)
    assert files["src/a.txt"] == b"hello\n"
    assert files["src/sub/r.bin"] == (tree / "sub/r.bin").read_bytes()
    assert files["src/sub/text.txt"] == (tree / "sub/text.txt").read_bytes()
    assert files["src/empty/"] == b""
    assert files["src/zero.txt"] == b""
    assert files["src/café/日本.txt"] == b"unicode"
    if os.name != "nt":
        assert stat.S_IMODE(out.stat().st_mode) == 0o600
    assert leftovers(out.parent) == []


def test_zipfile_cross_check(tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/bundle.zip"
    archive([tree], out)
    with zipfile.ZipFile(out) as zf:
        infos = zf.infolist()
    assert {i.filename for i in infos} == set(extract(out))
    assert all(i.compress_type == 99 and i.flag_bits & 1 for i in infos)


@pytest.mark.skipif(BSDTAR is None, reason="no libarchive tar (bsdtar)")
def test_libarchive_extracts(tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/bundle.zip"
    archive([tree], out)
    dest = tmp_path / "x"
    dest.mkdir()
    proc = subprocess.run(
        [str(BSDTAR), "-xf", str(out), "-C", str(dest), "--passphrase", PASSWORD],
        capture_output=True,
    )
    if proc.returncode != 0 and b"passphrase" in proc.stderr:
        pytest.skip("this tar has no --passphrase support")
    assert proc.returncode == 0, proc.stderr
    assert (dest / "src/sub/r.bin").read_bytes() == (tree / "sub/r.bin").read_bytes()


def test_non_ascii_password(tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/bundle.zip"
    archive([tree], out, password="pässwörd-ünïcode")
    assert extract(out, "pässwörd-ünïcode")["src/a.txt"] == b"hello\n"


def test_wrong_password_fails_verification(tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/bundle.zip"
    archive([tree], out)
    with pytest.raises(VerifyError, match="failed to decrypt"):
        verify_part(out, Password("wrong-password-here"), records_of(out))


def test_corrupt_ciphertext_fails(tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/bundle.zip"
    archive([tree], out)
    recs = records_of(out)
    data = bytearray(out.read_bytes())
    data[5000] ^= 0x01  # inside src/sub/r.bin's encrypted data
    out.write_bytes(bytes(data))
    with pytest.raises(VerifyError):
        verify_part(out, Password(PASSWORD), recs)


def test_existing_output_refused(tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/bundle.zip"
    out.write_text("precious")
    with pytest.raises(WriteError, match="already exist"):
        archive([tree], out)
    assert out.read_text() == "precious"
    (tmp_path / "out/bundle-volume01-of-02.zip").write_text("old part")
    out.unlink()
    with pytest.raises(WriteError, match="already exist"):
        archive([tree], out)


def test_force_replaces(tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/bundle.zip"
    out.write_text("old")
    archive([tree], out, "--force")
    assert extract(out)["src/a.txt"] == b"hello\n"
    assert leftovers(out.parent) == []


def test_growing_file_fails(tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/bundle.zip"
    options = args_for([tree], out)
    with collect_for(options) as c:
        with open(tree / "a.txt", "a") as fh:
            fh.write("more")
        with pytest.raises(WriteError, match="file size changed"):
            write_archive(options, c, lambda _: Password(PASSWORD), err=io.StringIO())
    assert not out.exists()
    assert leftovers(out.parent) == []


def test_shrinking_file_fails(tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/bundle.zip"
    options = args_for([tree], out)
    with collect_for(options) as c:
        (tree / "sub/text.txt").write_text("short")
        with pytest.raises(WriteError, match="file size changed"):
            write_archive(options, c, lambda _: Password(PASSWORD), err=io.StringIO())
    assert not out.exists()
    assert leftovers(out.parent) == []


def test_same_size_rewrite_after_collection_fails(tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/bundle.zip"
    options = args_for([tree], out)
    with collect_for(options) as c:
        path = tree / "a.txt"
        before = c.backend.stat_path(path).mtime
        path.write_bytes(b"HELLO\n")  # same size as b"hello\n"
        os.utime(path, (before + 2, before + 2))
        with pytest.raises(WriteError, match="file modification time changed"):
            write_archive(options, c, lambda _: Password(PASSWORD), err=io.StringIO())
    assert not out.exists()
    assert leftovers(out.parent) == []


def test_same_size_rewrite_during_read_is_refused(tree: Path, tmp_path: Path) -> None:
    options = args_for([tree], tmp_path / "out/bundle.zip")
    with collect_for(options) as c:
        entry = next(e for e in c.entries if e.arcname == "src/a.txt")
        path = tree / "a.txt"
        before = c.backend.stat_path(path).mtime
        rewritten = False

        def update(_chunk: bytes) -> None:
            nonlocal rewritten
            if not rewritten:
                rewritten = True
                path.write_bytes(b"HELLO\n")
                os.utime(path, (before + 2, before + 2))

        with pytest.raises(WriteError, match="file modification time changed"):
            for _chunk in read_chunks(c, entry, update):
                pass
        assert rewritten


def test_same_size_rewrite_between_pre_1980_timestamps_fails(tree: Path, tmp_path: Path) -> None:
    from zipseal.collect import DOS_MIN

    path = tree / "a.txt"
    old, new = 157766400.0, 283996800.0  # 1975-01-01 and 1979-01-01
    os.utime(path, (old, old))
    out = tmp_path / "out/bundle.zip"
    options = args_for([tree], out)
    with collect_for(options) as c:
        entry = next(e for e in c.entries if e.arcname == "src/a.txt")
        assert entry.mtime == DOS_MIN
        assert entry.source_mtime == old
        path.write_bytes(b"HELLO\n")
        os.utime(path, (new, new))
        with pytest.raises(WriteError, match="file modification time changed"):
            write_archive(options, c, lambda _: Password(PASSWORD), err=io.StringIO())
    assert not out.exists()


def test_touch_only_after_collection_fails(tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/bundle.zip"
    options = args_for([tree], out)
    with collect_for(options) as c:
        path = tree / "a.txt"
        before = c.backend.stat_path(path).mtime
        os.utime(path, (before + 2, before + 2))
        with pytest.raises(WriteError, match="file modification time changed"):
            write_archive(options, c, lambda _: Password(PASSWORD), err=io.StringIO())
    assert not out.exists()


def test_open_source_rejects_same_size_rewrite(tree: Path, tmp_path: Path) -> None:
    from zipseal.sources import open_source

    options = args_for([tree], tmp_path / "out/bundle.zip")
    with collect_for(options) as c:
        entry = next(e for e in c.entries if e.arcname == "src/a.txt")
        path = tree / "a.txt"
        before = c.backend.stat_path(path).mtime
        path.write_bytes(b"HELLO\n")
        os.utime(path, (before + 2, before + 2))
        with pytest.raises(WriteError, match="file modification time changed"):
            open_source(c, entry)


def test_size_change_before_final_check_is_refused(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    from zipseal.fs import get_backend

    options = args_for([tree], tmp_path / "out/bundle.zip")
    with collect_for(options) as c:
        entry = next(e for e in c.entries if e.arcname == "src/a.txt")
        backend = get_backend()
        real = backend.fstat
        calls = 0
        final = len(entry.relparts) + 1  # open checks, then the post-read check

        def fstat(self, handle):  # type: ignore[no-untyped-def]
            nonlocal calls
            found = real(handle)
            calls += 1
            if calls == final:
                return replace(found, size=found.size + 1)
            return found

        monkeypatch.setattr(type(backend), "fstat", fstat)
        received: list[bytes] = []
        with pytest.raises(WriteError, match="file size changed"):
            for _chunk in read_chunks(c, entry, received.append):
                pass
        assert b"".join(received) == b"hello\n"


def test_fstat_error_after_read_names_the_source(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from zipseal.fs import get_backend

    options = args_for([tree], tmp_path / "out/bundle.zip")
    with collect_for(options) as c:
        entry = next(e for e in c.entries if e.arcname == "src/a.txt")
        backend = get_backend()
        real = backend.fstat
        calls = 0
        final = len(entry.relparts) + 1

        def fstat(self, handle):  # type: ignore[no-untyped-def]
            nonlocal calls
            calls += 1
            if calls == final:
                raise OSError("simulated fstat failure")
            return real(handle)

        monkeypatch.setattr(type(backend), "fstat", fstat)
        with pytest.raises(WriteError, match="src/a.txt: the file changed since it was collected"):
            for _chunk in read_chunks(c, entry, lambda _chunk: None):
                pass


def test_growth_during_read_is_refused(tree: Path, tmp_path: Path) -> None:
    """One appended byte after the first chunk is caught, and not yielded."""
    options = args_for([tree], tmp_path / "out/bundle.zip")
    with collect_for(options) as c:
        entry = next(e for e in c.entries if e.arcname == "src/a.txt")
        received: list[bytes] = []

        def update(chunk: bytes) -> None:
            received.append(chunk)
            if len(received) == 1:
                with open(tree / "a.txt", "ab") as fh:
                    fh.write(b"x")

        yielded: list[bytes] = []
        with pytest.raises(WriteError, match="file size changed"):
            for chunk in read_chunks(c, entry, update):
                yielded.append(chunk)
        # The byte appended after collection never reaches the caller.
        assert yielded == received == [b"hello\n"]


def test_shrink_during_read_is_refused(tree: Path, tmp_path: Path) -> None:
    """A file truncated mid-read stops short of its collected size."""
    options = args_for([tree], tmp_path / "out/bundle.zip")
    with collect_for(options) as c:
        entry = next(e for e in c.entries if e.arcname == "src/sub/r.bin")
        received = 0

        def update(chunk: bytes) -> None:
            nonlocal received
            first = received == 0
            received += len(chunk)
            if first:
                with open(tree / "sub/r.bin", "r+b") as fh:
                    fh.truncate(10)

        with pytest.raises(WriteError, match="file size changed"):
            for _ in read_chunks(c, entry, update):
                pass
        assert received == 65536  # exactly the first chunk


def test_file_swapped_for_symlink_fails(tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/bundle.zip"
    secret = tmp_path / "secret.txt"
    secret.write_text("SECRET")  # same size as "hello\n"
    options = args_for([tree], out)
    with collect_for(options) as c:
        (tree / "a.txt").unlink()
        (tree / "a.txt").symlink_to(secret)
        with pytest.raises(WriteError, match="changed since it was collected"):
            write_archive(options, c, lambda _: Password(PASSWORD), err=io.StringIO())
    assert not out.exists()


def test_parent_folder_swapped_fails(tree: Path, tmp_path: Path) -> None:
    """A swapped folder holding a hard link to the original file is still refused."""
    out = tmp_path / "out/bundle.zip"
    options = args_for([tree], out)
    with collect_for(options) as c:
        (tree / "sub").rename(tmp_path / "old-sub")
        (tree / "sub").mkdir()
        for name in ("r.bin", "text.txt"):
            os.link(tmp_path / "old-sub" / name, tree / "sub" / name)
        with pytest.raises(WriteError, match="a folder above it changed"):
            write_archive(options, c, lambda _: Password(PASSWORD), err=io.StringIO())


@pytest.mark.skipif(os.name == "nt", reason="Windows has no mkfifo")
def test_file_swapped_for_fifo_fails_fast(tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/bundle.zip"
    options = args_for([tree], out)
    errors: list[BaseException] = []
    with collect_for(options) as c:
        (tree / "a.txt").unlink()
        os.mkfifo(tree / "a.txt")

        def go() -> None:
            try:
                write_archive(options, c, lambda _: Password(PASSWORD), err=io.StringIO())
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        t = threading.Thread(target=go, daemon=True)
        t.start()
        t.join(5)
        assert not t.is_alive(), "opening a FIFO blocked"
    assert errors and isinstance(errors[0], WriteError)


def test_planted_temp_symlink_not_followed(tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out/bundle.zip"
    victim = tmp_path / "victim.txt"
    victim.write_text("do not touch")
    (tmp_path / "out/bundle-volume01.zip.temp").symlink_to(victim)
    with pytest.raises(WriteError, match="earlier, interrupted run|refusing to write through"):
        archive([tree], out)
    assert victim.read_text() == "do not touch"


def test_final_name_appearing_mid_run_not_overwritten(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out/bundle.zip"
    import zipseal.pipeline as pipeline

    real_verify = pipeline.verify_part

    def verify_then_race(*a, **kw):  # type: ignore[no-untyped-def]
        real_verify(*a, **kw)
        out.write_text("someone else's file")

    monkeypatch.setattr(pipeline, "verify_part", verify_then_race)
    with pytest.raises(WriteError, match="appeared while zipseal was running"):
        archive([tree], out)
    assert out.read_text() == "someone else's file"
    assert leftovers(out.parent) == []


@pytest.mark.skipif(os.name == "nt", reason="--follow-symlinks is rejected on Windows")
def test_symlinked_root_and_folder_followed(tmp_path: Path) -> None:
    make_tree(tmp_path, {"real/a.txt": "a", "other/b.txt": "b"})
    (tmp_path / "real/linked").symlink_to(tmp_path / "other")
    (tmp_path / "rootlink").symlink_to(tmp_path / "real")
    (tmp_path / "out").mkdir()
    out = tmp_path / "out/bundle.zip"
    archive([tmp_path / "rootlink"], out, "--follow-symlinks")
    assert extract(out) == {"rootlink/a.txt": b"a", "rootlink/linked/b.txt": b"b"}


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX only")
def test_interrupt_cleans_temp_files(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out/bundle.zip"
    import zipseal.pipeline as pipeline

    def boom(*a, **kw):  # type: ignore[no-untyped-def]
        raise KeyboardInterrupt

    monkeypatch.setattr(pipeline, "verify_part", boom)
    with pytest.raises(KeyboardInterrupt):
        archive([tree], out)
    assert leftovers(out.parent) == []
    assert not out.exists()


@pytest.mark.skipif(BSDTAR is None, reason="no libarchive tar (bsdtar)")
@pytest.mark.parametrize("pw", ["pässwörd-ünïcode", "密码-password-日本語"])
def test_non_ascii_password_interop(tree: Path, tmp_path: Path, pw: str) -> None:
    """libarchive derives the key from UTF-8 bytes, as 7-Zip does."""
    out = tmp_path / "out/bundle.zip"
    archive([tree], out, password=pw)
    dest = tmp_path / "x"
    dest.mkdir()
    proc = subprocess.run(
        [str(BSDTAR), "-xf", str(out), "-C", str(dest), "--passphrase", pw], capture_output=True
    )
    assert proc.returncode == 0, proc.stderr
    assert (dest / "src/a.txt").read_text() == "hello\n"


def test_temp_planted_after_preflight_not_followed(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The O_EXCL | O_NOFOLLOW open is the last line of defence after preflight."""
    import zipseal.output as output_mod

    out = tmp_path / "out/bundle.zip"
    victim = tmp_path / "victim.txt"
    victim.write_text("do not touch")
    real = output_mod.create_exclusive
    planted: list[Path] = []

    def plant(path: Path, backend: object) -> int:
        path.symlink_to(victim)
        planted.append(path)
        return real(path, backend)  # type: ignore[arg-type]

    monkeypatch.setattr(output_mod, "create_exclusive", plant)
    with pytest.raises(WriteError, match="refusing to write through"):
        archive([tree], out)
    assert victim.read_text() == "do not touch"
    # The run did not create the planted name, so its cleanup leaves it alone.
    assert planted and all(p.is_symlink() for p in planted)


# `.partial` and `-part` are the names older versions used.
@pytest.mark.parametrize(
    "name", ["bundle-volume03.zip.temp", "bundle-volume03.zip.partial", "bundle-part03.zip.partial"]
)
def test_leftover_temp_file_fails_preflight(tree: Path, tmp_path: Path, name: str) -> None:
    (tmp_path / "out" / name).write_text("crashed run")
    with pytest.raises(WriteError, match="earlier, interrupted run"):
        archive([tree], tmp_path / "out/bundle.zip")
    assert (tmp_path / "out" / name).read_text() == "crashed run"


def test_a_part_name_with_dot_temp_does_not_block(tree: Path, tmp_path: Path) -> None:
    """No version wrote `-partNN.zip.temp`, so it is someone else's file."""
    (tmp_path / "out/bundle-part03.zip.temp").write_text("not ours")
    archive([tree], tmp_path / "out/bundle.zip")
    assert (tmp_path / "out/bundle-part03.zip.temp").read_text() == "not ours"


def test_symlinked_ancestor_is_followed_by_default(tmp_path: Path) -> None:
    make_tree(tmp_path, {"real/data/a.txt": "a"})
    (tmp_path / "link").symlink_to(tmp_path / "real")
    (tmp_path / "out").mkdir()
    out = tmp_path / "out/b.zip"
    archive([tmp_path / "link/data"], out)
    assert extract(out) == {"data/a.txt": b"a"}


@pytest.mark.skipif(os.name == "nt", reason="the name holds characters Windows filenames cannot")
def test_name_that_looks_like_a_zip64_locator(tmp_path: Path) -> None:
    """A file name ending in a fake Zip64 locator must not break verification."""
    name = "x" * 3 + "PK\x06\x07" + "y" * 5  # lands exactly 20 bytes before the EOCD
    src = tmp_path / "src"
    src.mkdir()
    (src / name).write_text("z")
    (tmp_path / "out").mkdir()
    out = tmp_path / "out/b.zip"
    archive([src / name], out)
    assert extract(out) == {name: b"z"}


def test_nothing_to_archive_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from zipseal import cli

    (tmp_path / "real.txt").write_text("x")
    (tmp_path / "link.txt").symlink_to(tmp_path / "real.txt")
    code = cli.main(
        [str(tmp_path / "link.txt"), "-o", str(tmp_path / "o.zip"), "--generate-password"]
    )
    assert code == 2
    assert "nothing to archive" in capsys.readouterr().err
    assert not (tmp_path / "o.zip").exists()


def test_no_progress_lines_when_not_a_tty(tree: Path, tmp_path: Path) -> None:
    import io as _io

    err = _io.StringIO()
    options = args_for([tree], tmp_path / "out/b.zip")
    with collect_for(options) as c:
        write_archive(options, c, lambda _: Password(PASSWORD), err=err)
    assert "writing part" not in err.getvalue()


def test_open_source_rejects_a_synthetic_entry() -> None:
    from zipseal.collect import DOS_MIN, Collection, FileEntry
    from zipseal.sources import open_source

    entry = FileEntry(None, (), "MANIFEST.txt", 1, DOS_MIN, 0o644, False, ())
    with pytest.raises(WriteError, match="synthetic entries cannot be read"):
        open_source(Collection(), entry)


@pytest.mark.skipif(
    os.name == "nt",
    reason="Windows open_leaf_at rejects a directory before the type check",
)
def test_open_source_checks_the_file_type_when_identity_matches(tree: Path, tmp_path: Path) -> None:
    from dataclasses import replace

    from zipseal.sources import open_source

    options = args_for([tree], tmp_path / "out" / "bundle.zip")
    with collect_for(options) as c:
        entry = next(e for e in c.entries if e.arcname == "src/a.txt")
        (tree / "a.txt").unlink()
        (tree / "a.txt").mkdir()
        identity = c.backend.stat_path(tree / "a.txt").identity
        forged = replace(entry, chain=(*entry.chain[:-1], identity))
        with pytest.raises(WriteError, match="the file type changed since it was collected"):
            open_source(c, forged)
