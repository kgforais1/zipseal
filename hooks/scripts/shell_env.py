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
    ASSIGNMENT,
    EXPANDED_WORD,
    IO_NUMBER,
    LITERAL_EXPANDED_WORD,
    SHELL_KEYWORDS,
    SHELL_OPERATORS,
    STRICT_EXPANSION,
    VANISHING_WORD,
    _locate_token,
    _operand_after_redirections,
    _skip_vanishing_word,
    _word_source,
)

ENV_SPACE_ESCAPE = re.compile(r"(?<!\\)\\_")


def _split_shell_words(value: str) -> list[str]:
    r"""Split a shell word list the way `env -S` does.

    GNU `env -S` treats an unescaped `\_` as a separator; `shlex` would keep
    the underscore attached to the word (`uvx\_zizmor==1.2.3`).
    """
    prepared = ENV_SPACE_ESCAPE.sub(" ", value)
    try:
        return shlex.split(prepared)
    except ValueError:
        return prepared.split()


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
        if prefix is None:
            # Quote characters can precede the option without changing its
            # value (`""-Sx`); split the value after the option instead.
            return _split_shell_words(option[2:]), index + 1, True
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


ENV_WRAPPER_FLAGS_WITH_OPERAND = frozenset(
    {"-u", "-C", "-P", "-a", "--unset", "--chdir", "--argv0"}
)

ENV_WRAPPER_FLAGS_NO_OPERAND = frozenset({"-i", "-0", "-v", "--ignore-environment", "--null"})

ENV_END_OF_OPTIONS = "--"

# A shell-only word in env's argv is not a binary. The marker stops the scan
# from reading it as a keyword or wrapper and ends the command position.
ENV_COMMAND_WORD = -3

# After `env`'s options, a word is the binary `env` execs. These names are not
# binaries (or are the shell forms of one), so they cannot be the command.
SHELL_ONLY_AFTER_ENV = (SHELL_KEYWORDS - {"command", "env", "time"}) | {"exec", "builtin"}


def _env_step_before_options(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
) -> int | None:
    """Return the index after a vanished word or a redirection in env's argv."""
    vanished = _skip_vanishing_word(tokens, line, index)
    if vanished is not None:
        return vanished
    after_redirections = _operand_after_redirections(tokens, line, index)
    return None if after_redirections == index else after_redirections


def _env_split_tokens(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
) -> bool:
    """Replace an `env -S` option and its operand with the split words."""
    split = _env_split_words(tokens[index][0], tokens, index, line)
    if split is None:
        return False
    words, next_index, expandable = split
    # The split words become the command, so they take the place of the option
    # and its operand in the token stream. They are an argument vector: `env`
    # runs them, the shell never parses them, so they carry no source offset.
    # A single-quoted operand was never expanded, so its words stay literal.
    offset = EXPANDED_WORD if expandable else LITERAL_EXPANDED_WORD
    tokens[index:next_index] = [(word, offset, offset) for word in words]
    return True


def _env_end_of_options(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
    assignment_seen: bool,
) -> int:
    """Handle `--` in env's argv.

    `--` ends env's options whether it was split out of the operand or written
    plainly; the next word is the utility. After an assignment, though, env has
    already left its options and `--` is the command name it tries to exec.
    """
    if assignment_seen:
        return _env_utility_index(tokens, line, index, options_ended=True)
    return _env_utility_index(tokens, line, index + 1, options_ended=True)


def _env_utility_index(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
    *,
    options_ended: bool,
) -> int:
    """Return the index of `env`'s utility word.

    After `env`'s own options end, the next word is the `argv[0]` that `env`
    execs, once assignments and shell redirections are skipped. A shell-only
    name is not a binary, and after `--` an option-looking word is not an
    option either, so neither can be the command: the scan tags it so a later
    pinned word is not read as one.
    """
    skipped_assignment = False
    while index < len(tokens):
        if ASSIGNMENT.match(tokens[index][0]):
            index += 1
            skipped_assignment = True
            continue
        skipped = _operand_after_redirections(tokens, line, index)
        if skipped != index:
            index = skipped
            continue
        break
    if index >= len(tokens):
        return index
    word, _word_start, end = tokens[index]
    if word == ENV_END_OF_OPTIONS and not options_ended and not skipped_assignment:
        # A redirection can sit between the option that ended the split and
        # the `--` (`env -S '' 2>/dev/null -- uvx …`).
        return _env_utility_index(tokens, line, index + 1, options_ended=True)
    if word in SHELL_ONLY_AFTER_ENV or (options_ended and word.startswith("-")):
        tokens[index] = (word, ENV_COMMAND_WORD, end)
    return index


def _env_option_word_skip(token: str) -> int:
    """Return how many words an `env -S` option word consumes."""
    if token in ENV_WRAPPER_FLAGS_WITH_OPERAND:
        return 2
    if token in ENV_WRAPPER_FLAGS_NO_OPERAND or (token.startswith("-") and "=" in token):
        return 1
    return 0


def _nested_split_words(tokens: list[tuple[str, int, int]], index: int) -> int | None:
    """Split a split-option word inside an `env -S` vector, in place.

    `env -S` parses the words it created as its own argv, so a `-S` inside the
    vector splits its next operand again (`env -S "-S uvx …"`). Returns the
    index to resume at (the replacement may be empty), or `None` when the word
    is not a split option.
    """
    token = tokens[index][0]
    if token in ("-S", "--split-string"):
        if index + 1 >= len(tokens):
            return None
        words = _split_shell_words(tokens[index + 1][0])
        tokens[index : index + 2] = [(word, EXPANDED_WORD, EXPANDED_WORD) for word in words]
        return index
    if token.startswith("--split-string="):
        words = _split_shell_words(token.split("=", 1)[1])
    elif token.startswith("-S") and len(token) > 2:
        words = _split_shell_words(token[2:])
    else:
        return None
    tokens[index : index + 1] = [(word, EXPANDED_WORD, EXPANDED_WORD) for word in words]
    return index
