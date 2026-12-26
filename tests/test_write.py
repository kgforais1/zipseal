"""write_part edges: admission failure, output creation and setup cleanup."""

from collections import deque
from pathlib import Path

import pytest
from helpers import PASSWORD, args_for, collect_for, make_tree

from zipseal import write as write_mod
from zipseal.collect import DOS_MIN, Collection, FileEntry
from zipseal.errors import WriteError
from zipseal.fs import get_backend
from zipseal.passwords import Password
from zipseal.plan import Layout, PartBudget
from zipseal.write import write_part


def test_write_part_rejects_an_entry_that_does_not_fit_an_empty_part(tmp_path: Path) -> None:
    entry = FileEntry(None, (), "big.bin", 1000, DOS_MIN, 0o644, False, ())
    collection = Collection(entries=[entry])
    budget = PartBudget(Layout(max_size=1))
    try:
        with pytest.raises(WriteError, match="does not fit in an empty part"):
            write_part(
                collection, deque([entry]), budget, Password(PASSWORD), 6, tmp_path / "out.zip"
            )
    finally:
        collection.close()


def test_write_part_creates_output_when_no_fd_is_given(tmp_path: Path) -> None:
    src = tmp_path / "src"
    make_tree(src, {"a.txt": b"hello"})
    out = tmp_path / "out"
    out.mkdir()
    options = args_for([src], out / "b.zip")
    with collect_for(options) as collection:
        result = write_part(
            collection,
            deque(collection.entries),
            PartBudget(Layout(None)),
            Password(PASSWORD),
            6,
            out / "direct.zip",
        )
    assert result.path == out / "direct.zip"
    assert result.size == result.path.stat().st_size
    assert [record.arcname for record in result.records] == ["src/a.txt"]


def test_write_part_closes_supplied_fd_when_setup_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = get_backend()
    fd = backend.create_exclusive(tmp_path / "out.zip", 0o600)
    closed: list[int] = []
    real_close = type(backend).close

    def record_close(self: object, handle: int) -> None:
        closed.append(handle)
        real_close(self, handle)  # type: ignore[arg-type]

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("setup failed")

    monkeypatch.setattr(type(backend), "close", record_close)
    monkeypatch.setattr(write_mod, "stream_zip", boom)
    collection = Collection(backend=backend)
    try:
        with pytest.raises(RuntimeError, match="setup failed"):
            write_part(
                collection,
                deque(),
                PartBudget(Layout(None)),
                Password(PASSWORD),
                6,
                tmp_path / "out.zip",
                fd=fd,
            )
    finally:
        collection.close()
    assert closed == [fd]


def test_check_accounting_reports_a_mismatch() -> None:
    with pytest.raises(WriteError, match="internal size accounting for the part is off by 1 bytes"):
        write_mod._check_accounting(Path("p.zip"), 10, 11, "part")
