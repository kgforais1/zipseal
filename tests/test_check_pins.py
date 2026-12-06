"""The pin guard must fail closed: every matrix row behaves as specified."""

import importlib.util
from pathlib import Path

import pytest


def _load_guard():
    path = Path(__file__).resolve().parent.parent / "hooks" / "scripts" / "check_pins.py"
    spec = importlib.util.spec_from_file_location("check_pins", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_guard = _load_guard()
check_hook_revs = _guard.check_hook_revs
check_uv_config = _guard.check_uv_config
check_workflow = _guard.check_workflow
scan = _guard.scan
main = _guard.main

VALID_SHA = "3e8a8703264a2f4a69428a0aa4dcb512790b2c8c"
REPO = "https://github.com/x/y"
UV_SHA = "1c37ad07a6a961277cf70c0d37d6f313000f5884"


def _config(repo: str, rev_line: str | None) -> str:
    lines = ["repos:", f"  - repo: {repo}"]
    if rev_line is not None:
        lines.append(f"    rev: {rev_line}")
    lines.extend(["    hooks:", "      - id: a"])
    return "\n".join(lines) + "\n"


def _setup_uv(with_block: str) -> str:
    return (
        "jobs:\n"
        "  check:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        f"      - uses: astral-sh/setup-uv@{UV_SHA}\n"
        f"{with_block}"
    )


def _uses_step(uses: str) -> str:
    return f"jobs:\n  check:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: {uses}\n"


def _run_step(command: str) -> str:
    return f"jobs:\n  check:\n    runs-on: ubuntu-latest\n    steps:\n      - run: {command}\n"


def _run_block(script: str) -> str:
    indented = "\n".join(f"          {line}" for line in script.splitlines())
    return f"jobs:\n  check:\n    runs-on: ubuntu-latest\n    steps:\n      - run: |\n{indented}\n"


EXACT = '        with:\n          version: "0.13.9"\n'
VERSION_FILE = "        with:\n          version-file: .github/uv.toml\n"

CONFIG_CASES = [
    ("valid hex with comment", _config(REPO, f"{VALID_SHA}  # v6.0.0"), False),
    ("tag rev", _config(REPO, "v8.30.0"), True),
    ("scp remote with tag rev", _config("git@example.com:x/y.git", "v1.0.0"), True),
    ("uppercase hex", _config(REPO, VALID_SHA.upper() + "  # v6"), True),
    ("short hex", _config(REPO, "3e8a8703  # short"), True),
    ("over-long hex", _config(REPO, VALID_SHA + "00  # long"), True),
    ("numeric rev", _config(REPO, "123"), True),
    (
        "mapping rev",
        "repos:\n  - repo: https://github.com/x/y\n    rev:\n      nested: true\n",
        True,
    ),
    ("local repo", "repos:\n  - repo: local\n    hooks:\n      - id: a\n", False),
    ("meta repo", "repos:\n  - repo: meta\n    hooks:\n      - id: a\n", False),
    ("remote repo with no rev key", _config(REPO, None), True),
    ("pinned rev with no comment", _config(REPO, VALID_SHA), True),
    ("rev without hooks key", f"repos:\n  - repo: {REPO}\n    rev: {VALID_SHA}  # v6\n", False),
    (
        "alias to valid hex",
        f".sha: &a {VALID_SHA}\nrepos:\n  - repo: {REPO}\n    rev: *a\n    hooks:\n      - id: a\n",
        False,
    ),
    (
        "alias to tag",
        f".tag: &t v1.0.0\nrepos:\n  - repo: {REPO}\n    rev: *t\n    hooks:\n      - id: a\n",
        True,
    ),
    (
        "undefined alias",
        f"repos:\n  - repo: {REPO}\n    rev: *nope\n    hooks:\n      - id: a\n",
        True,
    ),
    ("quoted sha with comment", _config(REPO, f'"{VALID_SHA}"  # v6'), False),
    ("quoted sha without comment", _config(REPO, f'"{VALID_SHA}"'), True),
    (
        "quoted key with comment",
        _config(REPO, f"{VALID_SHA}  # v6").replace("    rev:", '    "rev":'),
        False,
    ),
    (
        "quoted key without comment",
        _config(REPO, VALID_SHA).replace("    rev:", '    "rev":'),
        True,
    ),
    (
        "multiline value with comment",
        f"repos:\n  - repo: {REPO}\n    rev:\n      {VALID_SHA}  # v6\n    hooks:\n      - id: a\n",
        False,
    ),
    (
        "multiline value without comment",
        f"repos:\n  - repo: {REPO}\n    rev:\n      {VALID_SHA}\n    hooks:\n      - id: a\n",
        True,
    ),
]

WORKFLOW_CASES = [
    ("exact version", _setup_uv(EXACT), False),
    ("version-file pin", _setup_uv(VERSION_FILE), False),
    (
        "dot-slash version-file pin",
        _setup_uv("        with:\n          version-file: ./.github/uv.toml\n"),
        False,
    ),
    (
        "wrong version-file",
        _setup_uv("        with:\n          version-file: other.toml\n"),
        True,
    ),
    (
        "empty version-file",
        _setup_uv('        with:\n          version-file: ""\n'),
        True,
    ),
    (
        "both version and version-file",
        _setup_uv(f"{EXACT}          version-file: .github/uv.toml\n"),
        True,
    ),
    ("missing with block", _setup_uv(""), True),
    ("bare version key", _setup_uv("        with:\n          version:\n"), True),
    ("empty version", _setup_uv('        with:\n          version: ""\n'), True),
    ("latest", _setup_uv("        with:\n          version: latest\n"), True),
    ("latest-known", _setup_uv("        with:\n          version: latest-known\n"), True),
    ("range", _setup_uv('        with:\n          version: ">=0.12.10"\n'), True),
    ("pep440 range", _setup_uv('        with:\n          version: "~=0.12.10"\n'), True),
    ("wildcard", _setup_uv('        with:\n          version: "0.12.x"\n'), True),
    ("bare minor", _setup_uv('        with:\n          version: "0.12"\n'), True),
    ("float version", _setup_uv("        with:\n          version: 0.12\n"), True),
    (
        "expression version",
        _setup_uv('        with:\n          version: "${{ env.UV_VERSION }}"\n'),
        True,
    ),
    ("pinned uses", _uses_step(f"actions/checkout@{VALID_SHA}"), False),
    (
        "mixed-case setup-uv needs a version",
        _setup_uv("").replace("astral-sh/setup-uv", "Astral-Sh/Setup-Uv"),
        True,
    ),
    (
        "upper-case setup-uv with a version passes",
        _setup_uv(EXACT).replace("astral-sh/setup-uv", "ASTRAL-SH/SETUP-UV"),
        False,
    ),
    (
        "unrelated action containing the name",
        _uses_step(f"someone/astral-sh/setup-uv-fork@{VALID_SHA}"),
        False,
    ),
    ("tag uses", _uses_step("actions/checkout@v7"), True),
    ("local uses", _uses_step("./local-action"), False),
    ("docker uses", _uses_step("docker://img:tag"), False),
    (
        "inline pre-commit pin",
        _run_step("uvx --no-build pre-commit==4.7.0 run --all-files"),
        True,
    ),
    (
        "inline pip-audit pin",
        _run_step("uvx --no-build pip-audit==2.10.1 -r req.txt"),
        True,
    ),
    (
        "inline zizmor pin",
        _run_step("uvx --no-build --python 3.12 zizmor==1.31.0 --format=json ."),
        True,
    ),
    (
        "wrapped pre-commit pin",
        _run_block("uvx --no-build \\\npre-commit==4.7.0 run --all-files"),
        True,
    ),
    (
        "normalized pre_commit pin",
        _run_step("uvx pre_commit==4.7.0 run --all-files"),
        True,
    ),
    (
        "normalized ZIZMOR pin",
        _run_step("uvx ZIZMOR==1.31.0 --format=json ."),
        True,
    ),
    (
        "uvx --with multiple ci pins",
        _run_step("uvx --with pip-audit==2.10.1 --with zizmor==1.31.0 run.py"),
        True,
    ),
    (
        "chained uvx commands",
        _run_step("uvx pip-audit==2.10.1 -r r.txt && uvx zizmor==1.31.0 ."),
        True,
    ),
    (
        "quoted uvx pin is not a command",
        _run_step('echo "uvx pre-commit==4.7.0"'),
        False,
    ),
    (
        "single-quoted uvx pin is not a command",
        _run_step("echo 'uvx pre-commit==4.7.0'"),
        False,
    ),
    (
        "bare uvx argument is not a command",
        _run_step("echo uvx pre-commit==4.7.0"),
        False,
    ),
    (
        "quoted semicolon keeps uvx as echo argument",
        _run_step('echo ";" uvx pre-commit==4.7.0 run --all-files'),
        False,
    ),
    (
        "keyword if is not a command separator",
        _run_step("echo if uvx pre-commit==4.7.0 run --all-files"),
        False,
    ),
    (
        "compound if still flags uvx",
        _run_step("if uvx pre-commit==4.7.0 run --all-files; then true; fi"),
        True,
    ),
    (
        "redirection does not end uvx args",
        _run_step("uvx --no-build pip-audit==2.10.1 -r out.txt > /tmp/log"),
        True,
    ),
    (
        "escaped semicolon is not a command separator",
        _run_step(r"echo \; uvx pre-commit==4.7.0 run --all-files"),
        False,
    ),
    (
        "command builtin still runs uvx",
        _run_step("command uvx pre-commit==4.7.0 run --all-files"),
        True,
    ),
    (
        "extras spelling still pins tool",
        _run_step("uvx pip-audit[audit]==2.10.1 -r req.txt"),
        True,
    ),
    (
        "brace group command still flags",
        _run_block("{ uvx pre-commit==4.7.0 run --all-files; }"),
        True,
    ),
    (
        "env options before uvx",
        _run_step('env -i PATH="$PATH" uvx pre-commit==4.7.0 run --all-files'),
        True,
    ),
    (
        "env unset operand before uvx",
        _run_step("env -u PYTHONPATH uvx pre-commit==4.7.0 run --all-files"),
        True,
    ),
    (
        "command -p still runs uvx",
        _run_step("command -p uvx pre-commit==4.7.0 run --all-files"),
        True,
    ),
    (
        "uv tool run inline pin",
        _run_step("uv tool run pre-commit==4.7.0 run --all-files"),
        True,
    ),
    (
        "leading redirection before uvx",
        _run_block("> /dev/null uvx pre-commit==4.7.0 run --all-files"),
        True,
    ),
    (
        "colon argument is not a command",
        _run_block(": uvx pre-commit==4.7.0"),
        False,
    ),
    (
        "assignment command still flags",
        _run_step("FOO=bar uvx pre-commit==4.7.0"),
        True,
    ),
    (
        "quoted command still flags",
        _run_block('"uvx" pre-commit==4.7.0 run --all-files'),
        True,
    ),
    (
        "adjacent quoted equals still flags",
        _run_step('uvx pre-commit="="4.7.0'),
        True,
    ),
    (
        "split tool-name continuation",
        _run_block("uvx pre-commi\\\nt==4.7.0"),
        True,
    ),
    (
        "split pin continuation",
        _run_block("uvx pre-commit\\\n==4.7.0"),
        True,
    ),
    (
        "split equals continuation",
        _run_block("uvx pre-commit=\\\n=4.7.0"),
        True,
    ),
    (
        "pin without version is not a pin",
        _run_step("uvx pre-commit=="),
        False,
    ),
    (
        "commented fake uvx pin",
        _run_block(
            'uvx --from "$wheel" zipseal --version\n# Previous command used pre-commit==4.7.0'
        ),
        False,
    ),
    (
        "word-internal hash is not a comment",
        _run_block('uvx --from "$wheel" zipseal --version\necho $#\necho https://x/y#frag'),
        False,
    ),
    (
        "uncontinued next command pin",
        _run_block(
            'uvx --from "$wheel" zipseal --version\n'
            "uvx --no-build pre-commit==4.7.0 run --all-files"
        ),
        True,
    ),
    (
        "trailing comment pin",
        _run_block('uvx --from "$wheel" zipseal --version  # pre-commit==4.7.0'),
        False,
    ),
    (
        "next line uv pip install is not uvx",
        _run_block('uvx --from "$wheel" zipseal --version\nuv pip install zizmor==1.31.0'),
        False,
    ),
    (
        "locked ci command",
        _run_step("uv run --locked --group ci pre-commit run --all-files"),
        False,
    ),
    (
        "wheel smoke",
        _run_step('uvx --from "$wheel" zipseal --version'),
        False,
    ),
    (
        "unrelated workflow",
        "jobs:\n  check:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n",
        False,
    ),
]


UV_CONFIG_CASES = [
    ("exact pin", 'required-version = "==0.13.9"\n', False),
    ("range", 'required-version = ">=0.13.9"\n', True),
    ("bare version", 'required-version = "0.13.9"\n', True),
    ("two-part pin", 'required-version = "==0.13"\n', True),
    ("missing key", "", True),
    ("non-string", "required-version = 0.13\n", True),
    ("malformed toml", "required-version = [\n", True),
]


@pytest.mark.parametrize(
    ("name", "content", "fails"), CONFIG_CASES, ids=[c[0] for c in CONFIG_CASES]
)
def test_hook_revs_matrix(tmp_path: Path, name: str, content: str, fails: bool) -> None:
    target = tmp_path / "config.yaml"
    target.write_text(content, encoding="utf-8")
    findings = check_hook_revs(target)
    assert bool(findings) is fails, findings


def test_hook_revs_crlf(tmp_path: Path) -> None:
    content = (
        (f"repos:\n  - repo: {REPO}\n    rev: {VALID_SHA}  # v6\n    hooks:\n      - id: a\n")
        .encode()
        .replace(b"\n", b"\r\n")
    )
    target = tmp_path / "config.yaml"
    target.write_bytes(content)
    assert check_hook_revs(target) == []


@pytest.mark.parametrize(
    ("name", "content", "fails"), WORKFLOW_CASES, ids=[c[0] for c in WORKFLOW_CASES]
)
def test_workflow_matrix(tmp_path: Path, name: str, content: str, fails: bool) -> None:
    target = tmp_path / "workflow.yml"
    target.write_text(content, encoding="utf-8")
    findings = check_workflow(target)
    assert bool(findings) is fails, findings


@pytest.mark.parametrize(
    ("name", "content", "fails"), UV_CONFIG_CASES, ids=[c[0] for c in UV_CONFIG_CASES]
)
def test_uv_config_matrix(tmp_path: Path, name: str, content: str, fails: bool) -> None:
    target = tmp_path / "uv.toml"
    target.write_text(content, encoding="utf-8")
    findings = check_uv_config(target)
    assert bool(findings) is fails, findings


def test_scan_dispatches_on_filename(tmp_path: Path) -> None:
    dirty = _config(REPO, "v1.0.0")
    assert scan(tmp_path / "notes.txt") == []
    config = tmp_path / ".pre-commit-config.yaml"
    config.write_text(dirty, encoding="utf-8")
    assert scan(config) != []
    assert scan(config.resolve()) != []
    uv_dir = tmp_path / ".github"
    uv_dir.mkdir()
    uv_config = uv_dir / "uv.toml"
    uv_config.write_text('required-version = ">=0.13.9"\n', encoding="utf-8")
    assert scan(uv_config) != []
    uv_config.write_text('required-version = "==0.13.9"\n', encoding="utf-8")
    assert scan(uv_config) == []


def test_main_exit_codes(tmp_path: Path, capsys) -> None:
    target = tmp_path / ".pre-commit-config.yaml"
    target.write_text(_config(REPO, f"{VALID_SHA}  # v6"), encoding="utf-8")
    assert main([str(target)]) == 0
    assert capsys.readouterr().err == ""
    target.write_text(_config(REPO, "v1.0.0"), encoding="utf-8")
    assert main([str(target)]) == 1
    assert capsys.readouterr().err != ""


def test_real_tree_is_clean() -> None:
    root = Path(__file__).resolve().parent.parent
    assert check_hook_revs(root / ".pre-commit-config.yaml") == []
    assert check_uv_config(root / ".github" / "uv.toml") == []
    for name in ("ci.yml", "release.yml", "latest-deps.yml", "dependency-audit.yml"):
        assert check_workflow(root / ".github" / "workflows" / name) == []


def test_escaped_separators_do_not_start_comments() -> None:
    assert _guard._unquoted_comment_start("echo a\\ #x", 0) is None
    assert _guard._unquoted_comment_start("echo a\\;#x", 0) is None
    assert _guard._unquoted_comment_start("echo a #x", 0) == 7
    assert _guard._unquoted_comment_start("echo #x", 0) == 5


def test_comment_line_does_not_join_continuation() -> None:
    joined = _guard._join_shell_continuations("uvx foo \\\n# comment\npre-commit==4.7.0")
    assert joined.splitlines() == ["uvx foo ", "# comment", "pre-commit==4.7.0"]
    findings = _guard._inline_ci_tool_uvx_pins(joined)
    assert findings == []


def test_leading_redirection_block_reports_inline_uvx_pin(tmp_path: Path) -> None:
    target = tmp_path / "workflow.yml"
    target.write_text(
        _run_block("> /dev/null uvx pre-commit==4.7.0 run --all-files"),
        encoding="utf-8",
    )
    findings = check_workflow(target)
    assert findings == [
        f"{target}: job 'check' step 0 pins pre-commit inline with uvx or uv tool run; "
        "add it to the ci dependency group and use uv run --group ci"
    ]


INLINE_PIN_AFTER_SHELL_CONSTRUCT_CASES = [
    ("env split string", "env -S uvx pre-commit==4.7.0 run --all-files"),
    ("here string", "cat <<< note\nuvx pre-commit==4.7.0 run --all-files"),
    ("tab stripping heredoc", "cat <<-EOF\n\tbody\n\tEOF\nuvx pre-commit==4.7.0 run"),
    ("quoted heredoc body", "cat <<'EOF'\ntext \\\nEOF\nuvx pre-commit==4.7.0 run"),
]


@pytest.mark.parametrize(
    ("name", "script"),
    INLINE_PIN_AFTER_SHELL_CONSTRUCT_CASES,
    ids=[case[0] for case in INLINE_PIN_AFTER_SHELL_CONSTRUCT_CASES],
)
def test_inline_pin_after_shell_construct_is_reported(
    tmp_path: Path, name: str, script: str
) -> None:
    target = tmp_path / "workflow.yml"
    target.write_text(_run_block(script), encoding="utf-8")
    findings = check_workflow(target)
    assert findings == [
        f"{target}: job 'check' step 0 pins pre-commit inline with uvx or uv tool run; "
        "add it to the ci dependency group and use uv run --group ci"
    ]


def test_quoted_double_line_continuation_joins_for_pin_scan() -> None:
    joined = _guard._join_shell_continuations('uvx pre-commit="="\\\n4.7.0 run')
    assert _guard._physical_line_continues('uvx pre-commit="="\\\n')
    assert _guard._inline_ci_tool_uvx_pins(joined) == ["pre-commit"]


def test_heredoc_body_does_not_false_positive() -> None:
    script = "cat <<'EOF'\nuvx pre-commit==4.7.0 run\nEOF"
    assert _guard._inline_ci_tool_uvx_pins(script) == []


def test_heredoc_body_is_skipped_until_its_delimiter() -> None:
    # Different pins: the body pin must be skipped and the later one reported.
    script = "cat <<'EOF'\nuvx pip-audit==2.10.1 run\nEOF\nuvx pre-commit==4.7.0 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


def test_here_string_is_not_a_heredoc() -> None:
    assert _guard._heredocs_opened_on_line("cat <<< note") == []
    script = "cat <<< note\nuvx pre-commit==4.7.0 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


def test_tab_stripping_heredoc_uses_the_source_operator() -> None:
    assert _guard._heredocs_opened_on_line("cat <<-EOF") == [("EOF", True, False)]
    # A space before the dash makes `-EOF` the literal delimiter.
    assert _guard._heredocs_opened_on_line("cat << -EOF") == [("-EOF", False, False)]
    assert _guard._heredocs_opened_on_line("cat <<'EOF'") == [("EOF", False, True)]
    # A backslash inside a double-quoted delimiter escapes the next character.
    assert _guard._heredocs_opened_on_line('cat <<"a\\"b"') == [('a"b', False, True)]


def test_tab_stripping_heredoc_closes_on_an_indented_delimiter() -> None:
    script = "cat <<-EOF\n\tbody\n\tEOF\nuvx pre-commit==4.7.0 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


def test_quoted_heredoc_body_keeps_its_backslash_newline() -> None:
    # A quoted body is literal, so Bash closes the heredoc at EOF and runs the
    # command that follows it.
    script = "cat <<'EOF'\ntext \\\nEOF\nuvx pre-commit==4.7.0 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


def test_unquoted_heredoc_body_joins_its_backslash_newline() -> None:
    # Bash removes the backslash and the newline, so EOF no longer closes the
    # heredoc and the command after it never runs.
    script = "cat <<EOF\ntext \\\nEOF\nuvx pre-commit==4.7.0 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == []


def test_unquoted_heredoc_body_closes_on_a_joined_delimiter() -> None:
    # Bash joins the continued body line into EOF, which closes the heredoc,
    # so the command after it runs.
    script = "cat <<EOF\nE\\\nOF\nuvx pre-commit==4.7.0 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


def test_quoted_heredoc_body_does_not_close_on_a_joined_delimiter() -> None:
    # A quoted body is literal, so the continued line stays two lines and
    # neither of them is the delimiter.
    script = "cat <<'EOF'\nE\\\nOF\nuvx pre-commit==4.7.0 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == []


@pytest.mark.parametrize(
    "script",
    [
        "echo $((1 << 2))\nuvx pre-commit==4.7.0 run",
        "((1 << 2))\nuvx pre-commit==4.7.0 run",
        "[[ 1 << 2 ]]\nuvx pre-commit==4.7.0 run",
    ],
    ids=["arithmetic expansion", "arithmetic command", "conditional"],
)
def test_arithmetic_shift_is_not_a_heredoc(script: str) -> None:
    # A shift operator is not a here-document redirection, so the next line
    # is still scanned.
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


def test_env_split_string_words_are_an_argument_vector() -> None:
    # `env -S` runs the words it splits out. The shell never parses them, so
    # a separator inside the operand is an ordinary argument.
    equals_form = "env --split-string='echo ; uvx pre-commit==4.7.0'"
    assert _guard._inline_ci_tool_uvx_pins(equals_form) == []
    assert _guard._inline_ci_tool_uvx_pins("env -S 'echo ; uvx pre-commit==4.7.0'") == []


def test_env_split_string_detects_uv_tool_run() -> None:
    assert _guard._inline_ci_tool_uvx_pins("env -S 'uv tool run pre-commit==4.7.0'") == [
        "pre-commit"
    ]
    assert _guard._inline_ci_tool_uvx_pins("env -S 'uvx pre-commit==4.7.0'") == ["pre-commit"]


def test_env_split_string_skips_env_options_and_assignments() -> None:
    # `env` reads its own options and assignments before the utility, so the
    # command word still starts a new command.
    assert _guard._inline_ci_tool_uvx_pins("env -S 'FOO=1 uvx pre-commit==4.7.0'") == ["pre-commit"]
    assert _guard._inline_ci_tool_uvx_pins("env -S '-u PYTHONPATH uvx pre-commit==4.7.0'") == [
        "pre-commit"
    ]
    assert _guard._inline_ci_tool_uvx_pins("env -S '--unset=PYTHONPATH uvx pre-commit==4.7.0'") == [
        "pre-commit"
    ]
    assert _guard._inline_ci_tool_uvx_pins("env -S '-i uvx pre-commit==4.7.0'") == ["pre-commit"]


def test_multiline_arithmetic_expression_does_not_hide_a_later_pin() -> None:
    # An arithmetic command can continue on the next line, so the `<<` in it
    # is a shift operator. The line is not scanned, so the command after it
    # is still reported.
    script = "(( total = (a << 2) +\n        b ))\nuvx pre-commit==4.7.0 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


def test_separator_glued_to_a_closing_paren_starts_a_command() -> None:
    # `shlex` returns `));` as one token, but Bash reads `)` and `;`
    # separately: the `;` starts a new command.
    assert _guard._inline_ci_tool_uvx_pins("((x=1)); uvx pre-commit==4.7.0 run") == ["pre-commit"]
    assert _guard._inline_ci_tool_uvx_pins("(true); uvx pre-commit==4.7.0 run") == ["pre-commit"]
    assert _guard._inline_ci_tool_uvx_pins("x=$(( 1 << 2 )); uvx pre-commit==4.7.0 run") == [
        "pre-commit"
    ]
    assert _guard._inline_ci_tool_uvx_pins(
        "if (( 1 << 2 )); then uvx pre-commit==4.7.0 run; fi"
    ) == ["pre-commit"]


def test_quoted_operator_run_stays_one_argument() -> None:
    # A quoted run is one word, so the `;` inside it is not a separator.
    assert _guard._inline_ci_tool_uvx_pins('echo "); uvx pre-commit==4.7.0"') == []


def test_clobber_and_read_write_redirections_keep_a_later_pin_reported() -> None:
    # `>|` and `<>` are redirection operators, so their target is not a command
    # and the next word still runs.
    assert _guard._inline_ci_tool_uvx_pins(">|/dev/null uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("<>/dev/null uvx zizmor==1.2.3") == ["zizmor"]
    # A clobber target that looks like a command stays a file name.
    assert _guard._inline_ci_tool_uvx_pins("echo a >|uvx zizmor==1.2.3") == []


def test_io_number_redirection_prefix_keeps_a_later_pin_reported() -> None:
    # An IO number prefixes a redirection, so Bash still runs the next command.
    assert _guard._inline_ci_tool_uvx_pins("2>&1 uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("2>err.log uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("1>&2 uvx zizmor==1.2.3") == ["zizmor"]
    # Mid-command the number is a plain argument word and nothing runs after it.
    assert _guard._inline_ci_tool_uvx_pins("cat f 2>&1 uvx zizmor==1.2.3") == []


def test_spaced_or_quoted_io_number_is_a_command_word() -> None:
    # Bash reads an IO number only when the digits are glued to the operator:
    # a spaced or quoted digit is the command word and nothing after it runs.
    assert _guard._inline_ci_tool_uvx_pins("2 >f uvx zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("2 >|out.log uvx zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("\\2>&1 uvx zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins('2"">&1 uvx zizmor==1.2.3') == []
    # Glued numbers keep working, alone and chained.
    assert _guard._inline_ci_tool_uvx_pins("3>&1 2>&1 uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("2>&- uvx zizmor==1.2.3") == ["zizmor"]
    # A glued number after a separator still runs the command.
    assert _guard._inline_ci_tool_uvx_pins("a;2>&1 uvx zizmor==1.2.3") == ["zizmor"]
    # A spaced number before another redirect is a command that fails.
    assert _guard._inline_ci_tool_uvx_pins("a; 2 3>&1 uvx zizmor==1.2.3") == []


def test_quoted_or_escaped_redirect_target_keeps_a_later_pin_reported() -> None:
    # A quoted or backslash-escaped redirect target is still a file name, so
    # the next word runs; a shifted token offset must not hide the operator.
    assert _guard._inline_ci_tool_uvx_pins('2>"f" uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("2>'f' uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("2>\\f uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('true;>"f" uvx zizmor==1.2.3') == ["zizmor"]
    # A redirect with no command before it still precedes the command.
    assert _guard._inline_ci_tool_uvx_pins('>"f" uvx zizmor==1.2.3') == ["zizmor"]


def test_heredoc_dash_with_a_spaced_delimiter_keeps_a_later_pin_reported() -> None:
    # `<<-` tokenizes as `<<` plus a glued `-`; the delimiter is the word
    # after it and the command still runs.
    script = "<<- EOF uvx zizmor==1.2.3\nbody\nEOF"
    assert _guard._inline_ci_tool_uvx_pins(script) == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("2<<- EOF uvx zizmor==1.2.3") == ["zizmor"]


def test_heredoc_dash_with_an_empty_quoted_delimiter_keeps_a_later_pin_reported() -> None:
    # An empty quoted delimiter merges with the dash into one `-` token whose
    # source continues with a quote; consuming a further word would eat the
    # command that Bash runs.
    assert _guard._inline_ci_tool_uvx_pins('<<-"" uvx zizmor==1.2.3') == ["zizmor"]
    # And the quoted word after it stays a command word that runs nothing.
    assert _guard._inline_ci_tool_uvx_pins('<<-"" ">" uvx zizmor==1.2.3') == []


def test_empty_token_after_an_io_number_does_not_crash() -> None:
    # shlex can emit an empty word; the IO-number check must not crash on it.
    assert _guard._inline_ci_tool_uvx_pins('2 "" uvx zizmor==1.2.3') == []


def test_braces_are_arguments_to_a_running_command() -> None:
    # A brace is an ordinary word mid-command: Bash still runs the pin.
    assert _guard._inline_ci_tool_uvx_pins("uvx } zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("uvx { zizmor==1.2.3") == ["zizmor"]
    # A real separator still ends the invocation.
    assert _guard._inline_ci_tool_uvx_pins("uvx zizmor==1; }") == ["zizmor"]


def test_variable_command_word_keeps_the_next_word_a_command() -> None:
    # An unset variable vanishes at run time, so the word after it may still
    # be the command; reporting it is the conservative direction.
    assert _guard._inline_ci_tool_uvx_pins("$X uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("${X} uvx zizmor==1.2.3") == ["zizmor"]


def test_variable_word_must_be_bare_to_vanish() -> None:
    # A glued suffix is a different command word that Bash fails to run, so
    # nothing after it executes and the guard stays silent.
    assert _guard._inline_ci_tool_uvx_pins("$X-1 uvx zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("$X=1 uvx zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins('$X"" uvx zizmor==1.2.3') == []


def test_glued_quoted_separator_starts_a_command() -> None:
    # A separator directly before a quoted word still separates: the recorded
    # offset may sit on the quote, so the token is located in the source.
    assert _guard._inline_ci_tool_uvx_pins('echo ok;"uvx" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('echo ok&"uvx" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('true|"uvx" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('$X|"uvx" zizmor==1.2.3') == ["zizmor"]
    # A quoted separator glued to a word is one argument word, not a command.
    assert _guard._inline_ci_tool_uvx_pins('echo ";"uvx" zizmor==1.2.3') == []


def test_expanded_variable_and_backticks_keep_the_command_position() -> None:
    # `env -S` receives the variable already expanded by the shell, and an
    # empty command substitution vanishes: the next word still runs.
    assert _guard._inline_ci_tool_uvx_pins('env -S "$X uvx zizmor==1.2.3"') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S "$X" uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("`true` uvx zizmor==1.2.3") == ["zizmor"]


def test_exec_name_flag_takes_an_operand() -> None:
    # `exec -a foo uvx …` runs uvx with argv[0] foo.
    assert _guard._inline_ci_tool_uvx_pins("exec -a foo uvx zizmor==1.2.3") == ["zizmor"]


def test_expanded_variable_rule_is_bounded() -> None:
    # `env -S` receives the operand after shell expansion: a glued suffix or
    # a special parameter names a program that cannot run, and a single
    # quoted operand was never expanded at all.
    assert _guard._inline_ci_tool_uvx_pins('env -S "$X-1 uvx zizmor==1.2.3"') == []
    assert _guard._inline_ci_tool_uvx_pins('env -S "$$ uvx zizmor==1.2.3"') == []
    assert _guard._inline_ci_tool_uvx_pins("env -S '$X uvx zizmor==1.2.3'") == []
    # A whole variable name vanishes when unset, so the next word still runs.
    assert _guard._inline_ci_tool_uvx_pins('env -S "$X uvx zizmor==1.2.3"') == ["zizmor"]
    # A substitution inside the double quotes is expanded by the shell too.
    assert _guard._inline_ci_tool_uvx_pins('env -S "`true` uvx zizmor==1.2.3"') == ["zizmor"]


def test_backtick_word_must_be_one_substitution_to_vanish() -> None:
    # A glued suffix is a different command word that Bash fails to run.
    assert _guard._inline_ci_tool_uvx_pins("`true`x uvx zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("`true` uvx zizmor==1.2.3") == ["zizmor"]


def test_quoted_uv_tool_run_is_still_a_real_invocation() -> None:
    # A quoted `uv` still executes, so quoting cannot hide the invocation.
    assert _guard._inline_ci_tool_uvx_pins('"uv" tool run zizmor==1.2.3') == ["zizmor"]


def test_comment_character_inside_a_word_is_not_a_comment() -> None:
    # `$#` expands to a number, so the `;` after it still separates.
    assert _guard._inline_ci_tool_uvx_pins("echo $#;uvx zizmor==1.2.3") == ["zizmor"]


def test_vanishing_expansion_glued_to_uvx_is_reported() -> None:
    # An unset variable or empty substitution vanishes, so the glued word
    # itself may be `uvx`; reporting the arguments is the safe direction.
    assert _guard._inline_ci_tool_uvx_pins('$X"uvx" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("`true`uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("${X}uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('$X""uvx zizmor==1.2.3') == ["zizmor"]


def test_double_quoted_variable_keeps_the_next_word_a_command() -> None:
    # `"$X"` with X=env runs the next word through env, so reporting is the
    # conservative direction (an unset variable runs nothing).
    assert _guard._inline_ci_tool_uvx_pins('"$X" uvx zizmor==1.2.3') == ["zizmor"]
    # A single-quoted or escaped dollar is a literal command that fails.
    assert _guard._inline_ci_tool_uvx_pins("'$X' uvx zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("\\$X uvx zizmor==1.2.3") == []


def test_braced_default_expansions_keep_the_next_word_a_command() -> None:
    # `${X:-}` and its cousins expand to their default, which is empty when
    # X is unset, so the next word still runs.
    assert _guard._inline_ci_tool_uvx_pins("${X:-} uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("${X-} uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("${X[0]} uvx zizmor==1.2.3") == ["zizmor"]
    # A default that names a command is a run-time value: the word is the
    # command itself and the pinned word after it is an argument.
    assert _guard._inline_ci_tool_uvx_pins("${X:-uvx} zizmor==1.2.3") == []


def test_hash_after_a_brace_is_a_word_character() -> None:
    # Bash only starts a comment at a word that begins with `#`: a brace does
    # not end a word, so the rest of the line still runs.
    assert _guard._inline_ci_tool_uvx_pins("echo ${#X}; uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("echo x{#; uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("echo }#x; uvx zizmor==1.2.3") == ["zizmor"]


def test_glued_vanishing_word_after_a_separator_is_reported() -> None:
    # The record sits inside the word after a separator, but Bash runs the
    # pinned command in all three.
    assert _guard._inline_ci_tool_uvx_pins('echo ok;$X"uvx" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("echo ok ;  ${X}uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('echo ok&&$X"uvx" zizmor==1.2.3') == ["zizmor"]
    # A single-quoted dollar is literal text: the glued word cannot run.
    assert _guard._inline_ci_tool_uvx_pins("echo ok;'$X'\"uvx\" zizmor==1.2.3") == []


def test_special_parameters_do_not_vanish_into_a_command() -> None:
    # `$#` expands to the argument count, a number that cannot run.
    assert _guard._inline_ci_tool_uvx_pins("$# uvx zizmor==1.2.3") == []


def test_env_operand_quote_detection_skips_extra_spacing_and_escapes() -> None:
    # The shell skipped the extra space, and an escaped dollar never expands:
    # env runs a program named `$X` and nothing is pinned.
    assert _guard._inline_ci_tool_uvx_pins("env -S  '$X uvx zizmor==1.2.3'") == []
    assert _guard._inline_ci_tool_uvx_pins('env -S "\\$X uvx zizmor==1.2.3"') == []


def test_repeated_expansions_and_interleaved_quotes_glue_the_pinned_word() -> None:
    # Every expansion can be empty, so the whole word vanishes and `uvx` may
    # be the command; quotes and escapes may sit inside the word.
    assert _guard._inline_ci_tool_uvx_pins("$X$Y uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('$X$Y"uvx" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('"uvx"$X zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("u'v'x$X zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("$X\\uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("uvx$X$Y zizmor==1.2.3") == ["zizmor"]


def test_uvx_glued_to_a_trailing_vanishing_expansion_is_reported() -> None:
    # `uvx$X` with an unset X is the pinned command itself.
    assert _guard._inline_ci_tool_uvx_pins("uvx$X zizmor==1.2.3") == ["zizmor"]
    # The same bounds cover the `env -S` split words: `${#X}` and `$0` expand
    # to a length and a program name, so nothing after them runs.
    assert _guard._inline_ci_tool_uvx_pins('env -S "${#X} uvx zizmor==1.2.3"') == []
    assert _guard._inline_ci_tool_uvx_pins('env -S "$0 uvx zizmor==1.2.3"') == []


def test_glued_vanishing_forms_survive_quotes_and_repeats() -> None:
    # A double-quoted variable glued to `uvx` may vanish, an expansion may
    # repeat, and quotes may sit between and around the parts.
    assert _guard._inline_ci_tool_uvx_pins('echo ok;"$X"uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('uvx"$X" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('"uvx$X" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("uvx$X$Y zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("'uvx'\"$@\" zizmor==1.2.3") == ["zizmor"]


def test_quoted_operators_inside_a_word_end_it_correctly() -> None:
    # A quoted semicolon stays inside the word, so `uvx${X}";"` is one word
    # naming a command that does not exist.
    assert _guard._inline_ci_tool_uvx_pins('uvx${X}";" zizmor==1.2.3') == []


def test_env_split_glued_forms_detect_escaped_dollars() -> None:
    # An escaped dollar inside double quotes is literal: env runs a program
    # named `$X` in both glued spellings.
    assert _guard._inline_ci_tool_uvx_pins('env -S"\\$X uvx zizmor==1.2.3"') == []
    assert _guard._inline_ci_tool_uvx_pins('env --split-string="\\$X uvx zizmor==1.2.3"') == []


def test_non_vanishing_expansions_do_not_glue_into_the_pinned_word() -> None:
    # `$?`, `$#`, `$0` and `${#X}` expand to a number or a program name: the
    # glued word names a program that does not exist, so nothing runs.
    assert _guard._inline_ci_tool_uvx_pins("uvx$? zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("uvx$# zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("uvx$0 zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("uvx${#X} zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins('$#"uvx" zizmor==1.2.3') == []
    # A variable, a positional parameter and `@`/`*` can all be empty, and
    # a `${X:-}` default is empty too, so those glued words do run.
    assert _guard._inline_ci_tool_uvx_pins("uvx$1 zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('$X"uvx" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("${X:-}uvx zizmor==1.2.3") == ["zizmor"]


def test_io_number_never_prefixes_an_ampersand_redirection() -> None:
    # Bash reads `2&>f` as the command word `2` with an `&>` redirect, so
    # nothing after it runs and the guard stays silent.
    assert _guard._inline_ci_tool_uvx_pins("2&>f uvx zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("2&>>f uvx zizmor==1.2.3") == []


def test_spaced_digit_with_leading_whitespace_is_a_command_word() -> None:
    # Leading whitespace must not hide the space between the digit and the
    # operator: Bash runs neither form.
    assert _guard._inline_ci_tool_uvx_pins("  2 >f uvx zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("10 >f uvx zizmor==1.2.3") == []
    # The glued indented form still runs in Bash and is still reported.
    assert _guard._inline_ci_tool_uvx_pins("  2>&1 uvx zizmor==1.2.3") == ["zizmor"]


def test_tab_stripping_heredoc_keeps_a_continued_line_verbatim() -> None:
    # `<<-` strips the leading tabs of the first physical line only, so the
    # joined line keeps the tab of its continuation and does not close.
    script = "cat <<-EOF\n\tE\\\n\tOF\nuvx pre-commit==4.7.0 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == []


def test_tab_stripping_heredoc_closes_on_a_joined_delimiter() -> None:
    # Without a tab on the continuation line, the joined line is the
    # delimiter, so the command after it runs.
    script = "cat <<-EOF\n\tE\\\nOF\nuvx pre-commit==4.7.0 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


def test_env_split_string_runs_the_split_command() -> None:
    assert _guard._inline_ci_tool_uvx_pins("env -S uvx pre-commit==4.7.0 run") == ["pre-commit"]
    assert _guard._inline_ci_tool_uvx_pins("env -S 'uvx pre-commit==4.7.0'") == ["pre-commit"]
    assert _guard._inline_ci_tool_uvx_pins("env --split-string=uvx pre-commit==4.7.0") == [
        "pre-commit"
    ]


def test_env_split_string_text_is_not_an_executable() -> None:
    assert _guard._inline_ci_tool_uvx_pins("env -S echo uvx pre-commit==4.7.0") == []
    assert _guard._inline_ci_tool_uvx_pins("env -S 'echo uvx pre-commit==4.7.0'") == []


def test_env_unset_operand_is_still_skipped() -> None:
    assert _guard._inline_ci_tool_uvx_pins("env -u PYTHONPATH uvx pre-commit==4.7.0 run") == [
        "pre-commit"
    ]


def test_backslash_continuation_rules() -> None:
    assert not _guard._physical_line_continues("uvx pre-commit=\\\\\n")
    assert not _guard._physical_line_continues("uvx foo \\ \n")
    assert not _guard._physical_line_continues("echo 'foo\\'\n")
    assert _guard._physical_line_continues("uvx pre-commit=\\\n")
    joined = _guard._join_shell_continuations("uvx pre-commit=\\\n=4.7.0")
    assert "pre-commit==4.7.0" in joined
    assert _guard._inline_ci_tool_uvx_pins(joined) == ["pre-commit"]
    spaced = _guard._join_shell_continuations("uvx foo \\ \npre-commit==4.7.0")
    assert spaced.splitlines()[0].endswith("\\ ")
    assert _guard._inline_ci_tool_uvx_pins(spaced) == []
