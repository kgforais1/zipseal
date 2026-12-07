"""The shell reader behind the pin guard, tested against Bash's rules.

The policy rules (hook revs, uv config, action SHAs, and the workflow-level
pin report) stay in `test_check_pins.py`; this module covers the scanner API
directly, which is where quoting, here-documents, wrappers and `env -S` are
verified.
"""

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


def test_glued_quoted_separator_starts_a_command() -> None:
    # A separator directly before a quoted word still separates: the recorded
    # offset may sit on the quote, so the token is located in the source.
    assert _guard._inline_ci_tool_uvx_pins('echo ok;"uvx" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('echo ok&"uvx" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('true|"uvx" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('$X|"uvx" zizmor==1.2.3') == ["zizmor"]
    # A quoted separator glued to a word is one argument word, not a command.
    assert _guard._inline_ci_tool_uvx_pins('echo ";"uvx" zizmor==1.2.3') == []


def test_exec_name_flag_takes_an_operand() -> None:
    # `exec -a foo uvx …` runs uvx with argv[0] foo.
    assert _guard._inline_ci_tool_uvx_pins("exec -a foo uvx zizmor==1.2.3") == ["zizmor"]


def test_quoted_uv_tool_run_is_still_a_real_invocation() -> None:
    # A quoted `uv` still executes, so quoting cannot hide the invocation.
    assert _guard._inline_ci_tool_uvx_pins('"uv" tool run zizmor==1.2.3') == ["zizmor"]


def test_comment_character_inside_a_word_is_not_a_comment() -> None:
    # `$#` expands to a number, so the `;` after it still separates.
    assert _guard._inline_ci_tool_uvx_pins("echo $#;uvx zizmor==1.2.3") == ["zizmor"]


def test_hash_after_a_brace_is_a_word_character() -> None:
    # Bash only starts a comment at a word that begins with `#`: a brace does
    # not end a word, so the rest of the line still runs.
    assert _guard._inline_ci_tool_uvx_pins("echo ${#X}; uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("echo x{#; uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("echo }#x; uvx zizmor==1.2.3") == ["zizmor"]


def test_env_operand_quote_detection_skips_extra_spacing_and_escapes() -> None:
    # The shell skipped the extra space, and an escaped dollar never expands:
    # env runs a program named `$X` and nothing is pinned.
    assert _guard._inline_ci_tool_uvx_pins("env -S  '$X uvx zizmor==1.2.3'") == []
    assert _guard._inline_ci_tool_uvx_pins('env -S "\\$X uvx zizmor==1.2.3"') == []


def test_env_split_glued_forms_detect_escaped_dollars() -> None:
    # An escaped dollar inside double quotes is literal: env runs a program
    # named `$X` in both glued spellings.
    assert _guard._inline_ci_tool_uvx_pins('env -S"\\$X uvx zizmor==1.2.3"') == []
    assert _guard._inline_ci_tool_uvx_pins('env --split-string="\\$X uvx zizmor==1.2.3"') == []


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


@pytest.mark.parametrize(
    "option",
    [
        "-k 10 ",
        "-k10 ",
        "-s KILL ",
        "-sKILL ",
        "--kill-after=2 ",
        "--kill-after 2 ",
        "--signal=KILL ",
        "--signal KILL ",
        "--foreground ",
        "--preserve-status ",
        "-v ",
        "-f ",
        "-p ",
        "-- ",
    ],
)
def test_timeout_options_still_reach_the_command(option: str) -> None:
    # Every option form real `timeout` accepts leaves the duration and then
    # the command in place.
    script = f"timeout {option}5 uvx pre-commit==4.7.0 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


def test_timeout_skips_a_redirection_before_the_duration() -> None:
    for redirect in (">/dev/null", "2>/dev/null", "2>&1", "< /dev/null"):
        script = f"timeout {redirect} 5 uvx pre-commit==4.7.0 run"
        assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        "timeout 5 echo uvx pre-commit==4.7.0 run",
        "timeout 5",
        "timeout -k",
        "timeout -k 10",
        "timeout --",
        "timeout -k=10 5 uvx pre-commit==4.7.0 run",
        "timeout -s=KILL 5 uvx pre-commit==4.7.0 run",
    ],
    ids=[
        "not-the-command",
        "no-command",
        "missing-operand",
        "missing-duration",
        "end-of-options-only",
        "rejected-k-form",
        "rejected-s-form",
    ],
)
def test_timeout_without_a_command_is_silent(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == []


@pytest.mark.parametrize(
    "script",
    [
        "timeout -k; uvx pre-commit==4.7.0 run",
        "timeout 5; uvx pre-commit==4.7.0 run",
    ],
)
def test_timeout_stops_at_a_separator(script: str) -> None:
    # `timeout` fails, and the command after `;` still runs.
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        'env -S "nohup uvx pre-commit==4.7.0 run"',
        "env -S 'nohup uvx pre-commit==4.7.0 run'",
        'env -S "timeout 5 uvx pre-commit==4.7.0 run"',
        # Shell single quotes stop shell expansion, not `env -S` splitting.
        "env -S 'timeout 5 uvx pre-commit==4.7.0 run'",
        'env -S "timeout -k10 5 uvx pre-commit==4.7.0 run"',
        'env -S "timeout -- 5 uvx pre-commit==4.7.0 run"',
        'env -S"$X" timeout 5 uvx pre-commit==4.7.0 run',
        'env -S "$X" nohup uvx pre-commit==4.7.0 run',
    ],
)
def test_env_split_operand_follows_nohup_and_timeout(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        'env -S "echo uvx pre-commit==4.7.0 run"',
        # `env`'s own quoting keeps one word, so nothing named `timeout`
        # runs.
        "env -S \"'timeout 5 uvx pre-commit==4.7.0 run'\"",
        # `env` expands `${VAR}` only; a `$VAR` reaches it literally.
        "env -S '$X uvx pre-commit==4.7.0 run'",
    ],
)
def test_env_split_operand_keeps_non_commands_silent(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == []


@pytest.mark.parametrize(
    "script",
    [
        '"env" uvx pre-commit==4.7.0 run',
        "'env' uvx pre-commit==4.7.0 run",
        'e"nv" uvx pre-commit==4.7.0 run',
        '""env uvx pre-commit==4.7.0 run',
        '"nohup" uvx pre-commit==4.7.0 run',
        '"timeout" 5 uvx pre-commit==4.7.0 run',
        '"timeout" -k10 5 uvx pre-commit==4.7.0 run',
        '"exec" uvx pre-commit==4.7.0 run',
        '"command" uvx pre-commit==4.7.0 run',
        '"time" uvx pre-commit==4.7.0 run',
        '"time" -p uvx pre-commit==4.7.0 run',
        # macOS resolves a differently cased name on its default
        # case-insensitive filesystem, so the report is the safe answer.
        '"ENV" uvx pre-commit==4.7.0 run',
    ],
)
def test_quoted_wrapper_name_still_runs_the_command(script: str) -> None:
    # Quoting suppresses syntax interpretation, not command lookup.
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        '"echo" uvx pre-commit==4.7.0 run',
        '"if" uvx pre-commit==4.7.0 run',
        '"FOO=1" uvx pre-commit==4.7.0 run',
    ],
)
def test_quoted_non_wrapper_does_not_start_a_command(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == []


@pytest.mark.parametrize(
    "script",
    [
        "builtin uvx pre-commit==4.7.0 run",
        "builtin -- uvx pre-commit==4.7.0 run",
        "builtin echo uvx pre-commit==4.7.0 run",
        '"builtin" uvx pre-commit==4.7.0 run',
        "builtin",
        "builtin --",
    ],
)
def test_builtin_only_reaches_builtins(script: str) -> None:
    # `builtin` resolves builtin names only, so `uvx` cannot be the command.
    assert _guard._inline_ci_tool_uvx_pins(script) == []


@pytest.mark.parametrize(
    "script",
    [
        "builtin command uvx pre-commit==4.7.0 run",
        "builtin exec uvx pre-commit==4.7.0 run",
        "builtin -- command uvx pre-commit==4.7.0 run",
        "builtin builtin command uvx pre-commit==4.7.0 run",
        '"builtin" command uvx pre-commit==4.7.0 run',
    ],
)
def test_builtin_chains_still_run_the_command(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        "env -- exec uvx pre-commit==4.7.0 run",
        "env -- builtin uvx pre-commit==4.7.0 run",
        "env -- if uvx pre-commit==4.7.0 run",
        'env -S "--" exec uvx pre-commit==4.7.0 run',
        'env -S "--" 2>&1 exec uvx pre-commit==4.7.0 run',
        'env -S "--" if uvx pre-commit==4.7.0 run',
        'env -S "--" builtin uvx pre-commit==4.7.0 run',
        'env -S "" exec uvx pre-commit==4.7.0 run',
        'env -S "$X" exec uvx pre-commit==4.7.0 run',
        "env -S '' -- -- uvx pre-commit==4.7.0 run",
        "env -S'-- -u HOME uvx pre-commit==4.7.0 run'",
        "env -S '--time uvx pre-commit==4.7.0 run'",
    ],
)
def test_env_utility_is_a_binary_name(script: str) -> None:
    # After env's options end, the next word is `argv[0]`. A shell-only or
    # option-looking word is not a binary, so env runs nothing.
    assert _guard._inline_ci_tool_uvx_pins(script) == []


@pytest.mark.parametrize(
    "script",
    [
        "env uvx pre-commit==4.7.0 run",
        "env -- uvx pre-commit==4.7.0 run",
        "env -- FOO=1 uvx pre-commit==4.7.0 run",
        "env -- 2>&1 FOO=1 uvx pre-commit==4.7.0 run",
        "env -- time uvx pre-commit==4.7.0 run",
        'env -S "--" 2>&1 FOO=1 uvx pre-commit==4.7.0 run',
        'env -S "--" time uvx pre-commit==4.7.0 run',
        'env -S "--" timeout 5 uvx pre-commit==4.7.0 run',
        'env -S "--" uvx pre-commit==4.7.0 run',
        "env -S '-u PYTHONPATH uvx pre-commit==4.7.0 run'",
    ],
)
def test_env_utility_keeps_real_commands(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        "(( echo hi ); cat <<XX\nuvx pre-commit==4.7.0 run\nXX\n)",
        "(( echo hi ); cat <<'XX'\nuvx pre-commit==4.7.0 run\nXX\n)",
        "(( echo hi ); cat <<-XX\n\tuvx pre-commit==4.7.0 run\n\tXX\n)",
        "( ( echo hi ); cat <<XX\nuvx pre-commit==4.7.0 run\nXX\n)",
    ],
)
def test_nested_subshell_heredoc_body_is_literal(script: str) -> None:
    # `(( … ); cmd )` is nested subshells, so the `<<` opens a real heredoc
    # and its body is never executed.
    assert _guard._inline_ci_tool_uvx_pins(script) == []


def test_nested_subshell_keeps_a_later_pin_reported() -> None:
    script = "(( echo hi ); cat <<XX\nuvx pre-commit==4.7.0 run\nXX\n)\nuvx pip-audit==2.10.1 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pip-audit"]


def test_semicolon_inside_a_command_substitution_is_still_arithmetic() -> None:
    # A `;` inside `$( … )` is legal in arithmetic, so the group keeps its
    # `<<` as a shift operator and the next line is still scanned.
    script = "(( $(echo hi >&2; echo 1) + 1 ))\nuvx pre-commit==4.7.0 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        'env -S "-S uvx pre-commit==4.7.0 run"',
        'env -S "-S" "uvx pre-commit==4.7.0 run"',
        'env -S "-S -S uvx pre-commit==4.7.0 run"',
        # `-S` glued to its operand, inside the vector.
        'env -S "-Suvx pre-commit==4.7.0 run"',
        'env -S "--split-string=uvx pre-commit==4.7.0 run"',
        'env -S -S "uvx pre-commit==4.7.0 run"',
    ],
)
def test_nested_split_string_inside_an_env_vector(script: str) -> None:
    # `env -S` parses the words it created as its own argv, so a `-S` word
    # splits its next operand again.
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        "timeout $(true) 5 uvx pre-commit==4.7.0 run",
        "timeout $( true ) 5 uvx pre-commit==4.7.0 run",
        "timeout `true` 5 uvx pre-commit==4.7.0 run",
        "timeout $X 5 uvx pre-commit==4.7.0 run",
        "timeout 5 $(true) uvx pre-commit==4.7.0 run",
    ],
)
def test_timeout_duration_can_follow_a_vanishing_word(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        # A quoted expansion leaves an empty argument: an invalid duration.
        'timeout "$X" 5 uvx pre-commit==4.7.0 run',
        "timeout '$X' 5 uvx pre-commit==4.7.0 run",
        # An arithmetic expansion always yields a value.
        "timeout $((1)) 5 uvx pre-commit==4.7.0 run",
        # Nothing is left to be the duration.
        "timeout $(true) uvx pre-commit==4.7.0 run",
    ],
)
def test_timeout_keeps_a_real_duration(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == []


def test_time_keyword_accepts_p_and_end_of_options() -> None:
    # GNU Bash accepts both; where `--` is the command word instead, the
    # report is the fail-closed choice.
    assert _guard._inline_ci_tool_uvx_pins("time -p uvx pre-commit==4.7.0 run") == ["pre-commit"]
    assert _guard._inline_ci_tool_uvx_pins("time -- uvx pre-commit==4.7.0 run") == ["pre-commit"]


def test_env_end_of_options_after_a_redirection() -> None:
    script = "env -S '' 2>/dev/null -- uvx pre-commit==4.7.0 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]
    # A second `--` is the command name env tries (and fails) to exec.
    assert _guard._inline_ci_tool_uvx_pins("env -- -- uvx pre-commit==4.7.0 run") == []
