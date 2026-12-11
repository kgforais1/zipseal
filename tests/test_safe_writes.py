"""Failure handling, --force backups and the publication commit point (SPEC.md §6.5)."""

import io
import os
from pathlib import Path

import pytest
from helpers import PASSWORD, archive, args_for, collect_for, extract, leftovers, make_tree

import zipseal.fs as fs
import zipseal.output as output_mod
import zipseal.pipeline as pipeline
from zipseal.errors import VerifyError, WriteError
from zipseal.passwords import Password


@pytest.fixture
def src(tmp_path: Path) -> Path:
    s = tmp_path / "src"
    for i in range(6):
        make_tree(s, {f"f{i}.bin": os.urandom(150_000)})
    (tmp_path / "out").mkdir()
    return s


def test_failure_mid_part_leaves_nothing(
    src: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read error in the fourth file (second part) removes every `.temp` file."""
    import zipseal.fs as fs

    real_read = fs.PosixBackend.read
    calls = {"n": 0}

    def flaky(self, fd: int, n: int) -> bytes:
        calls["n"] += 1
        if calls["n"] == 12:
            raise OSError(5, "Input/output error")
        return real_read(self, fd, n)

    monkeypatch.setattr(fs.PosixBackend, "read", flaky)
    with pytest.raises(WriteError, match=r"f\d\.bin: cannot read: Input/output error"):
        archive([src], tmp_path / "out/b.zip", "--max-size", "400KB")
    monkeypatch.undo()
    assert os.listdir(tmp_path / "out") == []


def test_failure_in_verification_leaves_nothing(
    src: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def bad(*a, **kw):  # type: ignore[no-untyped-def]
        raise VerifyError("simulated")

    monkeypatch.setattr(pipeline, "verify_part", bad)
    with pytest.raises(VerifyError):
        archive([src], tmp_path / "out/b.zip", "--max-size", "400KB")
    assert os.listdir(tmp_path / "out") == []


def test_no_verify_still_checks_cap_and_writes(src: Path, tmp_path: Path) -> None:
    results = archive([src], tmp_path / "out/b.zip", "--max-size", "400KB", "--no-verify")
    assert len(results) > 1
    for r in results:
        assert r.path.stat().st_size <= 400_000
        extract(r.path)


def test_a_temp_file_that_cannot_be_deleted_is_a_warning_not_the_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    err = io.StringIO()
    out = output_mod.Output(tmp_path / "b.zip", force=False, warn=err)
    path, fd = out.new_temp(1)
    os.close(fd)

    def refuse(self, _path: object, *a: object, **kw: object) -> None:
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(fs.PosixBackend, "unlink", refuse)
    out.cleanup()
    assert f"could not delete temporary files. Delete them before the next run:\n  {path}" in (
        err.getvalue()
    )


def test_a_published_part_that_cannot_be_removed_is_not_called_no_archive(
    src: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    real_unlink = fs.PosixBackend.unlink

    def keep_temp_and_final(self, path, *a, **kw):  # type: ignore[no-untyped-def]
        if str(path).endswith((".temp", "b.zip")):
            raise PermissionError(1, "Operation not permitted")
        return real_unlink(self, path, *a, **kw)

    monkeypatch.setattr(fs.PosixBackend, "unlink", keep_temp_and_final)
    err = io.StringIO()
    options = args_for([src], out / "b.zip")
    with collect_for(options) as c, pytest.raises(WriteError) as info:
        pipeline.write_archive(options, c, lambda _: Password(PASSWORD), err=err)
    assert "a published part could not be removed" in str(info.value)
    assert "no archive was written" not in str(info.value)
    assert f"could not remove {out / 'b.zip'}" in err.getvalue()


def test_force_overwrites_only_own_targets(src: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    (out / "b.zip").write_text("old single")
    (out / "b-volume07-of-09.zip").write_text("stale part")
    (out / "unrelated.zip").write_text("leave me")
    options = args_for([src], out / "b.zip", "--force")
    err = io.StringIO()
    with collect_for(options) as c:
        pipeline.write_archive(options, c, lambda _: Password(PASSWORD), err=err)
    assert extract(out / "b.zip")
    assert (out / "b-volume07-of-09.zip").read_text() == "stale part"
    assert (out / "unrelated.zip").read_text() == "leave me"
    assert "older part files remain" in err.getvalue()
    assert leftovers(out) == []


def test_force_lists_an_old_single_archive_a_split_run_leaves(src: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    (out / "b.zip").write_text("old single")
    options = args_for([src], out / "b.zip", "--max-size", "400KB", "--no-verify", "--force")
    err = io.StringIO()
    with collect_for(options) as c:
        results = pipeline.write_archive(options, c, lambda _: Password(PASSWORD), err=err)
    assert len(results) > 1
    assert (out / "b.zip").read_text() == "old single"
    assert f"not touched:\n  {out / 'b.zip'}" in err.getvalue()


@pytest.mark.parametrize("force", [False, True])
def test_old_part_names_are_listed_but_never_replaced(
    src: Path, tmp_path: Path, force: bool
) -> None:
    out = tmp_path / "out"
    (out / "b-part01-of-02.zip").write_text("from an older zipseal")
    options = args_for([src], out / "b.zip", *(["--force"] if force else []))
    err = io.StringIO()
    with collect_for(options) as c:
        pipeline.write_archive(options, c, lambda _: Password(PASSWORD), err=err)
    assert extract(out / "b.zip")
    assert (out / "b-part01-of-02.zip").read_text() == "from an older zipseal"
    assert f"older part files remain and were not touched:\n  {out / 'b-part01-of-02.zip'}" in (
        err.getvalue()
    )


def test_force_failure_restores_originals(
    src: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    archive([src], out / "b.zip", "--max-size", "400KB")
    originals = {p.name: p.read_bytes() for p in out.iterdir()}
    assert len(originals) >= 3

    real_link = fs.PosixBackend.link
    calls = {"n": 0}

    def fail_second(self, a, b, *rest, **kw):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError(28, "No space left on device")
        return real_link(self, a, b, *rest, **kw)

    monkeypatch.setattr(fs.PosixBackend, "link", fail_second)
    with pytest.raises(WriteError, match="no archive was written"):
        archive([src], out / "b.zip", "--max-size", "400KB", "--force")
    monkeypatch.undo()
    assert {p.name: p.read_bytes() for p in out.iterdir()} == originals


def test_backup_deletion_failure_after_commit_keeps_outputs(
    src: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    archive([src], out / "b.zip", "--max-size", "400KB")
    old = {p.name: p.read_bytes() for p in out.iterdir()}

    real_unlink = fs.PosixBackend.unlink
    calls = {"n": 0}

    def fail_second_backup(self, path, *a, **kw):  # type: ignore[no-untyped-def]
        if "zipseal-backup" in str(path):
            calls["n"] += 1
            if calls["n"] == 2:
                raise PermissionError(13, "Permission denied")
        return real_unlink(self, path, *a, **kw)

    monkeypatch.setattr(fs.PosixBackend, "unlink", fail_second_backup)
    options = args_for([src], out / "b.zip", "--max-size", "400KB", "--force")
    err = io.StringIO()
    with collect_for(options) as c:
        results = pipeline.write_archive(options, c, lambda _: Password(PASSWORD), err=err)
    monkeypatch.undo()
    assert "could not delete old outputs" in err.getvalue()
    for r in results:
        assert r.path.read_bytes() != old[r.path.name]  # new output kept
        extract(r.path)
    backups = [p for p in out.iterdir() if "zipseal-backup" in p.name]
    assert len(backups) == 1


def test_output_folder_missing(src: Path, tmp_path: Path) -> None:
    with pytest.raises(WriteError, match="output folder does not exist"):
        archive([src], tmp_path / "nope/b.zip")


def test_disk_full_is_a_write_error(
    src: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(self, fd, data):  # type: ignore[no-untyped-def]
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("zipseal.fs.PosixBackend.write", full)
    with pytest.raises(WriteError, match="No space left"):
        archive([src], tmp_path / "out/b.zip")
    assert os.listdir(tmp_path / "out") == []


def test_temp_files_are_named_dot_temp(tmp_path: Path) -> None:
    out = output_mod.Output(tmp_path / "b.zip", force=False)
    path, fd = out.new_temp(1)
    os.close(fd)
    assert path.name == "b-volume01.zip.temp"
    out.cleanup()


def test_part_names_sort_with_many_parts(tmp_path: Path) -> None:
    out = output_mod.Output(tmp_path / "b.zip", force=False)
    for count, first, last in [
        (2, "b-volume01-of-02.zip", "b-volume02-of-02.zip"),
        (100, "b-volume001-of-100.zip", "b-volume100-of-100.zip"),
        (1000, "b-volume0001-of-1000.zip", "b-volume1000-of-1000.zip"),
    ]:
        names = [p.name for p in out.final_names(count)]
        assert names[0] == first and names[-1] == last
        assert names == sorted(names)
