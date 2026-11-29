"""Progress events: order, byte totals, and what they never carry (GUI plan chunk 2)."""

import io
import os
from pathlib import Path

import pytest
from helpers import PASSWORD, args_for, collect_for, leftovers, make_tree

from zipseal import cli
from zipseal.errors import EXIT_OK, Cancelled
from zipseal.job import run_job
from zipseal.options import Options
from zipseal.passwords import Password
from zipseal.pipeline import write_archive
from zipseal.progress import Progress
from zipseal.write import PartResult

Event = tuple[str, int, int, int]

SECRET = "test-secret-password"
CONTENTS = "PLAINTEXT-SECRET-CONTENTS"


class Recorder:
    """A `Progress` that keeps every event, in order."""

    def __init__(self) -> None:
        self.events: list[Event] = []
        self.part = 0

    def part_started(self, number: int) -> None:
        self.part = number
        self.events.append(("started", number, 0, 0))

    def bytes_written(self, written: int) -> None:
        self.events.append(("bytes", self.part, written, 0))

    def verifying(self, parts: int) -> None:
        self.events.append(("verifying", 0, parts, 0))

    def part_verifying(self, number: int, verified: int, total: int) -> None:
        self.events.append(("verify", number, verified, total))

    def part_verified(self, number: int, size: int) -> None:
        self.events.append(("verified", number, size, 0))

    def of(self, kind: str) -> list[Event]:
        return [e for e in self.events if e[0] == kind]

    def numbers(self, kind: str) -> list[int]:
        return [number for _, number, *_ in self.of(kind)]


def make_src(tmp_path: Path, files: int = 6, size: int = 150_000) -> Path:
    """Incompressible files, so a size cap really does split the archive into parts."""
    src = tmp_path / "src"
    for i in range(files):
        make_tree(src, {f"file-{i:02d}.bin": os.urandom(size)})
    return src


def archive_with(
    tmp_path: Path, *extra: str, name: str = "out"
) -> tuple[list[PartResult], Recorder]:
    """One archive per call, so a test can compare two runs in the same tmp_path."""
    destination = tmp_path / name
    destination.mkdir(exist_ok=True)
    options = args_for([make_src(tmp_path)], destination / "o.zip", *extra)
    rec = Recorder()
    with collect_for(options) as c:
        results = write_archive(options, c, lambda _: Password(PASSWORD), progress=rec)
    return results, rec


def assert_verification_sequence(results: list[PartResult], rec: Recorder) -> None:
    """Check every verify event's values and its position around the lifecycle."""
    kinds = [kind for kind, *_ in rec.events]
    verifying_at = kinds.index("verifying")
    verified_at = {
        number: index for index, (kind, number, *_) in enumerate(rec.events) if kind == "verified"
    }
    for number, result in enumerate(results, 1):
        events = [
            (index, event)
            for index, event in enumerate(rec.events)
            if event[0] == "verify" and event[1] == number
        ]
        total = sum(r.size for r in result.records)
        assert len(events) >= 2
        assert events[0][1] == ("verify", number, 0, total)
        assert events[-1][1] == ("verify", number, total, total)
        values = [event[2] for _, event in events]
        middle = values[1:-1]
        assert values == sorted(values)
        assert all(a < b for a, b in zip(middle, middle[1:], strict=False))
        assert all(0 <= value <= total for value in values)
        assert all(verifying_at < index < verified_at[number] for index, _ in events)
    for number in range(1, len(results)):
        first_next = next(
            index
            for index, event in enumerate(rec.events)
            if event[0] == "verify" and event[1] == number + 1
        )
        assert verified_at[number] < first_next


def test_recorder_is_a_progress() -> None:
    assert isinstance(Recorder(), Progress)


def test_one_part_reports_one_lifecycle(tmp_path: Path) -> None:
    results, rec = archive_with(tmp_path)
    assert len(results) == 1
    assert [kind for kind, *_ in rec.events[:1]] == ["started"]
    assert [kind for kind, *_ in rec.events[-1:]] == ["verified"]
    assert rec.numbers("started") == [1]
    assert rec.of("verified") == [("verified", 1, results[0].size, 0)]
    assert rec.of("bytes"), "the chunk loop reports at least once"
    assert_verification_sequence(results, rec)


def test_verification_progress_is_per_part_and_nondecreasing(tmp_path: Path) -> None:
    results, rec = archive_with(tmp_path, "--max-size", "400KB")
    assert len(results) > 1
    assert_verification_sequence(results, rec)


def test_hide_names_verification_totals_are_inner_entry_sizes(tmp_path: Path) -> None:
    results, rec = archive_with(tmp_path, "--max-size", "400KB", "--hide-names")
    assert len(results) > 1
    assert_verification_sequence(results, rec)


def test_zero_byte_entries_do_not_add_verify_chunks(tmp_path: Path) -> None:
    src = tmp_path / "src"
    make_tree(src, {"empty.txt": b"", "data.txt": b"abc"})
    destination = tmp_path / "out"
    destination.mkdir()
    options = args_for([src], destination / "o.zip")
    rec = Recorder()
    with collect_for(options) as c:
        results = write_archive(options, c, lambda _: Password(PASSWORD), progress=rec)
    assert len(results) == 1
    verify = rec.of("verify")
    assert verify[0] == ("verify", 1, 0, 3)
    assert verify[-1] == ("verify", 1, 3, 3)
    assert [e[2] for e in verify] == [0, 3, 3]
    assert_verification_sequence(results, rec)


def test_wholly_zero_byte_part_reports_two_zero_events(tmp_path: Path) -> None:
    src = tmp_path / "src"
    make_tree(src, {"empty.txt": b""})
    destination = tmp_path / "out"
    destination.mkdir()
    options = args_for([src], destination / "o.zip")
    rec = Recorder()
    with collect_for(options) as c:
        results = write_archive(options, c, lambda _: Password(PASSWORD), progress=rec)
    assert len(results) == 1
    assert rec.of("verify") == [("verify", 1, 0, 0), ("verify", 1, 0, 0)]
    assert_verification_sequence(results, rec)


def test_bytes_grow_and_end_at_the_part_size(tmp_path: Path) -> None:
    results, rec = archive_with(tmp_path, "--max-size", "400KB")
    assert len(results) > 1
    seen: dict[int, int] = {}
    for kind, number, value, total in rec.events:
        if kind == "started":
            seen[number] = 0
        elif kind == "bytes":
            assert value > seen[number], "byte counts only grow"
            seen[number] = value
        elif kind == "verifying":
            assert value == len(results)
        elif kind == "verify":
            assert total == sum(r.size for r in results[number - 1].records)
        else:
            assert kind == "verified"
            assert value == seen[number] == results[number - 1].size
    assert seen == {n: r.size for n, r in enumerate(results, 1)}


def test_parts_are_written_before_any_is_verified(tmp_path: Path) -> None:
    results, rec = archive_with(tmp_path, "--max-size", "400KB")
    assert rec.numbers("started") == list(range(1, len(results) + 1))
    assert rec.numbers("verified") == rec.numbers("started")
    kinds = [kind for kind, *_ in rec.events]
    first_check = kinds.index("verifying")
    assert "started" not in kinds[first_check:]
    assert kinds[first_check + 1 :].count("verified") == len(results)
    assert ("verifying", 0, len(results), 0) in rec.events


def test_planned_parts_report_the_same_shape(tmp_path: Path) -> None:
    """--order size plans the parts upfront; the events do not change shape."""
    streamed, streamed_rec = archive_with(tmp_path, "--max-size", "400KB", name="streamed")
    planned, planned_rec = archive_with(
        tmp_path, "--max-size", "400KB", "--order", "size", name="planned"
    )
    assert len(planned) == len(streamed)
    assert planned_rec.numbers("started") == streamed_rec.numbers("started")
    assert planned_rec.numbers("verified") == streamed_rec.numbers("verified")


def test_hide_names_counts_the_encrypted_part(tmp_path: Path) -> None:
    """With --hide-names the bytes on disk are the outer entry, teed from the inner zip."""
    results, rec = archive_with(tmp_path, "--max-size", "400KB", "--hide-names")
    assert len(results) > 1
    last: dict[int, int] = {}
    for _, number, value, _ in rec.of("bytes"):
        last[number] = value
    assert last == {n: r.size for n, r in enumerate(results, 1)}
    for _, number, _, total in rec.of("verify"):
        assert total == sum(r.size for r in results[number - 1].records)


def test_no_verify_still_reports_finished_parts(tmp_path: Path) -> None:
    """Under --no-verify nothing is decrypted, but every part is still reported."""
    results, rec = archive_with(tmp_path, "--max-size", "400KB", "--no-verify")
    assert len(results) > 1
    assert rec.numbers("verified") == list(range(1, len(results) + 1))
    assert [(n, v) for _, n, v, _ in rec.of("verified")] == [
        (n, r.size) for n, r in enumerate(results, 1)
    ]
    assert rec.of("verify") == []


class _CancelOnVerify(Recorder):
    def __init__(self) -> None:
        super().__init__()
        self.cancelled = False

    def part_verifying(self, number: int, verified: int, total: int) -> None:
        super().part_verifying(number, verified, total)
        if verified > 0 and not self.cancelled:
            self.cancelled = True
            raise Cancelled("cancelled: no archive was written")


class _CancelAtVerificationStart(Recorder):
    def part_verifying(self, number: int, verified: int, total: int) -> None:
        raise Cancelled("cancelled: no archive was written")


def test_cancel_during_verification_cleans_up_split_output(tmp_path: Path) -> None:
    destination = tmp_path / "out"
    destination.mkdir()
    options = args_for([make_src(tmp_path)], destination / "o.zip", "--max-size", "400KB")
    with collect_for(options) as c:
        with pytest.raises(Cancelled):
            write_archive(options, c, lambda _: Password(PASSWORD), progress=_CancelOnVerify())
    assert list(destination.iterdir()) == []
    assert leftovers(destination) == []


def test_cancel_at_verification_start_cleans_up_output(tmp_path: Path) -> None:
    destination = tmp_path / "out"
    destination.mkdir()
    options = args_for([make_src(tmp_path, files=1)], destination / "o.zip")
    with collect_for(options) as c:
        with pytest.raises(Cancelled):
            write_archive(
                options, c, lambda _: Password(PASSWORD), progress=_CancelAtVerificationStart()
            )
    assert list(destination.iterdir()) == []
    assert leftovers(destination) == []


def test_events_carry_no_secrets(tmp_path: Path) -> None:
    """Event payloads are part numbers and byte counts, and nothing else."""
    src = tmp_path / "src"
    make_tree(src, {f"secret-{i}.txt": CONTENTS for i in range(3)})
    options = Options(paths=[src], output=tmp_path / "out.zip")
    rec = Recorder()
    with collect_for(options) as c:
        write_archive(options, c, lambda _: Password(SECRET), progress=rec)
    payload = " ".join(str(e) for e in rec.events)
    for secret in (SECRET, CONTENTS, "secret", str(tmp_path)):
        assert secret not in payload


def test_run_job_forwards_progress(tmp_path: Path) -> None:
    src = tmp_path / "src"
    make_tree(src, {"a.txt": "hello\n", "b.txt": "world\n"})
    (tmp_path / "out").mkdir()
    rec = Recorder()
    options = Options(paths=[src], output=tmp_path / "out/b.zip")
    assert run_job(options, lambda _: Password(PASSWORD), progress=rec) == EXIT_OK
    kinds = [kind for kind, *_ in rec.events]
    assert kinds[0] == "started" and kinds[-1] == "verified"
    assert "verifying" in kinds
    assert set(kinds[1:-1]) == {"bytes", "verify", "verifying"}
    assert rec.of("verified")[0][2] == (tmp_path / "out/b.zip").stat().st_size
    assert (tmp_path / "out/b.zip").exists()


def test_dry_run_reports_no_progress(tmp_path: Path) -> None:
    src = tmp_path / "src"
    make_tree(src, {"a.txt": "hello\n"})
    rec = Recorder()
    options = Options(paths=[src], output=tmp_path / "out.zip", dry_run=True)
    assert run_job(options, lambda _: Password(PASSWORD), progress=rec) == EXIT_OK
    assert rec.events == []
    assert not (tmp_path / "out.zip").exists()


def test_tty_progress_lines() -> None:
    out = io.StringIO()
    progress = cli._TtyProgress(out)
    progress.part_started(1)
    progress.bytes_written(64)
    progress.part_started(2)
    progress.bytes_written(64)
    progress.verifying(2)
    progress.part_verifying(1, 0, 100)
    progress.part_verifying(1, 50, 100)
    progress.part_verifying(1, 100, 100)
    progress.part_verified(1, 100)
    progress.part_verified(2, 200)
    assert out.getvalue() == (
        "zipseal: writing part 1 ...\n"
        "zipseal: writing part 2 ...\n"
        "zipseal: verifying 2 part(s) ...\n"
    )


def test_tty_progress_announces_verification_before_it_runs() -> None:
    out = io.StringIO()
    progress = cli._TtyProgress(out)
    progress.part_started(1)
    progress.verifying(1)
    assert out.getvalue() == "zipseal: writing part 1 ...\nzipseal: verifying 1 part(s) ...\n"


class _FakeTty(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_cli_prints_progress_only_on_a_tty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = make_src(tmp_path, files=6, size=150_000)
    out = tmp_path / "out"
    out.mkdir()
    argv = [
        str(src),
        "-o",
        str(out / "b.zip"),
        "--max-size",
        "400KB",
        "--password-env",
        "ZS_PW",
    ]
    monkeypatch.setenv("ZS_PW", PASSWORD)

    tty = _FakeTty()
    monkeypatch.setattr(cli.sys, "stderr", tty)
    assert cli.main(argv) == EXIT_OK
    lines = tty.getvalue().splitlines()
    writing = [line for line in lines if line.startswith("zipseal: writing part")]
    assert writing == [f"zipseal: writing part {n} ..." for n in range(1, len(writing) + 1)]
    assert f"zipseal: verifying {len(writing)} part(s) ..." in lines
    assert f"zipseal: wrote {len(writing)} parts" in lines[-1]

    normal_tty = _FakeTty()
    monkeypatch.setattr(cli.sys, "stderr", normal_tty)
    normal_argv = [
        str(src),
        "-o",
        str(out / "one.zip"),
        "--password-env",
        "ZS_PW",
    ]
    assert cli.main(normal_argv) == EXIT_OK
    normal_lines = normal_tty.getvalue().splitlines()
    assert "zipseal: writing part 1 ..." in normal_lines
    assert "zipseal: verifying 1 part(s) ..." in normal_lines
    assert normal_lines[-1].startswith("zipseal: wrote 1 part")

    quiet = io.StringIO()
    monkeypatch.setattr(cli.sys, "stderr", quiet)
    assert cli.main([*argv, "--force"]) == EXIT_OK
    assert "writing part" not in quiet.getvalue()
    assert "verifying" not in quiet.getvalue()
    assert "zipseal: wrote" in quiet.getvalue()
