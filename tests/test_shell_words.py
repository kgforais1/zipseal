"""Vanishing expansions: the pin guard must run where Bash runs.

The word rules in `hooks/scripts/shell_words.py` decide which words vanish
at run time (a variable or substitution that expands to nothing), so the
next word may be the pinned command. These tests check the guard against
that contract through `_inline_ci_tool_uvx_pins`.
"""

import importlib.util
from pathlib import Path


def _load_guard():
    path = Path(__file__).resolve().parent.parent / "hooks" / "scripts" / "check_pins.py"
    spec = importlib.util.spec_from_file_location("check_pins", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_guard = _load_guard()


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


def test_expanded_variable_and_backticks_keep_the_command_position() -> None:
    # `env -S` receives the variable already expanded by the shell, and an
    # empty command substitution vanishes: the next word still runs.
    assert _guard._inline_ci_tool_uvx_pins('env -S "$X uvx zizmor==1.2.3"') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S "$X" uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("`true` uvx zizmor==1.2.3") == ["zizmor"]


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


def test_substitutions_glued_into_the_invocation_are_skipped() -> None:
    # A substitution that expands to nothing removes its word, wherever it
    # sits: as the word itself, inside an argument, or glued into one.
    assert _guard._inline_ci_tool_uvx_pins("uvx $(true) zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("uvx `true` zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("uvx a$(true) zizmor==1.2.3") == ["zizmor"]


def test_quoted_spellings_with_vanishing_parts_are_the_pinned_command() -> None:
    # Empty quote pairs, locale-quoted empties and mid-word substitutions all
    # vanish, leaving the pinned spelling as the command.
    assert _guard._inline_ci_tool_uvx_pins("uvx`true` zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("echo ok;$''u\"v\"x zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env u'v'x`true` zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S u"v"x"`true`" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('time $"uvx" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('if \'\'"$*"u"v"x zizmor==1.2.3; then true; fi') == [
        "zizmor"
    ]


def test_locale_ansi_c_and_quoted_expansion_spellings_are_the_command() -> None:
    # A locale-quoted or ANSI-C-quoted section, double quotes and empty
    # pairs all resolve away, leaving the pinned command.
    assert _guard._inline_ci_tool_uvx_pins("$'uvx' zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("\"uvx\"$'' zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("${X}$'uvx' zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('$Y$"uvx" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('$"uvx"$X zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('if $"u"v"x" zizmor==1.2.3; then true; fi') == ["zizmor"]
    # A word of quoted expansions vanishes as a whole, with or without more
    # expansions around it.
    assert _guard._inline_ci_tool_uvx_pins('"$@"$1 uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('"$@"$X uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('$X$Y"$@" uvx zizmor==1.2.3') == ["zizmor"]
    # A quoted expansion nested in a quoted operand still spells it.
    assert _guard._inline_ci_tool_uvx_pins('env -S ""$X"u"v"x$Yu zizmor==1.2.3') == ["zizmor"]


def test_empty_quote_pair_prefix_does_not_make_the_operand_literal() -> None:
    # An empty single-quoted pair quotes nothing, so the words after it are
    # still expanded by the shell and a vanishing one leaves the pinned
    # command. A whole single-quoted operand was never expanded and stays
    # literal.
    assert _guard._inline_ci_tool_uvx_pins("env -S ''$X uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S ''$X'uvx zizmor==1.2.3'") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S '$X uvx zizmor==1.2.3'") == []
    assert _guard._inline_ci_tool_uvx_pins("env -S '$X' -u HOME uvx zizmor==1.2.3") == []


def test_vanished_glued_operand_makes_the_next_word_the_operand() -> None:
    # When the glued `-S` operand vanishes, Bash leaves a bare `-S` and the
    # next word is the operand, which env splits into the pinned command.
    assert _guard._inline_ci_tool_uvx_pins("env -S\"$X\" 'uvx zizmor==1.2.3'") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S"$X" "uvx zizmor==1.2.3"') == ["zizmor"]
    # A standalone quoted command with a space inside is one word, and Bash
    # cannot run it, so the guard stays silent.
    assert _guard._inline_ci_tool_uvx_pins("'uvx zizmor==1.2.3'") == []


def test_option_at_end_of_line_does_not_crash() -> None:
    # A trailing option with no operand indexes nothing past the line.
    assert _guard._inline_ci_tool_uvx_pins("env --split-string=") == []
    assert _guard._inline_ci_tool_uvx_pins("env -S") == []


def test_vanished_glued_operand_still_lets_the_command_run() -> None:
    # Bash runs the pinned command whether a separator, redirection or the
    # bare `-S` follows, and env errors out on its missing operand.
    assert _guard._inline_ci_tool_uvx_pins('env -S"$X" ; uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S"$X" | uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S"$X" >/dev/null uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S$X ; uvx zizmor==1.2.3") == ["zizmor"]


def test_glued_operand_that_is_not_one_vanishing_word_takes_no_fallback() -> None:
    # A glued operand with literal text or more than one word is the operand
    # itself: the words after it do not vanish or split.
    assert _guard._inline_ci_tool_uvx_pins("env -S\"$X\"foo 'uvx zizmor==1.2.3'") == []
    assert _guard._inline_ci_tool_uvx_pins("env -S'$X'x zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins('env -S"$X""$Y"x zizmor==1.2.3') == []
    assert _guard._inline_ci_tool_uvx_pins("env -S\\$X zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("env -S'$X' uvx zizmor==1.2.3") == []


def test_vanished_glued_operand_families_report_the_next_word() -> None:
    # The glued operand can hold several quoted or empty expansions in a row;
    # every one vanishes, so Bash leaves a bare `-S` and the next word is the
    # operand.
    assert _guard._inline_ci_tool_uvx_pins("env -S$X''$1 'uvx zizmor==1.2.3'") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S"$X""$Y" \'uvx zizmor==1.2.3\'') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S"$X"\'\'$X "uvx zizmor==1.2.3"') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S$X$Y 'uvx zizmor==1.2.3'") == ["zizmor"]
    # Quotes or escapes between the `-S` letters do not hide the option.
    assert _guard._inline_ci_tool_uvx_pins("env \"-S\"$X 'uvx zizmor==1.2.3'") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env \"-S$X\" 'uvx zizmor==1.2.3'") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -\\S\"$X\" 'uvx zizmor==1.2.3'") == ["zizmor"]


def test_double_dash_after_a_vanished_glued_operand_ends_env_options() -> None:
    # A vanished glued operand leaves a bare `-S`, so env takes `--` as its
    # operand and splits it. That `--` ends env's options and the pinned
    # command runs, whether `-S` was glued or standalone.
    assert _guard._inline_ci_tool_uvx_pins("env -S'' -- uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S"$X" -- uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S$(true) -- uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S$( true ) -- uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S$(true ) -- uvx zizmor==1.2.3") == ["zizmor"]
    # The word before `--` can vanish even when it is not the `-S` operand.
    assert _guard._inline_ci_tool_uvx_pins('env -S "$X" -- uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S $X -- uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S $(true) -- uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S"$X -- uvx zizmor==1.2.3"') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S -- uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S'-- uvx zizmor==1.2.3'") == ["zizmor"]
    # After end-of-options, another option-looking word is the command Bash
    # tries to run; env must not consume it and expose a later pinned word.
    assert _guard._inline_ci_tool_uvx_pins("env -S'' -- -- uvx zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("env -S'' -- -u HOME uvx zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("env -S'-- -u HOME uvx zizmor==1.2.3'") == []
    # Env assignments still precede the utility after `--`; shell-only words
    # are then the utility itself, not wrappers or keywords that expose uvx.
    assert _guard._inline_ci_tool_uvx_pins("env -S'' -- FOO=1 uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S'' -- FOO=1 BAR=2 uvx zizmor==1.2.3") == [
        "zizmor"
    ]
    assert _guard._inline_ci_tool_uvx_pins("env -S'' -- exec uvx zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("env -S'' -- builtin uvx zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("env -S'' -- if uvx zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("env -S'' -- while uvx zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins("env -S'' -- exec -a x uvx zizmor==1.2.3") == []
    # These names can be real executables, so their own uvx arguments run.
    assert _guard._inline_ci_tool_uvx_pins("env -S'' -- command uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S'' -- time uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S'' -- env uvx zizmor==1.2.3") == ["zizmor"]


def test_split_double_dash_does_not_mark_shell_syntax_as_the_utility() -> None:
    # After `--`, shell separators, redirections and expansions still have
    # their shell meaning; only a plain word is env's utility.
    for separator in (";", "&&", "|"):
        assert _guard._inline_ci_tool_uvx_pins(f'env -S "--" {separator} uvx zizmor==1.2.3') == [
            "zizmor"
        ]
    for redirection in ("> /dev/null", "2>&1", "< /dev/null"):
        assert _guard._inline_ci_tool_uvx_pins(f'env -S "--" {redirection} uvx zizmor==1.2.3') == [
            "zizmor"
        ]
    assert _guard._inline_ci_tool_uvx_pins('env -S "--" $X uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S "--" "$X"uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S "--" ${X:-} uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S "--" FOO=1 ; uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S$(true) -- ; uvx zizmor==1.2.3") == ["zizmor"]
    # Shell-only utilities still cannot expose a later pin.
    assert _guard._inline_ci_tool_uvx_pins('env -S "--" exec -- uvx zizmor==1.2.3') == []
    assert _guard._inline_ci_tool_uvx_pins('env -S "--" builtin -- uvx zizmor==1.2.3') == []


def test_real_utilities_inside_a_split_operand_keep_the_command_position() -> None:
    # These utilities are real executables, not shell syntax in env's argv.
    for utility in ("time", "env", "command"):
        assert _guard._inline_ci_tool_uvx_pins(f'env -S "{utility} uvx zizmor==1.2.3"') == [
            "zizmor"
        ]
    assert _guard._inline_ci_tool_uvx_pins('env -S "-- time uvx zizmor==1.2.3"') == ["zizmor"]
    # Shell-only builtins and keywords are just missing executables to env.
    assert _guard._inline_ci_tool_uvx_pins('env -S "exec uvx zizmor==1.2.3"') == []
    assert _guard._inline_ci_tool_uvx_pins('env -S "builtin uvx zizmor==1.2.3"') == []
    assert _guard._inline_ci_tool_uvx_pins('env -S "if uvx zizmor==1.2.3"') == []


def test_redirection_between_a_vanished_operand_and_the_next_operand() -> None:
    # Redirections are shell syntax, not argv: env reads the next remaining
    # word as the `-S` operand, and the pinned utility follows it.
    for redirection in (">/dev/null", "2>&1", "< /dev/null"):
        script = f"env -S$(true) {redirection} -- uvx zizmor==1.2.3"
        assert _guard._inline_ci_tool_uvx_pins(script) == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("env -S$(true) > /dev/null uvx zizmor==1.2.3") == [
        "zizmor"
    ]


def test_escaped_dollar_and_dangling_backslash_do_not_vanish() -> None:
    # A backslash before `$` escapes the dollar, and a word cannot end with a
    # single backslash (it would escape the next character), so neither word
    # is the pinned command and nothing runs.
    assert _guard._inline_ci_tool_uvx_pins("uvx\\$X zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins('"uvx"\\ uv\\x zizmor==1.2.3') == []
    assert _guard._inline_ci_tool_uvx_pins("$Yuv\\x zizmor==1.2.3") == []


def test_special_params_and_substitutions_glue_the_pinned_word() -> None:
    # `$!`, a command substitution and repeated expansions can all be empty,
    # so the glued word may run the pinned command.
    assert _guard._inline_ci_tool_uvx_pins("uvx$! zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("$!uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("uvx$(true) zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("$1uvx$Y zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("${X:-}uvx$Y zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("u${X}v${Y}x zizmor==1.2.3") == ["zizmor"]
    # A quoted default keeps a word only in a standalone word; glued, the
    # default's empty string vanishes and the pinned word runs.
    assert _guard._inline_ci_tool_uvx_pins('uvx${X:-""} zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('${X:-""}uvx zizmor==1.2.3') == ["zizmor"]
    # Quotes between repeated expansions still glue the pinned word.
    assert _guard._inline_ci_tool_uvx_pins('"$X"$Y"uvx" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('$X"$Y"uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('"$@"$X"uvx" zizmor==1.2.3') == ["zizmor"]
    # The `env -S` gate keeps the position open for repeated expansions.
    assert _guard._inline_ci_tool_uvx_pins('env -S "$X$Y uvx zizmor==1.2.3"') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S"$X$Y uvx zizmor==1.2.3"') == ["zizmor"]


def test_repeated_expansions_and_interleaved_quotes_glue_the_pinned_word() -> None:
    # Every expansion can be empty, so the whole word vanishes and `uvx` may
    # be the command; quotes and escapes may sit inside the word.
    assert _guard._inline_ci_tool_uvx_pins("$X$Y uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('$X$Y"uvx" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('"uvx"$X zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("u'v'x$X zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("$X\\uvx zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("uvx$X$Y zizmor==1.2.3") == ["zizmor"]


def test_env_split_synthetic_glued_word_is_the_pinned_command() -> None:
    # The quotes in the operand terminate the variable name in Bash, so a
    # word that arrives as one name is the pinned command when empty.
    assert _guard._inline_ci_tool_uvx_pins('env -S "$X""uvx" zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S ""$X""uvx zizmor==1.2.3') == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('env -S ""uvx${X:-} zizmor==1.2.3"') == ["zizmor"]
    # An explicit quoted empty field is argv[0] for env, so nothing runs.
    assert _guard._inline_ci_tool_uvx_pins("env -S '\"\" uvx zizmor==1.2.3'") == []
    # Leading whitespace, with no quoted empty word, still leaves uvx first.
    assert _guard._inline_ci_tool_uvx_pins("env -S ' uvx zizmor==1.2.3'") == ["zizmor"]


def test_vanishing_substitution_words_do_not_end_the_invocation() -> None:
    # An unquoted substitution that expands to nothing removes its word, so
    # the words after it are still the pinned command's arguments.
    assert _guard._inline_ci_tool_uvx_pins("uvx $(true) zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins("uvx $(echo) zizmor==1.2.3") == ["zizmor"]
    assert _guard._inline_ci_tool_uvx_pins('"uvx" $(true) zizmor==1.2.3') == ["zizmor"]
    # A quoted spelling with no expansion is not a glued pinned word: Bash
    # runs the literal quoted word, which is not the pinned command.
    assert _guard._inline_ci_tool_uvx_pins("echo ok;'\"uvx' zizmor==1.2.3") == []
    assert _guard._inline_ci_tool_uvx_pins('echo ok;""uvx" zizmor==1.2.3') == []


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
