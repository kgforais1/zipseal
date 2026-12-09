#!/usr/bin/env python3
"""Find here-documents and skip non-code groups for the pin guard.

The here-document half of `shell_scanner.py`: arithmetic and conditional groups
hold operators that are not redirections, and a heredoc body is literal text.
"""

from __future__ import annotations

from typing import NamedTuple

from shell_words import _skip_quoted_text


def _skip_double_paren(line: str, start: int) -> int | None:
    """Return the offset after a balanced `((…))` group, or `None`.

    `None` means the group never closes on this line. An arithmetic expansion
    `$((…))` and an arithmetic command `((…))` hold a shift operator, not a
    here-document redirection.
    """
    index = start + 2
    depth = 1
    while index < len(line):
        char = line[index]
        if char == "\\":
            index += 2
            continue
        if char in "'\"":
            index = _skip_quoted_text(line, index + 1, char)
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                if line[index + 1 : index + 2] != ")":
                    return None
                return index + 2
        index += 1
    return None


def _skip_test_bracket(line: str, start: int) -> int | None:
    """Return the offset after a balanced `[[…]]` group, or `None`.

    `None` means the group never closes on this line. The `[[` conditional
    holds comparison operators, not here-document redirections.
    """
    index = start + 2
    while index < len(line):
        char = line[index]
        if char == "\\":
            index += 2
            continue
        if char in "'\"":
            index = _skip_quoted_text(line, index + 1, char)
            continue
        if line[index : index + 2] == "]]":
            return index + 2
        index += 1
    return None


def _read_heredoc_delimiter(line: str, start: int) -> tuple[str, bool, int]:
    """Read a heredoc delimiter word.

    Returns the delimiter, whether it was quoted, and the offset after the
    word. Bash never expands the delimiter word, but it removes quotes, and a
    quoted delimiter makes the body literal.
    """
    index = start
    length = len(line)
    while index < length and line[index] in " \t":
        index += 1
    parts: list[str] = []
    quoted = False
    while index < length:
        char = line[index]
        if char in " \t;|&<>()\n":
            break
        if char == "\\":
            quoted = True
            index += 1
            if index < length:
                parts.append(line[index])
                index += 1
            continue
        if char in "'\"":
            quoted = True
            if char == "'":
                closing = line.find(char, index + 1)
                if closing == -1:
                    parts.append(line[index + 1 :])
                    index = length
                    break
                parts.append(line[index + 1 : closing])
                index = closing + 1
                continue
            # Inside double quotes a backslash escapes the next character.
            index += 1
            while index < length:
                if line[index] == "\\" and index + 1 < length:
                    escaped = line[index + 1]
                    parts.append(escaped if escaped in '$`"\\' else f"\\{escaped}")
                    index += 2
                    continue
                if line[index] == '"':
                    index += 1
                    break
                parts.append(line[index])
                index += 1
            continue
        parts.append(char)
        index += 1
    return "".join(parts), quoted, index


def _double_paren_has_top_level_semicolon(line: str, start: int) -> bool:
    """True when a `;` sits at the `((` group's own level.

    A `;` inside a nested `( … )` or `$( … )` belongs to that group, so it does
    not prove the outer text is subshells.
    """
    index = start
    depth = 0
    while index < len(line):
        char = line[index]
        if char == "\\":
            index += 2
            continue
        if char in "'\"":
            index = _skip_quoted_text(line, index + 1, char)
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return False
        elif char == ";" and depth == 1:
            return True
        index += 1
    return False


def _skip_group(line: str, index: int) -> tuple[int, bool]:
    """Advance past escapes, quotes and groups that cannot hold a heredoc.

    Returns the next offset and whether the line must be abandoned. An
    arithmetic group that never closes may continue on the next line, so its
    `<<` cannot be read as a redirection; abandoning the line fails closed.
    """
    char = line[index]
    if char == "\\":
        return index + 2, False
    if char in "'\"":
        return _skip_quoted_text(line, index + 1, char), False
    if line.startswith(("$((", "(("), index):
        # An arithmetic expansion or command holds a shift operator, not a
        # heredoc; `$((` starts the group one character later than `((`.
        offset = index + 1 if char == "$" else index
        closing = _skip_double_paren(line, offset)
        if closing is not None:
            return closing, False
        # An unclosed `((` that holds a `;` at its own level is nested
        # subshells, not arithmetic (`;` cannot appear in arithmetic), so a
        # later `<<` still opens a here-document. An unclosed `$((` is a
        # syntax error, and an unclosed arithmetic command may continue on
        # the next line: both abandon the line, which fails closed.
        if char == "(" and _double_paren_has_top_level_semicolon(line, index):
            return index + 1, False
        return index, True
    if char == "[" and line.startswith("[[", index):
        # The conditional builtin holds comparison operators. An unclosed
        # `[[` is literal text, so keep scanning for a here-document.
        closing = _skip_test_bracket(line, index)
        return (index + 2, False) if closing is None else (closing, False)
    return index + 1, False


def _heredoc_at(line: str, index: int) -> tuple[str, bool, bool, int] | None:
    """Read a here-document operator at `index`, or `None` for a here-string.

    `<<<` is a here-string, not a heredoc, and has no closing delimiter.
    """
    if line.startswith("<<<", index):
        return None
    operator_end = index + 2
    strip_tabs = False
    if operator_end < len(line) and line[operator_end] == "-":
        strip_tabs = True
        operator_end += 1
    delimiter, quoted, after = _read_heredoc_delimiter(line, operator_end)
    return delimiter, strip_tabs, quoted, after


def _heredocs_opened_on_line(line: str) -> list[tuple[str, bool, bool]]:
    """Return (delimiter, strip_tabs, quoted) for each heredoc opened on a line.

    The operator is read from the source text: `shlex` always splits `<<-` into
    `<<` and `-EOF`, so it cannot tell `<<-EOF` from `<< -EOF`. `<<<` is a
    here-string, not a heredoc, and has no closing delimiter. A shift operator
    inside an arithmetic expansion or command is not a redirection either.
    """
    opened: list[tuple[str, bool, bool]] = []
    index = 0
    while index < len(line):
        if line.startswith("<<", index):
            heredoc = _heredoc_at(line, index)
            if heredoc is None:
                index += 3  # A here-string, not a heredoc.
                continue
            delimiter, strip_tabs, quoted, index = heredoc
            if delimiter:
                opened.append((delimiter, strip_tabs, quoted))
            continue
        index, abandon = _skip_group(line, index)
        if abandon:
            break
    return opened


def _ends_with_active_backslash(text: str) -> bool:
    """True when `text` ends with a backslash that joins the next line.

    Only an odd number of trailing backslashes leaves one active.
    """
    if not text.endswith("\\"):
        return False
    backslashes = 0
    index = len(text) - 1
    while index >= 0 and text[index] == "\\":
        backslashes += 1
        index -= 1
    return backslashes % 2 == 1


class _Heredoc(NamedTuple):
    """An open here-document and the logical body line read so far."""

    delimiter: str
    strip_tabs: bool
    quoted: bool
    accumulated: str = ""
    continuing: bool = False

    def logical_line(self, line: str) -> str:
        """The logical body line that `line` completes.

        A quoted body is literal, so every physical line stands alone. An
        unquoted body joins a continued line, and the joined line is what the
        delimiter is matched against.
        """
        text = line.rstrip("\r\n")
        if self.quoted or not self.continuing:
            # The first physical line of a logical line: `<<-` strips the
            # leading tabs of that line only.
            if self.strip_tabs:
                text = text.lstrip("\t")
            return text
        # A continuation line: Bash appends it verbatim, so its tabs stay.
        return f"{self.accumulated[:-1]}{text}"

    def next_line(self, text: str) -> _Heredoc:
        """Record `text` as the logical body line read so far."""
        continuing = not self.quoted and _ends_with_active_backslash(text)
        return self._replace(accumulated=text, continuing=continuing)
