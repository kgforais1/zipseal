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
        "timeout duration still runs uvx",
        _run_step("timeout 5 uvx pre-commit==4.7.0 run --all-files"),
        True,
    ),
    (
        "nohup still runs uvx",
        _run_step("nohup uvx pre-commit==4.7.0 run --all-files"),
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
    # The hook checks the repository that contains it; its arguments only
    # decide whether pre-commit runs it.
    target = tmp_path / ".pre-commit-config.yaml"
    target.write_text(_config(REPO, f"{VALID_SHA}  # v6"), encoding="utf-8")
    assert main([], root=tmp_path) == 0
    assert capsys.readouterr().err == ""
    target.write_text(_config(REPO, "v1.0.0"), encoding="utf-8")
    assert main([".pre-commit-config.yaml"], root=tmp_path) == 1
    assert capsys.readouterr().err != ""


def test_real_repository_main_passes() -> None:
    assert main([]) == 0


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


def test_comment_line_joins_continuation_before_comment_detection() -> None:
    # Backslash-newline is removed before comments are found, so the joined
    # line carries the `#` at a word boundary; it still starts a comment.
    joined = _guard._join_shell_continuations("uvx foo \\\n# comment\npre-commit==4.7.0")
    assert joined.splitlines()[0] == "uvx foo # comment"
    assert _guard._inline_ci_tool_uvx_pins("uvx foo \\\n# comment\nuvx pre-commit==4.7.0") == [
        "pre-commit"
    ]


def test_hash_after_a_continued_word_stays_in_the_argument() -> None:
    # `/tmp/cache\` + `#tmp` joins into one word, so the `#` is not a comment
    # and the pin after it still runs.
    script = "uvx --from /tmp/cache\\\n#tmp pre-commit==4.7.0 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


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


def test_spaced_inline_pin_is_reported() -> None:
    # A quoted PEP 508 requirement may put spaces around `==`; uvx resolves it
    # as a pin (`uvx "pre-commit == 4.7.0"`).
    assert _guard._inline_ci_tool_uvx_pins('uvx "pre-commit == 4.7.0" run') == ["pre-commit"]
    assert _guard._inline_ci_tool_uvx_pins("uvx 'pip-audit[extra] == 2.10.1'") == ["pip-audit"]
    # An unquoted `==` is a separate argument, so it is not a pin.
    assert _guard._inline_ci_tool_uvx_pins("uvx pre-commit == 4.7.0") == []


def test_helper_change_scans_every_workflow(tmp_path: Path) -> None:
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    target = workflows / "ci.yml"
    target.write_text(_run_block("uvx pre-commit==4.7.0 run"), encoding="utf-8")
    # The helper file carries no pins itself, so the hook must fall back to
    # the workflows; otherwise a scanner change would pass silently.
    assert _guard.main(["hooks/scripts/shell_words.py"], root=tmp_path) == 1
    target.write_text(_run_block("uv run --group ci pre-commit run"), encoding="utf-8")
    assert _guard.main(["hooks/scripts/shell_words.py"], root=tmp_path) == 0


def test_spaced_pin_requires_a_version_not_an_operator() -> None:
    # `===` is malformed, not a pin; uv rejects it, so it stays silent.
    assert _guard._inline_ci_tool_uvx_pins('uvx "pre-commit ==="') == []


def test_every_scanner_module_triggers_the_hook() -> None:
    # The hook's `files:` filter is an explicit list, so a new scanner module
    # must be added to it or edits to the module run no check.
    root = Path(__file__).resolve().parent.parent
    config = (root / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    trigger = next(line for line in config.splitlines() if "check_pins|shell_" in line)
    modules = sorted(path.name for path in (root / "hooks" / "scripts").glob("shell_*.py"))
    assert modules
    for name in [*modules, "check_pins.py"]:
        stem = Path(name).stem
        assert stem in trigger, f"{stem} missing from the check-pins files filter"


def test_v_prefixed_inline_pin_is_reported() -> None:
    # PEP 440 ignores a leading `v`, and uv normalises it, so it is a pin.
    assert _guard._inline_ci_tool_uvx_pins("uvx pre-commit==v4.7.0 run") == ["pre-commit"]
    assert _guard._inline_ci_tool_uvx_pins('uvx "pip-audit == v2.10.1"') == ["pip-audit"]
    # `===` is PEP 440 arbitrary equality: uv accepts it and normalises the
    # version, so it is still a pin.
    assert _guard._inline_ci_tool_uvx_pins("uvx pre-commit===4.7.0") == ["pre-commit"]
    assert _guard._inline_ci_tool_uvx_pins('uvx "pip-audit === 2.10.1"') == ["pip-audit"]
    # A `===` with no version is malformed and stays silent.
    assert _guard._inline_ci_tool_uvx_pins("uvx pre-commit===") == []


def test_missing_referenced_uv_config_is_reported(tmp_path: Path) -> None:
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    target = workflows / "ci.yml"
    target.write_text(_setup_uv(VERSION_FILE), encoding="utf-8")
    # The referenced file is absent: the workflow must not pass silently.
    assert _guard.main([], root=tmp_path) == 1
    (tmp_path / ".github" / "uv.toml").write_text(
        'required-version = "==0.13.9"\n', encoding="utf-8"
    )
    assert _guard.main([], root=tmp_path) == 0


def test_quoted_version_file_key_selects_the_uv_config(tmp_path: Path) -> None:
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text(
        _setup_uv('        with:\n          "version-file": .github/uv.toml\n'), encoding="utf-8"
    )
    # The quoted key is a real reference to a missing file.
    assert _guard.main([], root=tmp_path) == 1


def test_comment_mention_of_the_uv_config_does_not_select_it(tmp_path: Path) -> None:
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text(
        _run_block("# version-file: .github/uv.toml"), encoding="utf-8"
    )
    assert _guard.main([], root=tmp_path) == 0


def test_hash_inside_a_parameter_expansion_is_not_a_comment() -> None:
    # `#` inside `${…}` is an operator (`${X#pat}`, `${X##*/}`, `${#X}`), not
    # the start of a comment, so the pin later on the line still reports.
    for script in (
        "uvx --from ${X#a} pre-commit==4.7.0",
        "uvx --from ${X##*/} pre-commit==4.7.0",
        "uvx ${#X} pre-commit==4.7.0",
        "uvx --from ${X:-#} pre-commit==4.7.0",
        "uvx --from ${X:- #} pre-commit==4.7.0",
    ):
        assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]
