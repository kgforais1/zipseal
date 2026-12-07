#!/usr/bin/env python3
"""Decide when a word is a shell prefix and when it runs a command.

The command-position half of `shell_scanner.py`: keywords, assignments, the
`env` / `time` / `command` / `exec` / `nohup` wrappers, and the five spellings
of a `uvx` or `uv tool run` invocation.
"""

from __future__ import annotations

from shell_env import _env_split_words
from shell_words import (
    ASSIGNMENT,
    EXPANDED_WORD,
    IO_NUMBER,
    LITERAL_EXPANDED_WORD,
    SHELL_OPERATORS,
    _bare_expansion_word,
    _bare_uvx_source,
    _expanded_word_vanishes,
    _glued_uvx_word,
    _locate_token,
    _operand_after_redirections,
    _plain_utility_word,
    _suffix_uvx_word,
    _token_backslash_leading,
    _token_expanded,
    _token_quoted,
    _unquoted_command_separator,
    _unquoted_redirection,
    _word_source,
    _word_span,
)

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

SHELL_COMMAND_WRAPPERS = frozenset({"command", "env", "exec", "builtin", "nohup"})

ENV_WRAPPER_FLAGS_WITH_OPERAND = frozenset({"-u", "-C", "-P"})

ENV_WRAPPER_FLAGS_NO_OPERAND = frozenset({"-i", "-0", "-v", "--ignore-environment", "--null"})

# A synthetic option-looking word after `--` is env's command, not an option.
ENV_COMMAND_WORD = -3

COMMAND_WRAPPER_FLAGS_WITH_OPERAND: frozenset[str] = frozenset()

HEREDOC_DASH_OPERATOR = "<<"

TIMEOUT_END_OF_OPTIONS = "--"

TIMEOUT_OPTIONS_WITH_OPERAND = frozenset({"-k", "-s", "--kill-after", "--signal"})

TIMEOUT_OPTIONS_WITHOUT_OPERAND = frozenset(
    {"-v", "--verbose", "-f", "--foreground", "-p", "--preserve-status"}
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
    if name == "exec" and flag == "-a":
        return 1
    return 0


def _collect_inline_tool_run_arguments(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
) -> tuple[list[str], int]:
    collected: list[str] = []
    while index < len(tokens):
        argument, argument_start, _argument_end = tokens[index]
        # An unquoted substitution that expands to nothing removes its word,
        # so the words after it are still the arguments (`uvx $(true)
        # zizmor==1.2.3` runs the pinned command). A backtick substitution is
        # one token; `$( … )` arrives as the operator tokens.
        if argument == "$" and index + 1 < len(tokens) and tokens[index + 1][0] == "(":
            index += 1  # the dollar
            depth = 0
            while index < len(tokens):
                depth += tokens[index][0].count("(") - tokens[index][0].count(")")
                index += 1
                if depth <= 0:
                    break
            continue
        if argument[:1] == "`" and argument[-1:] == "`" and len(argument) > 1:
            index += 1
            continue
        if argument == "(" and collected and collected[-1].endswith("$"):
            # A command substitution glued to the previous word: it expands
            # to nothing more often than not, so the words after it are still
            # the arguments.
            depth = 0
            while index < len(tokens):
                depth += tokens[index][0].count("(") - tokens[index][0].count(")")
                index += 1
                if depth <= 0:
                    break
            continue
        # A brace is an ordinary argument word to a running command (`uvx }
        # zizmor==1` still runs the pin); only real separators end it.
        if _unquoted_command_separator(argument, line, argument_start) and argument not in (
            "{",
            "}",
        ):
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
            if wrapper == "env" and option == "--":
                # A split -- ends env's options; the next word is the utility.
                command_index = index + 1
                while command_index < len(tokens) and ASSIGNMENT.match(tokens[command_index][0]):
                    command_index += 1
                if command_index < len(tokens):
                    command, command_start, end = tokens[command_index]
                    if _plain_utility_word(line, command, command_start) and command not in (
                        "command",
                        "env",
                        "time",
                    ):
                        tokens[command_index] = (command, ENV_COMMAND_WORD, end)
                return command_index
            if _expanded_word_vanishes(line, option, option_start):
                index += 1
                continue
            break
        if _unquoted_command_separator(option, line, option_start):
            break
        if not _wrapper_leading_token(option):
            break
        if wrapper == "env":
            split = _env_split_words(option, tokens, index, line)
            if split is not None:
                words, next_index, expandable = split
                # The split words become the command, so they take the place of
                # the option and its operand in the token stream. They are an
                # argument vector: `env` runs them, the shell never parses
                # them, so they carry no source offset. A single-quoted
                # operand was never expanded, so its words stay literal.
                offset = EXPANDED_WORD if expandable else LITERAL_EXPANDED_WORD
                tokens[index:next_index] = [(word, offset, offset) for word in words]
                continue
        operands = _wrapper_flag_operand_count(wrapper, option)
        index += 1
        index += operands
    return index


def _quoted_word_is_prefix(line: str, token: str, start: int) -> bool:
    """True when a quoted word may still act as a shell prefix.

    Quoting blocks syntax interpretation, with one exception: a double-quoted
    expansion can vanish (`"$X" uvx …`), leaving the next word as the command.
    """
    if not _token_quoted(line, _locate_token(line, token, start)):
        return True
    return _word_source(line, token, start).startswith('"') and _bare_expansion_word(
        line, token, start
    )


def _env_option_word_skip(token: str) -> int:
    """Return how many words an `env -S` option word consumes."""
    if token in ENV_WRAPPER_FLAGS_WITH_OPERAND:
        return 2
    if token in ENV_WRAPPER_FLAGS_NO_OPERAND or (token.startswith("-") and "=" in token):
        return 1
    return 0


def _expanded_wrapper_skip(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
    token: str,
) -> int | None:
    """Return the next index for a wrapper inside an `env -S` word vector.

    The split words are an argument vector, so a real binary among them still
    wraps the command: `env -S "nohup uvx …"` runs the pin. `exec` and
    `builtin` are binary names here, and no such binary exists.
    """
    if token in ("time",):
        return index + 1
    if token in ("command", "env"):
        return _skip_wrapper_options(tokens, line, index + 1, wrapper=token)
    if token.lower() in ("nohup",):
        return index + 1
    if token.lower() in ("timeout",):
        return _skip_timeout_options(tokens, line, index + 1)
    return None


def _prefix_from_expanded_word(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
) -> int | None:
    """Advance past a word that came from an expanded `env -S` operand."""
    token, start, _end = tokens[index]
    if start == ENV_COMMAND_WORD:
        return None
    wrapper = _expanded_wrapper_skip(tokens, line, index, token)
    if wrapper is not None:
        return wrapper
    # An expanded `env -S` word is an argument vector entry, not shell
    # syntax. `env` still reads its own options, assignments and flag
    # operands before the utility, so skip those to reach the command word.
    if ASSIGNMENT.match(token):
        return index + 1
    skip = _env_option_word_skip(token)
    if skip:
        return index + skip
    if _expanded_word_vanishes(line, token, start):
        # An empty expansion vanishes after shell expansion, leaving the
        # next word as the command. Glued suffixes and pinned spellings
        # are not prefixes; literal single-quoted operands never expand.
        return index + 1
    if start == LITERAL_EXPANDED_WORD and token == "":
        # `env -S` drops empty fields, so the next word is the command.
        return index + 1
    return None


def _redirection_start(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
) -> tuple[int, str, int]:
    """Return the redirection operator's index, value and source offset.

    An IO number counts only glued to its operator (`2>&1`), so it is folded
    into the operator here.
    """
    token, start, _end = tokens[index]
    nxt = tokens[index + 1] if index + 1 < len(tokens) else None
    if nxt is None or not IO_NUMBER.match(token):
        return index, token, start
    # Recorded token offsets shift, so locate the digits in the source text:
    # skip any whitespace the record swallowed, then require the operator's
    # first character right after the digits. Bash lets a number prefix only
    # redirections starting with < or >, never `&>`.
    pos = next((i for i in range(start, len(line)) if not line[i].isspace()), start)
    glued = not line.startswith(token, pos) or line[pos + len(token) :].startswith(nxt[0])
    if not glued or _token_backslash_leading(line, pos) or nxt[0][:1] not in ("<", ">"):
        return index, token, start
    following = tokens[index + 1]
    return index + 1, following[0], following[1]


def _skip_heredoc_dash(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
    token: str,
    start: int,
) -> int:
    """Consume `<<-`'s spaced dash word, then the delimiter after it.

    `<<-` with a spaced delimiter tokenizes as `<<` plus a lone `-`: the dash
    belongs to the operator, and the word after it is the heredoc delimiter.
    (`<<-EOF` already merges dash and delimiter into one token, which the plain
    skip handles.) When the delimiter was quoted empty (`<<-""`), shlex merges
    it with the dash into one `-` token whose source continues with a quote;
    consuming a further word would eat the command, so the dash is only
    consumed when the source after it separates.
    """
    dash_pos = _locate_token(line, token, start)
    after_dash = line[dash_pos + 3 : dash_pos + 4]
    separates = not after_dash or after_dash.isspace() or after_dash in SHELL_OPERATORS
    if (
        token == HEREDOC_DASH_OPERATOR
        and tokens[index][0] == "-"
        and line.startswith("<<-", dash_pos)
        and separates
    ):
        index += 1
    return index + 1


def _skip_redirection_token(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
) -> int | None:
    """Return the index after a leading redirection, or `None` for none.

    `None` lets the caller keep checking the same word for a vanishing
    expansion.
    """
    index, token, start = _redirection_start(tokens, line, index)
    if not _unquoted_redirection(token, line, start):
        return None
    index += 1
    if index < len(tokens):
        return _skip_heredoc_dash(tokens, line, index, token, start)
    return index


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
        words = _timeout_option_words(token)
        if words:
            if words == 2 and _timeout_operand_is_missing(tokens, line, index):
                return index
            index += words
            continue
        if token.startswith("-") and len(token) > 1:
            return index
        return index + 1
    return index


def _prefix_word_skip(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
    token: str,
) -> int | None:
    """Return the next index for a keyword, `timeout` or a wrapper word."""
    if token in SHELL_KEYWORDS:
        return index + 1
    if token.lower() in ("timeout",):
        return _skip_timeout_options(tokens, line, index + 1)
    if token.lower() in SHELL_COMMAND_WRAPPERS:
        return _skip_wrapper_options(tokens, line, index + 1, wrapper=token.lower())
    return None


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
        return _prefix_from_expanded_word(tokens, line, index)
    if not _quoted_word_is_prefix(line, token, start):
        return None
    prefix = _prefix_word_skip(tokens, line, index, token)
    if prefix is not None:
        return prefix
    if ASSIGNMENT.match(token):
        return index + 1
    redirection = _skip_redirection_token(tokens, line, index)
    if redirection is not None:
        return redirection
    if token.startswith(("$", "`")) and _bare_expansion_word(line, token, start):
        # An unset variable or an empty command substitution vanishes at run
        # time (`$X uvx …`, `&grave;true&grave; uvx …`), so the word after it
        # may still be the command. A glued suffix (`$X-1`, `$X""`, a
        # backtick word plus `x`) is a different word that Bash fails to
        # run. The report is conservative.
        return index + 1
    return None


def _index_after_word(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
) -> int:
    """Return the index after the source word that `tokens[index]` starts."""
    token, start, _end = tokens[index]
    word, begin = _word_span(line, token, start)
    if begin < 0:
        # A synthetic word (an inserted `env -S` word, a negative offset)
        # has no source position, so it is a single token: the words after
        # it are the arguments.
        return index + 1
    end = begin + len(word)
    # Token spans carry the same one-character shift, so a token that
    # straddles the word end is still inside it.
    while index < len(tokens) and tokens[index][1] <= end:
        index += 1
    return index


def _invocation_argument_index(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
) -> int | None:
    """Return where a `uvx` / `uv tool run` invocation's arguments start."""
    token, start, _end = tokens[index]
    # A quoted executable name still executes (`"uv" tool run …`), so a
    # quote never hides this invocation.
    if (
        token.lower() == "uv"
        and index + 2 < len(tokens)
        and tokens[index + 1][0].lower() == "tool"
        and tokens[index + 2][0].lower() == "run"
    ):
        return index + 3
    if token.lower() == "uvx":
        return index + 1
    if _bare_uvx_source(line, token, start):
        # A spelling Bash resolves to the pinned command: `uvx`, `$"uvx"`,
        # `$'uvx'`, `"uvx"$''`.
        return index + 1
    if token.startswith(("$", "`")) and _glued_uvx_word(line, token, start):
        # `$X"uvx"`, "`true`uvx": the expansion can be empty, so the word
        # itself may run the pinned command. Treat it as the invocation and
        # collect the words after the whole word.
        return _index_after_word(tokens, line, index)
    if _suffix_uvx_word(line, token, start):
        # `uvx$X`, "uvx$(true)": the pinned command itself with a vanishing
        # expansion glued after it, so the word is the invocation. A command
        # substitution inside it splits the token stream, so the tokens that
        # lie inside the word source are stepped over first.
        return _index_after_word(tokens, line, index)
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
    arguments = _invocation_argument_index(tokens, line, index)
    if arguments is None:
        return None
    run_args, index = _collect_inline_tool_run_arguments(tokens, line, arguments)
    return run_args, index
