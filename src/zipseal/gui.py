"""The desktop GUI's controller: the whole GUI with no Tk in it (plan: Desktop GUI).

`Controller` turns the window's plain values into `Options`, checks the two
password fields, generates a password on the calling (main) thread before the
worker exists, and runs one job in a daemon thread that reports back over a
`queue.Queue`. The worker never touches a widget and the view never touches the
job.

`gui_view` is the window; it is imported by `main()` below, so importing this
module (and testing the controller) needs no display.

Security rules for this pair of modules (plan, "Security rules for the GUI"):
password fields are always masked; a generated password is made on the main
thread, reaches the worker only through the `get_password` callback, is shown in
a modal only after a successful run, and is never written to the log area (the
core is called without a `password_out`, so it has nowhere to print one); the
fields are cleared after every run; nothing is persisted; and error dialogs show
`ZipsealError` messages only, with one generic line for anything unexpected.
"""

from __future__ import annotations

import io
import os
import queue
import threading
import time
import traceback
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import NamedTuple, TextIO

from zipseal import passwords
from zipseal.errors import EXIT_USAGE, EXIT_WRITE, Cancelled, UsageError, ZipsealError
from zipseal.job import run_job
from zipseal.options import Options
from zipseal.output import Output
from zipseal.passwords import Password
from zipseal.progress import Progress
from zipseal.sizes import parse_size


# ── what the worker puts on the queue, as typed events ────────────────────────
class Log(NamedTuple):
    """One line for the log area: the core's warnings and its final report."""

    line: str


class ProgressUpdate(NamedTuple):
    """One of the core's `Progress` events, for the status line and the bar."""

    phase: str  # "started", "bytes", "verifying", "verify" or "verified"
    number: int  # the part, or 0 when the phase has no part number
    value: int  # bytes written, bytes hashed for "verify", or verified size
    total: int = 0  # plaintext bytes in the part for "verify", otherwise 0


class Error(NamedTuple):
    """A `ZipsealError` message, or the one generic line for anything unexpected."""

    message: str


class Stopped(NamedTuple):
    """The user cancelled the run, and nothing was written."""

    message: str


class Done(NamedTuple):
    """The worker finished: the run either succeeded or already reported why not."""


Event = Log | ProgressUpdate | Error | Stopped | Done

UNEXPECTED = "zipseal stopped: an unexpected error, and no archive was written"


@dataclass(frozen=True)
class JobSpec:
    """What the window lets the user set, as plain values (plan: Screen).

    `max_size` is in bytes, `level` is a deflate level, and `excludes` is text
    with one glob per line, like the CLI's repeated `--exclude`.
    """

    paths: list[Path]
    output: Path
    max_size: int | None
    level: int
    excludes: str = ""
    follow_symlinks: bool = False
    hide_names: bool = False
    force: bool = False
    dry_run: bool = False


class _LogSink(io.StringIO):
    """A warning sink that turns worker output into queue events and keeps no text.

    It is a `StringIO` because the core's sinks are typed as text streams. Each
    complete line becomes a `Log` event for the view to append, and is not kept,
    so nothing the worker writes accumulates here.
    """

    def __init__(self, events: queue.Queue[Event]) -> None:
        super().__init__()
        self._events = events
        self._pending = ""

    def write(self, text: str) -> int:
        self._pending += text
        while "\n" in self._pending:
            line, _, self._pending = self._pending.partition("\n")
            if line:
                self._events.put(Log(line))
        return len(text)

    def flush(self) -> None:
        """Nothing is buffered on disk, so `print(..., flush=True)` changes nothing."""


BYTES_INTERVAL = 0.1  # seconds between byte-count events, so the queue stays short


class _QueueProgress:
    """A `Progress` that puts events on the queue. It runs in the worker thread, so
    the queue is the only thing it touches.

    Byte counts are running totals, so each one replaces the last. At most one
    writing or intermediate verification event is queued per `BYTES_INTERVAL`,
    which bounds the queue however fast the disk is. Verification always queues
    its initial zero and terminal total.

    It is also where a cancel lands. The core calls it once per chunk written
    and during verification, so raising `Cancelled` here stops the job within
    one chunk, and the core's usual cleanup removes the `.temp` files.
    """

    def __init__(self, events: queue.Queue[Event], cancel: threading.Event) -> None:
        self._events = events
        self._cancel = cancel
        self._last_bytes = float("-inf")
        self._last_verify = float("-inf")

    def _check(self) -> None:
        if self._cancel.is_set():
            raise Cancelled("cancelled: no archive was written")

    def part_started(self, number: int) -> None:
        self._check()
        self._events.put(ProgressUpdate("started", number, 0))
        self._last_bytes = float("-inf")

    def bytes_written(self, written: int) -> None:
        self._check()
        now = time.monotonic()
        if now - self._last_bytes >= BYTES_INTERVAL:
            self._last_bytes = now
            self._events.put(ProgressUpdate("bytes", 0, written))

    def verifying(self, parts: int) -> None:
        self._check()
        self._events.put(ProgressUpdate("verifying", 0, parts))

    def part_verifying(self, number: int, verified: int, total: int) -> None:
        self._check()
        now = time.monotonic()
        if verified == 0:
            self._last_verify = float("-inf")
        if verified == total or now - self._last_verify >= BYTES_INTERVAL:
            self._last_verify = now
            self._events.put(ProgressUpdate("verify", number, verified, total))

    def part_verified(self, number: int, size: int) -> None:
        self._check()
        self._events.put(ProgressUpdate("verified", number, size))


ICON = Path(__file__).with_name("icon.svg")
CUSTOM_SIZE = "Custom…"
SIZE_PRESETS = (
    "no limit",
    "10 MB",
    "20 MB",
    "100 MB",
    "500 MB",
    "1 GB",
    "5 GB",
    "10 GB",
    "20 GB",
    CUSTOM_SIZE,
)


def parse_max_size(text: str, custom_mb: str = "") -> int | None:
    """Turn the size choice into a cap in bytes, or None for no limit.

    `CUSTOM_SIZE` takes its value from `custom_mb`, a plain number of
    megabytes (1 MB = 1,000,000 bytes, as in the CLI).
    """
    stripped = text.strip()
    if stripped.lower() in ("", "no limit"):
        return None
    if stripped == CUSTOM_SIZE:
        return _parse_custom_mb(custom_mb)
    return parse_size(stripped)


def _parse_custom_mb(text: str) -> int:
    stripped = text.strip()
    if not stripped:
        raise UsageError("enter the custom part size in MB")
    try:
        megabytes = Decimal(stripped)
    except InvalidOperation:
        raise UsageError(
            f"the custom part size must be a number of MB, such as 25, not {stripped!r}"
        ) from None
    if not megabytes.is_finite():
        raise UsageError(f"the custom part size must be a number of MB, not {stripped!r}")
    if megabytes <= 0:
        raise UsageError(f"the custom part size must be greater than zero, not {stripped!r}")
    size = megabytes * 1_000_000
    if size != size.to_integral_value():
        raise UsageError(f"the custom part size {stripped!r} MB is not a whole number of bytes")
    return int(size)


def parse_level(text: str) -> int:
    """Turn the level box into a deflate level."""
    try:
        level = int(text.strip())
    except ValueError:
        raise UsageError(
            f"the compression level must be a whole number from 0 to 9, not {text.strip()!r}"
        ) from None
    if not 0 <= level <= 9:
        raise UsageError(f"the compression level must be from 0 to 9, not {level}")
    return level


def build_options(spec: JobSpec) -> Options:
    """Turn a `JobSpec` into `Options`, as `cli.parse_args` does for the CLI.

    Raises `UsageError` for anything the window should report before a thread
    starts. The screen has no manifest or verify switch, so those stay off, and
    `default_excludes` stays on: the junk-file globs are always skipped.
    """
    if not spec.paths:
        raise UsageError("add at least one file or folder")
    if not spec.output.name:
        # An empty output box arrives as `Path("")`, which is `Path(".")`.
        raise UsageError("choose an output name")
    excludes = [line.strip() for line in spec.excludes.splitlines() if line.strip()]
    return Options(
        paths=list(spec.paths),
        output=spec.output,
        max_size=spec.max_size,
        level=spec.level,
        excludes=excludes,
        default_excludes=True,
        follow_symlinks=spec.follow_symlinks,
        hide_names=spec.hide_names,
        order="path",
        no_verify=False,
        force=spec.force,
        dry_run=spec.dry_run,
    )


def save_as_start(current: str) -> tuple[str, str]:
    """The folder and bare file name to open the `Save as…` dialog with.

    The dialog's name field must get a name, never the whole path. Given a path,
    macOS shows it in that field, and what the user types is added to it.
    """
    text = current.strip()
    if not text:
        return "", ""
    path = Path(text)
    # Windows has no per-user "~name" convention, and its expanduser can
    # silently mangle such a name, so only "~", "~/..." and "~\\..." expand there.
    windows_ambiguous = (
        os.name == "nt"
        and text.startswith("~")
        and not text.startswith(("~/", "~\\"))
        and text != "~"
    )
    if not windows_ambiguous:
        try:
            path = path.expanduser()
        except RuntimeError:  # "~name" with no such user is a literal name
            pass
    folder = path.parent
    return (str(folder) if folder != Path() and folder.is_dir() else ""), path.name


def existing_outputs(options: Options) -> list[Path]:
    """The names this run would write over (SPEC.md §6.5), for the overwrite question.

    A folder that cannot be listed is not reported here; the job itself reports it,
    with the message the CLI would show.
    """
    try:
        return Output(options.output, force=False).existing()
    except ZipsealError:
        return []


class Controller:
    """One window's model: it runs a job and reports over a queue.

    This is plain Python, so it is testable without a display. The view reads its
    widgets into a `JobSpec`, calls `start`, and drains `poll()` from `after()`.
    The worker thread only puts events on the queue.
    """

    def __init__(self) -> None:
        self.events: queue.Queue[Event] = queue.Queue()
        self._generated: Password | None = None
        self._cancel = threading.Event()

    # ── main thread ───────────────────────────────────────────────────────────

    def start(
        self,
        spec: JobSpec,
        *,
        generate: bool = False,
        password: str = "",
        confirm: str = "",
    ) -> None:
        """Validate, then run `spec` in a daemon thread.

        Raises `UsageError` for anything the window should show without starting a
        thread: a malformed option, or two passwords that do not match. Password
        length and content stay the core's check, not this one's.
        """
        options = build_options(spec)
        secret: Password | None = None
        if generate and not spec.dry_run:
            # Made here, on the main thread, before the worker exists (plan).
            self._generated = secret = passwords.generate()
        elif not spec.dry_run and not generate:
            if password != confirm:
                raise UsageError("the two passwords do not match")
            secret = Password(password)
        # A dry run never asks for a password (SPEC.md §6.6), so there is nothing
        # to hand over.
        holder = secret if secret is not None else Password("")

        self._cancel = threading.Event()  # a fresh one, so an old cancel cannot leak in
        progress = _QueueProgress(self.events, self._cancel)
        log = _LogSink(self.events)
        threading.Thread(
            target=self._work,
            args=(options, holder, progress, log),
            daemon=True,
        ).start()

    def cancel(self) -> None:
        """Ask the running job to stop. It stops at its next progress event.

        Collecting the inputs reports no progress, so a cancel there waits for the
        first part to start. Publication reports none either, so a run that is
        already renaming its parts finishes.
        """
        self._cancel.set()

    def poll(self) -> list[Event]:
        """Everything queued since the last call, oldest first."""
        events: list[Event] = []
        while True:
            try:
                events.append(self.events.get_nowait())
            except queue.Empty:
                return events

    def take_generated_password(self) -> Password | None:
        """Hand the generated password to the caller exactly once.

        Only call this after a `Done` event, on the main thread: the worker reads
        nothing else from the controller, and a failed run has already cleared it.
        """
        password, self._generated = self._generated, None
        return password

    def clear_password(self) -> None:
        """Forget any generated password: the run failed, or it is over."""
        self._generated = None

    # ── worker thread ─────────────────────────────────────────────────────────

    def _work(
        self,
        options: Options,
        password: Password,
        progress: Progress,
        log: TextIO,
    ) -> None:
        ending: Event
        try:
            # No `password_out`: the generated password is shown in a modal, never
            # in the log area.
            run_job(options, lambda _: password, progress=progress, warn=log, out=log)
        except Cancelled as exc:
            ending = Stopped(str(exc))
        except ZipsealError as exc:
            ending = Error(str(exc))
        except Exception:
            # A bug. The plan shows no traceback, so the view only gets the generic
            # line; the traceback goes to the console for a bug report.
            traceback.print_exc()
            ending = Error(UNEXPECTED)
        else:
            # A successful run keeps it: the view takes it for the modal.
            self.events.put(Done())
            return
        # A failed run never shows a password. Clear it before the last event, so
        # the view cannot start a new run, with a new password, until this is done.
        self.clear_password()
        self.events.put(ending)


def main() -> int:
    """Open the window: the `zipseal-gui` script entry point.

    `--self-test` runs the headless check and proves Tk is bundled, without
    importing `gui_view`. `--gui-smoke` drives the real window through one
    create-and-reopen round trip (needs a display).
    """
    import sys

    args = sys.argv[1:]
    if "--self-test" in args:
        if args != ["--self-test"]:
            print("zipseal: error: --self-test runs on its own", file=sys.stderr)
            return EXIT_USAGE
        try:
            from zipseal.selftest import main as selftest_main
        except Exception as exc:  # a broken bundle must still print one line
            reason = " ".join(str(exc).split()) or type(exc).__name__
            print(f"zipseal: self-test failed: {reason}", file=sys.stderr)
            return EXIT_WRITE
        return selftest_main(check_tk=True)
    if "--gui-smoke" in args:
        if args != ["--gui-smoke"]:
            print("zipseal: error: --gui-smoke runs on its own", file=sys.stderr)
            return EXIT_USAGE
        try:
            from zipseal.gui_view import smoke

            smoke()
        except Exception as exc:  # a broken bundle must still print one line
            reason = " ".join(str(exc).split()) or type(exc).__name__
            print(f"zipseal: gui smoke failed: {reason}", file=sys.stderr)
            return EXIT_WRITE
        print("zipseal: gui smoke ok")
        return 0
    from zipseal.gui_view import run  # Tk is imported there, not here (plan: threading)

    return run()


__all__ = [
    "CUSTOM_SIZE",
    "ICON",
    "SIZE_PRESETS",
    "Controller",
    "Done",
    "Error",
    "Event",
    "JobSpec",
    "Log",
    "ProgressUpdate",
    "Stopped",
    "build_options",
    "existing_outputs",
    "main",
    "parse_level",
    "parse_max_size",
    "save_as_start",
]
