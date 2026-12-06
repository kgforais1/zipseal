#!/usr/bin/env python3
"""Shell word rules for the pin guard (`check_pins.py`, `shell_scanner.py`).

Tokens and the words they spell: operator sets, `shlex` token offsets and
where a word really starts and ends in the source, quoting and escaping
checks, and which words can vanish at run time (a variable or substitution
that expands to nothing), because a vanishing word may leave the pinned
command at the command position. The scanner consumes these; this module
never reaches back into it.
"""

from __future__ import annotations

import re

SHELL_COMMAND_SEPARATORS = frozenset(
    {";", ";;", ";&", ";;&", "&", "|", "||", "|&", "&&", "(", ")", "{", "}"}
)

SHELL_REDIRECTIONS = frozenset({"<", ">", "<<", ">>", "<<<", "&>", "&>>", "<&", ">&", "<>", ">|"})

SHELL_OPERATORS = SHELL_COMMAND_SEPARATORS | SHELL_REDIRECTIONS

PUNCTUATION_CHARS = "();<>|&"

SHELL_OPERATORS_BY_LENGTH = tuple(sorted(SHELL_OPERATORS, key=len, reverse=True))

ASSIGNMENT = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]*=")

IO_NUMBER = re.compile(r"\A[0-9]+\Z")

_NON_BRACED_EXPANSION = (
    r"\$[A-Za-z_]\w*(?!\w)"
    r"|\$[1-9@*!]"
    r"|\$\([^()]*\)"
    r"|`[^`]+`"
)

STRICT_EXPANSION = (
    rf"(?:{_NON_BRACED_EXPANSION})"
    r"|\$\{(?!#)[^}\"']*\}"
)

GLUED_EXPANSION = (
    rf"(?:{_NON_BRACED_EXPANSION})"
    r"|\$\{(?!#)[^}]*\}"
)

VANISHING_WORD = re.compile(rf"\A(?:{STRICT_EXPANSION})+\Z")

EXPANSION_WORD = re.compile(rf"\A\"?(?:{STRICT_EXPANSION})+\"?\Z")

_QUOTES = r"[\"']*"

_GLUE = r"[\"'\\]*"

# Expansions removed with the shortest variable name, and the bare spelling
# left behind: what a synthetic `env -S` word spells once every expansion is
# empty.
_SKELETON_EXPANSION = re.compile(r"\$[A-Za-z_]\w*?|\$[1-9@*!]|\$\{[^}]*\}|\$\([^()]*\)|`[^`]+`")
# Escapes only: a literal quote left in the skeleton means the word spells
# something quoted (`'uvx'`), which is not the pinned command.
_SKELETON_UVX = re.compile(r"\A[\\]*u[\\]*v[\\]*x[\\]*\Z")

# An empty quote pair is skippable before the first expansion; single
# quotes around an expansion are literal and keep it non-vanishing.
# A skippable prefix before the first expansion: empty quote pairs and
# locale-quoted empty strings (`$''`), and a quoted expansion. Single
# quotes around an expansion are literal and keep it non-vanishing.
_LEADING_RUN = rf"(?:(?:\$[\"']{{2}}|[\"']{{2}})?(?:\"?(?:{GLUED_EXPANSION})\"?)?)*"

_EXPANSION_RUN = rf"(?:{_QUOTES}(?:{GLUED_EXPANSION}){_QUOTES})*"

UVX_SPELLING = (
    rf"{_LEADING_RUN}{_GLUE}u{_EXPANSION_RUN}{_GLUE}v"
    rf"{_EXPANSION_RUN}{_GLUE}x{_EXPANSION_RUN}{_QUOTES}"
)

GLUED_UVX_WORD = re.compile(
    rf"\A\"?(?:{GLUED_EXPANSION}{_QUOTES})+{UVX_SPELLING}(?:(?:{GLUED_EXPANSION}){_QUOTES})*{_QUOTES}\Z"
)

# The pinned command itself, optionally quoted, with a vanishing expansion
# glued after it: `uvx$X` is `uvx` when `X` is unset. At least one expansion
# must follow the spelling, because a bare quoted spelling (`"uvx"`,
# `'"uvx'`) is just the quoted pinned word and Bash either runs it plainly
# (reported by the unquoted `uvx` clause) or runs something else. Quotes may
# sit between and around the expansions.
SUFFIX_UVX_WORD = re.compile(
    rf"\A(?=[^$`]*[$`]){UVX_SPELLING}(?:(?:{GLUED_EXPANSION}){_QUOTES})*{_QUOTES}\Z"
)

EXPANDED_WORD = -1

LITERAL_EXPANDED_WORD = -2


def _token_expanded(start: int) -> bool:
    """True when a token came from an expanded `env -S` operand."""
    return start < 0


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
    if _token_expanded(start) or token not in SHELL_COMMAND_SEPARATORS:
        return False
    pos = _locate_token(line, token, start)
    return not _token_quoted(line, pos) and not _token_backslash_leading(line, pos)


def _locate_token(line: str, token: str, start: int) -> int:
    """Return the source position of the token: recorded, or one earlier.

    Recorded offsets shift by one when the previous token ended without
    whitespace, because `shlex` consumed that character as its lookahead.
    """
    if line.startswith(token, start):
        return start
    if start > 0 and line.startswith(token, start - 1):
        return start - 1
    return start


def _word_span(line: str, token: str, start: int) -> tuple[str, int]:
    """Return the word's source text and its start offset.

    Recorded offsets shift by one when the previous token ended without
    whitespace, because `shlex` consumed that character as its lookahead, and
    a leading space is skipped inside the record, so the word is widened
    both ways from the located position: whitespace is skipped forward, then
    the walk continues back over word characters to the word's start. Braces
    are word characters here (`${X}` is one variable word). A synthetic word
    (an inserted `env -S` word, a negative offset) has no source position.
    """
    if start < 0:
        # A synthetic word (an inserted `env -S` word) has no source
        # position; it stands for itself.
        return token, start
    pos = _locate_token(line, token, start)
    while pos < len(line) and line[pos].isspace():
        pos += 1
    begin = pos
    while (
        begin > 0
        and not line[begin - 1].isspace()
        and (line[begin - 1] not in SHELL_OPERATORS or line[begin - 1] in "{}")
    ):
        begin -= 1
    end = begin
    while end < len(line):
        if line[end] == "\\":
            # An escape quotes the next character, including a space or an
            # operator, so it stays inside the word.
            end += 2
        elif line.startswith("$(", end):
            # A command substitution is part of the word even when it holds
            # an operator character: advance past the closing paren.
            closing = line.find(")", end)
            end = len(line) if closing < 0 else closing + 1
        elif line[end] in "'\"":
            # A quoted run is part of one word, even when it holds an
            # operator character: advance past the closing quote.
            end = _skip_quoted_text(line, end + 1, line[end])
        elif line[end].isspace() or (line[end] in SHELL_OPERATORS and line[end] not in "{}"):
            break
        else:
            end += 1
    return line[begin:end], begin


def _word_source(line: str, token: str, start: int) -> str:
    """Return the word's source text around its located position."""
    return _word_span(line, token, start)[0]


def _bare_expansion_word(line: str, token: str, start: int) -> bool:
    """True for a word that is exactly one expansion, optionally double-quoted.

    Double quotes expand, so `"$X"` may vanish at run time (an unset `X`
    leaves an empty word that cannot run, but `X=env` runs the next word
    through env). A glued suffix (`$X-1`, `$X""`, a backtick word plus `x`)
    forms a different word that Bash fails to run. Single quotes and an
    escaped dollar never expand.
    """
    return EXPANSION_WORD.match(_word_source(line, token, start)) is not None


def _locale_uvx_word(line: str, token: str, start: int) -> bool:
    """True for a locale-quoted spelling of `uvx`: `$"uvx"`.

    A translated string is the command itself in a plain locale, so the
    guard must treat it as the pinned invocation.
    """
    word = _word_source(line, token, start)
    return (
        word.startswith('$"') and word.endswith('"') and _SKELETON_UVX.match(word[2:-1]) is not None
    )


def _glued_uvx_word(line: str, token: str, start: int) -> bool:
    """True for a vanishing expansion glued to a literal `uvx`.

    `$X"uvx"`, "`true`uvx" and `${X}uvx` all run the pinned command when the
    expansion is empty, so the word itself may be the pinned invocation. A
    synthetic word lost its quotes, so a name Bash terminated at a quote
    reads as one name here: `env -S "$X""uvx"` arrives as `$Xuvx`, and the
    word is `uvx` when the expansion is empty.
    """
    if GLUED_UVX_WORD.match(_word_source(line, token, start)) is not None:
        return True
    # Only a shell-expanded word can lose its quotes; a literal one (a
    # single-quoted `env -S` operand) keeps them and never vanishes. The
    # quotes are gone from the value, so the name a quote terminated reads
    # as one name: remove the expansions with the shortest name and require
    # the literal skeleton to spell `uvx`, which is the word Bash runs when
    # every expansion is empty (`$X""uvx` arrives as `$Xuvx`).
    if start != EXPANDED_WORD:
        return False
    skeleton = _SKELETON_EXPANSION.sub("", token)
    return _SKELETON_UVX.match(skeleton) is not None


def _suffix_uvx_word(line: str, token: str, start: int) -> bool:
    """True for `uvx` with a vanishing expansion glued after it.

    `uvx$X` is `uvx` when `X` is unset, so the pinned command itself runs.
    """
    return SUFFIX_UVX_WORD.match(_word_source(line, token, start)) is not None


def _unquoted_redirection(token: str, line: str, start: int) -> bool:
    if _token_expanded(start) or token not in SHELL_REDIRECTIONS:
        return False
    pos = _locate_token(line, token, start)
    return not _token_quoted(line, pos) and not _token_backslash_leading(line, pos)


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
