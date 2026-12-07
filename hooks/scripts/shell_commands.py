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
        if start == ENV_COMMAND_WORD:
            return None
        if token in ("time",):
            return index + 1
        if token in ("command", "env"):
            return _skip_wrapper_options(tokens, line, index + 1, wrapper=token)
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
        if _expanded_word_vanishes(line, token, start):
            # An empty expansion vanishes after shell expansion, leaving the
            # next word as the command. Glued suffixes and pinned spellings
            # are not prefixes; literal single-quoted operands never expand.
            return index + 1
        if start == LITERAL_EXPANDED_WORD and token == "":
            # `env -S` drops empty fields, so the next word is the command.
            return index + 1
        return None
    # Quoted words are not shell prefixes, except a double-quoted expansion
    # that may vanish. Locate the token before checking its source quote.
    if _token_quoted(line, _locate_token(line, token, start)) and not (
        _word_source(line, token, start).startswith('"')
        and _bare_expansion_word(line, token, start)
    ):
        return None
    if token in SHELL_KEYWORDS:
        return index + 1
    if token.lower() in ("timeout",):
        return index + 2
    if token.lower() in SHELL_COMMAND_WRAPPERS:
        return _skip_wrapper_options(tokens, line, index + 1, wrapper=token.lower())
    if ASSIGNMENT.match(token):
        return index + 1
    nxt = tokens[index + 1] if index + 1 < len(tokens) else None
    if nxt is not None and IO_NUMBER.match(token):
        # An IO number counts only glued to its operator (`2>&1`); recorded
        # token offsets shift, so locate the digits in the source text: skip
        # any whitespace the record swallowed, then require the operator's
        # first character right after the digits. Bash lets a number prefix
        # only redirections starting with < or >, never `&>`.
        pos = next((i for i in range(start, len(line)) if not line[i].isspace()), start)
        glued = not line.startswith(token, pos) or line[pos + len(token) :].startswith(nxt[0])
        if glued and not _token_backslash_leading(line, pos) and nxt[0][:1] in ("<", ">"):
            index += 1
            token, start, _end = tokens[index]
    if _unquoted_redirection(token, line, start):
        index += 1
        if index < len(tokens):
            # `<<-` with a spaced delimiter tokenizes as `<<` plus a lone
            # `-`: the dash belongs to the operator, and the word after it is
            # the heredoc delimiter. (`<<-EOF` already merges dash and
            # delimiter into one token, which the plain skip handles.) When
            # the delimiter was quoted empty (`<<-""`), shlex merges it with
            # the dash into one `-` token whose source continues with a
            # quote; consuming a further word would eat the command, so the
            # dash is only consumed when the source after it separates.
            dash_pos = _locate_token(line, token, start)
            after_dash = line[dash_pos + 3 : dash_pos + 4]
            if (
                token == HEREDOC_DASH_OPERATOR
                and tokens[index][0] == "-"
                and line.startswith("<<-", dash_pos)
                and (not after_dash or after_dash.isspace() or after_dash in SHELL_OPERATORS)
            ):
                index += 1
            index += 1
        return index
    if token.startswith(("$", "`")) and _bare_expansion_word(line, token, start):
        # An unset variable or an empty command substitution vanishes at run
        # time (`$X uvx …`, `&grave;true&grave; uvx …`), so the word after it
        # may still be the command. A glued suffix (`$X-1`, `$X""`, a
        # backtick word plus `x`) is a different word that Bash fails to
        # run. The report is conservative.
        return index + 1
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
    # A quoted executable name still executes (`"uv" tool run …`), so a
    # quote never hides this invocation.
    if (
        token.lower() == "uv"
        and index + 2 < len(tokens)
        and tokens[index + 1][0].lower() == "tool"
        and tokens[index + 2][0].lower() == "run"
    ):
        # A quoted `uv` still executes (`"uv" tool run …`), so quoting does
        # not hide this invocation.
        index += 3
        run_args, index = _collect_inline_tool_run_arguments(tokens, line, index)
        return run_args, index
    if token.lower() == "uvx":
        index += 1
        run_args, index = _collect_inline_tool_run_arguments(tokens, line, index)
        return run_args, index
    if _bare_uvx_source(line, token, start):
        # A spelling Bash resolves to the pinned command: `uvx`, `$"uvx"`,
        # `$'uvx'`, `"uvx"$''`.
        index += 1
        run_args, index = _collect_inline_tool_run_arguments(tokens, line, index)
        return run_args, index
    if token.startswith(("$", "`")) and _glued_uvx_word(line, token, start):
        # `$X"uvx"`, "`true`uvx": the expansion can be empty, so the word
        # itself may run the pinned command. Treat it as the invocation and
        # collect the words after the whole word.
        word, begin = _word_span(line, token, start)
        end = begin + len(word)
        # Token spans carry the same one-character shift, so a token that
        # straddles the word end is still inside it. A synthetic word (an
        # inserted `env -S` word, a negative offset) has no source position,
        # so it is a single token: the words after it are the arguments.
        if begin < 0:
            index += 1
        else:
            end = begin + len(word)
            while index < len(tokens) and tokens[index][1] <= end:
                index += 1
        run_args, index = _collect_inline_tool_run_arguments(tokens, line, index)
        return run_args, index
    if _suffix_uvx_word(line, token, start):
        # `uvx$X`, "uvx$(true)": the pinned command itself with a vanishing
        # expansion glued after it, so the word is the invocation. A command
        # substitution inside it splits the token stream, so the tokens that
        # lie inside the word source are stepped over first.
        word, begin = _word_span(line, token, start)
        end = begin + len(word)
        if begin < 0:
            index += 1
        else:
            end = begin + len(word)
            while index < len(tokens) and tokens[index][1] <= end:
                index += 1
        run_args, index = _collect_inline_tool_run_arguments(tokens, line, index)
        return run_args, index
    return None
