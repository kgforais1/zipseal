# Plan: shell scanner — module split, complexity, and remaining Bash gaps

Date: 2026-12-06
Status: in-progress
Linked: `TODO.md` (split `shell_scanner.py`, scanner long-tail), PR #43
Reviewed: seaglass-alpha-free, 2026-12-06 — verdict SOUND WITH CHANGES; all
corrections below are incorporated (see "Review changes").

## Why

`hooks/scripts/shell_scanner.py` enforces rule 4 of the `check-pins` hook: a
workflow `run:` block must not pin `pip-audit`, `pre-commit` or `zizmor`
inline through `uvx tool==x.y.z` or `uv tool run …`. It has grown to 999 lines
against a 1000-line hard cap, so no helper can be extracted, and CodeFactor
fails the PR with three complexity notices:

| Function | CodeFactor | Local ruff C901 | Line |
|---|---|---|---|
| `_consume_command_prefix` | 31 | 23 | 558 |
| `_try_inline_uv_invocation` | 16 | 11 | 655 |
| `_heredocs_opened_on_line` | 19 | 15 | 856 |

CodeFactor is not a merge gate (the PR is `MERGEABLE`/`UNSTABLE`, SonarCloud
passes), so this is hygiene plus real false-negative/false-positive fixes.
The split is the enabler: at 999 lines the file cannot absorb the helpers the
complexity refactor needs.

Verified gaps (each reproduced against real Bash 5.3 + a fake `uvx` that logs
its arguments, `PATH=<fake>:/usr/bin:/bin`):

| Input | Bash | Scanner |
|---|---|---|
| `timeout -k10 5 uvx zizmor==1.2.3` (also `-k 10`, `-sKILL`, `--kill-after=2`, `--foreground`, `-f`, `-p`, redirect before the duration) | runs | silent |
| `env -S 'nohup uvx zizmor==1.2.3'`, `env -S 'timeout 5 uvx …'`, `env -S "$X" timeout 5 uvx …` | runs | silent |
| `"env" uvx …`, `'nohup' …`, `"timeout" 5 …`, `"exec" …`, `"command" …`, `e"nv" …` | runs | silent |
| `env -S "--" 2>&1 exec uvx zizmor==1.2.3`, `env -- exec uvx …` | runs nothing | reports |
| `builtin uvx zizmor==1.2.3`, `builtin -- uvx …` | runs nothing | reports |
| `(( echo hi ); cat <<XX` … `XX` `)` | heredoc body is literal | reports the body |

## Constraints

- `shell_scanner.py` and every new module stay under the 1000-line hard cap;
  target under 600 each (`hooks/scripts/check_file_size.py`).
- Behavior matches real Bash. Every semantic change gets a pytest test and a
  real-Bash differential case, run on macOS BSD tools and, where the container
  is available, GNU coreutils.
- The hook keeps running as a plain script: `check_pins.py` adds its own
  directory to `sys.path` and imports `shell_scanner` by module name.
- `tests/` reaches the scanner only through `check_pins` (`_guard._…`), so the
  split needs no test changes beyond new cases.
- No external review bot is triggered. No merge.

## Ground truth (measured, not assumed)

- `builtin uvx …` and `builtin -- uvx …` do **not** run it; `builtin command
  uvx …`, `builtin exec uvx …`, `builtin -- command uvx …` do.
- `"builtin" uvx …` does not run it (and is currently silent).
- `env -S 'timeout 5 uvx …'` **does** run it: shell single quotes stop shell
  expansion, not `env -S` splitting. `env -S "'timeout 5 uvx …'"` does not
  (env's own quoting makes one word). `env -S '$X uvx …'` does not (`env`
  expands only `${VAR}`, not `$VAR`; that form stays out of scope).
- `env -- exec uvx …` and `env -S "--" 2>&1 exec uvx …` run nothing; `env -S
  "--" time uvx …` runs it (`/usr/bin/time` exists on both targets).
- `env -S "command uvx …"` is platform-dependent (`/usr/bin/command` exists on
  macOS, not Linux); the scanner reports, which is the conservative choice.
- `(( echo hi ); cat <<XX … XX )` is nested subshells; `;` inside a command
  substitution in real arithmetic is legal (`(( $(echo hi >&2; echo 1) + 1 ))`
  exits 0), so `;` alone does not prove subshells.
- `timeout` accepts `-k10`, `-sKILL`, `-k 10`, `-s KILL`, `--kill-after=2`,
  `--kill-after 2`, `--signal=KILL`, `--signal 2`, `--`, `-v`, `-f`, `-p`,
  `--foreground`, `--preserve-status`; it rejects `-k=10`, `-s=KILL`.

## Phase 1 — split the module

Mechanical move only: no logic edits, no renames, byte-identical bodies. Every
commit keeps `shell_scanner.py` under the hard cap. Measured code lines from an
AST scan of the current file (excluding import headers):

| New module | Contents | Code lines |
|---|---|---|
| `shell_lex.py` | `COMMENT_WORD_END`, `_quote_state_at`, `_physical_line_continues`, `_line_starts_shell_comment`, `_join_shell_command`, `_join_shell_continuations`, `_unquoted_comment_start`, `_sanitize_shell_comments`, `_tokenize_shell_attempt`, `_tokenize_shell`, `_is_punctuation_run`, `_split_operator_run` | 202 |
| `shell_heredoc.py` | `_skip_double_paren`, `_skip_test_bracket`, `_read_heredoc_delimiter`, `_heredocs_opened_on_line`, `_ends_with_active_backslash`, `_Heredoc` | 203 |
| `shell_env.py` | `_split_shell_words`, `_env_operand_single_quoted`, `GLUED_SEGMENT`, `GLUED_ONE_EXPANSION`, `OPTION_PREFIX`, `_operand_last_token`, `_env_split_words` | 112 |
| `shell_commands.py` | `_wrapper_leading_token`, `_wrapper_flag_operand_count`, `_collect_inline_tool_run_arguments`, `_skip_wrapper_options`, `_consume_command_prefix`, `_try_inline_uv_invocation`, `ENV_COMMAND_WORD`, `SHELL_KEYWORDS`, `SHELL_COMMAND_WRAPPERS`, `ENV_WRAPPER_FLAGS_*`, `COMMAND_WRAPPER_FLAGS_WITH_OPERAND`, `HEREDOC_DASH_OPERATOR` | 300 |
| `shell_scanner.py` | `_uvx_segments_from_line`, `_uvx_invocation_segments`, the five-name facade | 59 |

`shell_words.py` (346 lines) stays untouched. Imports per module: `shell_lex` ←
`re`, `shlex`, `PUNCTUATION_CHARS`, `SHELL_OPERATORS_BY_LENGTH`,
`_token_quoted`, `_token_backslash_leading`; `shell_heredoc` ← `NamedTuple`,
`_skip_quoted_text`; `shell_env` ← `re`, `shlex`, `ASSIGNMENT`, `IO_NUMBER`,
`SHELL_OPERATORS`, `STRICT_EXPANSION`, `VANISHING_WORD`, `_locate_token`,
`_operand_after_redirections`, `_word_source`; `shell_commands` ← the word
predicates it already uses.

Dependency direction: `shell_words` ← `shell_lex` ← {`shell_heredoc`,
`shell_commands`}; `shell_env` ← `shell_commands`; `shell_scanner` ← all. One
edge only between the new modules (`_skip_wrapper_options` → `_env_split_words`).

- [ ] Create the four modules and move the code verbatim.
- [ ] Keep the five-name facade in `shell_scanner.py`
      (`_heredocs_opened_on_line`, `_join_shell_continuations`,
      `_physical_line_continues`, `_unquoted_comment_start`,
      `_uvx_invocation_segments`), re-exported with `# noqa: F401`;
      `check_pins.py` unchanged.
- [ ] Add `shell_lex|shell_heredoc|shell_env|shell_commands` to the
      `check-pins` `files:` regex in `.pre-commit-config.yaml`, or edits to
      them stop triggering the hook.
- [ ] Update the module docstrings. `AGENTS.md` has only a directory-level
      `hooks/scripts/` line, so no layout edit is needed.
- [ ] Verify: `uv run pytest` (528), 21 hooks, seeds 21/55/99/7/2/3/4 MISS=0,
      `tmp/probe_r18.py`, `tmp/probe_r19.py` unchanged; `uvx ruff check
      --select C901` before/after shows the same six functions.

## Phase 2 — complexity

Behavior-preserving extractions. `uvx ruff check --select C901` is the local
proxy (CodeFactor's numbers differ; confirm on the push). The required final
shape is `_consume_command_prefix` under 10 and `_try_inline_uv_invocation` /
`_heredocs_opened_on_line` reduced; the helper functions must also stay under
10 or the finding just moves.

### `_consume_command_prefix` (23 → target ≤ 10)

- [ ] Extract `_prefix_from_expanded_word(tokens, line, index) -> int | None`
      with the **entire** `_token_expanded` block: `ENV_COMMAND_WORD`, `time`,
      `command`/`env`, `ASSIGNMENT`, both env flag sets, `-x=y`,
      `_expanded_word_vanishes`, and empty `LITERAL_EXPANDED_WORD`.
- [ ] Extract `_skip_redirection_token(tokens, line, index) -> int | None`
      covering the IO-number shift (`nxt`, `pos`, `glued`,
      `_token_backslash_leading`, `<`/`>`) **and** `_unquoted_redirection`
      **and** the `<<-` spaced-dash rule. `None` means "not a redirection", so
      the caller keeps its final `$`/backtick `_bare_expansion_word` check.
      Returning `int` alone cannot express the fallthrough, and leaving the
      IO-number arm behind keeps complexity at 12.
- [ ] Main keeps: quoted-source gate (with the double-quoted vanishing
      expansion), keyword, timeout, wrappers, assignment, the two helpers, and
      the final `$`/backtick check.

### `_try_inline_uv_invocation` (11 → target ≤ 10)

- [ ] Extract `_invocation_argument_index(tokens, line, index) -> int | None`
      returning the index where arguments start for the five spellings
      (`uv tool run`, `uvx`, bare source, glued word, suffix word).
- [ ] Extract `_index_after_word(tokens, line, index) -> int` for the two
      source-span walks; read `start = tokens[index][1]`, keep
      `word, begin = _word_span(...)` and test `begin < 0` (synthetic offsets
      are `-1`/`-2`/`-3`), then return `index + 1`.
- [ ] Main: one call, one `_collect_inline_tool_run_arguments`.
- [ ] Note: `_collect_inline_tool_run_arguments` (12) and
      `_skip_wrapper_options` (12) are above the local proxy but are *not*
      CodeFactor findings; leave them unless CodeFactor flags them after the
      push.

### `_heredocs_opened_on_line` (15 → target ≤ 10)

- [ ] Extract `_skip_group(line, index) -> tuple[int, bool]` covering
      backslash, quotes, `$((`, `((`, `[[`: returns the next offset and an
      `abandon` flag. The `((` arm stays inside this helper so Phase 7 changes
      one function, not the caller (the review's ordering objection).
- [ ] Extract `_heredoc_at(line, index) -> tuple[str, bool, bool, int] | None`:
      `<<<` rejection, `-` strip, delimiter read.
- [ ] Main loop: `while index < length`, one `_skip_group`, one `_heredoc_at`.

- [ ] CodeFactor: the three notices gone on the next push (verify after upload).

## Phase 3 — `timeout` option forms

`_consume_command_prefix` skips `timeout` with `index + 2` (one bare duration).
Real `timeout` parses its own options first.

- [ ] Harden `_locate_token` in `shell_words.py`: `if start < 0: return start`.
      `_env_split_words` can hand a synthetic `"2"` to
      `_operand_after_redirections`, which calls `_locate_token` with a
      negative start; today that reads `line[-1]`.
- [ ] Add `_skip_timeout_options(tokens, line, index) -> int`: at each slot
      stop on a command separator; skip redirections only when
      `_token_expanded(start)` is false; accept `-k`/`-s`/`--kill-after`/
      `--signal` with a separate operand, and `-k10`, `-sKILL`,
      `--kill-after=2`, `--signal=KILL` as one token; accept `-v`,
      `--verbose`, `-f`, `--foreground`, `-p`, `--preserve-status`; accept
      `--`; then consume exactly one duration word. Reject `-k=10`, `-s=KILL`
      and unknown options (stop, conservative-silent).
- [ ] Call it from the unquoted `timeout` branch.

Tests (`tests/test_check_pins.py`):

- [ ] `test_timeout_options_still_reach_the_command` — `-k 10 5`, `-k10 5`,
      `-s KILL 5`, `-sKILL 5`, `--kill-after=2 5`, `--signal=KILL 5`,
      `--foreground 5`, `-f 5`, `-p 5`, `-- 5`, redirect before the duration.
- [ ] `test_timeout_without_a_command_is_silent` — `timeout 5 echo uvx …`,
      `timeout 5`, `timeout -k`, `timeout -k 10`, `timeout --`.
- [ ] `test_timeout_stops_at_a_separator` — `timeout -k; uvx …` and
      `timeout 5; uvx …` report the pin after the `;`.

## Phase 4 — wrappers inside an `env -S` argument vector

Split words enter the token stream with synthetic offsets (`EXPANDED_WORD`,
`LITERAL_EXPANDED_WORD`) and reach the expanded branch, which handles `time`,
`command` and `env` but not `nohup`/`timeout`.

- [ ] In `_prefix_from_expanded_word`, add `nohup` (skip one word) and
      `timeout` (the Phase 3 skipper). Do **not** add `exec`/`builtin`: inside
      `env -S` they are binary names and no such binary exists.
- [ ] Remember the quoting levels: a shell-single-quoted operand is still
      split by `env` (`env -S 'timeout 5 uvx …'` runs it), while `env`'s own
      quoting keeps one word (`env -S "'timeout 5 uvx …'"` runs nothing).

Tests:

- [ ] `test_env_split_operand_follows_nohup_and_timeout` — `env -S "nohup uvx
      …"`, `env -S "timeout 5 uvx …"`, `env -S 'timeout 5 uvx …'`,
      `env -S "timeout -k10 5 uvx …"`, `env -S "$X" timeout 5 uvx …` all
      report.
- [ ] Negatives: `env -S "echo uvx …"`, `env -S "'timeout 5 uvx …'"`,
      `env -S '$X uvx …'` stay silent.

## Phase 5 — quoted wrapper names

A quoted literal still executes (`"env" uvx …` runs `uvx`); quoting suppresses
syntax interpretation, not command lookup. Lookup is case-sensitive: only the
lowercase names count (`"ENV"` is a missing binary).

- [ ] Add one shared dispatcher `_wrapper_prefix(tokens, line, index, name)`
      used by both the quoted and unquoted branches: `timeout` →
      `_skip_timeout_options`; `time` → the existing keyword routing (plus one
      optional `-p`/`--` for the external binary); `command`/`env`/`exec`/
      `nohup` → `_skip_wrapper_options`.
- [ ] Add `QUOTABLE_WRAPPERS = {"env", "exec", "command", "nohup", "timeout",
      "time"}`; route a quoted word whose source has no `$`/backtick and whose
      lowercased value is in the set. `builtin` is excluded.
- [ ] Keep the unquoted paths behaving exactly as today (the dispatcher is
      shared, not duplicated).

Tests:

- [ ] `test_quoted_wrapper_name_still_runs_the_command` — `"env" uvx …`,
      `'nohup' uvx …`, `"timeout" 5 uvx …`, `"exec" uvx …`, `"command" uvx
      …`, `"time" uvx …`, `e"nv" uvx …`.
- [ ] `test_quoted_non_wrapper_does_not_start_a_command` — `"echo" uvx …`,
      `"if" uvx …`, `"FOO=1" uvx …`, `"ENV" uvx …`, `"builtin" uvx …`.

## Phase 6 — `env`'s utility is a binary name; `builtin` is a restricted router

Two separate fixes:

- [ ] **`env` utility:** after `env`'s options end (plain `--` or first
      non-option), compute `utility = _operand_after_redirections(...)`. If the
      word is shell-only — `(SHELL_KEYWORDS - {"command", "env", "time"}) |
      {"exec", "builtin"}` — return `utility + 1` so later words are not a
      command position. `time` is a keyword but also `/usr/bin/time`, and
      `command`/`env` are real binaries on at least one target; keep all three
      routed, as today.
- [ ] In the split-`--` branch, skip redirections before choosing the tag
      (`_operand_after_redirections` instead of `index + 1`).
- [ ] **`builtin`:** do **not** remove it from `SHELL_COMMAND_WRAPPERS` —
      `builtin command uvx …` and `builtin exec uvx …` really run `uvx`. Add
      `_skip_builtin(tokens, line, index) -> int`: skip `builtin`, an optional
      `--`, then require the next word to be `command`, `exec`, or `builtin`
      (chained) and route it; any other word (`uvx`, a keyword, a non-builtin)
      ends the command position silently, which fixes `builtin uvx`.

Tests:

- [ ] `test_env_utility_is_a_binary_name` — `env -- exec uvx …`,
      `env -S "--" 2>&1 exec uvx …`, `env -- builtin uvx …`,
      `env -S "--" if uvx …` silent.
- [ ] `test_env_utility_keeps_real_wrappers` — `env -- time uvx …`,
      `env -S "--" timeout 5 uvx …`, `env uvx …` report.
- [ ] `test_builtin_only_reaches_builtins` — `builtin uvx …`,
      `builtin -- uvx …`, `builtin echo uvx …`, `"builtin" uvx …` silent;
      `builtin command uvx …`, `builtin exec uvx …`,
      `builtin -- command uvx …` report.

## Phase 7 — unclosed `((` that is really nested subshells

`_skip_double_paren` returns `None` for `(( echo hi ); cat <<XX`, so the line is
abandoned and its `<<XX` never opens a heredoc; the body is scanned as code.
`;` alone is not proof (it is legal inside `$()` in real arithmetic), so the
test must be a `;` at the group's own level, outside quotes, escapes, `$()` and
nested `$((…))`.

- [ ] Extend the `((` arm of `_skip_group`: while scanning for the closing
      `))`, record a top-level `;`. If the group balances, it is arithmetic.
      If it does not balance and a top-level `;` was seen, return
      `(index + 1, abandon=False)` so the scan continues and can open the
      heredoc; otherwise return abandon.
- [ ] Keep `$((…))` and `[[…]]` unchanged.

Tests:

- [ ] `test_nested_subshell_heredoc_body_is_literal` — the confirmed case
      reports nothing, and a real pin after the subshell reports.
- [ ] `test_semicolon_inside_a_command_substitution_is_still_arithmetic` —
      `(( $(echo hi >&2; echo 1) + 1 ))` followed by a pin still reports.
- [ ] `test_unclosed_arithmetic_still_abandons_the_line` — the existing
      multiline case stays green.
- [ ] `test_semicolon_after_double_paren_still_reports` — `((echo hi); uvx …)`.

## Verification (every phase, then once at the end)

- [ ] `uv run pytest` — 528 + new; `uv run pytest tests/test_check_pins.py
      tests/test_shell_words.py -q`. No scanner test is marked slow/gui, so the
      default deselection costs no coverage.
- [ ] `uv run --group ci pre-commit run --all-files` — 21 hooks.
- [ ] `uvx ruff check --select C901 hooks/scripts/` — before/after numbers for
      every changed function, including new helpers.
- [ ] Seeds 21/55/99/7/2/3/4: `uv run python tmp/fuzz_r10/fuzz10.py 4000
      <seed>` → MISS=0, CRASHES=0, and an EXTRA diff against the pre-phase
      output. The seven documented conservative deltas are:
      `2> $X uvx`, `2>*(glob) uvx`, `1<2 uvx`, `echo { uvx`, the `"uv uv"`
      family, `X=uvx; $X`, `"$X" uvx`.
- [ ] `tmp/probe_r18.py`, `tmp/probe_r19.py` and the ten
      `tmp/probe_redir{,2..10}.sh` batteries agree with Bash.
- [ ] macOS BSD and GNU coreutils both exercised for `timeout`, `time`,
      `command`, `env -S` (the forms differ).
- [ ] `wc -l hooks/scripts/*.py` — no module over 600.
- [ ] Aikido scan of the changed files is clean.
- [ ] `git status` clean; one Conventional Commit per phase (`refactor:` for
      1–2, `fix:` for 3–7) with a `CHANGELOG.dev.md` entry.

## Review and push

- [ ] Update `.context/handoff.md` with the phase state.
- [ ] Haiku reviews the finished series against the differential corpora.
- [ ] Log anything left in `TODO.md`, then push
      `git push origin HEAD:plan/ci-tool-groups` (fast-forward, never force).
- [ ] Confirm the PR head and CI; CodeFactor is the acceptance signal for
      Phase 2. Do not merge.

## Out of scope

- `env -S "command uvx …"`: macOS runs it through `/usr/bin/command`, Linux
  does not; the scanner reports (conservative).
- `env -S '${X} …'` with `X` exported: GNU `env` expands `${VAR}` itself; the
  scanner does not model env's own substitution. Documented, not changed.
- `"time" -f FMT` / `/usr/bin/time` options beyond a single `-p`/`--`.
- `&&`/`||` command lists, `case` arms, function bodies: documented
  conservative boundary since round 1.
- `shell_words.py` stays as is; it is under its cap and stable.

## Review changes (seaglass, 2026-12-06)

1. Phase 6 no longer treats every `SHELL_KEYWORDS` member as shell-only
   (`time` is a real binary) and no longer removes `builtin`; `builtin` became
   a restricted router so `builtin command/exec` keep reporting.
2. Phase 5 gained one shared dispatcher so quoted `"timeout"`/`"time"` reach
   the right handler; case sensitivity recorded.
3. Phase 4's "single-quoted operand is literal" claim was wrong: `env -S` still
   splits it. Tests flipped and the shell-vs-env quoting levels documented.
4. `_skip_redirection_token` returns `int | None`; the caller keeps the final
   `$`/backtick check; `_index_after_word` takes the token index.
5. `_skip_group` owns the `((` arm so Phase 7 does not collide with Phase 2.
6. Phase 7 requires a top-level `;`; `;` inside `$()` is legal arithmetic.
7. Phase 3 lists the accepted/rejected `timeout` forms exactly, plus separator
   stops and a `_locate_token` negative-offset guard.
8. Phase 1 moves `COMMENT_WORD_END`, records `_skip_quoted_text`, and drops the
   invented `AGENTS.md` layout edit.
9. Verification diffs EXTRA per phase and names the seven conservative deltas.
