"""CLI edges: password sources, broken self-test import and interrupts."""

import argparse
import builtins
from pathlib import Path

import pytest
from helpers import PASSWORD

from zipseal import cli
from zipseal.errors import EXIT_INTERRUPT, EXIT_WRITE
from zipseal.passwords import Password


def test_get_password_reads_a_password_file(tmp_path: Path) -> None:
    path = tmp_path / "pw.txt"
    path.write_text(PASSWORD + "\n")
    args = argparse.Namespace(
        generate_password=False, password_env=None, password_file=path, password_prompt=False
    )
    assert cli.get_password(args).value == PASSWORD


def test_get_password_prompts_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.passwords, "from_prompt", lambda: Password(PASSWORD))
    args = argparse.Namespace(
        generate_password=False, password_env=None, password_file=None, password_prompt=True
    )
    assert cli.get_password(args).value == PASSWORD


def test_cli_self_test_reports_a_broken_import(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real_import = builtins.__import__

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name.startswith("zipseal.selftest"):
            raise RuntimeError("broken selftest")
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert cli.main(["--self-test"]) == EXIT_WRITE
    captured = capsys.readouterr()
    assert "zipseal: self-test failed: broken selftest" in captured.err
    assert captured.out == ""


def test_cli_reports_keyboard_interrupt(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def interrupt(*args: object, **kwargs: object) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "parse_args", lambda argv: object())
    monkeypatch.setattr(cli, "run", interrupt)
    assert cli.main([]) == EXIT_INTERRUPT
    assert "zipseal: interrupted" in capsys.readouterr().err
