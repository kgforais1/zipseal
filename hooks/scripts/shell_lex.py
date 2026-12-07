#!/usr/bin/env python3
"""Join, comment-blank and tokenize shell text for the pin guard.

This is the lexing half of `shell_scanner.py`: continuations, comment
sanitising, the `shlex` wrapper that keeps source offsets, and punctuation
splitting. The word rules live in `shell_words.py`.
"""

from __future__ import annotations

import re
import shlex

from shell_words import (
    PUNCTUATION_CHARS,
    SHELL_OPERATORS_BY_LENGTH,
    _token_backslash_leading,
    _token_quoted,
)

COMMENT_WORD_END = " \t\r\n;()<>|&"


def _quote_state_at(text: str, index: int) -> tuple[bool, bool]:
    in_single = False
    in_double = False
    escaped = False
    for position in range(index):
        char = text[position]
        if escaped:
            escaped = False
            continue
        if char == "\\" and not in_single:
            escaped = True
            continue
        if char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
    return in_single, in_double


def _physical_line_continues(line: str) -> bool:
    """True when a trailing backslash continues onto the next physical line."""
    body = line.rstrip("\r\n")
    if _unquoted_comment_start(body, 0) is not None:
        return False
    if re.search(r"[ \t]$", body):
        return False
    if not body.endswith("\\"):
        return False
    backslashes = 0
    index = len(body) - 1
    while index >= 0 and body[index] == "\\":
        backslashes += 1
        index -= 1
    if backslashes % 2 == 0:
        return False
    in_single, in_double = _quote_state_at(body, len(body) - 1)
    if in_single:
        return False
    # Unquoted and double-quoted lines both join on an active trailing backslash.
    return True


def _join_shell_command(lines: list[str], index: int) -> tuple[str, int]:
    """Join one logical command that starts at `lines[index]`.

    Returns the joined text and the number of physical lines it consumed.
    """
    merged = lines[index]
    consumed = 1
    while index + consumed < len(lines) and _physical_line_continues(merged):
        next_line = lines[index + consumed]
        # Backslash-newline is removed before tokens are formed, so a `#` on
        # the continued line is a comment only if the joined text puts it at a
        # word boundary (`/tmp/cache\` + `#tmp` keeps the argument).
        consumed += 1
        merged = merged.rstrip("\r\n")
        if merged.endswith("\\"):
            merged = merged[:-1]
        merged += next_line
    return merged, consumed


def _join_shell_continuations(text: str) -> str:
    """Join every logical command in a script.

    The scanner joins one command at a time (see `_join_shell_command`) so that
    here-document bodies stay untouched. This helper joins a whole script.
    """
    # Shell removes a backslash before a newline, inserting nothing. A `\` that
    # sits on the same line as a shell comment does not continue (`echo x \ #`).
    parts = re.split(r"(\r\n|\n|\r)", text)
    lines: list[str] = []
    for index in range(0, len(parts), 2):
        if index < len(parts):
            lines.append(parts[index])
    built: list[str] = []
    index = 0
    while index < len(lines):
        merged, consumed = _join_shell_command(lines, index)
        built.append(merged)
        index += consumed
    return "\n".join(built)


def _in_parameter_expansion(text: str, position: int) -> bool:
    """True when `position` sits inside a `${ … }` parameter expansion.

    A `#` there is an operator or word text (`${X#pat}`, `${X:- #}`), never the
    start of a comment.
    """
    depth = 0
    in_single = False
    in_double = False
    escaped = False
    index = 0
    while index < position:
        char = text[index]
        if escaped:
            escaped = False
        elif char == "\\" and not in_single:
            escaped = True
        elif char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
        elif not in_single and char == "$" and text[index + 1 : index + 2] == "{":
            depth += 1
            index += 1
        elif depth and char == "}":
            depth -= 1
        index += 1
    return depth > 0


def _unquoted_comment_start(text: str, start: int) -> int | None:
    in_single = False
    in_double = False
    escaped = False
    previous_char = ""
    previous_escaped = False
    index = start
    while index < len(text):
        char = text[index]
        if escaped:
            escaped = False
            previous_char = char
            previous_escaped = True
            index += 1
            continue
        if char == "\\" and not in_single:
            escaped = True
            index += 1
            continue
        if char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
        elif (
            char == "#"
            and not in_single
            and not in_double
            and (index == start or (not previous_escaped and previous_char in COMMENT_WORD_END))
            and not _in_parameter_expansion(text, index)
        ):
            return index
        previous_char = char
        previous_escaped = False
        index += 1
    return None


def _sanitize_shell_comments(text: str) -> str:
    """Replace shell comment text with spaces, preserving offsets and newlines.

    Continuation lines are joined before this runs, so remaining newlines are
    real command boundaries. A comment is blanked through the end of its line,
    while quoting and word-internal `#` (`$#`, `url#frag`) stay untouched.
    """
    preserved: list[str] = []
    cursor = 0
    while True:
        comment = _unquoted_comment_start(text, cursor)
        if comment is None:
            preserved.append(text[cursor:])
            break
        preserved.append(text[cursor:comment])
        end = comment
        while end < len(text) and text[end] not in "\r\n":
            end += 1
        preserved.append(" " * (end - comment))
        cursor = end
    return "".join(preserved)


def _tokenize_shell_attempt(text: str) -> list[tuple[str, int, int]] | None:
    """Tokenize once, or return None when a quotation never closes."""
    lexer = shlex.shlex(text, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    # Real comments are blanked by `_sanitize_shell_comments` first, which
    # knows a `#` only starts a comment at a word start: shlex would also
    # drop the rest of the line after a word-internal `#` (`echo $#`).
    lexer.commenters = ""
    tokens: list[tuple[str, int, int]] = []
    try:
        while True:
            start = lexer.instream.tell()
            token = lexer.get_token()
            if token == lexer.eof:
                break
            end = lexer.instream.tell()
            if _is_punctuation_run(token, text, start):
                tokens.extend(_split_operator_run(token, start))
            else:
                tokens.append((token, start, end))
    except ValueError:
        return None
    return tokens


def _tokenize_shell(text: str) -> list[tuple[str, int, int]]:
    """Tokenize shell text, returning (value, start, end) for each word.

    Values have shell quoting removed, so `pre-commit="="4.7.0` is one
    `pre-commit==4.7.0` token. Bash reads an unterminated quotation as
    running to the end of the line, so a closing quote is appended and the
    text tokenized again rather than dropping the whole line.
    """
    tokens = _tokenize_shell_attempt(text)
    if tokens is not None:
        return tokens
    for closer in ('"', "'"):
        tokens = _tokenize_shell_attempt(text + closer)
        if tokens is not None:
            return tokens
    return []


def _is_punctuation_run(token: str, text: str, start: int) -> bool:
    """True when a token is an unquoted, unescaped run of punctuation.

    `shlex` returns a run such as `));` as one token, but Bash reads `)` and
    `;` separately: the `;` starts a new command.
    """
    if not token or _token_quoted(text, start) or _token_backslash_leading(text, start):
        return False
    return all(char in PUNCTUATION_CHARS for char in token)


def _split_operator_run(token: str, start: int) -> list[tuple[str, int, int]]:
    """Split a run of punctuation into the shell operators it holds."""
    parts: list[tuple[str, int, int]] = []
    offset = 0
    while offset < len(token):
        for operator in SHELL_OPERATORS_BY_LENGTH:
            if token.startswith(operator, offset):
                parts.append((operator, start + offset, start + offset + len(operator)))
                offset += len(operator)
                break
        else:
            parts.append((token[offset], start + offset, start + offset + 1))
            offset += 1
    return parts
