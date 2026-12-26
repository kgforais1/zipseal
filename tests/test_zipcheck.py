"""Corrupt one structure at a time; verification must catch every one (SPEC.md §6.6)."""

import hashlib
import io
import struct
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from helpers import PASSWORD, archive, extract, make_tree
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from zipseal.errors import VerifyError
from zipseal.passwords import Password
from zipseal.verify import verify_part
from zipseal.write import EntryRecord
from zipseal.zipcheck import (
    AES_METHOD,
    CENTRAL,
    CENTRAL_SIG,
    EOCD,
    EOCD_SIG,
    LOCAL,
    LOCAL_SIG,
    MAX16,
    MAX32,
    ZIP64_EOCD,
    ZIP64_EOCD_SIG,
    ZIP64_LOCATOR,
    ZIP64_LOCATOR_SIG,
    CentralEntry,
    _extras,
    check_aes_entries,
    check_inner_tail,
    check_locals,
    read_central,
)

Mutation = Callable[[bytearray], None]


@pytest.fixture
def part(tmp_path: Path) -> tuple[Path, list[EntryRecord]]:
    make_tree(tmp_path / "src", {"a.txt": "alpha" * 100, "b.txt": "bravo" * 50, "d/": ""})
    (tmp_path / "out").mkdir()
    out = tmp_path / "out/p.zip"
    archive([tmp_path / "src"], out)
    records = [
        EntryRecord(n, len(d), n.endswith("/"), hashlib.sha256(d).digest())
        for n, d in extract(out).items()
    ]
    return out, records


def central_offsets(data: bytes) -> list[int]:
    eocd = len(data) - EOCD.size
    *_, cd_size, cd_offset, _ = EOCD.unpack_from(data, eocd)
    offsets, pos = [], cd_offset
    while pos < cd_offset + cd_size:
        assert struct.unpack_from("<I", data, pos)[0] == CENTRAL_SIG
        f = CENTRAL.unpack_from(data, pos)
        offsets.append(pos)
        pos += CENTRAL.size + f[10] + f[11] + f[12]
    return offsets


def set_central(field: int, value: int, entry: int = 0) -> Mutation:
    """Overwrite one field of a central entry. Field offsets follow the CENTRAL struct."""
    layout = {"flags": (8, "<H"), "method": (10, "<H"), "crc": (16, "<I"),
              "comp": (20, "<I"), "uncomp": (24, "<I"), "offset": (42, "<I")}  # fmt: skip
    del layout  # documented above; the callers pass the byte offset directly

    def mutate(data: bytearray) -> None:
        pos = central_offsets(bytes(data))[entry] + field
        width = 2 if field in (8, 10, 34) else 4
        data[pos : pos + width] = value.to_bytes(width, "little")

    return mutate


def truncate_end(data: bytearray) -> None:
    del data[-10:]


def junk_central(data: bytearray) -> None:
    pos = central_offsets(bytes(data))[0]
    data[pos : pos + 40] = b"\xaa" * 40


def eocd_count(data: bytearray) -> None:
    eocd = len(data) - EOCD.size
    data[eocd + 10 : eocd + 12] = (99).to_bytes(2, "little")


def cd_offset_past_end(data: bytearray) -> None:
    eocd = len(data) - EOCD.size
    data[eocd + 16 : eocd + 20] = (len(data) + 100).to_bytes(4, "little")


def bad_central_sig(data: bytearray) -> None:
    pos = central_offsets(bytes(data))[0]
    data[pos : pos + 4] = b"\x00" * 4


def eocd_count_too_small(data: bytearray) -> None:
    eocd = len(data) - EOCD.size
    data[eocd + 8 : eocd + 12] = (2).to_bytes(2, "little") * 2


def zip64_in_size(field: int) -> Mutation:
    def mutate(data: bytearray) -> None:
        set_central(field, 0xFFFFFFFF)(data)

    return mutate


def aes_vendor_version(data: bytearray) -> None:
    """Turn the first central entry into AE-1."""
    pos = central_offsets(bytes(data))[0]
    i = data.index(b"\x01\x99\x07\x00\x02\x00AE", pos)
    data[i + 4 : i + 6] = (1).to_bytes(2, "little")


MUTATIONS: dict[str, Mutation] = {
    "truncated end record": truncate_end,
    "junk central directory": junk_central,
    "eocd entry count": eocd_count,
    "directory offset past end": cd_offset_past_end,
    "central compressed size": set_central(20, 12345),
    "central uncompressed size": set_central(24, 7),
    "central crc": set_central(16, 0xDEADBEEF),
    "central method": set_central(10, 8),
    "central flags": set_central(8, 0x0808),
    "central local offset": set_central(42, 3),
    "second entry offset": set_central(42, 0, entry=1),
    "central aes extra": aes_vendor_version,
    "central bad signature": bad_central_sig,
    "central multi-disk entry": set_central(34, 1),
    "central compressed size is zip64 without extra": zip64_in_size(20),
    "central uncompressed size is zip64 without extra": zip64_in_size(24),
    "central local offset is zip64 without extra": zip64_in_size(42),
    "eocd entry count too small": eocd_count_too_small,
}


@pytest.mark.parametrize("name", list(MUTATIONS))
def test_mutation_fails_verification(name: str, part: tuple[Path, list[EntryRecord]]) -> None:
    path, records = part
    verify_part(path, Password(PASSWORD), records)  # unmutated part passes
    data = bytearray(path.read_bytes())
    MUTATIONS[name](data)
    path.write_bytes(bytes(data))
    with pytest.raises(VerifyError):
        verify_part(path, Password(PASSWORD), records)


@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(offset=st.integers(min_value=0), byte=st.integers(min_value=0, max_value=255))
def test_random_byte_mutation_never_crashes(
    offset: int, byte: int, part: tuple[Path, list[EntryRecord]]
) -> None:
    """A mutated part is either still valid or a VerifyError, never a crash."""
    path, records = part
    original = path.read_bytes()
    data = bytearray(original)
    pos = offset % len(data)
    if data[pos] == byte:
        return
    data[pos] = byte
    path.write_bytes(bytes(data))
    try:
        verify_part(path, Password(PASSWORD), records)
    except VerifyError:
        pass
    finally:
        path.write_bytes(original)


@pytest.mark.parametrize("cut", [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 100, 1000])
def test_truncated_end_always_fails(cut: int, part: tuple[Path, list[EntryRecord]]) -> None:
    """Cutting the archive short never verifies."""
    path, records = part
    original = path.read_bytes()
    path.write_bytes(original[:-cut])
    try:
        with pytest.raises(VerifyError):
            verify_part(path, Password(PASSWORD), records)
    finally:
        path.write_bytes(original)


def test_records_must_match(part: tuple[Path, list[EntryRecord]]) -> None:
    path, records = part
    wrong = [EntryRecord(r.arcname, r.size + 1, r.is_dir, r.sha256) for r in records]
    with pytest.raises(VerifyError, match="does not list the files"):
        verify_part(path, Password(PASSWORD), wrong)


def test_zip64_end_records_checked(tmp_path: Path) -> None:
    """A part with 64-bit entries has Zip64 end records; disagreeing counts are caught."""
    from zipseal import plan

    make_tree(tmp_path / "src", {"a.txt": "x"})
    (tmp_path / "out").mkdir()
    out = tmp_path / "out/p.zip"
    original = plan.ZIP64_FROM_INDEX
    plan.ZIP64_FROM_INDEX = 0
    try:
        archive([tmp_path / "src"], out)
    finally:
        plan.ZIP64_FROM_INDEX = original
    data = bytearray(out.read_bytes())
    z64 = data.rindex(struct.pack("<I", ZIP64_EOCD_SIG))
    assert z64 + ZIP64_EOCD.size + 20 + EOCD.size == len(data)
    records = [EntryRecord("src/a.txt", 1, False, hashlib.sha256(b"x").digest())]
    verify_part(out, Password(PASSWORD), records)
    # Both Zip64 entry counts (this disk, total) set to 5: still caught.
    data[z64 + 24 : z64 + 40] = (5).to_bytes(8, "little") * 2
    out.write_bytes(bytes(data))
    with pytest.raises(VerifyError):
        verify_part(out, Password(PASSWORD), records)


def _read_central(data: bytes) -> tuple[list[CentralEntry], int]:
    return read_central(lambda offset, size: data[offset : offset + size], len(data), "probe")


def _synth_eocd(**fields: int) -> bytes:
    values = {"disk": 0, "cd_disk": 0, "n_disk": 0, "n_total": 0, "cd_size": 0, "cd_offset": 0}
    values.update(fields)
    return EOCD.pack(
        EOCD_SIG,
        values["disk"],
        values["cd_disk"],
        values["n_disk"],
        values["n_total"],
        values["cd_size"],
        values["cd_offset"],
        0,
    )


def _synth_zip64(**fields: int) -> bytes:
    values = {
        "sig": ZIP64_EOCD_SIG,
        "size": ZIP64_EOCD.size - 12,
        "disk": 0,
        "cd_disk": 0,
        "n_disk": 0,
        "n_total": 0,
        "cd_size": 0,
        "cd_offset": 0,
    }
    values.update(fields)
    return ZIP64_EOCD.pack(
        values["sig"],
        values["size"],
        45,
        45,
        values["disk"],
        values["cd_disk"],
        values["n_disk"],
        values["n_total"],
        values["cd_size"],
        values["cd_offset"],
    )


def _sentinel_eocd() -> bytes:
    return _synth_eocd(
        disk=MAX16, cd_disk=MAX16, n_disk=MAX16, n_total=MAX16, cd_size=MAX32, cd_offset=MAX32
    )


def _zip64_probe(
    eocd: bytes, *, z: bytes | None = None, locator: tuple[int, int, int] = (0, 0, 1)
) -> bytes:
    return (
        (z if z is not None else _synth_zip64())
        + ZIP64_LOCATOR.pack(ZIP64_LOCATOR_SIG, *locator)
        + eocd
    )


def test_read_central_rejects_too_short() -> None:
    with pytest.raises(VerifyError, match="too short to be a zip"):
        _read_central(b"\x00" * (EOCD.size - 1))


def test_read_central_rejects_zip64_locator_and_record_edges() -> None:
    eocd = _sentinel_eocd()
    cases = [
        (_zip64_probe(eocd, locator=(1, 0, 1)), "multi-disk Zip64 locator"),
        (_zip64_probe(eocd, locator=(0, 1, 1)), "not where the locator says"),
        (_zip64_probe(eocd, z=_synth_zip64(size=0)), "malformed Zip64 end record"),
        (_zip64_probe(eocd, z=_synth_zip64(disk=1)), "multi-disk Zip64 fields are set"),
    ]
    for data, message in cases:
        with pytest.raises(VerifyError, match=message):
            _read_central(data)


@pytest.mark.parametrize(
    ("eocd", "z", "what"),
    [
        (
            _synth_eocd(n_disk=3, n_total=3, cd_size=MAX32, cd_offset=MAX32),
            _synth_zip64(n_disk=4, n_total=4),
            "entry count",
        ),
        (
            _synth_eocd(n_disk=MAX16, n_total=MAX16, cd_size=7, cd_offset=MAX32),
            _synth_zip64(n_disk=MAX16, n_total=MAX16, cd_size=8, cd_offset=MAX32),
            "directory size",
        ),
        (
            _synth_eocd(n_disk=MAX16, n_total=MAX16, cd_size=MAX32, cd_offset=7),
            _synth_zip64(n_disk=MAX16, n_total=MAX16, cd_size=MAX32, cd_offset=8),
            "directory offset",
        ),
    ],
)
def test_read_central_rejects_disagreeing_zip64_records(eocd: bytes, z: bytes, what: str) -> None:
    with pytest.raises(VerifyError, match=f"end records disagree on the {what}"):
        _read_central(_zip64_probe(eocd, z=z))


def test_read_central_requires_zip64_records_when_values_need_them() -> None:
    with pytest.raises(VerifyError, match="no Zip64 end record exists"):
        _read_central(_synth_eocd(cd_size=MAX32))


def test_extras_rejects_truncated_fields_and_duplicates() -> None:
    with pytest.raises(VerifyError, match="truncated extra field"):
        _extras(b"\x01\x00", "probe")
    with pytest.raises(VerifyError, match="truncated extra field"):
        _extras(b"\x01\x00\x05\x00ab", "probe")
    with pytest.raises(VerifyError, match="duplicate extra field 0x0001"):
        _extras(b"\x01\x00\x00\x00\x01\x00\x00\x00", "probe")


def test_check_locals_rejects_bad_signature_and_descriptor() -> None:
    entry = CentralEntry("x", 0, AES_METHOD, 0, 0, 0, 0, b"", b"x")
    zeros = b"\x00" * LOCAL.size
    with pytest.raises(VerifyError, match="bad local header signature"):
        check_locals(lambda offset, size: zeros[offset : offset + size], [entry], 0, "probe")

    local = LOCAL.pack(LOCAL_SIG, 0, 0x08, AES_METHOD, 0, 0, 0, 0, 0, 1, 0)
    data = local + b"x" + b"\x00" * 16
    descriptor_entry = CentralEntry("x", 0x08, AES_METHOD, 0, 0, 0, 0, b"", b"x")
    with pytest.raises(VerifyError, match="bad data descriptor"):
        check_locals(
            lambda offset, size: data[offset : offset + size],
            [descriptor_entry],
            len(data),
            "probe",
        )


def _aes_entry(**overrides: object) -> CentralEntry:
    fields: dict[str, object] = {
        "name": "a.txt",
        "flags": 0x01,
        "method": AES_METHOD,
        "crc": 0,
        "compressed": 0,
        "uncompressed": 0,
        "offset": 0,
        "aes": struct.pack("<H2sBH", 2, b"AE", 3, 0),
        "raw_name": b"a.txt",
    }
    fields.update(overrides)
    return CentralEntry(**fields)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"flags": 0}, "not AES encrypted"),
        ({"method": 8}, "not AES encrypted"),
        ({"aes": b""}, "malformed AES field"),
        ({"aes": struct.pack("<H2sBH", 1, b"AE", 3, 0)}, "not AE-2 AES-256"),
        ({"aes": struct.pack("<H2sBH", 2, b"ZZ", 3, 0)}, "not AE-2 AES-256"),
        ({"aes": struct.pack("<H2sBH", 2, b"AE", 1, 0)}, "not AE-2 AES-256"),
        ({"crc": 1}, "AE-2 entry has a non-zero CRC"),
    ],
)
def test_check_aes_entries_requires_ae2_aes256(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(VerifyError, match=message):
        check_aes_entries([_aes_entry(**overrides)], "probe")


def _inner_zip(contents: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as zf:
        for name, data in contents.items():
            zf.writestr(name, data)
    return buffer.getvalue()


def test_inner_tail_rejects_a_truncated_tail() -> None:
    with pytest.raises(VerifyError, match="central directory is larger than expected"):
        check_inner_tail(b"", 100, [], "probe")


def test_inner_tail_checks_encryption_order_and_first_offset() -> None:
    raw = _inner_zip({"a.txt": b"x"})
    records = [EntryRecord("a.txt", 1, False, b"")]
    check_inner_tail(raw, len(raw), records, "probe")
    cd_offset = EOCD.unpack_from(raw, len(raw) - EOCD.size)[6]

    encrypted = bytearray(raw)
    set_central(8, 0x0001)(encrypted)
    with pytest.raises(VerifyError, match="inner entries must not be encrypted"):
        check_inner_tail(bytes(encrypted), len(raw), records, "probe")

    out_of_order = bytearray(raw)
    set_central(42, cd_offset)(out_of_order)
    with pytest.raises(VerifyError, match="local header offset is out of order"):
        check_inner_tail(bytes(out_of_order), len(raw), records, "probe")

    shifted = bytearray(raw)
    set_central(42, 5)(shifted)
    with pytest.raises(VerifyError, match="first entry does not start at offset 0"):
        check_inner_tail(bytes(shifted), len(raw), records, "probe")


def test_read_central_rejects_bad_signature_and_truncated_entry(
    part: tuple[Path, list[EntryRecord]],
) -> None:
    path, _ = part
    bad_sig = bytearray(path.read_bytes())
    pos = central_offsets(bytes(bad_sig))[0]
    bad_sig[pos : pos + 4] = b"\x00" * 4
    with pytest.raises(VerifyError, match="bad signature"):
        _read_central(bytes(bad_sig))

    truncated = bytearray(path.read_bytes())
    pos = central_offsets(bytes(truncated))[0]
    truncated[pos + 28 : pos + 30] = (1000).to_bytes(2, "little")
    with pytest.raises(VerifyError, match="truncated"):
        _read_central(bytes(truncated))

    bad_name = bytearray(path.read_bytes())
    pos = central_offsets(bytes(bad_name))[0]
    bad_name[pos + CENTRAL.size] = 0xFF
    with pytest.raises(VerifyError, match="name is not UTF-8"):
        _read_central(bytes(bad_name))


def test_check_locals_rejects_bytes_before_the_central_directory() -> None:
    with pytest.raises(VerifyError, match="bytes between the last entry"):
        check_locals(lambda offset, size: b"", [], 5, "probe")
