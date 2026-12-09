"""The shell reader's edge cases: nested env splits, vanishing words, time.

Split from `test_shell_scanner.py` to stay under the file-size cap. The same
`_guard` loader is used so these tests call the scanner directly.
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
    ],
)
def test_timeout_keeps_a_real_duration(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == []


def test_time_keyword_accepts_p_and_end_of_options() -> None:
    # GNU Bash accepts both flags, separately and together; where `--` is the
    # command word instead, the report is the fail-closed choice.
    for script in (
        "time -p uvx pre-commit==4.7.0 run",
        "time -- uvx pre-commit==4.7.0 run",
        "time -p -- uvx pre-commit==4.7.0 run",
    ):
        assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]
    # A quoted flag is the command word, not an option.
    assert _guard._inline_ci_tool_uvx_pins("time '--' uvx pre-commit==4.7.0 run") == []
    assert _guard._inline_ci_tool_uvx_pins('time "-p" uvx pre-commit==4.7.0 run') == []


def test_env_end_of_options_after_a_redirection() -> None:
    script = "env -S '' 2>/dev/null -- uvx pre-commit==4.7.0 run"
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]
    # A second `--` is the command name env tries (and fails) to exec.
    assert _guard._inline_ci_tool_uvx_pins("env -- -- uvx pre-commit==4.7.0 run") == []


@pytest.mark.parametrize(
    "script",
    [
        'env -S "--split-string="',
        'env -S "-S" "--split-string="',
        'env -S "-S --split-string=-S --split-string="',
        'env -S "--split-string=--split-string="',
        'env -S "-S"',
    ],
)
def test_empty_nested_split_does_not_crash(script: str) -> None:
    # A nested split that expands to nothing used to index past the token
    # list; an empty command must be silent, not fatal.
    assert _guard._inline_ci_tool_uvx_pins(script) == []


def test_deep_nested_split_does_not_crash() -> None:
    script = 'env -S "' + "-S " * 1200 + 'uvx pre-commit==4.7.0 run"'
    assert isinstance(_guard._inline_ci_tool_uvx_pins(script), list)


@pytest.mark.parametrize(
    "script",
    [
        'env -S "-S --" uvx pre-commit==4.7.0 run',
        'env -S "-S -- uvx pre-commit==4.7.0 run"',
    ],
)
def test_nested_split_can_produce_end_of_options(script: str) -> None:
    # The nested `-S` splits a `--`, which still ends env's options.
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        # `$((true) )` closes with `) )`, so it is a command substitution.
        "timeout $((true) ) 5 uvx pre-commit==4.7.0 run",
        'timeout $(echo "(" >/dev/null) 5 uvx pre-commit==4.7.0 run',
        'timeout $(echo ")" >/dev/null) 5 uvx pre-commit==4.7.0 run',
        r"timeout $(echo \) >/dev/null) 5 uvx pre-commit==4.7.0 run",
        "timeout `echo x >/dev/null` 5 uvx pre-commit==4.7.0 run",
    ],
)
def test_timeout_substitution_with_parens_vanishes(script: str) -> None:
    # Parens inside quotes or escapes do not move the depth, and `$((…))`
    # that does not close with `))` is a command substitution.
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


def test_timeout_arithmetic_duration_is_not_vanishing() -> None:
    # `$((1+1))` is a duration; the following word is then the command.
    assert _guard._inline_ci_tool_uvx_pins("timeout $((1+1)) 5 uvx pre-commit==4.7.0 run") == []


@pytest.mark.parametrize(
    "script",
    [
        'env -S "time -p uvx pre-commit==4.7.0 run"',
        'env -S "time -- uvx pre-commit==4.7.0 run"',
        "env 2>/dev/null -S 'uvx pre-commit==4.7.0 run'",
        "env $X -- uvx pre-commit==4.7.0 run",
    ],
)
def test_env_options_survive_redirections_and_a_vanished_word(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        # After an assignment env has left its options; `--` is the command.
        "env X=1 -- uvx pre-commit==4.7.0 run",
        "env X=1 2>/dev/null -- uvx pre-commit==4.7.0 run",
        "env 2>/dev/null X=1 -- uvx pre-commit==4.7.0 run",
    ],
)
def test_env_dash_dash_after_an_assignment_is_the_command(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == []


@pytest.mark.parametrize(
    "script",
    [
        # Quote characters before the option do not change its value.
        'env ""-Sx uvx pre-commit==4.7.0 run',
        'env ""-S--',
    ],
)
def test_quote_prefixed_split_option_does_not_crash(script: str) -> None:
    # `""-Sx` used to raise AttributeError from the option regex.
    assert _guard._inline_ci_tool_uvx_pins(script) == []


@pytest.mark.parametrize(
    "script",
    [
        "timeout $(true)5 uvx pre-commit==4.7.0 run",
        "timeout $(true)-k 1 5 uvx pre-commit==4.7.0 run",
        'timeout $(true)"5" uvx pre-commit==4.7.0 run',
        "timeout -k $(true)1 5 uvx pre-commit==4.7.0 run",
        'timeout $(printf "")5 uvx pre-commit==4.7.0 run',
        "timeout -s KILL $(true)5 5 uvx pre-commit==4.7.0 run",
        "timeout -- $(true)5 uvx pre-commit==4.7.0 run",
        "timeout -k5 $(true)2 uvx pre-commit==4.7.0 run",
        "timeout $(true)10m uvx pre-commit==4.7.0 run",
    ],
)
def test_timeout_prefix_with_a_glued_expansion_still_finds_the_command(script: str) -> None:
    # A word the expansion only partly covers may be an option or a duration,
    # so the scan continues past the prefix words (`$(true)-k 1 5 uvx …`).
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


def test_timeout_prefix_with_a_runtime_expansion_reports_the_pin() -> None:
    # `$(true)$X5` may be empty or may supply the duration; `$(true)` may be
    # `$(echo 5)`. The value is unknowable statically, so fail closed and
    # report the pin the shell could run (`timeout 5 uvx …`).
    assert _guard._inline_ci_tool_uvx_pins("timeout $(true)$X5 uvx pre-commit==4.7.0 run") == [
        "pre-commit"
    ]
    assert _guard._inline_ci_tool_uvx_pins("timeout $(true) uvx pre-commit==4.7.0 run") == [
        "pre-commit"
    ]
    # Fractional, exponent and hex-float durations are valid (`timeout .5`,
    # `1e1`, `0x10`, `.5e1`, `1.5s`).
    for duration in (".5", "+0.5", "1.5s", "1e1", "1E0", "0x10", "0x1p3", ".5e1", "0xd"):
        script = f"timeout $(true) {duration} uvx pre-commit==4.7.0 run"
        assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]
    # Infinity and overflow are GNU durations; NaN is a BSD one. Fail closed:
    # check the following command for each.
    for accepted in ("inf", "infs", "Infinity", "1e400", "nan", "nans", "nan(1)", "NAN()"):
        script = f"timeout $(true) {accepted} uvx pre-commit==4.7.0"
        assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]
    # Not a duration on either platform: the prefix ends, nothing is reported.
    for invalid in ("5abc", "1_0", "-0.5"):
        script = f"timeout $(true) {invalid} uvx pre-commit==4.7.0"
        assert _guard._inline_ci_tool_uvx_pins(script) == []


def test_option_split_treats_backslash_underscore_as_a_separator() -> None:
    # GNU `env -S` splits on `\_`; shlex would keep `uvx_zizmor==…` as one word.
    assert _guard._inline_ci_tool_uvx_pins(r"env -S 'uvx\_zizmor==1.2.3'") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins(r"env -S 'uvx\_--verbose\_zizmor==1.2.3'") == ["zizmor"]
    # A doubled backslash is a literal backslash, not a separator.
    assert _guard._inline_ci_tool_uvx_pins(r"env -S 'uvx\\_zizmor==1.2.3'") == []


@pytest.mark.parametrize(
    "script",
    [
        "uvx $(uvx zizmor==1.2.3)",
        "uvx --from $(uvx zizmor==1.2.3) pre-commit==4.7.0",
        "uvx $(echo $(uvx zizmor==1.2.3))",
        "echo $(uvx zizmor==1.2.3)",
        "FOO=$(uvx zizmor==1.2.3)",
        "echo hi $(uvx zizmor==1.2.3) && uvx pip-audit==1.2.3",
    ],
)
def test_pins_inside_a_command_substitution_are_reported(script: str) -> None:
    # The substitution's output is an argument, but the commands inside it
    # still run, so a pin there must be reported.
    assert "zizmor" in _guard._inline_ci_tool_uvx_pins(script)


def test_substitution_without_a_pin_is_silent() -> None:
    assert _guard._inline_ci_tool_uvx_pins("uvx $(echo zizmor==1.2.3)") == []


@pytest.mark.parametrize(
    "script",
    [
        "env -Suvx zizmor==1.2.3",
        'env "-S"uvx zizmor==1.2.3',
        "env -S'uvx zizmor==1.2.3'",
    ],
)
def test_attached_split_option_spellings_report(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == ["zizmor"]


@pytest.mark.parametrize(
    "script",
    [
        "uv >/dev/null tool run pre-commit==4.7.0",
        "uv tool >/dev/null run pre-commit==4.7.0",
        "uv 2>&1 tool run pre-commit==4.7.0",
        "env --unset FOO uvx pre-commit==4.7.0",
        "env --unset=FOO uvx pre-commit==4.7.0",
        "env -S '--unset FOO uvx pre-commit==4.7.0'",
        "env --chdir /tmp uvx pre-commit==4.7.0",
        "env --argv0 x uvx pre-commit==4.7.0",
    ],
)
def test_option_operands_and_redirections_before_the_command(script: str) -> None:
    # env's long options take a separate operand, and redirections between
    # `uv` and `tool run` are shell syntax; neither hides the pin.
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        "cat <<EOF\n$(uvx pre-commit==4.7.0)\nEOF",
        "cat <<EOF\n`uvx pre-commit==4.7.0`\nEOF",
        "cat <<EOF\npre $(uvx pre-commit==4.7.0) post\nEOF",
    ],
)
def test_substitution_in_an_unquoted_heredoc_body_is_scanned(script: str) -> None:
    # An unquoted body still expands substitutions, so those commands run.
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        "cat <<EOF\n\\$(uvx pre-commit==4.7.0)\nEOF",
        "cat <<'EOF'\n$(uvx pre-commit==4.7.0)\nEOF",
        'cat <<"EOF"\n$(uvx pre-commit==4.7.0)\nEOF',
        "cat <<EOF\nuvx pre-commit==4.7.0\nEOF",
        # A `#` inside the substitution starts a comment there too.
        "cat <<EOF\n$(echo hi # uvx pre-commit==4.7.0)\nEOF",
    ],
)
def test_literal_heredoc_body_text_is_not_a_command(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == []


@pytest.mark.parametrize(
    "script",
    [
        "echo `uvx pre-commit==4.7.0`",
        "echo hi `uvx pre-commit==4.7.0`",
        'echo "`uvx pre-commit==4.7.0`"',
        "x=`uvx pre-commit==4.7.0`",
        'echo "$(uvx pre-commit==4.7.0)"',
        'echo "a $(uvx pre-commit==4.7.0) b"',
        'x="$(uvx pre-commit==4.7.0)"',
    ],
)
def test_substitution_in_code_is_scanned_even_when_quoted(script: str) -> None:
    # `$( … )` and backticks run whether or not they are quoted.
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        "echo '$(uvx pre-commit==4.7.0)'",
        "echo '`uvx pre-commit==4.7.0`'",
        r"echo \$(uvx pre-commit==4.7.0)",
        r"echo \`uvx pre-commit==4.7.0\`",
    ],
)
def test_literal_substitution_text_is_not_a_command(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == []


@pytest.mark.parametrize(
    "script",
    [
        "sudo uvx pre-commit==4.7.0",
        "sudo -E uvx pre-commit==4.7.0",
        "sudo -u root uvx pre-commit==4.7.0",
        "sudo --user root uvx pre-commit==4.7.0",
        "sudo --user=root uvx pre-commit==4.7.0",
        "sudo --group staff uvx pre-commit==4.7.0",
        "doas uvx pre-commit==4.7.0",
        '"sudo" uvx pre-commit==4.7.0',
        "env -S 'sudo uvx pre-commit==4.7.0'",
    ],
)
def test_privilege_wrappers_are_followed(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        'echo $(echo "$(uvx pre-commit==4.7.0)")',
        "echo $(echo `uvx pre-commit==4.7.0`)",
        'echo "$(echo `uvx pre-commit==4.7.0`)"',
        'cat <<EOF\n$(echo "$(uvx pre-commit==4.7.0)")\nEOF',
        "cat <<EOF\n$(echo `uvx pre-commit==4.7.0`)\nEOF",
    ],
)
def test_nested_substitutions_are_scanned(script: str) -> None:
    # A quoted or backtick substitution nested in another still runs.
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


def test_nested_substitution_without_a_pin_is_silent() -> None:
    assert _guard._inline_ci_tool_uvx_pins('echo $(echo "$(echo hi)")') == []


def test_single_quotes_inside_a_body_substitution_stay_literal() -> None:
    # The body expands, but the substitution's own single quotes protect it.
    script = "cat <<EOF\n$(echo '$(uvx pre-commit==4.7.0)')\nEOF"
    assert _guard._inline_ci_tool_uvx_pins(script) == []


@pytest.mark.parametrize(
    "script",
    [
        r"echo \$(foo; uvx pre-commit==4.7.0)",
        r"echo \$(a && uvx pre-commit==4.7.0)",
        r"echo \$(a | uvx pre-commit==4.7.0)",
    ],
)
def test_escaped_expansion_across_a_separator_is_literal(script: str) -> None:
    # Bash rejects these lines (the literal `(` meets an operator), so the
    # masked span hides no runnable command.
    assert _guard._inline_ci_tool_uvx_pins(script) == []


@pytest.mark.parametrize(
    "script",
    [
        # Bash rejects any line with an unquoted `\$(`, so nothing runs.
        r"echo \$(foo) ; uvx pre-commit==4.7.0",
        r"echo \$(foo) $(( '$(uvx pre-commit==4.7.0)' ))",
        # A stray closing paren is also a syntax error.
        "echo $(( '$(uvx pre-commit==4.7.0)' )) )",
    ],
)
def test_unparseable_escaped_or_unbalanced_lines_are_silent(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == []


@pytest.mark.parametrize(
    "script",
    [
        "case x in x) $(uvx pre-commit==4.7.0);; esac",
        'case x in x) "$(uvx pre-commit==4.7.0)";; esac',
        "case x in x) `uvx pre-commit==4.7.0`;; esac",
        'case x in (x) "$(uvx pre-commit==4.7.0)";; esac',
        # A quoted pattern's `)` is glued to a word, not a stray token.
        'case x in "x") "$(uvx pre-commit==4.7.0)";; esac',
        "case x in 'x') \"$(uvx pre-commit==4.7.0)\";; esac",
        'case "x" in "x") `uvx pre-commit==4.7.0`;; esac',
    ],
)
def test_case_arm_substitution_is_still_reported(script: str) -> None:
    # A `)` from a case pattern must not suppress the arm's own substitution.
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        'echo "\\$(foo)" ; uvx pre-commit==4.7.0',
        "echo '\\$(foo)' ; uvx pre-commit==4.7.0",
        'echo "\\$(foo)" $(uvx pre-commit==4.7.0)',
        'echo "\\$(foo)"; $(uvx pre-commit==4.7.0)',
        'echo "$(echo "x")" "\\$(foo)" ; uvx pre-commit==4.7.0',
    ],
)
def test_quoted_escaped_dollar_paren_does_not_silence_the_line(script: str) -> None:
    # Inside quotes `\$(` is literal text; the rest of the line still runs.
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        # A glued `)` is only a case pattern inside `case … esac`.
        'echo "x") "$(uvx pre-commit==4.7.0)"',
        'echo x) "$(uvx pre-commit==4.7.0)"',
        'echo "x") `uvx pre-commit==4.7.0`',
    ],
)
def test_glued_closing_paren_outside_a_case_is_a_syntax_error(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == []


@pytest.mark.parametrize(
    "script",
    [
        'case x in\n"x") "$(uvx pre-commit==4.7.0)" ;;\nesac',
        'case x in\nx) "$(uvx pre-commit==4.7.0)" ;;\nesac',
    ],
)
def test_case_context_carries_across_lines(script: str) -> None:
    # A case statement may span lines; the pattern line has no `case` on it.
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


def test_quoted_case_text_does_not_create_a_case_context() -> None:
    assert _guard._inline_ci_tool_uvx_pins('echo "case" x) "$(uvx pre-commit==4.7.0)"') == []


@pytest.mark.parametrize(
    "script",
    [
        # A nested case's `esac` closes only the inner statement.
        'case z in\nx) case y in\n y) ;;\n esac\n ;;\nz) "$(uvx pre-commit==4.7.0)" ;;\nesac',
        # `esac` as an arm word or assignment value is not the keyword.
        'case z in\nx) echo esac ;;\nz) "$(uvx pre-commit==4.7.0)" ;;\nesac',
        'case z in\nx) y=esac ;;\nz) "$(uvx pre-commit==4.7.0)" ;;\nesac',
    ],
)
def test_case_depth_survives_nested_and_arm_word_esac(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        # `case` after a conditional keyword is still a command.
        'if case x in\nx) echo "$(uvx pre-commit==4.7.0)" ;;\nesac\nthen :; fi',
        'while case x in\nx) echo "$(uvx pre-commit==4.7.0)" ;;\nesac\ndo :; done',
        # A reserved word used as an argument is not a command boundary.
        'case z in\nx) echo then esac ;;\nz) echo "$(uvx pre-commit==4.7.0)" ;;\nesac',
    ],
)
def test_case_keywords_are_position_sensitive(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]


@pytest.mark.parametrize(
    "script",
    [
        # A substitution is one opaque word: the `esac` after it is an argument.
        'case z in\nx) $(printf echo) esac ;;\nz) echo "$(uvx pre-commit==4.7.0)" ;;\nesac',
        # A pattern may be `(esac)`; that `esac` is pattern text, not the keyword.
        'case z in\n(esac) : ;;\nz) echo "$(uvx pre-commit==4.7.0)" ;;\nesac',
    ],
)
def test_case_patterns_are_not_commands(script: str) -> None:
    assert _guard._inline_ci_tool_uvx_pins(script) == ["pre-commit"]
