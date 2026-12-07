#!/usr/bin/env python3
"""Split and inspect `env -S` operands for the pin guard.

`env -S` turns one operand into an argument vector. This module reproduces the
splitting, the option spellings the split can be glued to, and the quoting that
decides whether the shell expanded the operand before `env` saw it.
"""

from __future__ import annotations

import re
import shlex

from shell_words import (
    IO_NUMBER,
    SHELL_OPERATORS,
    STRICT_EXPANSION,
    VANISHING_WORD,
    _locate_token,
    _operand_after_redirections,
    _word_source,
)


def _split_shell_words(value: str) -> list[str]:
    """Split a shell word list the way `env -S` does."""
    try:
        return shlex.split(value)
    except ValueError:
        return value.split()


def _env_operand_single_quoted(line: str, option: str, operand_start: int) -> bool:
    r"""True when the `env -S` operand was never expanded by the shell.

    A single-quoted operand is literal text (`env -S '$X uvx …'` runs a
    program named `$X`), and so is an escaped dollar inside double quotes
    (`"\$X"`). The record can sit one character late and after a space the
    shell skipped, so whitespace is stepped over first.
    """
    at = operand_start
    while at < len(line) and line[at].isspace():
        at += 1
    if line[at : at + 1] == "'":
        # Single quotes never expand, but only when the quoted section is a
        # word of its own: an empty pair followed by more text (`''$X …`)
        # quotes nothing, and the words after it still expand.
        close = line.find("'", at + 1)
        return close != -1 and line[close + 1 : close + 2] in ("", " ", "\t", "\n")
    if line[at : at + 1] == '"':
        # An escaped dollar inside double quotes is literal too.
        return line[at + 1 : at + 2] == "\\"
    return False


# A glued `-S` source made only of expansions, empty pairs and quotes: every
# expansion can be empty, so the operand vanishes and Bash leaves a bare
# `-S` whose operand is the next word. Separators between the expansions are
# zero or more quote characters and empty pairs — `$X$Y`, `"$X""$Y"`,
# `"$X"''$Y` — because the bare `-S` still holds. Literal text or an escape
# keeps the word, so those sources take no fallback.
GLUED_SEGMENT = rf"[\"']*(?:{STRICT_EXPANSION})"
GLUED_ONE_EXPANSION = re.compile(
    rf"\A(?:[\"']|'')*{GLUED_SEGMENT}(?:(?:[\"']|'')*{GLUED_SEGMENT})*[\"']*\Z"
)
# The `-S` option as its source spellings allow: quotes and escapes may sit
# between the letters and wrap them (`-S`, `"-S"`, `-\S`). A closing quote is
# consumed only when an opening one wrapped the option, so the operand's own
# opening quote stays part of the operand (`-S'$X'` keeps a literal operand).
OPTION_PREFIX = re.compile(r"(['\"]?)[\\']*--?[\\']*S")


def _operand_last_token(tokens: list[tuple[str, int, int]], index: int, line: str = "") -> int:
    """Return the last token in an operand, including a glued substitution."""
    last = index
    while last + 1 < len(tokens) and tokens[last][0].endswith("$") and tokens[last + 1][0] == "(":
        cursor = last + 1
        depth = 0
        while cursor < len(tokens):
            depth += tokens[cursor][0].count("(") - tokens[cursor][0].count(")")
            cursor += 1
            if depth <= 0:
                break
        last = cursor - 1
        while last + 1 < len(tokens) and tokens[last + 1][1] <= tokens[last][2]:
            following = tokens[last + 1]
            begin = _locate_token(line, following[0], following[1])
            if line and line[begin - 1 : begin].isspace():
                break
            last += 1
    return last


def _env_split_words(
    option: str,
    tokens: list[tuple[str, int, int]],
    index: int,
    line: str,
) -> tuple[list[str], int, bool] | None:
    """Return the words `env -S` expands to, the index after the option, and
    whether the shell expanded the operand before `env` split it.

    `env -S` splits its operand on whitespace into the command and its
    arguments.
    """
    if option in ("-S", "--split-string"):
        if index + 1 >= len(tokens):
            return None
        operand_start = tokens[index + 1][1]
        # A command substitution glued into the operand splits the token
        # stream, so the operand word is read from the source up to the end
        # of the run.
        last = _operand_last_token(tokens, index + 1)
        if last == index + 1:
            operand = tokens[index + 1][0]
        else:
            end = tokens[last][2] + 1
            operand = line[operand_start:end]
        literal = _env_operand_single_quoted(line, option, operand_start)
        return _split_shell_words(operand), last + 1, not literal
    if option.startswith("--split-string="):
        operand_start = _locate_token(line, option, tokens[index][1]) + len("--split-string=")
        literal = _env_operand_single_quoted(line, option, operand_start)
        return _split_shell_words(option.split("=", 1)[1]), index + 1, not literal
    if option.startswith("-S") and len(option) > 2:
        # The option's first two source characters are not always the
        # literal `-S`: quotes or escapes may sit between the letters
        # (`"-S"$X`, `-\S"$X"`), so the operand starts after the -S letters
        # in the source word.
        raw = _word_source(line, option, tokens[index][1])
        prefix = OPTION_PREFIX.match(raw)
        prefix_len = prefix.end()
        if prefix.group(1) and raw.startswith(prefix.group(1), prefix_len):
            # A closing quote that wraps the two letters closes the option.
            prefix_len += 1
        operand_start = _locate_token(line, option, tokens[index][1]) + prefix_len
        literal = _env_operand_single_quoted(line, option, operand_start)
        raw = raw[prefix_len:]
        last = _operand_last_token(tokens, index, line)
        # Read a fragmented command substitution as one complete source word.
        words = [raw] if last != index else _split_shell_words(option[2:])
        operand_index = _operand_after_redirections(tokens, line, last + 1)
        if (
            not literal
            and len(words) == 1
            and VANISHING_WORD.match(words[0])
            and GLUED_ONE_EXPANSION.match(raw)
            and operand_index < len(tokens)
            and tokens[operand_index][0] not in SHELL_OPERATORS
            and not IO_NUMBER.match(tokens[operand_index][0])
        ):
            return _split_shell_words(tokens[operand_index][0]), operand_index + 1, True
        return _split_shell_words(option[2:]), index + 1, not literal
    return None
