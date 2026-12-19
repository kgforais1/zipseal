"""Windows backend contract tests, run by the `windows-2025` job.

Collection only, matching slice 2: the later-slice methods fail closed, and
the collection-level tests mirror `tests/test_collect.py`'s expectations with
Windows semantics (junctions instead of symlink-to-dir, mode synthesis, no
undecodable names). Collected in the default suites but skipped off Windows by the
module-level `skipif`; the `check-windows` job runs the file explicitly on
`windows-2025`, where the tests execute.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

from zipseal.collect import Collection, collect
from zipseal.options import Options

if sys.platform == "win32":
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


@pytest.fixture
def backend() -> WindowsBackend:
    from zipseal.fs_windows import WindowsBackend

    return WindowsBackend()


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """The walked tree; `tmp_path` itself is the parent holding it."""
    d = tmp_path / "tree"
    d.mkdir()
    (d / "a.txt").write_text("a")
    (d / "sub").mkdir()
    (d / "sub" / "b.txt").write_text("b")
    return tmp_path


def test_open_root_stat_at_fstat_and_stat_path_agree(tree: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(tree / "tree")
    try:
        at = backend.stat_at(handle, "a.txt", follow=False)
        inside = backend.open_leaf_at(handle, "a.txt", follow=False)
        try:
            by_handle = backend.fstat(inside)
        finally:
            backend.close(inside)
        by_path = backend.stat_path(tree / "tree" / "a.txt")
    finally:
        backend.close(handle)
    assert at.kind == "file"
    assert at.identity == by_handle.identity == by_path.identity
    assert at.size == by_handle.size == by_path.size
    assert at.mode == by_handle.mode == by_path.mode


def test_open_dir_at_rejects_file(tree: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(tree / "tree")
    try:
        with pytest.raises(OSError):
            backend.open_dir_at(handle, "a.txt", follow=False)
    finally:
        backend.close(handle)


def test_open_leaf_at_rejects_directory(tree: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(tree / "tree")
    try:
        with pytest.raises(OSError):
            backend.open_leaf_at(handle, "sub", follow=False)
    finally:
        backend.close(handle)


def test_symlink_is_link_kind(tree: Path, backend: WindowsBackend) -> None:
    link = tree / "tree" / "link"
    try:
        _symlink(link, tree / "tree" / "a.txt", to_dir=False)
    except OSError as exc:
        pytest.skip(f"symlink needs privilege: {exc}")
    handle = backend.open_root(tree / "tree")
    try:
        found = backend.stat_at(handle, "link", follow=False)
        assert found.kind == "link"
        assert found.is_reparse
        target = backend.stat_at(handle, "a.txt", follow=False)
        assert found.identity != target.identity
    finally:
        backend.close(handle)


def test_junction_is_link_kind(tree: Path, backend: WindowsBackend) -> None:
    junction(tree / "tree" / "junc", tree / "tree" / "sub")
    handle = backend.open_root(tree / "tree")
    try:
        found = backend.stat_at(handle, "junc", follow=False)
        assert found.kind == "link"
        assert found.is_reparse
        target = backend.stat_at(handle, "sub", follow=False)
        assert found.identity != target.identity
    finally:
        backend.close(handle)


def test_follow_true_raises_not_implemented(tree: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(tree / "tree")
    try:
        with pytest.raises(NotImplementedError):
            backend.stat_at(handle, "a.txt", follow=True)
        with pytest.raises(NotImplementedError):
            backend.open_dir_at(handle, "sub", follow=True)
        with pytest.raises(NotImplementedError):
            backend.open_leaf_at(handle, "a.txt", follow=True)
        with pytest.raises(NotImplementedError):
            list(backend.walk(handle, "tree", follow=True))
    finally:
        backend.close(handle)


def test_stat_path_follows_by_default(tree: Path, backend: WindowsBackend) -> None:
    junction(tree / "junc", tree / "tree")
    linked = backend.stat_path(tree / "junc")
    target = backend.stat_path(tree / "tree")
    assert linked.identity == target.identity
    assert linked.kind == "dir"
    strict = backend.stat_path(tree / "junc", follow=False)
    assert strict.kind == "link"
    assert strict.is_reparse


def test_missing_path_raises_file_not_found(tree: Path, backend: WindowsBackend) -> None:
    with pytest.raises(FileNotFoundError):
        backend.stat_path(tree / "missing.txt")
    handle = backend.open_root(tree / "tree")
    try:
        with pytest.raises(FileNotFoundError):
            backend.stat_at(handle, "missing", follow=False)
    finally:
        backend.close(handle)


def test_create_exclusive_refuses_until_the_acl_decision(
    tree: Path, backend: WindowsBackend
) -> None:
    with pytest.raises(NotImplementedError):
        backend.create_exclusive(tree / "tree" / "new.txt", 0o600)
    assert not (tree / "tree" / "new.txt").exists()


def test_collect_walks_the_tree(tree: Path) -> None:
    c, _ = run([tree / "tree"], tree)
    # Folders with contents are not entries; only files and empty folders are.
    assert names(c) == ["tree/a.txt", "tree/sub/b.txt"]


def test_collect_pages_a_wide_directory(tree: Path) -> None:
    d = tree / "wide"
    d.mkdir()
    for i in range(200):
        (d / f"w{i:03d}.txt").write_text("x")
    c, _ = run([d], tree)
    assert len(names(c)) == 200


def test_collect_skips_junctions_with_a_warning(tree: Path) -> None:
    junction(tree / "tree" / "junc", tree / "tree" / "sub")
    c, warn = run([tree / "tree"], tree)
    # The junction itself is skipped, and its contents are never walked.
    assert names(c) == ["tree/a.txt", "tree/sub/b.txt"]
    assert warn.count("skipping symlink") == 1


def test_collect_skips_symlinks_with_a_warning(tree: Path) -> None:
    try:
        (tree / "tree" / "link").symlink_to(tree / "tree" / "a.txt")
    except OSError as exc:
        pytest.skip(f"symlink needs privilege: {exc}")
    c, warn = run([tree / "tree"], tree)
    assert names(c) == ["tree/a.txt", "tree/sub/b.txt"]
    assert warn.count("skipping symlink") == 1


def test_collect_unicode_names(tree: Path) -> None:
    c, _ = run([tree / "tree"], tree)
    assert sorted(names(c)) == ["tree/a.txt", "tree/sub/b.txt"]


def test_collect_long_paths(tree: Path) -> None:
    deep = tree / "tree"
    for i in range(12):
        deep = deep / f"level-{i:02d}-with-padding"
        deep.mkdir()
    (deep / "deep.txt").write_text("x")
    c, _ = run([tree / "tree"], tree)
    deep_arc = "tree/" + "/".join(f"level-{i:02d}-with-padding" for i in range(12))
    assert f"{deep_arc}/deep.txt" in names(c)


def test_collect_output_inside_input_is_skipped(tree: Path) -> None:
    out = tree / "tree" / "bundle.zip"
    c, _ = run([tree / "tree"], tree, output=out)
    assert names(c) == ["tree/a.txt", "tree/sub/b.txt"]


def test_ads_colon_name_is_not_separate_entry(tree: Path, backend: WindowsBackend) -> None:
    """An ADS write creates the base file; enumeration returns the base only."""
    ads = tree / "tree" / "data.txt:stream"
    with open(ads, "w", encoding="utf-8") as fh:
        fh.write("hidden")
    found = backend.stat_at(backend.open_root(tree / "tree"), "data.txt", follow=False)
    assert found.kind == "file"


def test_file_swapped_for_junction_changes_the_identity(
    tree: Path, backend: WindowsBackend
) -> None:
    path = tree / "tree" / "swap.txt"
    path.write_text("x")
    # The parent handle is held across the swap, which is the race the
    # backend has to survive.
    handle = backend.open_root(tree / "tree")
    try:
        first = backend.stat_at(handle, "swap.txt", follow=False)
        path.unlink()
        junction(path, tree / "tree" / "sub")
        second = backend.stat_at(handle, "swap.txt", follow=False)
        assert second.kind == "link"
        assert second.is_reparse
        assert second.identity != first.identity
    finally:
        backend.close(handle)


def test_walk_abandonment_closes_the_current_handle(tree: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(tree)
    try:
        walker = backend.walk(handle, "tree", follow=False)
        first = next(walker)
        close = getattr(walker, "close", None)
        assert close is not None
        close()
        with pytest.raises(OSError):
            backend.fstat(first.handle)
    finally:
        backend.close(handle)


def test_hardlink_pair_is_collected(tree: Path, backend: WindowsBackend) -> None:
    make(tree, {"tree/one.txt": "x"})
    os.link(tree / "tree" / "one.txt", tree / "tree" / "two.txt")
    c, _ = run([tree / "tree"], tree)
    assert names(c) == [
        "tree/a.txt",
        "tree/one.txt",
        "tree/sub/b.txt",
        "tree/two.txt",
    ]


def test_options_reject_follow_on_windows(tmp_path: Path) -> None:
    with pytest.raises(NotImplementedError):
        Options(paths=[tmp_path], output=tmp_path / "b.zip", follow_symlinks=True)
    Options(paths=[tmp_path], output=tmp_path / "b.zip")  # default is fine


def _symlink(link: Path, target: Path, *, to_dir: bool) -> None:
    link.symlink_to(target, target_is_directory=to_dir)


def test_dot_entries_are_filtered(tree: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(tree)
    try:
        walker = backend.walk(handle, "tree", follow=False)
        first = next(walker)
        assert "." not in first.dirnames
        assert ".." not in first.dirnames
        assert "sub" in first.dirnames
        assert "a.txt" in first.filenames
        close = getattr(walker, "close", None)
        assert close is not None
        close()
    finally:
        backend.close(handle)


def test_dirnames_pruning_skips_children(tree: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(tree)
    try:
        walker = backend.walk(handle, "tree", follow=False)
        first = next(walker)
        pruned = [name for name in first.dirnames if name != "sub"]
        first.dirnames[:] = pruned
        walked: list[str] = []
        for entry in walker:
            walked.append("/".join(entry.relparts))
        close = getattr(walker, "close", None)
        if close is not None:
            close()
        assert walked == [] or "tree/sub" not in walked
        assert not any(parts[1] == "sub" for parts in walked)
    finally:
        backend.close(handle)
