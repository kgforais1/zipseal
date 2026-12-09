#!/usr/bin/env python3
"""Parse `timeout`'s own options and its single duration.

`timeout` reads its options and one duration before the command word. Getting
this wrong either hides the command the pin guard must see or reports a word
that never runs, so the accepted and rejected forms live in one place.
"""

from __future__ import annotations

from shell_words import (
    _expansion_word,
    _operand_after_redirections,
    _unquoted_command_separator,
    _word_end_index,
)

TIMEOUT_END_OF_OPTIONS = "--"

TIMEOUT_OPTIONS_WITH_OPERAND = frozenset({"-k", "-s", "--kill-after", "--signal"})


TIMEOUT_OPTIONS_WITHOUT_OPERAND = frozenset(
    {"-v", "--verbose", "-f", "--foreground", "-p", "--preserve-status"}
)


def _timeout_option_words(token: str) -> int:
    """Return how many words a `timeout` option consumes (0 for a duration).

    GNU and BSD `timeout` accept the short operand attached (`-k10`, `-sKILL`)
    but not with `=` (`-k=10`, `-s=KILL`), and the long operand either as a
    separate word or after `=`.
    """
    if token in TIMEOUT_OPTIONS_WITH_OPERAND:
        return 2
    if token in TIMEOUT_OPTIONS_WITHOUT_OPERAND:
        return 1
    if token.startswith(("--kill-after=", "--signal=")):
        return 1
    if token.startswith(("-k", "-s")) and len(token) > 2 and token[2] != "=":
        return 1
    return 0


def _duration_value(value: str) -> float | None:
    """Return the number a `timeout` duration word names, or `None`."""
    if not value or "_" in value:
        # Bash's `strtod` rejects digit separators.
        return None
    lowered = value.lstrip("+-").lower()
    if lowered.startswith("nan(") and lowered.endswith(")"):
        # C99 `nan(n-char-sequence)`, which BSD `strtod` accepts.
        return float("nan")
    try:
        if value.lstrip("+-").lower().startswith("0x"):
            return float.fromhex(value)
        return float(value)
    except OverflowError:
        # A literal too large for a float is infinity to GNU timeout.
        return float("inf")
    except ValueError:
        return None


def _is_timeout_duration(token: str) -> bool:
    """True for a duration `timeout` accepts on either CI platform.

    The whole token is tried first, so `0xd` is the hex value 13 and not
    `0x` plus a day suffix; then an `s`/`m`/`h`/`d` unit is stripped. Infinity
    (and overflow) are GNU durations, NaN is a BSD one, so the fail-closed
    choice is to treat both as durations and check the following command.
    """
    candidates = [token]
    if token[-1:] in ("s", "m", "h", "d"):
        candidates.append(token[:-1])
    return any(_duration_value(candidate) is not None for candidate in candidates)


def _timeout_operand_is_missing(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
) -> bool:
    """True when an option's operand slot is absent or a command separator."""
    operand = index + 1
    if operand >= len(tokens):
        return True
    token, start, _end = tokens[operand]
    return _unquoted_command_separator(token, line, start)


def _skip_timeout_options(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
) -> int:
    """Return the index after `timeout`'s options and its single duration.

    `timeout` reads its own options and one duration before the command word.
    An unknown option or a missing duration means timeout runs nothing, so the
    scan stops there instead of reading the next word as a command.
    """
    tainted = False
    while index < len(tokens):
        token, start, _end = tokens[index]
        if _unquoted_command_separator(token, line, start):
            return index
        after_redirections = _operand_after_redirections(tokens, line, index)
        if after_redirections != index:
            # A redirection (with or without an IO number) is shell syntax
            # around `timeout`, not one of its words.
            index = after_redirections
            continue
        if token == TIMEOUT_END_OF_OPTIONS:
            index += 1
            continue
        expansion = _expansion_word(tokens, line, index)
        if expansion is not None:
            after, kind = expansion
            index = after
            if kind == "value":
                # An arithmetic expansion is always the duration.
                return after
            # A command substitution or name expansion may be empty or may
            # supply a value, so the prefix is opaque: skip option-like words
            # and report the first real command word.
            tainted = True
            continue
        words = _timeout_option_words(token)
        if words:
            if words == 2:
                if _timeout_operand_is_missing(tokens, line, index):
                    return index
                index = _word_end_index(tokens, line, index + 1)
            else:
                index += 1
            continue
        if token.startswith("-") and len(token) > 1:
            return index
        if tainted:
            # The opaque word may have been the duration; a duration word is
            # still part of the prefix, anything else is the command.
            if _is_timeout_duration(token):
                index += 1
                continue
            return index
        return index + 1
    return index
