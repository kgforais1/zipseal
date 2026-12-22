"""The command line as a process: exit codes, streams and prompts.

The other tests call `cli.main` in-process, which hides argv handling, the
console script and stdin behaviour. These run the installed `zipseal` script
(or `python -m zipseal`) the way a user would.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

CONSOLE = shutil.which("zipseal")


def run(*args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    # The installed console script when there is one (the test job installs
    # the project), so the entry point itself is exercised.
    command = [CONSOLE] if CONSOLE else [sys.executable, "-m", "zipseal"]
    return subprocess.run(
        [*command, *args],
        input=stdin,
        capture_output=True,
        timeout=60,
    )


def test_version_prints_and_exits_zero() -> None:
    proc = run("--version")
    assert proc.returncode == 0
    assert proc.stdout.startswith(b"zipseal ")
    assert proc.stderr == b""


def test_self_test_exits_zero_and_prints_one_line() -> None:
    proc = run("--self-test")
    assert proc.returncode == 0
    assert proc.stdout.strip() == b"zipseal: self-test ok"
    assert b"password" not in proc.stdout.lower()
    assert proc.stderr == b""


def test_self_test_rejects_extra_arguments() -> None:
    proc = run("--self-test", "extra")
    assert proc.returncode == 1
    assert b"--self-test runs on its own" in proc.stderr


def test_missing_input_is_exit_2(tmp_path: Path) -> None:
    proc = run(str(tmp_path / "absent"), "-o", str(tmp_path / "b.zip"))
    assert proc.returncode == 2
    assert b"no such file or folder" in proc.stderr


def test_no_tty_and_no_password_fails_promptly(tmp_path: Path) -> None:
    """With no terminal the password prompt cannot hang the run."""
    source = tmp_path / "in"
    source.mkdir()
    (source / "a.txt").write_text("x")
    proc = run(str(source), "-o", str(tmp_path / "b.zip"), stdin=b"")
    assert proc.returncode != 0
    assert not (tmp_path / "b.zip").exists()


def test_generated_password_goes_to_stderr_only(tmp_path: Path) -> None:
    source = tmp_path / "in"
    source.mkdir()
    (source / "a.txt").write_text("x")
    out = tmp_path / "b.zip"
    proc = run(str(source), "-o", str(out), "--generate-password")
    assert proc.returncode == 0, proc.stderr
    assert out.exists()
    # The password is printed once, on stderr; stdout never carries it.
    match = re.search(rb"generated password: (\S+)", proc.stderr)
    assert match, proc.stderr
    value = match.group(1)
    assert value not in proc.stdout
    assert value not in proc.stderr.replace(match.group(0), b"")
