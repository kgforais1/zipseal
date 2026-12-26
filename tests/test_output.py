"""Output edges: preflight failures, publication rollback and cleanup warnings."""

import io
import os
from pathlib import Path

import pytest

from zipseal import output as output_mod
from zipseal.errors import WriteError
from zipseal.fs import get_backend
from zipseal.output import Output

BACKEND = type(get_backend())


def test_existing_wraps_a_folder_listing_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(self: object, path: Path) -> list[str]:
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(BACKEND, "listdir", boom)
    out = Output(tmp_path / "b.zip", force=False)
    with pytest.raises(WriteError, match="Input/output error"):
        out.existing()


def test_preflight_reports_a_folder_that_cannot_create_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def deny(self: object, path: Path, mode: int) -> int:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(BACKEND, "create_exclusive", deny)
    out = Output(tmp_path / "b.zip", force=False)
    with pytest.raises(WriteError, match="cannot create files here: No space left on device"):
        out.preflight()


def test_preflight_requires_hard_links(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def deny(self: object, src: Path, dst: Path) -> None:
        raise OSError(1, "Operation not permitted")

    monkeypatch.setattr(BACKEND, "link", deny)
    out = Output(tmp_path / "b.zip", force=False)
    with pytest.raises(WriteError, match="does not support hard links"):
        out.preflight()


def test_publish_reraises_unexpected_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = Output(tmp_path / "b.zip", force=False)
    temp, fd = out.new_temp(1)
    os.close(fd)
    final = tmp_path / "b.zip"

    def boom(self: object, src: Path, dst: Path) -> None:
        raise RuntimeError("bug while linking")

    monkeypatch.setattr(BACKEND, "link", boom)
    with pytest.raises(RuntimeError, match="bug while linking"):
        out.publish([temp], [final])
    assert not final.exists()


def test_publish_ignores_a_listing_error_after_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = Output(tmp_path / "b.zip", force=False, warn=io.StringIO())
    temp, fd = out.new_temp(1)
    os.close(fd)

    def boom(self: object, path: Path) -> list[str]:
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(BACKEND, "listdir", boom)
    final = tmp_path / "b.zip"
    out.publish([temp], [final])
    assert final.exists()


def test_rollback_warns_when_restore_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    final = tmp_path / "b.zip"
    final.write_text("old")
    warn = io.StringIO()
    out = Output(final, force=True, warn=warn)
    temp, fd = out.new_temp(1)
    os.close(fd)
    real_rename = BACKEND.rename

    def rename(self: object, src: Path, dst: Path, *, replace: bool) -> None:
        if replace:
            raise OSError(13, "Permission denied")
        real_rename(self, src, dst, replace=replace)  # type: ignore[arg-type]

    def link_boom(self: object, src: Path, dst: Path) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(BACKEND, "rename", rename)
    monkeypatch.setattr(BACKEND, "link", link_boom)
    with pytest.raises(WriteError, match="publishing failed: No space left on device"):
        out.publish([temp], [final])
    assert "could not restore" in warn.getvalue()


def test_cleanup_ignores_an_already_removed_temp(tmp_path: Path) -> None:
    warn = io.StringIO()
    out = Output(tmp_path / "b.zip", force=False, warn=warn)
    temp, fd = out.new_temp(1)
    os.close(fd)
    os.unlink(temp)
    out.cleanup()
    assert out.temps == []
    assert warn.getvalue() == ""


def test_create_exclusive_wraps_an_oserror(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def deny(self: object, path: Path, mode: int) -> int:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(BACKEND, "create_exclusive", deny)
    with pytest.raises(WriteError, match="No space left on device"):
        output_mod.create_exclusive(tmp_path / "x.zip", get_backend())
