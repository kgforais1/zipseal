"""Windows backend contract tests, run by the `windows-2025` job.

Collection only, matching slice 2: the later-slice methods fail closed, and
the collection-level tests mirror `tests/test_collect.py`'s expectations with
Windows semantics (junctions instead of symlink-to-dir, mode synthesis, no
undecodable names). Skipped off Windows by the `windows` marker.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

from zipseal.collect import Collection, collect
from zipseal.errors import InputError

if True:  # the import is Windows-only; tests are skipped everywhere else
    from typing import TYPE_CHECKING

    if TYPE_CHECKING:
        from zipseal.fs_windows import WindowsBackend

pytestmark = [
    pytest.mark.windows,
    pytest.mark.skipif(sys.platform != "win32", reason="Windows only"),
]

DEFAULT_EXCLUDES = [".DS_Store", "._*", "Thumbs.db"]


def run(
    paths: list[Path],
    tmp_path: Path,
    *,
    excludes: list[str] | None = None,
    follow: bool = False,
    output: Path | None = None,
) -> tuple[Collection, str]:
    warn = io.StringIO()
    c = collect(
        paths,
        excludes=DEFAULT_EXCLUDES if excludes is None else excludes,
        follow_symlinks=follow,
        output=output or tmp_path / "out" / "bundle.zip",
        warn=warn,
    )
    return c, warn.getvalue()


def names(c: Collection) -> list[str]:
    return [e.arcname for e in c.entries]


def make(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def junction(link: Path, target: Path) -> None:
    """Create a junction; they need no privilege, unlike symlinks."""
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        check=True,
        capture_output=True,
    )


def _symlink(link: Path, target: Path, *, to_dir: bool) -> None:
    link.symlink_to(target, target_is_directory=to_dir)


@pytest.fixture
def backend() -> WindowsBackend:
    from zipseal.fs_windows import WindowsBackend

    return WindowsBackend()


@pytest.fixture
def root(tmp_path: Path) -> Path:
    d = tmp_path / "d"
    d.mkdir()
    (d / "a.txt").write_text("a")
    (d / "sub").mkdir()
    (d / "sub" / "b.txt").write_text("b")
    return tmp_path


def test_open_root_stat_at_fstat_and_stat_path_agree(root: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(root / "d")
    try:
        at = backend.stat_at(handle, "a.txt", follow=False)
        inside = backend.open_leaf_at(handle, "a.txt", follow=False)
        try:
            by_handle = backend.fstat(inside)
        finally:
            backend.close(inside)
        by_path = backend.stat_path(root / "d" / "a.txt")
    finally:
        backend.close(handle)
    assert at.kind == "file"
    assert at.identity == by_handle.identity == by_path.identity
    assert at.size == by_handle.size == by_path.size
    assert at.mode == by_handle.mode == by_path.mode


def test_open_dir_at_rejects_file(root: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(root / "d")
    try:
        with pytest.raises(OSError):
            backend.open_dir_at(handle, "a.txt", follow=False)
    finally:
        backend.close(handle)


def test_open_leaf_at_rejects_directory(root: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(root / "d")
    try:
        with pytest.raises(OSError):
            backend.open_leaf_at(handle, "sub", follow=False)
    finally:
        backend.close(handle)


def test_symlink_is_link_kind(root: Path, backend: WindowsBackend) -> None:
    (root / "d" / "link").symlink_to(root / "d" / "a.txt")
    handle = backend.open_root(root / "d")
    try:
        found = backend.stat_at(handle, "link", follow=False)
        assert found.kind == "link"
        assert found.is_reparse
        assert found.identity != backend.stat_at(handle, "a.txt", follow=False).identity
    finally:
        backend.close(handle)


def test_junction_is_link_kind(root: Path, backend: WindowsBackend) -> None:
    junction(root / "d" / "junc", root / "d" / "sub")
    handle = backend.open_root(root / "d")
    try:
        found = backend.stat_at(handle, "junc", follow=False)
        assert found.kind == "link"
        assert found.is_reparse
        assert found.identity != backend.stat_at(handle, "sub", follow=False).identity
    finally:
        backend.close(handle)


def test_follow_true_raises_not_implemented(root: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(root / "d")
    try:
        with pytest.raises(NotImplementedError):
            backend.stat_at(handle, "a.txt", follow=True)
        with pytest.raises(NotImplementedError):
            backend.open_dir_at(handle, "sub", follow=True)
        with pytest.raises(NotImplementedError):
            backend.open_leaf_at(handle, "a.txt", follow=True)
        with pytest.raises(NotImplementedError):
            list(backend.walk(handle, "d", follow=True))
    finally:
        backend.close(handle)


def test_stat_path_follows_by_default(root: Path, backend: WindowsBackend) -> None:
    junction(root / "junc", root / "d")
    linked = backend.stat_path(root / "junc")
    target = backend.stat_path(root / "d")
    assert linked.identity == target.identity
    assert linked.kind == "dir"
    strict = backend.stat_path(root / "junc", follow=False)
    assert strict.kind == "link"
    assert strict.is_reparse


def test_missing_and_existing_errors(root: Path, backend: WindowsBackend) -> None:
    with pytest.raises(FileNotFoundError):
        backend.stat_path(root / "missing.txt")
    handle = backend.open_root(root / "d")
    try:
        with pytest.raises(FileNotFoundError):
            backend.stat_at(handle, "missing", follow=False)
    finally:
        backend.close(handle)
    with pytest.raises(FileExistsError):
        backend.create_exclusive(root / "d" / "a.txt", 0o600)


def test_create_exclusive_refuses_until_the_acl_decision(
    root: Path, backend: WindowsBackend
) -> None:
    with pytest.raises(NotImplementedError):
        backend.create_exclusive(root / "d" / "new.txt", 0o600)
    assert not (root / "d" / "new.txt").exists()


def test_collect_walks_the_tree(root: Path) -> None:
    c, _ = run([root / "d"], root)
    assert sorted(names(c)) == ["d/a.txt", "d/sub", "d/sub/b.txt"]


def test_collect_pages_a_wide_directory(root: Path) -> None:
    d = root / "d"
    d.mkdir()
    for i in range(200):
        (d / f"w{i:03d}.txt").write_text("x")
    c, _ = run([d], root)
    assert len(names(c)) == 200


def test_collect_skips_junctions_with_a_warning(root: Path) -> None:
    make(root, {"d/sub/b.txt": "b"})
    junction(root / "d" / "junc", root / "d" / "sub")
    c, warn = run([root / "d"], root)
    assert "d/junc" not in names(c)
    assert "d/junc/b.txt" not in names(c)
    assert warn.count("skipping symlink") == 1


def test_collect_skips_symlinks_with_a_warning(root: Path) -> None:
    make(root, {"d/a.txt": "x"})
    try:
        (root / "d" / "link").symlink_to(root / "d" / "a.txt")
    except OSError as exc:
        pytest.skip(f"symlink needs privilege: {exc}")
    c, warn = run([root / "d"], root)
    assert names(c) == ["d/a.txt"]
    assert warn.count("skipping symlink") == 1


def test_collect_rejects_a_junction_cycle(root: Path) -> None:
    make(root, {"d/sub/a.txt": "x"})
    junction(root / "d" / "sub" / "back", root / "d")
    with pytest.raises(InputError, match="cycle"):
        run([root / "d"], root)


def test_collect_unicode_names(root: Path) -> None:
    make(root, {"d/café.txt": "x", "d/日本語/notes.txt": "y"})
    c, _ = run([root / "d"], root)
    assert sorted(names(c)) == ["d/café.txt", "d/日本語", "d/日本語/notes.txt"]


def test_collect_long_paths(root: Path) -> None:
    deep = root / "d"
    for i in range(12):
        deep = deep / f"level-{i:02d}-with-padding"
        deep.mkdir()
    (deep / "deep.txt").write_text("x")
    c, _ = run([root / "d"], root)
    assert "d/" + "/".join(f"level-{i:02d}-with-padding" for i in range(12)) in names(c)
    assert any(name.endswith("deep.txt") for name in names(c))


def test_collect_output_inside_input_is_skipped(root: Path) -> None:
    make(root, {"d/a.txt": "x"})
    out = root / "d" / "bundle.zip"
    c, _ = run([root / "d"], root, output=out)
    assert names(c) == ["d/a.txt"]


def test_collect_ads_colon_name(root: Path) -> None:
    d = root / "d"
    d.mkdir()
    ads = d / "data.txt:stream"
    with open(ads, "w", encoding="utf-8") as fh:
        fh.write("hidden")
    c, _ = run([d], root)
    assert "data.txt:stream" in names(c)


def test_file_swapped_for_junction_changes_the_identity(
    root: Path, backend: WindowsBackend
) -> None:
    path = root / "d" / "swap.txt"
    path.write_text("x")
    handle = backend.open_root(root / "d")
    try:
        first = backend.stat_at(handle, "swap.txt", follow=False)
    finally:
        backend.close(handle)

    path.unlink()
    junction(path, root / "d" / "sub")

    handle = backend.open_root(root / "d")
    try:
        second = backend.stat_at(handle, "swap.txt", follow=False)
        assert second.kind == "link"
        assert second.is_reparse
        assert second.identity != first.identity
    finally:
        backend.close(handle)


def test_walk_abandonment_closes_the_current_handle(root: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(root)
    try:
        walker = backend.walk(handle, "d", follow=False)
        first = next(walker)
        close = getattr(walker, "close", None)
        assert close is not None
        close()
        with pytest.raises(OSError):
            backend.fstat(first.handle)
    finally:
        backend.close(handle)


def test_hardlink_pair_is_collected(root: Path, backend: WindowsBackend) -> None:
    make(root, {"d/one.txt": "x"})
    os.link(root / "d" / "one.txt", root / "d" / "two.txt")
    c, _ = run([root / "d"], root)
    assert names(c) == ["d/one.txt", "d/two.txt"]


def test_options_reject_follow_on_windows(tmp_path: Path) -> None:
    from zipseal.options import Options

    with pytest.raises(NotImplementedError):
        Options(paths=[tmp_path], output=tmp_path / "b.zip", follow_symlinks=True)
    Options(paths=[tmp_path], output=tmp_path / "b.zip")  # default is fine
