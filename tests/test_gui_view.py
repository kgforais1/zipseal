"""The window's Cancel and Save as wiring. These need a real Tk display, so they carry `gui`."""

import pytest


@pytest.fixture
def view(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    pytest.importorskip("tkinter")
    import tkinter as tk

    from zipseal import gui_view

    def no_dialogs(*args: object, **_kwargs: object) -> None:
        pytest.fail(f"unexpected dialog: {args}")  # a real one would wait forever

    for name in ("showerror", "showinfo", "askyesno"):
        monkeypatch.setattr(gui_view.messagebox, name, no_dialogs)
    root = tk.Tk()
    root.withdraw()
    try:
        yield gui_view.View(root)
    finally:
        root.destroy()


@pytest.mark.gui
def test_cancel_is_enabled_only_for_a_real_run(view) -> None:  # type: ignore[no-untyped-def]
    assert str(view.cancel_button["state"]) == "disabled"
    view._set_busy(True, cancellable=False)  # a dry run
    assert str(view.cancel_button["state"]) == "disabled"
    view._set_busy(True, cancellable=True)
    assert str(view.cancel_button["state"]) == "normal"
    view._set_busy(False)
    assert str(view.cancel_button["state"]) == "disabled"


@pytest.mark.gui
def test_a_run_that_finishes_after_cancel_does_not_say_cancelling(view) -> None:  # type: ignore[no-untyped-def]
    view._set_busy(True, cancellable=True)
    view._cancel()
    assert view.status.get() == "cancelling …"
    view._finished()
    assert view.status.get() == "done"


@pytest.mark.gui
@pytest.mark.parametrize(("dry_run", "state"), [(True, "disabled"), (False, "normal")])
def test_start_enables_cancel_only_for_a_real_run(
    view, tmp_path, monkeypatch: pytest.MonkeyPatch, dry_run: bool, state: str
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(view.controller, "start", lambda *_a, **_k: None)
    view._add([tmp_path])
    view.output.insert(0, str(tmp_path / "b.zip"))
    view._start(dry_run=dry_run)
    assert str(view.cancel_button["state"]) == state


@pytest.mark.gui
def test_save_as_passes_the_folder_and_a_bare_name(
    view, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    from zipseal import gui_view

    seen: dict[str, object] = {}

    def fake_dialog(**kwargs: object) -> str:
        seen.update(kwargs)
        return str(tmp_path / "new.zip")

    monkeypatch.setattr(gui_view.filedialog, "asksaveasfilename", fake_dialog)
    view.output.insert(0, str(tmp_path / "old.zip"))
    view._save_as()
    assert seen["initialdir"] == str(tmp_path)
    assert seen["initialfile"] == "old.zip"
    assert view.output.get() == str(tmp_path / "new.zip")


@pytest.mark.gui
def test_verify_progress_status(view) -> None:  # type: ignore[no-untyped-def]
    from zipseal.gui import ProgressUpdate

    view._set_busy(True, cancellable=True)
    view._handle(ProgressUpdate("verify", 1, 512, 1024))
    assert view.status.get() == "verifying part 1 … 512 of 1,024 bytes"


@pytest.mark.gui
def test_verified_progress_status(view) -> None:  # type: ignore[no-untyped-def]
    from zipseal.gui import ProgressUpdate

    view._set_busy(True, cancellable=True)
    view._handle(ProgressUpdate("verified", 1, 2048))
    assert view.status.get() == "part 1 verified, 2,048 bytes"


@pytest.mark.gui
def test_queued_progress_does_not_hide_cancelling(view) -> None:  # type: ignore[no-untyped-def]
    from zipseal.gui import ProgressUpdate, Stopped

    view._set_busy(True, cancellable=True)
    view._cancel()
    view._handle(ProgressUpdate("bytes", 0, 4096))  # queued before the cancel landed
    view._handle(ProgressUpdate("verify", 1, 512, 1024))
    assert view.status.get() == "cancelling …"
    view._handle(Stopped("cancelled: no archive was written"))
    assert view.status.get() == "cancelled: no archive was written"
    view._set_busy(True, cancellable=True)  # the next run shows progress again
    view._handle(ProgressUpdate("started", 1, 0))
    assert view.status.get() == "writing part 1 …"


@pytest.mark.gui
def test_create_archive_round_trip_through_the_window(
    view, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    import os
    import stat
    import time

    from helpers import PASSWORD, extract, make_tree

    src = tmp_path / "in"
    make_tree(
        src,
        {
            "hello.txt": b"hello\r\n",
            "binary.bin": bytes(range(256)),
            "café/日本.txt": b"unicode",
            "empty/": b"",
        },
    )
    out = tmp_path / "out" / "b.zip"
    out.parent.mkdir()
    view._add([src])
    view.output.insert(0, str(out))
    view.password.insert(0, PASSWORD)
    view.confirm.insert(0, PASSWORD)
    view._start(dry_run=False)
    view._poll()  # start the window's own polling loop once
    deadline = time.monotonic() + 30
    while view.status.get() not in ("done", "failed") and time.monotonic() < deadline:
        view.root.update()
        time.sleep(0.01)
    assert view.status.get() == "done"
    files = extract(out)
    assert files["in/hello.txt"] == b"hello\r\n"
    assert files["in/binary.bin"] == bytes(range(256))
    assert files["in/café/日本.txt"] == b"unicode"
    assert files["in/empty/"] == b""
    if os.name != "nt":
        assert stat.S_IMODE(out.stat().st_mode) == 0o600


@pytest.mark.gui
def test_gui_smoke_mode_round_trips(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import sys

    from zipseal import gui

    monkeypatch.setattr(sys, "argv", ["zipseal-gui", "--gui-smoke"])
    assert gui.main() == 0
    assert capsys.readouterr().out.strip() == "zipseal: gui smoke ok"
