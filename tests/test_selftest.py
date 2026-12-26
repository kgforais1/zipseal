"""`--self-test`: the headless end-to-end check and its two entry points."""

import sys
from pathlib import Path

import pytest

import zipseal.selftest as selftest
from zipseal import cli
from zipseal.errors import EXIT_WRITE, WriteError


def test_self_test_passes_and_says_so(capsys: pytest.CaptureFixture[str]) -> None:
    assert selftest.main(check_tk=False) == 0
    assert capsys.readouterr().out.strip() == selftest.OK_LINE


def test_self_test_failure_is_one_line_and_exit_3(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(*_args: object, **_kwargs: object) -> int:
        raise WriteError("simulated failure")

    monkeypatch.setattr(selftest, "run_job", boom)
    assert selftest.main(check_tk=False) == EXIT_WRITE
    captured = capsys.readouterr()
    assert "zipseal: self-test failed: simulated failure" in captured.err
    assert captured.out == ""


def _spy_on_temp(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    import tempfile

    seen: list[Path] = []
    real = tempfile.TemporaryDirectory

    def spy(*args: str, **kwargs: object) -> tempfile.TemporaryDirectory[str]:
        folder = real(*args, **kwargs)  # type: ignore[arg-type]
        seen.append(Path(folder.name))
        return folder

    monkeypatch.setattr(selftest.tempfile, "TemporaryDirectory", spy)
    return seen


def test_the_temp_folder_is_removed_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _spy_on_temp(monkeypatch)
    assert selftest.main(check_tk=False) == 0
    assert seen and not seen[0].exists()


def test_the_temp_folder_is_removed_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _spy_on_temp(monkeypatch)

    def boom(*_args: object, **_kwargs: object) -> int:
        raise WriteError("simulated failure")

    monkeypatch.setattr(selftest, "run_job", boom)
    assert selftest.main(check_tk=False) == EXIT_WRITE
    assert seen and not seen[0].exists()


def test_cli_runs_the_self_test_without_inputs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # No paths and no -o: the parser would reject them, so this proves the
    # flag is intercepted before parsing.
    assert cli.main(["--self-test"]) == 0
    assert capsys.readouterr().out.strip() == selftest.OK_LINE


def test_cli_rejects_extra_arguments(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--self-test", "extra"]) == 1
    assert "--self-test runs on its own" in capsys.readouterr().err


def test_cli_rejects_extra_arguments_before_the_flag(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["extra", "--self-test"]) == 1
    assert "--self-test runs on its own" in capsys.readouterr().err


@pytest.mark.parametrize("flag", ["-h", "--help", "--version"])
@pytest.mark.parametrize("self_test_first", [False, True], ids=["flag-first", "self-test-first"])
def test_cli_rejects_help_and_version_with_self_test(
    flag: str, self_test_first: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--self-test", flag] if self_test_first else [flag, "--self-test"]
    assert cli.main(argv) == 1
    assert "--self-test runs on its own" in capsys.readouterr().err


def test_double_dash_makes_self_test_a_path(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--", "--self-test"]) == 1
    assert "required: -o/--output" in capsys.readouterr().err


def test_gui_handles_it_before_importing_the_view(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import importlib

    pytest.importorskip("tkinter")

    # Drop the modules first, so an import at module load would show up too.
    for name in ("zipseal.gui", "zipseal.gui_view", "tkinter"):
        sys.modules.pop(name, None)
    gui = importlib.import_module("zipseal.gui")
    sys.modules.pop("zipseal.gui_view", None)
    sys.modules.pop("tkinter", None)
    monkeypatch.setattr(sys, "argv", ["zipseal-gui", "--self-test"])
    assert gui.main() == 0
    assert "zipseal.gui_view" not in sys.modules  # the window was never imported
    assert "tkinter" in sys.modules  # but the bundled-Tk check did run
    assert capsys.readouterr().out.strip() == selftest.OK_LINE


def test_cli_never_imports_tk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sys.modules.pop("tkinter", None)
    assert cli.main(["--self-test"]) == 0
    assert "tkinter" not in sys.modules


def test_a_too_old_tk_fails_the_gui_check(monkeypatch: pytest.MonkeyPatch) -> None:
    tkinter = pytest.importorskip("tkinter")

    monkeypatch.setattr(tkinter, "TkVersion", 1.0)
    assert selftest.main(check_tk=True) == EXIT_WRITE


def test_a_split_that_does_not_split_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(selftest, "CAP", 10_000_000)
    seen = _spy_on_temp(monkeypatch)
    assert selftest.main(check_tk=False) == EXIT_WRITE
    assert seen and not seen[0].exists()


def test_a_manifest_that_misses_a_name_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    real = selftest._members

    def wrong_manifest(parts, password, hide_names):  # type: ignore[no-untyped-def]
        found = real(parts, password, hide_names)
        if selftest.MANIFEST_NAME in found:
            found[selftest.MANIFEST_NAME] = b"nothing here"
        return found

    monkeypatch.setattr(selftest, "_members", wrong_manifest)
    seen = _spy_on_temp(monkeypatch)
    assert selftest.main(check_tk=False) == EXIT_WRITE
    assert seen and not seen[0].exists()


def test_gui_rejects_extra_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    import zipseal.gui as gui

    # No Tk here: the usage error comes back before selftest is imported.
    monkeypatch.setattr(sys, "argv", ["zipseal-gui", "--self-test", "extra"])
    assert gui.main() == 1


def test_members_rejects_a_part_that_is_not_hidden_names(tmp_path: Path) -> None:
    from helpers import PASSWORD, archive, make_tree

    src = tmp_path / "src"
    make_tree(src, {"a.txt": b"x"})
    out = tmp_path / "b.zip"
    archive([src], out)
    with pytest.raises(RuntimeError, match="not one payload"):
        selftest._members([out], PASSWORD, True)


def test_check_variant_reports_a_failed_or_empty_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from zipseal.options import Options

    options = Options(paths=[], output=tmp_path / "out" / "bundle.zip")
    monkeypatch.setattr(selftest, "run_job", lambda *args, **kwargs: 1)
    with pytest.raises(RuntimeError, match="plain: exit 1"):
        selftest._check_variant("plain", options, "test-password-long", {})

    monkeypatch.setattr(selftest, "run_job", lambda *args, **kwargs: 0)
    monkeypatch.setattr(selftest, "_parts", lambda output: [])
    with pytest.raises(RuntimeError, match="plain: no output"):
        selftest._check_variant("plain", options, "test-password-long", {})


def test_check_variant_reports_output_mismatches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from zipseal.options import Options

    options = Options(paths=[], output=tmp_path / "out" / "bundle.zip")
    monkeypatch.setattr(selftest, "run_job", lambda *args, **kwargs: 0)
    monkeypatch.setattr(selftest, "_parts", lambda output: [tmp_path / "x.zip"])
    monkeypatch.setattr(
        selftest,
        "_members",
        lambda *args: {"input/a.txt": b"wrong", "input/empty/": b""},
    )
    with pytest.raises(RuntimeError, match="plain: contents differ"):
        selftest._check_variant("plain", options, "test-password-long", {"a.txt": b"right"})

    monkeypatch.setattr(selftest, "_members", lambda *args: {"input/a.txt": b"right"})
    with pytest.raises(RuntimeError, match="plain: no empty folder entry"):
        selftest._check_variant("plain", options, "test-password-long", {"a.txt": b"right"})


def test_gui_self_test_reports_a_broken_import(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import builtins

    import zipseal.gui as gui

    real_import = builtins.__import__

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name.startswith("zipseal.selftest"):
            raise RuntimeError("broken bundle")
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.setattr(sys, "argv", ["zipseal-gui", "--self-test"])
    assert gui.main() == EXIT_WRITE
    captured = capsys.readouterr()
    assert "zipseal: self-test failed: broken bundle" in captured.err
    assert captured.out == ""


def test_gui_main_hands_off_to_the_view(monkeypatch: pytest.MonkeyPatch) -> None:
    import types

    import zipseal
    import zipseal.gui as gui

    fake = types.ModuleType("zipseal.gui_view")
    fake.run = lambda: 7  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "zipseal.gui_view", fake)
    monkeypatch.setattr(zipseal, "gui_view", fake, raising=False)
    monkeypatch.setattr(sys, "argv", ["zipseal-gui"])
    assert gui.main() == 7


def test_gui_smoke_rejects_extra_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    import zipseal.gui as gui

    monkeypatch.setattr(sys, "argv", ["zipseal-gui", "--gui-smoke", "extra"])
    assert gui.main() == 1


@pytest.mark.parametrize("broken", [False, True])
def test_gui_smoke_reports_success_or_failure(
    broken: bool,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import types

    import zipseal
    import zipseal.gui as gui

    fake = types.ModuleType("zipseal.gui_view")

    def smoke() -> None:
        if broken:
            raise RuntimeError("simulated window failure")

    fake.smoke = smoke  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "zipseal.gui_view", fake)
    monkeypatch.setattr(zipseal, "gui_view", fake, raising=False)
    monkeypatch.setattr(sys, "argv", ["zipseal-gui", "--gui-smoke"])
    if broken:
        assert gui.main() == EXIT_WRITE
        assert "zipseal: gui smoke failed: simulated window failure" in capsys.readouterr().err
    else:
        assert gui.main() == 0
        assert capsys.readouterr().out.strip() == "zipseal: gui smoke ok"
