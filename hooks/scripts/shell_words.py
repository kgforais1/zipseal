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

EXPANSION_WORD = re.compile(rf"\A(?:\"(?:{STRICT_EXPANSION})\"|(?:{STRICT_EXPANSION}))+\Z")

_QUOTES = r"[\"']*"

_GLUE = r"[\"'\\]*"

# Expansions removed with the shortest variable name, and the bare spelling
# left behind: what a synthetic `env -S` word spells once every expansion is
# empty.
# An expansion as it arrives in a synthetic word's value. Each one can also
# end early, because a name Bash terminated at a quote reads as one name
# here: `$X""uvx` arrives as `$Xuvx`, and the word is `uvx` when the
# expansion is empty, so both name lengths are tried.
_SKELETON_NAME = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*")
_EXPANSION_IN_VALUE = re.compile(
    r"\$[A-Za-z_][A-Za-z0-9_]*|\$[1-9@*!]|\$\{[^}]*\}|\$\([^()]*\)|`[^`]+`"
)
_EXPANSION_LIMIT = 64
# Escapes only: a literal quote left in the skeleton means the word spells
# something quoted (`'uvx'`), which is not the pinned command.
_SKELETON_UVX = re.compile(r"\A[\\]*u[\\]*v[\\]*x\Z")
# A locale-quoted (`$"…"`) or ANSI-C-quoted (`$'…'`) section: its content is
# a plain string the shell produced, so the wrapper resolves to a plain
# double-quoted section before the word is matched. The quotes stay: they
# terminate a variable name (`$Y$"uvx"` is `$Y` plus `uvx`), which the
# wrapper letters would otherwise run into.
_ANSI_OR_LOCALE_QUOTED = re.compile(r"\$(['\"])([^'\"]*)\1")
_ANSI_OR_LOCALE_QUOTED_SUB = r'"\2"'
_DOUBLE_QUOTED = re.compile(r'"([^"]*)"')
# Empty quote pairs vanish from a word; non-empty single quotes are literal.
_EMPTY_QUOTES = re.compile(r"''|\"\"")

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
    A synthetic token (`env -S`, a negative marker) has no source position, so
    its offset is returned unchanged rather than indexing from the end of the
    line.
    """
    if start < 0:
        return start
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
    word = _ANSI_OR_LOCALE_QUOTED.sub(_ANSI_OR_LOCALE_QUOTED_SUB, line[begin:end])
    return word, begin


def _bare_uvx_source(line: str, token: str, start: int) -> bool:
    """True when the word spells the pinned command once Bash resolves it.

    A locale-quoted or ANSI-C-quoted section and double quotes resolve to
    plain text; escapes glue the letters; single quotes are literal text and
    keep the word something else (`'"uvx'` is not the pinned command).
    """
    word = _word_source(line, token, start)
    word = _EMPTY_QUOTES.sub("", word)
    word = _DOUBLE_QUOTED.sub(r"\1", word)
    return _SKELETON_UVX.match(word) is not None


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


def _skeleton_candidates(token: str) -> list[str]:
    """Return every spelling of the word once the expansions are empty.

    Each plain-name expansion may end anywhere inside its name, because a
    name Bash terminated at a quote reads as one name here, so both lengths
    are tried. Other expansions and literals keep their boundaries.
    """
    if not token:
        return [token]
    spans = []
    for span in _EXPANSION_IN_VALUE.finditer(token):
        if _SKELETON_NAME.fullmatch(span.group()):
            spans.append([span.group()[: size + 2] for size in range(len(span.group()) - 1)])
        else:
            spans.append([span.group()])
    combos = 1
    for options in spans:
        combos *= len(options)
    if not spans or combos > _EXPANSION_LIMIT:
        return [token]
    from itertools import product

    results = []
    for combo in product(*spans):
        text = token
        for piece in combo:
            text = text.replace(piece, "", 1)
        results.append(text)
    return results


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
    return any(
        _SKELETON_UVX.match(candidate) is not None for candidate in _skeleton_candidates(token)
    )


def _suffix_uvx_word(line: str, token: str, start: int) -> bool:
    """True for `uvx` with a vanishing expansion glued after it.

    `uvx$X` is `uvx` when `X` is unset, so the pinned command itself runs.
    """
    return SUFFIX_UVX_WORD.match(_word_source(line, token, start)) is not None


def _expanded_word_vanishes(line: str, token: str, start: int) -> bool:
    if start != EXPANDED_WORD or not VANISHING_WORD.match(token):
        return False
    return not _glued_uvx_word(line, token, start) and not _suffix_uvx_word(line, token, start)


def _unquoted_redirection(token: str, line: str, start: int) -> bool:
    if _token_expanded(start) or token not in SHELL_REDIRECTIONS:
        return False
    pos = _locate_token(line, token, start)
    return not _token_quoted(line, pos) and not _token_backslash_leading(line, pos)


def _plain_utility_word(line: str, token: str, start: int) -> bool:
    """True for a plain utility, not shell syntax or a vanishing word."""
    return (
        not token.startswith(("$", "`"))
        and not IO_NUMBER.match(token)
        and not _unquoted_command_separator(token, line, start)
        and not _unquoted_redirection(token, line, start)
    )


def _operand_after_redirections(tokens: list[tuple[str, int, int]], line: str, index: int) -> int:
    """Return the next argv word after any interspersed redirections."""
    while index < len(tokens):
        token, start, _end = tokens[index]
        if IO_NUMBER.match(token) and index + 1 < len(tokens):
            following = tokens[index + 1]
            pos = _locate_token(line, token, start)
            if line[pos + len(token) :].startswith(following[0]):
                index += 1
                token, start, _end = tokens[index]
        if not _unquoted_redirection(token, line, start):
            break
        index += 2
    return index


def _expansion_end(line: str, start: int) -> int | None:
    """Return the offset after the expansion that starts at `start`, or `None`.

    Covers `$( … )` and `` ` … ` ``. Quotes and escapes are skipped, so a
    `(` or `)` inside them does not move the depth.
    """
    if line[start : start + 1] == "`":
        index = start + 1
        while index < len(line):
            if line[index] == "\\":
                index += 2
                continue
            if line[index] == "`":
                return index + 1
            index += 1
        return None
    if line[start : start + 2] != "$(":
        return None
    index = start + 1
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
                return index + 1
        index += 1
    return None


def _arithmetic_expansion(line: str, start: int, end: int) -> bool:
    """True when `$(( … ))` at `start` is arithmetic, not `$( ( … ) )`.

    Bash reads `$((` as arithmetic only when the group closes with `))`;
    otherwise it is a command substitution holding a subshell (`$((true) )`).
    """
    return line[start + 1 : start + 3] == "((" and line[end - 2 : end] == "))"


def _skip_vanishing_word(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
) -> int | None:
    """Return the index after a word that expands to nothing, or `None`.

    Only an unquoted expansion vanishes: `$X`, `` `true` `` and `$(true)`
    disappear before the command runs, while `"$X"` leaves an empty argument.
    An arithmetic expansion always yields a value, so it does not vanish.
    """
    token, start, _end = tokens[index]
    if _token_quoted(line, start):
        return None
    at = _locate_token(line, token, start)
    expansion_end = _expansion_end(line, at)
    if expansion_end is not None:
        following = line[expansion_end : expansion_end + 1]
        if following and following not in " \t\n\r;|&()<>":
            # A glued suffix (`` `true`uvx ``, `$(true)5`) makes a different
            # word that does not vanish.
            return None
        if token in ("$",) and _arithmetic_expansion(line, at, expansion_end):
            return None
        while index < len(tokens):
            # Recorded token offsets shift by one; locate the real start.
            if _locate_token(line, tokens[index][0], tokens[index][1]) >= expansion_end:
                break
            index += 1
        return index
    if token.startswith(("$", "`")) and _bare_expansion_word(line, token, start):
        return index + 1
    return None


NAME_EXPANSION = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*|\{[^}]*\}|[0-9@*#?$!_-])")


def _word_end_index(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
) -> int:
    """Return the token index after the shell word that starts at `index`.

    Tokens glued to the previous one (no whitespace in the source) are part of
    the same word, so `$(true)5` is one word built from five tokens.
    """
    last = index
    while last + 1 < len(tokens):
        begin = _locate_token(line, tokens[last + 1][0], tokens[last + 1][1])
        if begin <= 0 or line[begin - 1].isspace():
            break
        last += 1
    return last + 1


def _word_stop(line: str, start: int) -> int:
    """Return the source offset just after the shell word at `start`."""
    index = start
    while index < len(line):
        char = line[index]
        if char == "\\":
            index += 2
            continue
        if char in "'\"":
            close = line.find(char, index + 1)
            if close < 0:
                return len(line)
            index = close + 1
            continue
        if char in ("$", "`"):
            end = _expansion_end(line, index)
            if end is not None:
                index = end
                continue
            match = NAME_EXPANSION.match(line, index)
            if match is not None:
                index = match.end()
                continue
        if char in " \t\r\n;|&()<>":
            break
        index += 1
    return index


def _word_vanishes(line: str, start: int, stop: int) -> bool:
    """True when `line[start:stop]` holds only expansions and quotes.

    `$(true)5` carries a literal `5`, so it cannot vanish; `$(true)$X5` is two
    expansions and can.
    """
    index = start
    while index < stop:
        char = line[index]
        if char == "\\":
            return False
        if char == "'":
            close = line.find("'", index + 1)
            if close < 0 or close >= stop or line[index + 1 : close]:
                return False
            index = close + 1
            continue
        if char == '"':
            close = line.find('"', index + 1)
            if close < 0 or close >= stop or not _word_vanishes(line, index + 1, close):
                return False
            index = close + 1
            continue
        if char in ("$", "`"):
            end = _expansion_end(line, index)
            if end is None:
                match = NAME_EXPANSION.match(line, index)
                if match is None or match.end() > stop:
                    return False
                index = match.end()
                continue
            if end > stop:
                return False
            index = end
            continue
        return False
    return True


def _expansion_word(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
) -> tuple[int, str] | None:
    """Return `(index after the word, kind)` for an unquoted expansion.

    `kind` is `"vanish"` when the word is only expansions (it may disappear),
    `"value"` when it is an arithmetic expansion (always a value), and
    `"opaque"` when a literal is glued to an expansion.
    """
    token, start, _end = tokens[index]
    if _token_quoted(line, start):
        return None
    at = _locate_token(line, token, start)
    if not line.startswith(("$", "`"), at):
        return None
    stop = _word_stop(line, at)
    after = index
    while after < len(tokens) and _locate_token(line, tokens[after][0], tokens[after][1]) < stop:
        after += 1
    expansion_end = _expansion_end(line, at)
    if (
        expansion_end is not None
        and expansion_end == stop
        and _arithmetic_expansion(line, at, expansion_end)
    ):
        return after, "value"
    if _word_vanishes(line, at, stop):
        return after, "vanish"
    return after, "opaque"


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
