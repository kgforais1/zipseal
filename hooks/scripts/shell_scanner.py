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


def _uvx_segments_from_line(line: str) -> list[str]:
    """Return argument tokens for inline `uvx` / `uv tool run` on one shell line."""
    segments = _substitution_segments(line)
    # An escaped substitution is literal text; blank it so its tokens are not
    # read as shell syntax.
    masked = _mask_escaped_substitutions(line)
    segments.extend(_segments_in_tokens(_tokenize_shell(masked), masked))
    return segments


def _has_command_separator(line: str, start: int, end: int) -> bool:
    """True when a command separator sits between `start` and `end`."""
    index = start
    while index < end:
        char = line[index]
        if char == "\\":
            index += 2
            continue
        if char in "'\"":
            close = line.find(char, index + 1)
            index = end if close < 0 else close + 1
            continue
        if char in ";|&\n\r":
            return True
        index += 1
    return False


def _mask_escaped_substitutions(line: str) -> str:
    """Blank `\\$( … )` and `\\` … ` so neither tokenizes as a command.

    An escaped dollar or backtick never expands, but the tokens inside it
    would otherwise look like shell syntax. A span that crosses a command
    separator is left alone: it is not one word, and a command inside it must
    stay visible.
    """
    chars = list(line)
    index = 0
    while index < len(line) - 1:
        if line[index] == "\\" and line[index + 1] in ("$", "`"):
            end = _expansion_end(line, index + 1)
            if end is not None and not _has_command_separator(line, index, end):
                for position in range(index, end):
                    if chars[position] not in "\r\n":
                        chars[position] = " "
                index = end
                continue
        index += 1
    return "".join(chars)


def _substitution_segments(line: str, depth: int = 0) -> list[str]:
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
                        segments.extend(_substitution_segments(inner, depth + 1))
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
                        segments.extend(_substitution_segments(inner, depth + 1))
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
        segments.extend(_uvx_segments_from_line(command))
        for delimiter, strip_tabs, quoted in _heredocs_opened_on_line(command):
            pending.append(_Heredoc(delimiter, strip_tabs, quoted))
        index += consumed
    return segments
