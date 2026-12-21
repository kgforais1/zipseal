"""Round-trip property: any tree archives and extracts to the same files (SPEC.md §6.1)."""

import tempfile
from pathlib import Path

from helpers import archive, extract
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from zipseal.errors import InputError

# Windows refuses these as ordinary file names, whatever the platform.
RESERVED = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)}

NAME = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_-", min_size=1, max_size=8).filter(
    lambda name: name not in RESERVED and not name.endswith((".", " "))
)
COMPONENTS = st.lists(NAME, min_size=1, max_size=3)
CONTENT = st.one_of(
    st.binary(max_size=300),
    st.text(max_size=120).map(lambda text: text.encode("utf-8")),
)
ITEM = st.tuples(COMPONENTS, st.one_of(st.none(), CONTENT))


def _tree(items: list[tuple[list[str], bytes | None]]) -> dict[str, bytes | None]:
    """Keep one entry per path (folded, as a case-insensitive disk would)."""
    tree: dict[str, bytes | None] = {}
    folded: set[str] = set()
    for parts, data in items:
        rel = "/".join(parts)
        key = rel.casefold()
        if key in folded:
            continue
        # A file cannot be a parent of something else.
        if any(prefix in tree and tree[prefix] is not None for prefix in _parents(parts)):
            continue
        folded.add(key)
        tree[rel] = data
    return tree


def _parents(parts: list[str]) -> list[str]:
    return ["/".join(parts[:depth]) for depth in range(1, len(parts) + 1)]


TREE = st.lists(ITEM, max_size=8).map(_tree)


def _materialise(tree: dict[str, bytes | None], src: Path) -> dict[str, bytes]:
    expected: dict[str, bytes] = {}
    for rel, data in tree.items():
        path = src / rel
        if data is None:
            path.mkdir(parents=True, exist_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            expected[f"src/{rel}"] = data
    return expected


def _files(extracted: dict[str, bytes]) -> dict[str, bytes]:
    return {name: data for name, data in extracted.items() if not name.endswith("/")}


@settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(tree=TREE)
def test_roundtrip(tree: dict[str, bytes | None], tmp_path: Path) -> None:
    # Hypothesis reuses tmp_path across examples, so each gets its own tree.
    work = Path(tempfile.mkdtemp(dir=tmp_path))
    src = work / "src"
    src.mkdir()
    expected = _materialise(tree, src)
    (work / "out").mkdir()
    out = work / "out/b.zip"
    archive([src], out)
    assert _files(extract(out)) == expected


@settings(
    max_examples=15,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(tree=TREE, cap=st.integers(min_value=1024, max_value=4096))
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
    except InputError:
        # A single entry larger than the cap is its own documented refusal.
        return
    merged: dict[str, bytes] = {}
    parts = sorted((work / "out").iterdir())
    for part in parts:
        assert part.suffix == ".zip"
        merged.update(_files(extract(part)))
    assert merged == expected
