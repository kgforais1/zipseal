#!/usr/bin/env python3
"""Block version pins that can float at run time.

Usage (pre-commit passes matching staged files):
  uv run python hooks/scripts/check_pins.py FILE...

Four rules (see dev-docs/plans/2026-10-15-sha-pin-ci-tooling.md, Task 3):

1. Hook revs: in `.pre-commit-config.yaml`, every `repo:` except `local` and
   `meta` must pin a full 40-character lowercase hex SHA, and each pinned
   `rev` must carry its release tag as a trailing comment. Comment positions
   come from `yaml.compose` marks, since parsing discards comments; alias use
   is detected at the key position and exempted because pre-commit resolves
   it identically.
2. uv versions: in every workflow, each `astral-sh/setup-uv` step must pin
   the uv version. Either set `with.version` to a full literal release
   version, or set `with.version-file: .github/uv.toml` and leave `version`
   unset. The referenced file must carry an exact `required-version`
   (`==x.y.z`), which this hook validates directly. The action name is matched
   case-insensitively, since GitHub resolves owner/repo that way.
3. Action refs: in every workflow, each `uses:` naming a remote action must
   pin a full 40-character lowercase hex SHA. Local (`./…`) and `docker://…`
   refs are skipped.
4. CI tool pins: in every workflow, a `run:` step must not pin `pip-audit`,
   `pre-commit` or `zizmor` through an inline `uvx … ==` or `uv tool run … ==`
   version. Those tools belong in the `ci` dependency group and run through
   `uv run --group ci`. `uvx --from "$wheel" …` smoke checks are local
   artifacts, not registry pins, and are allowed.

Exit 1 on any finding.
"""

from __future__ import annotations

import re
import shlex
import sys
import tomllib
from pathlib import Path
from typing import NamedTuple

import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode

FULL_SHA = re.compile(r"\A[0-9a-f]{40}\Z")
EXACT_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
EXACT_REQUIRED_VERSION = re.compile(r"==[0-9]+\.[0-9]+\.[0-9]+")
COMMENT = re.compile(r"#[ \t]*\S")
USES_SHA = re.compile(r"\A[^@\s]+@[0-9a-f]{40}\Z")
CI_LOCKED_TOOLS = frozenset({"pip-audit", "pre-commit", "zizmor"})
# A shell comment begins at an unquoted `#` that starts a word: at the start
# of a command or after whitespace or a command separator. `$#` and a URL
# fragment inside a word are not comments.
COMMENT_WORD_END = " \t\r\n;{}()<>|&"
PKG_VERSION_PIN = re.compile(
    r"\b(?P<tool>[A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]+\])?==(?P<version>[^\s'\"]+)",
    re.IGNORECASE,
)
SHELL_COMMAND_SEPARATORS = frozenset(
    {";", ";;", ";&", ";;&", "&", "|", "||", "|&", "&&", "(", ")", "{", "}"}
)
SHELL_REDIRECTIONS = frozenset({"<", ">", "<<", ">>", "<<<", "&>", "&>>", "<&", ">&", "<>", ">|"})
SHELL_OPERATORS = SHELL_COMMAND_SEPARATORS | SHELL_REDIRECTIONS
# The punctuation `shlex` groups into one token, and the operators Bash reads
# inside such a run, longest first so `));` splits into `)`, `)`, `;`.
PUNCTUATION_CHARS = "();<>|&"
SHELL_OPERATORS_BY_LENGTH = tuple(sorted(SHELL_OPERATORS, key=len, reverse=True))
SHELL_KEYWORDS = frozenset(
    {
        "if",
        "then",
        "else",
        "elif",
        "while",
        "until",
        "for",
        "select",
        "case",
        "esac",
        "do",
        "done",
        "function",
        "coproc",
        "in",
        "!",
        "time",
        "fi",
    }
)
SHELL_COMMAND_WRAPPERS = frozenset({"command", "env", "exec", "builtin"})
# `env` flags and how many operands each takes. `-S` is not listed: it splits
# its operand into command words instead of consuming it.
ENV_WRAPPER_FLAGS_WITH_OPERAND = frozenset({"-u", "-C", "-P"})
ENV_WRAPPER_FLAGS_NO_OPERAND = frozenset({"-i", "-0", "-v", "--ignore-environment", "--null"})
COMMAND_WRAPPER_FLAGS_WITH_OPERAND: frozenset[str] = frozenset()
ASSIGNMENT = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]*=")
# A Bash IO number such as the `2` of `2>&1`. Bash reads only ASCII digits.
IO_NUMBER = re.compile(r"\A[0-9]+\Z")
# Source offset of a word that came from an expanded `env -S` operand. Such a
# word is an argument vector entry, not shell syntax.
EXPANDED_WORD = -1

SKIP_REPOS = {"local", "meta"}
# GitHub resolves owner/repo case-insensitively, so a re-cased reference
# still runs setup-uv and must still pin an exact version.
SETUP_UV = "astral-sh/setup-uv"
# The one CI uv pin; setup-uv reads `required-version` from it.
CI_UV_CONFIG = ".github/uv.toml"


def _read_text(path: Path) -> tuple[str | None, list[str]]:
    try:
        return path.read_bytes().decode("utf-8"), []
    except (OSError, UnicodeDecodeError) as exc:
        return None, [f"{path}: cannot read file: {exc}"]


def _pep503_normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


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


def _line_starts_shell_comment(line: str) -> bool:
    body = line.rstrip("\r\n")
    leading = len(body) - len(body.lstrip())
    if leading >= len(body):
        return False
    return _unquoted_comment_start(body, leading) == leading


def _join_shell_command(lines: list[str], index: int) -> tuple[str, int]:
    """Join one logical command that starts at `lines[index]`.

    Returns the joined text and the number of physical lines it consumed.
    """
    merged = lines[index]
    consumed = 1
    while index + consumed < len(lines) and _physical_line_continues(merged):
        next_line = lines[index + consumed]
        if _line_starts_shell_comment(next_line):
            merged = merged.rstrip("\r\n")
            if merged.endswith("\\"):
                merged = merged[:-1]
            break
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


def _tokenize_shell(text: str) -> list[tuple[str, int, int]]:
    """Tokenize shell text, returning (value, start, end) for each word.

    Values have shell quoting removed, so `pre-commit="="4.7.0` is one
    `pre-commit==4.7.0` token. Invalid shell text yields no tokens.
    """
    lexer = shlex.shlex(text, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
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
        return []
    return tokens


def _token_expanded(start: int) -> bool:
    """True when a token came from an expanded `env -S` operand."""
    return start < 0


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


def _token_quoted(line: str, start: int) -> bool:
    if _token_expanded(start):
        return False
    return start < len(line) and line[start] in "'\""


def _token_backslash_leading(line: str, start: int) -> bool:
    # POSIX shlex emits `\";\"` and `\\;` as literal operator tokens, not separators.
    if _token_expanded(start):
        return False
    return start < len(line) and line[start] == "\\"


def _unquoted_command_separator(token: str, line: str, start: int) -> bool:
    return (
        not _token_expanded(start)
        and token in SHELL_COMMAND_SEPARATORS
        and not _token_quoted(line, start)
        and not _token_backslash_leading(line, start)
    )


def _unquoted_redirection(token: str, line: str, start: int) -> bool:
    return (
        not _token_expanded(start)
        and token in SHELL_REDIRECTIONS
        and not _token_quoted(line, start)
        and not _token_backslash_leading(line, start)
    )


def _wrapper_leading_token(token: str) -> bool:
    return token.startswith("-") or bool(ASSIGNMENT.match(token))


def _wrapper_flag_operand_count(wrapper: str, flag: str) -> int:
    if "=" in flag:
        return 0
    name = wrapper.lower()
    if name == "env" and flag in ENV_WRAPPER_FLAGS_WITH_OPERAND:
        return 1
    if name == "command" and flag in COMMAND_WRAPPER_FLAGS_WITH_OPERAND:
        return 1
    return 0


def _split_shell_words(value: str) -> list[str]:
    """Split a shell word list the way `env -S` does."""
    try:
        return shlex.split(value)
    except ValueError:
        return value.split()


def _env_split_words(
    option: str,
    tokens: list[tuple[str, int, int]],
    index: int,
) -> tuple[list[str], int] | None:
    """Return the words `env -S` expands to and the index after the option.

    `env -S` splits its operand on whitespace into the command and its
    arguments.
    """
    if option in ("-S", "--split-string"):
        if index + 1 >= len(tokens):
            return None
        return _split_shell_words(tokens[index + 1][0]), index + 2
    if option.startswith("--split-string="):
        return _split_shell_words(option.split("=", 1)[1]), index + 1
    if option.startswith("-S") and len(option) > 2:
        return _split_shell_words(option[2:]), index + 1
    return None


def _collect_inline_tool_run_arguments(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
) -> tuple[list[str], int]:
    collected: list[str] = []
    while index < len(tokens):
        argument, argument_start, _argument_end = tokens[index]
        if _unquoted_command_separator(argument, line, argument_start):
            break
        if _unquoted_redirection(argument, line, argument_start):
            index += 1
            if index < len(tokens):
                index += 1
            continue
        collected.append(argument)
        index += 1
    return collected, index


def _skip_wrapper_options(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
    *,
    wrapper: str,
) -> int:
    while index < len(tokens):
        option, option_start, _option_end = tokens[index]
        if _token_expanded(option_start):
            break
        if _unquoted_command_separator(option, line, option_start):
            break
        if not _wrapper_leading_token(option):
            break
        if wrapper == "env":
            split = _env_split_words(option, tokens, index)
            if split is not None:
                words, next_index = split
                # The split words become the command, so they take the place of
                # the option and its operand in the token stream. They are an
                # argument vector: `env` runs them, the shell never parses
                # them, so they carry no source offset.
                tokens[index:next_index] = [(word, EXPANDED_WORD, EXPANDED_WORD) for word in words]
                continue
        operands = _wrapper_flag_operand_count(wrapper, option)
        index += 1
        index += operands
    return index


def _consume_command_prefix(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
    *,
    expect_command: bool,
) -> int | None:
    """Advance past a shell keyword, wrapper, assignment, or leading redirection."""
    if not expect_command:
        return None
    token, start, _end = tokens[index]
    if _token_expanded(start):
        # An expanded `env -S` word is an argument vector entry, not shell
        # syntax. `env` still reads its own options and assignments before the
        # utility, so skip those to reach the command word.
        if ASSIGNMENT.match(token):
            return index + 1
        if token in ENV_WRAPPER_FLAGS_WITH_OPERAND:
            return index + 2
        if token in ENV_WRAPPER_FLAGS_NO_OPERAND:
            return index + 1
        if token.startswith("-") and "=" in token:
            return index + 1
        return None
    if _token_quoted(line, start):
        return None
    if token in SHELL_KEYWORDS:
        return index + 1
    if token.lower() in SHELL_COMMAND_WRAPPERS:
        return _skip_wrapper_options(tokens, line, index + 1, wrapper=token.lower())
    if ASSIGNMENT.match(token):
        return index + 1
    nxt = tokens[index + 1] if index + 1 < len(tokens) else None
    if nxt is not None and IO_NUMBER.match(token):
        # An IO number counts only glued to its operator (`2>&1`); recorded
        # token offsets shift, so locate the digits in the source text.
        pos = line.find(token, max(0, start - 1), start + 1)
        glued = pos < 0 or line[pos + len(token) :].startswith(nxt[0])
        if glued and not _token_backslash_leading(line, start) and nxt[0] in SHELL_REDIRECTIONS:
            index += 1
            token, start, _end = tokens[index]
    if _unquoted_redirection(token, line, start):
        index += 1
        if index < len(tokens):
            index += 1
        return index
    return None


def _try_inline_uv_invocation(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
    *,
    expect_command: bool,
) -> tuple[list[str], int] | None:
    if not expect_command:
        return None
    token, start, _end = tokens[index]
    # A quoted executable name (`"uvx" …`) is still a real invocation; `uv tool run` stays unquoted.
    if (
        token.lower() == "uv"
        and not _token_quoted(line, start)
        and index + 2 < len(tokens)
        and tokens[index + 1][0].lower() == "tool"
        and tokens[index + 2][0].lower() == "run"
    ):
        index += 3
        run_args, index = _collect_inline_tool_run_arguments(tokens, line, index)
        return run_args, index
    if token.lower() == "uvx":
        index += 1
        run_args, index = _collect_inline_tool_run_arguments(tokens, line, index)
        return run_args, index
    return None


def _uvx_segments_from_line(line: str) -> list[str]:
    """Return argument tokens for inline `uvx` / `uv tool run` on one shell line."""
    tokens = _tokenize_shell(line)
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
        invocation = _try_inline_uv_invocation(tokens, line, index, expect_command=expect_command)
        if invocation is not None:
            run_args, index = invocation
            segments.extend(run_args)
            expect_command = False
            continue
        if expect_command:
            expect_command = False
        index += 1
    return segments


def _skip_quoted_text(line: str, start: int, quote: str) -> int:
    """Return the offset after the closing quote of a quoted run."""
    index = start
    length = len(line)
    while index < length:
        char = line[index]
        if char == "\\" and quote == '"':
            index += 2
            continue
        if char == quote:
            return index + 1
        index += 1
    return length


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


def _heredocs_opened_on_line(line: str) -> list[tuple[str, bool, bool]]:
    """Return (delimiter, strip_tabs, quoted) for each heredoc opened on a line.

    The operator is read from the source text: `shlex` always splits `<<-` into
    `<<` and `-EOF`, so it cannot tell `<<-EOF` from `<< -EOF`. `<<<` is a
    here-string, not a heredoc, and has no closing delimiter. A shift operator
    inside an arithmetic expansion or command is not a redirection either.
    """
    opened: list[tuple[str, bool, bool]] = []
    index = 0
    length = len(line)
    while index < length:
        char = line[index]
        if char == "\\":
            index += 2
            continue
        if char == "'":
            index = _skip_quoted_text(line, index + 1, "'")
            continue
        if char == '"':
            index = _skip_quoted_text(line, index + 1, '"')
            continue
        if char == "$" and line.startswith("$((", index):
            # An arithmetic expansion holds a shift operator, not a heredoc.
            closing = _skip_double_paren(line, index + 1)
            if closing is None:
                break  # An unclosed expansion is a syntax error.
            index = closing
            continue
        if char == "(" and line.startswith("((", index):
            # An arithmetic command holds a shift operator, not a heredoc. An
            # unclosed `((` may continue on the next line, so abandon the line
            # rather than read its `<<` as a here-document. That fails closed.
            closing = _skip_double_paren(line, index)
            if closing is None:
                break
            index = closing
            continue
        if char == "[" and line.startswith("[[", index):
            # The conditional builtin holds comparison operators. An unclosed
            # `[[` is literal text, so keep scanning for a here-document.
            closing = _skip_test_bracket(line, index)
            if closing is None:
                index += 2
                continue
            index = closing
            continue
        if char == "<" and line.startswith("<<", index):
            if line.startswith("<<<", index):
                index += 3
                continue
            operator_end = index + 2
            strip_tabs = False
            if operator_end < length and line[operator_end] == "-":
                strip_tabs = True
                operator_end += 1
            delimiter, quoted, index = _read_heredoc_delimiter(line, operator_end)
            if delimiter:
                opened.append((delimiter, strip_tabs, quoted))
            continue
        index += 1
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


def _inline_ci_tool_uvx_pins(run: str) -> list[str]:
    tools: list[str] = []
    seen: set[str] = set()
    for segment in _uvx_invocation_segments(run):
        for match in PKG_VERSION_PIN.finditer(segment):
            normalized = _pep503_normalize(match.group("tool"))
            if normalized in CI_LOCKED_TOOLS and normalized not in seen:
                seen.add(normalized)
                tools.append(normalized)
    return tools


def _parse(path: Path, text: str) -> tuple[object, list[str]]:
    try:
        return yaml.safe_load(text), []
    except yaml.YAMLError as exc:
        return None, [f"{path}: malformed YAML: {exc}"]


def check_hook_revs(path: Path) -> list[str]:
    findings: list[str] = []
    text, errors = _read_text(path)
    if errors or text is None:
        return errors
    try:
        root = yaml.compose(text)
    except yaml.YAMLError as exc:
        return [f"{path}: malformed YAML: {exc}"]
    lines = text.splitlines()
    # splitlines() handles \n, \r\n and lone \r alike, so mark columns,
    # which count from the start of the visual line, stay aligned.
    repos: object = None
    if isinstance(root, MappingNode):
        for key, value in root.value:
            if isinstance(key, ScalarNode) and key.value == "repos":
                repos = value
    if not isinstance(repos, SequenceNode):
        return [f"{path}: no `repos:` list found"]
    for entry in repos.value:
        if not isinstance(entry, MappingNode):
            return [f"{path}: malformed repo entry: {entry!r}"]
        fields: dict[str, tuple[object, object]] = {}
        for key, value in entry.value:
            if isinstance(key, ScalarNode):
                fields[key.value] = (key, value)
        repo_node = fields.get("repo", (None, None))[1]
        repo = repo_node.value if isinstance(repo_node, ScalarNode) else None
        if repo in SKIP_REPOS:
            continue
        rev_key, rev_val = fields.get("rev", (None, None))
        if not isinstance(rev_val, ScalarNode) or not FULL_SHA.match(rev_val.value):
            findings.append(f"{path}: repo {repo!r} rev must be a 40-char hex SHA")
            continue
        # Comment check on the rev scalar's own source position: safe_load
        # and compose both discard comments, so the raw line where the scalar
        # ends must carry the tag. Key position (not value) reveals alias use,
        # because compose resolves `rev: *anchor` to the anchored node.
        if isinstance(rev_key, ScalarNode):
            after = lines[rev_key.start_mark.line][rev_key.end_mark.column :]
            after = after.lstrip()
            if after.startswith(":"):
                after = after[1:].lstrip()
                if after.startswith("*"):
                    continue  # alias use: pre-commit resolves it identically
        end = rev_val.end_mark
        tail = lines[end.line][end.column :]
        if not COMMENT.search(tail):
            findings.append(f"{path}:{end.line + 1}: pinned rev carries no tag comment")
    return findings


def _iter_steps(data: object) -> list[tuple[dict, str]]:
    """Yield (step, where) for every step and every reusable-workflow job."""
    found: list[tuple[dict, str]] = []
    if not isinstance(data, dict):
        return found
    jobs = data.get("jobs")
    if not isinstance(jobs, dict):
        return found
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        if isinstance(job.get("uses"), str):
            found.append((job, f"job {job_name!r}"))
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        for index, step in enumerate(steps):
            if isinstance(step, dict):
                found.append((step, f"job {job_name!r} step {index}"))
    return found


def check_setup_uv_pin(path: Path, where: str, node: dict) -> list[str]:
    """Return findings for one setup-uv step's version pin."""
    with_block = node.get("with")
    values = with_block if isinstance(with_block, dict) else {}
    version = values.get("version")
    version_file = values.get("version-file")
    if version is not None and version_file is not None:
        return [f"{path}: {where} setup-uv sets both version and version-file"]
    if version is not None:
        if isinstance(version, str) and EXACT_VERSION.fullmatch(version):
            return []
        return [f"{path}: {where} setup-uv version must be an exact x.y.z release"]
    if isinstance(version_file, str) and version_file.removeprefix("./") == CI_UV_CONFIG:
        return []
    return [f"{path}: {where} setup-uv must set an exact version or version-file: {CI_UV_CONFIG}"]


def check_workflow(path: Path) -> list[str]:
    findings: list[str] = []
    text, errors = _read_text(path)
    if errors or text is None:
        return errors
    data, errors = _parse(path, text)
    if errors:
        return errors
    for node, where in _iter_steps(data):
        run = node.get("run")
        if isinstance(run, str):
            for tool in _inline_ci_tool_uvx_pins(run):
                findings.append(
                    f"{path}: {where} pins {tool} inline with uvx or uv tool run; "
                    "add it to the ci dependency group and use uv run --group ci"
                )
        uses = node.get("uses")
        if not isinstance(uses, str):
            continue
        if uses.startswith("./") or uses.startswith("docker://"):
            continue
        if not USES_SHA.match(uses):
            findings.append(f"{path}: {where} uses must pin a 40-char hex SHA")
        if uses.rsplit("@", 1)[0].lower() == SETUP_UV:
            findings.extend(check_setup_uv_pin(path, where, node))
    return findings


def check_uv_config(path: Path) -> list[str]:
    """Require the one CI uv pin to be an exact `required-version`."""
    text, errors = _read_text(path)
    if errors or text is None:
        return errors
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        return [f"{path}: malformed TOML: {exc}"]
    required = data.get("required-version")
    if not isinstance(required, str) or not EXACT_REQUIRED_VERSION.fullmatch(required):
        return [f"{path}: required-version must be an exact `==x.y.z` pin, found {required!r}"]
    return []


def scan(path: Path) -> list[str]:
    if path.name == ".pre-commit-config.yaml":
        return check_hook_revs(path)
    normalized = path.as_posix()
    if normalized.endswith(CI_UV_CONFIG):
        return check_uv_config(path)
    if ".github/workflows/" in normalized:
        return check_workflow(path)
    return []


def main(argv: list[str]) -> int:
    findings = [f for name in argv for f in scan(Path(name))]
    for finding in findings:
        print(f"[pins] {finding}", file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
