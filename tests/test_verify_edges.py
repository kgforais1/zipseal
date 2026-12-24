"""verify.py edges: entry mismatches, reopen failure and inner payload checks."""

from pathlib import Path

import pytest
from helpers import PASSWORD, archive, extract, make_tree

import zipseal.verify as verify_mod
from zipseal.errors import VerifyError
from zipseal.passwords import Password
from zipseal.verify import _verify_inner, verify_part
from zipseal.write import EntryRecord
from zipseal.zipcheck import EOCD, EOCD_SIG


@pytest.fixture
def part(tmp_path: Path) -> tuple[Path, list[EntryRecord]]:
    import hashlib

    src = tmp_path / "src"
    make_tree(src, {"a.txt": b"x"})
    (tmp_path / "out").mkdir()
    out = tmp_path / "out" / "p.zip"
    archive([src], out)
    records = [
        EntryRecord(name, len(data), name.endswith("/"), hashlib.sha256(data).digest())
        for name, data in extract(out).items()
    ]
    return out, records


def test_verify_part_rejects_a_hash_mismatch(part: tuple[Path, list[EntryRecord]]) -> None:
    path, records = part
    wrong = [EntryRecord(r.arcname, r.size, r.is_dir, b"\x00" * 32) for r in records]
    with pytest.raises(VerifyError, match="does not match its source"):
        verify_part(path, Password(PASSWORD), wrong)


def test_verify_part_rejects_missing_entries(part: tuple[Path, list[EntryRecord]]) -> None:
    path, records = part
    extra = EntryRecord("extra.txt", 0, False, b"\x00" * 32)
    with pytest.raises(VerifyError, match="entries are missing"):
        verify_part(path, Password(PASSWORD), [*records, extra])


def test_verify_part_reports_a_reopen_failure(tmp_path: Path) -> None:
    with pytest.raises(VerifyError, match="cannot reopen for verification"):
        verify_part(tmp_path / "missing.zip", Password(PASSWORD), [])


def test_verify_inner_rejects_a_foreign_first_entry() -> None:
    with pytest.raises(VerifyError, match="does not hold payload.zip"):
        _verify_inner("p.zip", [], [], (0, 0))


def test_verify_inner_drains_the_payload_and_rejects_extra_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty = EOCD.pack(EOCD_SIG, 0, 0, 0, 0, 0, 0, 0)
    monkeypatch.setattr(verify_mod, "stream_unzip", lambda *args, **kwargs: iter(()))
    outer = [(b"payload.zip", None, iter([empty]))]
    _verify_inner("p.zip", outer, [], (len(empty), len(empty)))

    outer_with_extra = [
        (b"payload.zip", None, iter([empty])),
        (b"extra", None, iter([b""])),
    ]
    with pytest.raises(VerifyError, match="holds more than payload.zip"):
        _verify_inner("p.zip", outer_with_extra, [], (len(empty), len(empty)))


def test_verify_part_rejects_an_unexpected_entry(part: tuple[Path, list[EntryRecord]]) -> None:
    path, records = part
    wrong = [EntryRecord("other.txt", r.size, r.is_dir, r.sha256) for r in records]
    with pytest.raises(VerifyError, match="unexpected entry"):
        verify_part(path, Password(PASSWORD), wrong)
