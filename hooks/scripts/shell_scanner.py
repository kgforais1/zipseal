#!/usr/bin/env python3
"""Scan a workflow `run:` block the way Bash reads it.

This is the driver half of the pin guard (`check_pins.py`): it walks the
logical commands, skips here-document bodies, and reports the argument segments
of every `uvx` / `uv tool run` invocation at a command position. The lexing,
here-document, `env -S` and command-prefix halves live in `shell_lex.py`,
`shell_heredoc.py`, `shell_env.py` and `shell_commands.py`; the word rules in
`shell_words.py`.
"""

from __future__ import annotations

import re

from shell_commands import _consume_command_prefix, _try_inline_uv_invocation
from shell_heredoc import _Heredoc, _heredocs_opened_on_line
from shell_lex import (
    _join_shell_command,
    _join_shell_continuations,  # noqa: F401  re-exported for check_pins
    _physical_line_continues,  # noqa: F401  re-exported for check_pins
    _sanitize_shell_comments,
    _tokenize_shell,
    _unquoted_comment_start,  # noqa: F401  re-exported for check_pins
)
from shell_words import _arithmetic_expansion, _expansion_end, _unquoted_command_separator

NESTED_COMMAND_DEPTH = 100


def _segments_in_tokens(
    tokens: list[tuple[str, int, int]],
    line: str,
    depth: int = 0,
) -> list[str]:
    """Return the argument segments of every invocation in `tokens`."""
    segments: list[str] = []
    expect_command = True
    index = 0
    while index < len(tokens):
        token, start, _end = tokens[index]
        if _unquoted_command_separator(token, line, start):
            expect_command = True
            index += 1
            continue
        prefix_next = _consume_command_prefix(tokens, line, index, expect_command=expect_command)
        if prefix_next is not None:
            index = prefix_next
            continue
        if index >= len(tokens):
            # An `env -S` split can empty the token list under the cursor.
            break
        invocation = _try_inline_uv_invocation(tokens, line, index, expect_command=expect_command)
        if invocation is not None:
            run_args, index, nested = invocation
            segments.extend(run_args)
            if depth < NESTED_COMMAND_DEPTH:
                for begin, end in nested:
                    if begin < end:
                        segments.extend(_segments_in_tokens(tokens[begin:end], line, depth + 1))
            expect_command = False
            continue
        if expect_command:
            expect_command = False
        index += 1
    return segments


def _uvx_segments_from_line(line: str, *, in_case: bool = False) -> list[str]:
    """Return argument tokens for inline `uvx` / `uv tool run` on one shell line."""
    # An escaped substitution is literal text; blank it so its tokens are not
    # read as shell syntax.
    masked = _mask_escaped_substitutions(line)
    if _has_unquoted_escaped_dollar_paren(line):
        # Bash rejects any line with `\$(` outside quotes: nothing runs.
        return []
    segments: list[str] = []
    if not _has_stray_closing_paren(line, in_case):
        segments.extend(_substitution_segments(line))
    segments.extend(_segments_in_tokens(_tokenize_shell(masked), masked))
    return segments


def _scan_outside_quotes(line: str):
    """Yield `(index, char)` for characters outside quotes and escapes.

    A substitution is opaque: its own quotes must not move the outer state.
    """
    in_single = False
    in_double = False
    index = 0
    while index < len(line):
        char = line[index]
        if char == "\\" and not in_single:
            index += 2
            continue
        if char in ("$", "`") and not in_single:
            end = _expansion_end(line, index)
            if end is not None:
                index = end
                continue
        if char == "'" and not in_double:
            in_single = not in_single
            # Yield the delimiter: a quoted word before `)` is not a stray.
            yield index, char
            index += 1
            continue
        if char == '"' and not in_single:
            in_double = not in_double
            yield index, char
            index += 1
            continue
        if not in_single and not in_double:
            yield index, char
        index += 1


def _has_unquoted_escaped_dollar_paren(line: str) -> bool:
    """True when the line holds a `\\$(` outside quotes.

    The `(` is then a shell operator where a subshell cannot start, so Bash
    rejects the whole line and nothing in it runs. Inside quotes the escape
    is literal text and the line is still valid.
    """
    in_single = False
    in_double = False
    index = 0
    while index < len(line) - 2:
        char = line[index]
        if char == "\\" and not in_single:
            if not in_double and line[index + 1] == "$" and line[index + 2] == "(":
                return True
            index += 2
            continue
        if char in ("$", "`") and not in_single:
            end = _expansion_end(line, index)
            if end is not None:
                # The substitution's own quotes are independent.
                index = end
                continue
        if char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
        index += 1
    return False


CASE_KEYWORD = re.compile(r"\bcase\b")

# Tokens after which a command may start.
# Shell operators after which a command may start.
CASE_OPERATORS = frozenset({";", ";;", ";&", ";;&", "&", "&&", "|", "||", "(", ")", "{", "}"})

# Reserved words that introduce a command, when they sit at a command position.
CASE_COMMAND_KEYWORDS = frozenset({"if", "then", "else", "elif", "while", "until", "do", "!"})


def _masked_outside_quotes(line: str) -> str:
    """Return the line with quoted and substituted text replaced by `_`.

    `_` is a word character, so a masked span stays one opaque word: its
    contents cannot be read as keywords, and it does not merge the words on
    either side of it.
    """
    masked = ["_"] * len(line)
    for index, char in _scan_outside_quotes(line):
        masked[index] = char
    return "".join(masked)


def _closes_a_case_pattern(masked: str, index: int, in_case: bool) -> bool:
    """True when the `)` at `index` terminates a `case` pattern.

    `masked` is the line with quoted and substituted text blanked. `in_case`
    carries the context from earlier lines, so a pattern on its own line is
    recognised.
    """
    if in_case:
        return True
    return CASE_KEYWORD.search(masked, 0, index) is not None


def _case_state_after(line: str, state: tuple[int, bool, bool]) -> tuple[int, bool, bool]:
    """Return `(depth, in_pattern, await_in)` after `line`.

    Patterns sit between `case … in` (or `;;`) and their `)`, and are not
    commands: a pattern word such as `esac` must not close the statement. A
    command substitution is an opaque word, so the word after it is an
    argument rather than the command.
    """
    depth, in_pattern, await_in = state
    expect_command = True
    for word, _start, _end in _tokenize_shell(_masked_outside_quotes(line)):
        if in_pattern:
            if word in ("(", ")"):
                # `(` is the optional pattern opener; `)` ends the pattern.
                in_pattern = word == "("
                if word == ")":
                    expect_command = True
            continue
        if await_in:
            if word == "in":
                await_in = False
                in_pattern = True
            continue
        if word in (";;", ";&", ";;&"):
            if depth:
                in_pattern = True
            expect_command = True
            continue
        if word in CASE_OPERATORS:
            expect_command = True
            continue
        if expect_command:
            if word in CASE_COMMAND_KEYWORDS:
                # `then case …`, `if case …`: still a command position.
                continue
            if word == "case":
                depth += 1
                await_in = True
            elif word == "esac":
                depth = max(0, depth - 1)
                if depth == 0:
                    in_pattern = False
                    await_in = False
        expect_command = False
    return depth, in_pattern, await_in


def _has_stray_closing_paren(line: str, in_case: bool) -> bool:
    """True when a `)` closes no group and is not a case-pattern terminator.

    A `)` glued to a word is a case pattern only inside a `case … esac`; any
    other unmatched `)` makes the line a Bash syntax error, where nothing runs.
    """
    masked = _masked_outside_quotes(line)
    depth = 0
    previous = " "
    for index, char in _scan_outside_quotes(line):
        if char == "(":
            depth += 1
        elif char == ")":
            if depth == 0:
                if previous.isspace() or previous in ";|&({":
                    return True
                if not _closes_a_case_pattern(masked, index, in_case):
                    return True
            else:
                depth -= 1
        previous = char
    return False


def _mask_escaped_substitutions(line: str) -> str:
    """Blank `\\$( … )` and `\\` … ` so neither tokenizes as a command.

    An escaped dollar or backtick never expands, but the tokens inside it
    would otherwise look like shell syntax. Bash rejects a line whose escaped
    span crosses a command separator, so nothing is lost by masking it.
    """
    chars = list(line)
    index = 0
    while index < len(line) - 1:
        if line[index] == "\\" and line[index + 1] in ("$", "`"):
            end = _expansion_end(line, index + 1)
            if end is not None:
                for position in range(index, end):
                    if chars[position] not in "\r\n":
                        chars[position] = " "
                index = end
                continue
        index += 1
    return "".join(chars)


def _substitution_segments(
    line: str,
    depth: int = 0,
    *,
    single_quotes: bool = True,
) -> list[str]:
    """Return invocations inside substitutions in code.

    A `$( … )` or backtick substitution runs whether or not it is quoted, but
    not inside single quotes and not when escaped.
    """
    segments: list[str] = []
    index = 0
    in_single = False
    in_double = False
    while index < len(line):
        char = line[index]
        if char == "\\" and not in_single:
            index += 2
            continue
        if char == "'" and not in_double:
            if single_quotes:
                in_single = not in_single
            index += 1
            continue
        if char == '"' and not in_single:
            in_double = not in_double
            index += 1
            continue
        if in_single:
            index += 1
            continue
        if char in ("$", "`"):
            end = _expansion_end(line, index)
            if end is not None:
                if char in ("$",) and _arithmetic_expansion(line, index, end):
                    if depth < NESTED_COMMAND_DEPTH:
                        # Arithmetic text is not a command, but a `$( … )`
                        # nested inside it is.
                        inner = line[index + 3 : end - 2]
                        # Arithmetic text treats quotes as ordinary
                        # characters, so `$(( '$(uvx …)' ))` still runs.
                        segments.extend(
                            _substitution_segments(inner, depth + 1, single_quotes=False)
                        )
                    index = end
                    continue
                inner = line[index + 2 : end - 1] if char in ("$",) else line[index + 1 : end - 1]
                command = _sanitize_shell_comments(inner)
                segments.extend(_segments_in_tokens(_tokenize_shell(command), command, depth + 1))
                if depth < NESTED_COMMAND_DEPTH:
                    # A quoted or backtick substitution nested in this one is
                    # still a command region.
                    segments.extend(_substitution_segments(command, depth + 1))
                index = end
                continue
        index += 1
    return segments


def _body_substitutions(line: str, depth: int = 0) -> list[str]:
    """Return invocations inside substitutions that run in a heredoc body.

    An unquoted here-document body still expands `$( … )` and backticks, and
    those commands run; the rest of the body is literal text.
    """
    segments: list[str] = []
    index = 0
    while index < len(line):
        char = line[index]
        if char == "\\":
            index += 2
            continue
        if char in ("$", "`"):
            end = _expansion_end(line, index)
            if end is not None:
                if char in ("$",) and _arithmetic_expansion(line, index, end):
                    if depth < NESTED_COMMAND_DEPTH:
                        # Arithmetic text is not a command, but a `$( … )`
                        # nested inside it is.
                        inner = line[index + 3 : end - 2]
                        # Arithmetic text treats quotes as ordinary
                        # characters, so `$(( '$(uvx …)' ))` still runs.
                        segments.extend(
                            _substitution_segments(inner, depth + 1, single_quotes=False)
                        )
                    index = end
                    continue
                inner = line[index + 2 : end - 1] if char in ("$",) else line[index + 1 : end - 1]
                # `#` still starts a comment inside the substitution, so blank
                # comment text before tokenizing (offsets are preserved).
                command = _sanitize_shell_comments(inner)
                segments.extend(_segments_in_tokens(_tokenize_shell(command), command, depth + 1))
                if depth < NESTED_COMMAND_DEPTH:
                    # Inside the substitution normal shell quoting applies.
                    segments.extend(_substitution_segments(command, depth + 1))
                index = end
                continue
        index += 1
    return segments


def _uvx_invocation_segments(text: str) -> list[str]:
    """Return argument tokens for real command-position `uvx` invocations.

    Tokenizing keeps quoted text (`echo "uvx pre-commit==…"`) and `uvx` as an
    ordinary argument from producing findings, while assignments (`FOO=bar
    uvx …`) and keywords (`if uvx …; then uvx …`) still mark command positions.
    Here-document bodies are skipped so literal text cannot false-positive.
    """
    segments: list[str] = []
    # Open heredocs, in the order Bash reads their bodies.
    pending: list[_Heredoc] = []
    lines = text.splitlines()
    case_state: tuple[int, bool, bool] = (0, False, False)
    index = 0
    while index < len(lines):
        line = lines[index]
        if pending:
            heredoc = pending[0]
            body = heredoc.logical_line(line)
            if body == heredoc.delimiter:
                pending.pop(0)
            else:
                if not heredoc.quoted:
                    segments.extend(_body_substitutions(body))
                pending[0] = heredoc.next_line(body)
            index += 1
            continue
        # A command spans its continuation lines. Its heredoc body, if any,
        # starts after the last of them.
        merged, consumed = _join_shell_command(lines, index)
        command = _sanitize_shell_comments(merged)
        depth, in_pattern, _await_in = case_state
        segments.extend(_uvx_segments_from_line(command, in_case=depth > 0 or in_pattern))
        # A case statement can span physical lines.
        case_state = _case_state_after(command, case_state)
        for delimiter, strip_tabs, quoted in _heredocs_opened_on_line(command):
            pending.append(_Heredoc(delimiter, strip_tabs, quoted))
        index += consumed
    return segments
