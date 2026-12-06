#!/usr/bin/env python3
"""Decide what a workflow `run:` block really executes.

This is the shell-scanning half of the pin guard (`check_pins.py`): it joins
continuations, skips comments and here-document bodies, tokenizes the way
`shlex` plus Bash read a line, and returns the argument segments of every
`uvx` / `uv tool run` invocation that sits at a command position. It is a
heuristic and fails closed on constructs it cannot parse. The pin policy
rules live in `check_pins.py`.
"""

from __future__ import annotations

import re
import shlex
from typing import NamedTuple

# A shell comment begins at an unquoted `#` that starts a word: at the start
# of a command or after whitespace or a command separator. `$#` and a URL
# fragment inside a word are not comments.
COMMENT_WORD_END = " \t\r\n;()<>|&"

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
# An expansion that can vanish: a variable, a positional parameter `$1`-`$9`,
# `$@` or `$*`, `${X}` with an optional empty default, or a backtick
# substitution. `$?`, `$#`, `$0`, `$$` and `${#X}` never vanish: they expand
# to a number or a program name, so a word that glues to them cannot run, and
# a quoted default keeps a word that survives.
VANISHING_EXPANSION = r"\$[A-Za-z_]\w*|\$[1-9]|\$[@*]|\$\{(?!#)[^}\"']*\}|`[^`]+`"
VANISHING_WORD = re.compile(rf"\A(?:{VANISHING_EXPANSION})\Z")
# A word that is expansions and adjacent quotes only: the word may vanish at
# run time when every expansion is empty. A glued suffix (`$X-1`, `$X""`) is
# a different word that Bash fails to run.
EXPANSION_WORD = re.compile(rf"\A\"?(?:{VANISHING_EXPANSION})+\"?\Z")
# `uvx` spelled with quotes or escapes between the letters: `u'v'x` is one
# word spelling `uvx`, and `$X\uvx` glues an escaped letter onto it.
UVX_SPELLING = r"[\"'\\]*u[\"'\\]*v[\"'\\]*x[\"'\\]*"
# A vanishing expansion glued to a literal `uvx`: `$X"uvx"`, "`true`uvx". The
# expansion can be empty, so the word itself may run the pinned command.
GLUED_UVX_WORD = re.compile(rf"\A\"?(?:{VANISHING_EXPANSION})+{UVX_SPELLING}\Z")
# The pinned command itself, optionally quoted, with a vanishing expansion
# glued after it: `uvx$X` is `uvx` when `X` is unset. The expansion may
# repeat and quotes or escapes may sit between and around the parts.
SUFFIX_UVX_WORD = re.compile(
    rf"\A{UVX_SPELLING}(?:[\"'\\]?(?:{VANISHING_EXPANSION})[\"'\\]?)*[\"'\\]*\Z"
)
# Source offset of a word that came from an expanded `env -S` operand. Such a
# word is an argument vector entry, not shell syntax.
EXPANDED_WORD = -1
# Source offset of a word from a single-quoted `env -S` operand: the shell
# never expanded it, so it is an ordinary literal word.
LITERAL_EXPANDED_WORD = -2
# `<<-` with a spaced delimiter: the dash token that belongs to the operator.
HEREDOC_DASH_OPERATOR = "<<"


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


def _word_source(line: str, token: str, start: int) -> str:
    """Return the word's source text around its located position.

    Recorded offsets shift by one when the previous token ended without
    whitespace, because `shlex` consumed that character as its lookahead, and
    a leading space is skipped inside the record, so the word is widened
    both ways from the located position: whitespace is skipped forward, then
    the walk continues back over word characters to the word's start. Braces
    are word characters here (`${X}` is one variable word). A synthetic word
    (an inserted `env -S` word, a negative offset) has no source position.
    """
    if start < 0:
        return token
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
        if line[end] in "'\"":
            # A quoted run is part of one word, even when it holds an
            # operator character: advance past the closing quote.
            end = _skip_quoted_text(line, end + 1, line[end])
        elif line[end].isspace() or (line[end] in SHELL_OPERATORS and line[end] not in "{}"):
            break
        else:
            end += 1
    return line[begin:end]


def _bare_expansion_word(line: str, token: str, start: int) -> bool:
    """True for a word that is exactly one expansion, optionally double-quoted.

    Double quotes expand, so `"$X"` may vanish at run time (an unset `X`
    leaves an empty word that cannot run, but `X=env` runs the next word
    through env). A glued suffix (`$X-1`, `$X""`, a backtick word plus `x`)
    forms a different word that Bash fails to run. Single quotes and an
    escaped dollar never expand.
    """
    return EXPANSION_WORD.match(_word_source(line, token, start)) is not None


def _glued_uvx_word(line: str, token: str, start: int) -> bool:
    """True for a vanishing expansion glued to a literal `uvx`.

    `$X"uvx"`, "`true`uvx" and `${X}uvx` all run the pinned command when the
    expansion is empty, so the word itself may be the pinned invocation.
    """
    return GLUED_UVX_WORD.match(_word_source(line, token, start)) is not None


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
    if line[at : at + 1] in ("'", '"'):
        # Single quotes never expand; an escaped dollar inside double quotes
        # is literal too.
        return line[at] == "'" or line[at + 1 : at + 2] == "\\"
    return False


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
        literal = _env_operand_single_quoted(line, option, operand_start)
        return _split_shell_words(tokens[index + 1][0]), index + 2, not literal
    if option.startswith("--split-string="):
        operand_start = _locate_token(line, option, tokens[index][1]) + len("--split-string=")
        literal = _env_operand_single_quoted(line, option, operand_start)
        return _split_shell_words(option.split("=", 1)[1]), index + 1, not literal
    if option.startswith("-S") and len(option) > 2:
        operand_start = _locate_token(line, option, tokens[index][1]) + 2
        literal = _env_operand_single_quoted(line, option, operand_start)
        return _split_shell_words(option[2:]), index + 1, not literal
    return None


def _collect_inline_tool_run_arguments(
    tokens: list[tuple[str, int, int]],
    line: str,
    index: int,
) -> tuple[list[str], int]:
    collected: list[str] = []
    while index < len(tokens):
        argument, argument_start, _argument_end = tokens[index]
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
        if start == EXPANDED_WORD and token.startswith(("$", "`")) and VANISHING_WORD.match(token):
            # `env -S "$X uvx …"`: the shell expands `$X` inside the double
            # quotes before `env` splits the string, and an empty
            # substitution vanishes, so the next word may still be the
            # command. Only a whole variable name vanishes (`$X-1` and `$$`
            # name programs that cannot run) and a single-quoted operand was
            # never expanded at all.
            return index + 1
        return None
    # A quoted word is never a keyword, wrapper, assignment or redirection.
    # The record may sit one character late, so check the located position.
    # A double-quoted bare expansion (`"$X"`) still may vanish, so it is not
    # treated as an ordinary quoted command word.
    if _token_quoted(line, _locate_token(line, token, start)) and not (
        _word_source(line, token, start).startswith('"')
        and _bare_expansion_word(line, token, start)
    ):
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
    if token.startswith(("$", "`")) and _glued_uvx_word(line, token, start):
        # `$X"uvx"`, "`true`uvx": the expansion can be empty, so the word
        # itself may run the pinned command. Treat it as the invocation and
        # collect the words after it.
        index += 1
        run_args, index = _collect_inline_tool_run_arguments(tokens, line, index)
        return run_args, index
    if token[:3].lower() == "uvx" and _suffix_uvx_word(line, token, start):
        # `uvx$X`: the pinned command itself with a vanishing expansion glued
        # after it. Same conservative treatment.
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
