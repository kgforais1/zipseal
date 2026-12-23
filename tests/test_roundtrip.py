"""Round-trip property: any tree archives and extracts to the same files (SPEC.md §6.1)."""

import tempfile
from pathlib import Path

from helpers import PASSWORD, archive
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from stream_unzip import stream_unzip

from zipseal.errors import InputError

# Windows refuses these as ordinary file names, whatever the platform.
RESERVED = (
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)

# Mixed case so the case-folded dedupe below is actually exercised.
NAME = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-",
    min_size=1,
    max_size=8,
).filter(lambda name: name.casefold() not in RESERVED)
COMPONENTS = st.lists(NAME, min_size=1, max_size=3)
CONTENT = st.one_of(
    st.binary(max_size=300),
    st.text(max_size=120).map(lambda text: text.encode("utf-8")),
)
ITEM = st.tuples(COMPONENTS, st.one_of(st.none(), CONTENT))


def _tree(items: list[tuple[list[str], bytes | None]]) -> dict[str, bytes | None]:
    """Keep one entry per path, folded as a case-insensitive disk would."""
    tree: dict[str, bytes | None] = {}
    folded_paths: set[str] = set()
    folded_files: set[str] = set()
    for parts, data in items:
        rel = "/".join(parts)
        key = rel.casefold()
        if key in folded_paths:
            continue
        # A file cannot be a parent of something else, in either order, and
        # the comparison is case-folded because the disk is.
        ancestors = ["/".join(parts[:depth]).casefold() for depth in range(1, len(parts))]
        if any(ancestor in folded_files for ancestor in ancestors):
            continue
        if data is not None and any(other.startswith(key + "/") for other in folded_paths):
            continue
        folded_paths.add(key)
        if data is not None:
            folded_files.add(key)
        tree[rel] = data
    return tree


TREE = (
    st.lists(ITEM, max_size=8)
    .map(_tree)
    .filter(lambda tree: any(data is not None for data in tree.values()))
)


def _dir_entries(src: Path) -> set[str]:
    """Directory members zipseal writes: one per empty directory, and `src/`.

    A folder with contents is not an entry, so only empty ones appear.
    """
    found: set[str] = set()
    for path in [src, *(p for p in src.rglob("*") if p.is_dir())]:
        if any(path.iterdir()):
            continue
        rel = path.relative_to(src).as_posix()
        found.add("src/" if rel == "." else f"src/{rel}/")
    return {name.casefold() for name in found}


def _materialise(tree: dict[str, bytes | None], src: Path) -> dict[str, bytes]:
    expected: dict[str, bytes] = {}
    for rel, data in tree.items():
        path = src / rel
        if data is None:
            path.mkdir(parents=True, exist_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            expected[f"src/{rel}".casefold()] = data
    return expected


def _members(path: Path) -> tuple[dict[str, bytes], set[str]]:
    """File contents and directory names, after proving no name repeats.

    `helpers.extract` returns a dict, which would silently keep only the last
    of two members with the same name, so the sequence is checked first.
    """
    entries = [
        (name.decode(), b"".join(chunks))
        for name, _, chunks in stream_unzip([path.read_bytes()], password=PASSWORD.encode())
    ]
    # A case-insensitive disk returns one spelling; two spellings would be a
    # real collision. Directories are entries too, so check all of them.
    assert len({name.casefold() for name, _ in entries}) == len(entries)
    files = {name.casefold(): data for name, data in entries if not name.endswith("/")}
    dirs = {name.casefold() for name, _ in entries if name.endswith("/")}
    return files, dirs


@settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(tree=TREE, level=st.sampled_from([0, 1, 6, 9]))
def test_roundtrip(tree: dict[str, bytes | None], level: int, tmp_path: Path) -> None:
    # Hypothesis reuses tmp_path across examples, so each gets its own tree.
    work = Path(tempfile.mkdtemp(dir=tmp_path))
    src = work / "src"
    src.mkdir()
    expected = _materialise(tree, src)
    (work / "out").mkdir()
    out = work / "out/b.zip"
    archive([src], out, "--level", str(level))
    files, dirs = _members(out)
    assert files == expected
    assert dirs == _dir_entries(src)


@settings(
    max_examples=15,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(tree=TREE, cap=st.integers(min_value=256, max_value=4096))
def test_roundtrip_across_parts(tree: dict[str, bytes | None], cap: int, tmp_path: Path) -> None:
    """Every part opens on its own, and together they hold the whole tree."""
    work = Path(tempfile.mkdtemp(dir=tmp_path))
    src = work / "src"
    src.mkdir()
    expected = _materialise(tree, src)
    (work / "out").mkdir()
    out = work / "out/b.zip"
    try:
        archive([src], out, "--max-size", str(cap))
    except InputError as exc:
        # A single entry larger than the cap is its own documented refusal.
        assert "cannot fit" in str(exc), exc
        return
    merged: dict[str, bytes] = {}
    seen_dirs: set[str] = set()
    parts = sorted((work / "out").iterdir())
    for part in parts:
        assert part.suffix == ".zip"
        found, dirs = _members(part)
        assert not (merged.keys() & found.keys()), "a file is in two parts"
        assert not (seen_dirs & dirs), "a directory is in two parts"
        merged.update(found)
        seen_dirs |= dirs
    assert merged == expected
    assert seen_dirs == _dir_entries(src)
