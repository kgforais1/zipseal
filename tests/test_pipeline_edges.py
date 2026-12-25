"""Pipeline edges: part estimates, planned groups and the post-write size gate."""

import io
from collections import deque
from pathlib import Path

import pytest
from helpers import PASSWORD, args_for, collect_for, make_tree

from zipseal import pipeline
from zipseal.errors import VerifyError, WriteError
from zipseal.passwords import Password
from zipseal.write import PartResult


def test_estimate_parts_without_a_size_cap_is_one(tmp_path: Path) -> None:
    options = args_for([tmp_path], tmp_path / "out.zip")
    assert pipeline.estimate_parts(options, []) == 1


def test_a_planned_part_that_still_has_entries_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "src"
    make_tree(src, {"a.txt": b"a", "b.txt": b"b"})
    out = tmp_path / "out"
    out.mkdir()
    options = args_for([src], out / "b.zip", "--max-size", "1MB", "--order", "size")

    def stub(
        collection: object,
        queue: deque[object],
        budget: object,
        password: object,
        level: int,
        path: Path,
        extras: object,
        progress: object,
        fd: int,
    ) -> PartResult:
        collection.backend.close(fd)  # type: ignore[attr-defined]
        return PartResult(path)

    monkeypatch.setattr(pipeline, "write_part", stub)
    with collect_for(options) as c:
        with pytest.raises(WriteError, match="a planned part did not fit"):
            pipeline.write_archive(options, c, lambda _: Password(PASSWORD), err=io.StringIO())


def test_a_part_over_the_size_cap_fails_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "src"
    make_tree(src, {"a.txt": b"hi"})
    out = tmp_path / "out"
    out.mkdir()
    options = args_for([src], out / "b.zip", "--max-size", "1000")

    def oversized(
        collection: object,
        queue: deque[object],
        budget: object,
        password: object,
        level: int,
        path: Path,
        extras: object,
        progress: object,
        fd: int,
    ) -> PartResult:
        queue.clear()
        view = memoryview(b"x" * 2000)
        while view:
            written = collection.backend.write(fd, view)  # type: ignore[attr-defined]
            view = view[written:]
        collection.backend.close(fd)  # type: ignore[attr-defined]
        return PartResult(path)

    monkeypatch.setattr(pipeline, "write_part", oversized)
    with collect_for(options) as c:
        with pytest.raises(VerifyError, match=r"bytes exceeds --max-size"):
            pipeline.write_archive(options, c, lambda _: Password(PASSWORD), err=io.StringIO())
