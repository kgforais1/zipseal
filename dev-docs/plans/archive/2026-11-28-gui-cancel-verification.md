# Plan: Cancel a GUI run during verification

Date: 2026-11-28
Status: complete
Linked: `TODO.md` item "Let a GUI cancel land while a part is being verified"

## Goal

Make the GUI's Cancel button take effect while a part is being verified, and
show how much of the part has been checked. Today verification runs from one
`Progress` event to the next with no intermediate callback, so a cancel waits
for the whole part to decrypt. A large part can take long enough that the
window appears frozen.

The archive format, success criteria, publication rules and CLI output do not
change. This is a progress and cancellation hook, not a change to
verification.

## Current behavior

`pipeline.write_archive` writes every part, emits `Progress.verifying(parts)`,
then loops over the parts:

```python
verify_part(r.path, password, r.records, inner=inner)
progress.part_verified(number, size)
```

`verify_part` streams the decrypted entries through `_check_entries`, which
hashes each plaintext chunk, but it has no callback. The GUI's
`_QueueProgress` only checks its cancel event in `part_started`,
`bytes_written`, `verifying` and `part_verified`. A cancel therefore lands
only after the current part has finished decrypting and the structural check
in `zipcheck.py` has returned. `SPEC.md` §5.1 records this: "Verifying a part
reports no progress until the part is done, so a cancel there waits for it."

The CLI's `_TtyProgress` prints one line per part while writing and one line
before verification starts; `part_verified` is silent. It has no cancel
mechanism, and its output must stay the same.

## Decisions

### 1. One new `Progress` event for verification

Add this method to the `Progress` protocol:

```python
def part_verifying(self, number: int, verified: int, total: int) -> None:
    """Part `number` is being decrypted; `verified` of its plaintext bytes
    have been hashed so far. Called once with 0 at the start of each part,
    once per non-empty plaintext chunk, then exactly once with
    `verified == total`. The terminal value may equal the last chunk's
    value; the sequence is nondecreasing, not strictly increasing."""
```

`verified` counts plaintext bytes already fed to the SHA-256 check, and
`total` is `sum(r.size for r in records)`. For `--hide-names`, these are the
inner zip's entry sizes, not the outer file's size. Both are exact and need
no new file reads.

The method carries only a part number and byte counts. It never carries a
file name, archive path, password or file content. That matches the existing
`Progress` rule in `progress.py`.

Every part gets its own initial `(number, 0, total)` and terminal
`(number, total, total)` call, including a zero-byte part where both values
are 0. The initial call checks cancellation before any entry data is
consumed. The terminal call marks the end of the entry-data check, after the member
loop and the entry-count check, and checks cancellation before the structural
check. When the last chunk reaches
`total`, the terminal value repeats it, so callers must not require strictly
increasing values across the whole sequence.

### 2. Hook in the consumer, not inside `stream_unzip`

Call `part_verifying` from `_check_entries`, where each plaintext chunk is
hashed, rather than from `_file_chunks` or from a generator passed into
`stream_unzip`. The GUI's cancel implementation raises `Cancelled`; raising
from the consumer loop cannot be swallowed by `stream_unzip`'s internals. It
also means the exception propagates straight out of `verify_part`, through
`write_archive`'s existing `finally: out.cleanup()`, and the GUI maps it to
`Stopped` exactly as it does for a cancel during writing.

`_check_entries` gets optional `progress` and `number` arguments. `verify_part`
gets keyword-only `progress: Progress | None = None` and `number: int = 0`, so
every existing direct caller keeps working. `pipeline.write_archive` passes the
same progress object it already has and the 1-based part number.

`_verify_inner` forwards both values to `_check_entries`, so `--hide-names`
gets the same progress and cancellation behavior without a second code path.

### 3. GUI event shape and status line

`ProgressUpdate` gains a trailing `total: int = 0` field, so existing
three-argument constructions keep working. Its `phase` comment gains
`"verify"`, and its `value` comment says "bytes hashed" for that phase.
`_QueueProgress.part_verifying`:

- calls `_check()` before any throttling, so a cancel is observed on every
  callback even when no event is queued;
- queues intermediate `ProgressUpdate("verify", number, verified, total)`
  events at most once per `BYTES_INTERVAL` (0.1 s), like `bytes_written`;
- always queues every part's initial `verified == 0` event and its terminal
  `verified == total` event, so the view sees each part start and finish the
  entry-data check, even when the terminal repeats the last chunk's value;
- resets the verification throttle whenever `verified == 0`, not only when
  the verification phase starts, so the second and later parts get their
  initial event too.

`gui_view._handle` must pass `event.total` to `_show_progress`, which becomes
`_show_progress(self, phase, number, value, total=0)`. It adds an explicit
`elif phase == "verify":` branch; the existing `else` remains the
`"verified"` branch, so a `"verify"` event cannot fall through to
"part N verified":

```
verifying part 2 … 1,048,576 of 4,194,304 bytes
```

The progress bar stays indeterminate. The status line is enough for this
change, and a determinate bar would need a second, cross-part total that the
current event model does not carry. `part_verified` replaces the status with
the existing "part N verified, X bytes" once the structural check passes.

The CLI's `_TtyProgress.part_verifying` is a no-op with a docstring saying the
CLI reports part starts and the verification start, not byte counts. Its
printed output is unchanged.

### 4. Scope of cancellation

The streaming decrypt of entry data is chunked and cancellable. The remaining
work is not chunked:

- `stream_unzip` may consume central-directory bytes while it finishes an
  entry;
- `_verify_inner` drains the inner central directory and checks the outer
  payload's HMAC (`verify.py:127-133`);
- `zipcheck.py` reads end records, the central directory, every local header
  and data descriptor;
- entries whose plaintext size is zero produce no per-chunk callback at all.

All of that is metadata- or entry-count-bound rather than part-size-bound. A
cancel pressed during any of it lands at the existing `part_verified` check
when the work returns.

This is deliberate: adding per-entry cancellation to the structural parser
would add a second callback path for phases that normally take little time
next to decrypting the part. If a real archive with a very large number of
entries, or a very large zero-byte tree, shows a measurable pause, that is a
separate change; the plan records it here rather than pretending the tail is
chunked.

A cancel after the final part's `part_verified` still lets publication finish,
as `SPEC.md` already says. A cancel before verification starts is already
caught by `verifying`. A `--no-verify` run never emits verification events.

## Tasks

- [x] Add `Progress.part_verifying` to `src/zipseal/progress.py`, with the
      byte-count-only rule and the `no_verify` exemption in its docstring.
      Update the module docstring's description of the event order.
- [x] Add keyword-only `progress` and `number` arguments to `verify_part`, and
      optional `progress`/`number` arguments to `_check_entries`. Emit the
      initial `(0, total)`, one event per non-empty plaintext chunk, and the
      terminal `(total, total)` even when it repeats the last chunk. Skip
      empty chunks. Pass the arguments through `_verify_inner`. Keep
      `verify_part`'s `UnzipError` handling unchanged; `Cancelled` is a
      `ZipsealError`, not an `UnzipError`, and must escape.
- [x] In `pipeline.write_archive`, pass `progress=progress, number=number` to
      `verify_part`. Do not call `part_verifying` from the pipeline.
- [x] Add `part_verifying` to the GUI's `_QueueProgress`, add `total` to
      `ProgressUpdate` and update its `phase`/`value` comments, and reset the
      verification throttle on every part's initial `verified == 0` event.
      Update the `_QueueProgress` docstring: the core now calls it during
      verification as well as while writing, so a cancel can land on a
      decryption chunk.
- [x] Update `gui_view._handle` to pass `event.total`, change
      `_show_progress` to accept `total=0`, and add the explicit
      `elif phase == "verify":` branch before the `else` `"verified"` branch.
- [x] Add the no-op `part_verifying` to the CLI's `_TtyProgress`, and extend
      `test_tty_progress_lines` so it calls the method and still asserts the
      exact output. Confirm the CLI's output is byte-for-byte unchanged for a
      normal and a split run.
- [x] Update `SPEC.md` §5.1 and §6.6, `user-docs/gui.md`'s Cancel paragraph,
      `CHANGELOG.md` under `Unreleased`, and `CHANGELOG.dev.md` for the
      internal `Progress` protocol addition. Link this plan from both
      changelog entries; use the archived path in the completion commit.
- [x] At completion, delete the linked item from `TODO.md`, set this plan's
      status to `complete`, and move it to `dev-docs/plans/archive/` per
      `dev-docs/README.md`. In the same commit, point the `CHANGELOG.md` link
      at the archived path so it never points at a missing file.

## Tests

All tests run headlessly except the view test, which carries `@pytest.mark.gui`.

### `tests/test_progress.py`

- Extend `Recorder` with `part_verifying`, and make its event a four-tuple
  `(kind, number, value, total)` so the verification total is not lost. Append
  `0` for the existing events and update `Event`, `of`, `numbers`, and every
  test that unpacks the old three-tuple.
- One part: treat the first verify event as the initial
  `(number, 0, total)`, the last as the terminal `(number, total, total)`, and
  the events between as per-chunk. Assert the per-chunk `verified` values
  strictly grow and the terminal may repeat the last chunk's value. The
  overall sequence is nondecreasing, and the total equals the sum of the
  writer's recorded entry sizes. Every event sits between `verifying` and
  `verified`.
- A zero-byte entry: no per-chunk event for that entry. If the whole part is
  zero bytes, there are no chunk events at all and the initial and terminal
  values are both 0; if other entries have data, the terminal is their total.
- Split run (`--max-size`): each part has its own sequence, with the right
  part number and its own initial zero, and no sequence starts before the
  previous part's `verified` event.
- `--hide-names`: the totals describe the inner entries, not the outer part
  size, and the same event order holds.
- `--no-verify`: no `verify` events at all.
- Cancellation: use a split input so several `.temp` files exist, and cancel
  on the first `part_verifying` call with `verified > 0`, while the consumer
  loop is active. Assert `write_archive` raises `Cancelled`, the output
  directory is empty, and `helpers.leftovers` reports no `.temp`/`.partial`
  files. Do not check only a single `b.zip`: split runs publish
  `NAME-volumeNN-of-MM.zip` finals, so also reject any file matching
  `NAME-volume*-of-*.zip`. Add a separate small test for the initial
  `verified == 0` callback, but it must not be the only cancellation test.

### `tests/test_gui.py`

- The existing progress test also asserts a `verify` event with the part
  number, a total equal to the sum of the writer's recorded entry sizes (not
  the `.zip` size; for the `make_source` fixture, the two source file sizes),
  and that the last `verify` event precedes `verified`.
- Cancel while verifying: monkeypatch `_QueueProgress.part_verifying` to call
  `controller.cancel()` and then the original method, but only on the first
  callback with `verified > 0`, so the test exercises an active consumer
  loop. The run ends in `Stopped` with the usual message, emits no `Error`,
  leaves no `.temp` or final file, and drops a generated password.
  Parameterize normal and `hide_names=True` runs.
- Throttling: many `part_verifying` calls queue at most one intermediate event
  per `BYTES_INTERVAL`, while every part's initial zero and terminal total are
  always queued. A cancel is still observed on a throttled call.
- The existing "an old cancel does not stop the next run" test keeps passing.

### CLI output

- Extend `test_tty_progress_lines` with several `part_verifying` calls,
  including `(1, 0, 100)`, `(1, 50, 100)` and `(1, 100, 100)`, and keep the
  exact expected string unchanged.
- Keep the end-to-end TTY test for a normal and a split run, so the no-op is
  checked through the CLI, not only at the unit level.

### `tests/test_gui_view.py`

- `_handle(ProgressUpdate("verify", 1, 512, 1024))` sets the status to
  `verifying part 1 … 512 of 1,024 bytes`, proving it does not fall through to
  the `"verified"` branch.
- The existing `ProgressUpdate("verified", ...)` case still says
  `part N verified, X bytes`.
- A queued `verify` event does not hide `cancelling …` after Cancel, extending
  the existing queued-progress test.

### Regression and gates

```sh
uv run pytest -q
uv run pytest -m gui          # needs a real Tk display
pre-commit run --all-files
git diff --check
```

The full suite must stay at the current count plus the new tests; the CLI
tests must not change their expected output. Run `uvx vulture src` if the
change adds or removes any helper, so no dead code lands.

## Manual acceptance

With a large synthetic input (at least several hundred MB, or a lower
`--max-size` with several parts), start a GUI run and press Cancel after the
status changes to `verifying part 1 …` and the byte count is greater than
zero. Confirm that:

- the status counts upward while the part decrypts;
- the run stops without waiting for the rest of a multi-gigabyte decrypt;
- the log says `cancelled: no archive was written` with no error dialog;
- the output folder has no final part and no `.temp` file.

Repeat once with `--hide-names` checked.

## Risks and edge cases

- **Exception swallowing:** the hook is in `_check_entries`, outside
  `stream_unzip`, so a `Cancelled` raised there cannot be converted to an
  `UnzipError`. The cancellation test proves the exception reaches
  `write_archive` and its cleanup.
- **Queue flooding:** the GUI throttles intermediate events to one per 0.1 s
  but always queues every part's initial zero and terminal total, including a
  terminal that repeats the last chunk. A 4 GiB part makes about 65,000 core
  callbacks but only a bounded number of GUI queue entries.
- **Wrong or corrupt archive:** progress may stop partway or show 100% before
  the structural check fails. The final state is the existing `VerifyError`,
  not a success.
- **Empty entry or empty part:** a zero-byte entry produces no per-chunk
  event but does not change the part's total when other entries have data. If
  the whole part is zero bytes, `total` is zero and the initial and terminal
  calls are both `(0, 0)`, so they still check cancellation.
- **Protocol change:** `Progress` is an internal protocol. Every
  implementation in this repo (`_TtyProgress`, `_QueueProgress`, the test
  `Recorder`) and every test double must add the method. There is no public
  API promise for third-party `Progress` implementations.
- **CLI compatibility:** `_TtyProgress.part_verifying` does nothing, so stdout
  and stderr text and flushing behavior do not change. `test_tty_progress_lines`
  calls it directly so an accidental print cannot slip through.
- **Security:** events carry only a part number and counts. No file name,
  path, password or content is added to the queue, the status line or the log.
- **Structural and metadata tail:** documented above. A cancel during
  `stream_unzip`'s central-directory drain, `_verify_inner`'s outer-HMAC
  drain, a run of zero-byte entries, or `zipcheck` waits for that work and
  lands at `part_verified`. All of it is bounded by entry count or metadata,
  not by the size of the encrypted entry data.

## Review changes

- 2026-11-28: Round 1 review by HungerG Free and Seaglass Alpha Free. The
  Kilo ERNIE 5.5 free route was rate-limited before it could review and was
  replaced with Seaglass at the user's direction. Changes:
  - Cancellation tests now cancel on the first callback with `verified > 0`,
    while the consumer loop is active; the core test uses a split input so
    several `.temp` files exist, and a separate test covers the initial zero
    callback.
  - The event contract is nondecreasing: one initial zero, strictly growing
    non-empty chunks, and one terminal total that may repeat the last chunk.
    Every part gets its own initial zero; the GUI resets its throttle for it.
  - `Recorder` events become four-tuples so the verification total is kept;
    all event helpers and unpackers are updated.
  - The GUI section now explicitly passes `event.total` through `_handle`
    and gives `_show_progress` an explicit `"verify"` branch, so it cannot
    fall through to `"verified"`.
  - The CLI test calls `part_verifying` and keeps the exact output, and the
    unchunked tail now names central-directory draining, outer-HMAC draining
    and zero-byte entries.
  - The changelog links the archived plan path in the same commit that moves
    it. The earlier "one line per finished part" claim and the GUI test's
    "total equal to verified size" assertion were corrected.
- 2026-11-28: Round 2 by HungerG Free and Seaglass Alpha Free against
  `1b10f40`. Seaglass cleared the revised plan. HungerG cleared all round-1
  findings but found one remaining minor: the split cancellation test must
  reject `NAME-volumeNN-of-MM.zip` finals, not only a single output name. The
  test now asserts an empty output directory and rejects matching volume
  names.
- 2026-11-28: Final clearance at `4e80499`: HungerG Free and Seaglass Alpha
  Free both returned `VERDICT: CLEAR`.
- 2026-11-28: Muse Spark 1.3 Contributor reviewed `e8e6ea6` and returned
  `VERDICT: CLEAR` with no findings. The author review found three
  precision gaps: the empty-entry risk bullet conflated a zero-byte entry
  with a zero-byte part, the `_QueueProgress` docstring update was missing
  from the task list, and the one-part test did not say which events are the
  initial and terminal. Muse confirmed the clarity edits at `0f4f226` with
  `VERDICT: CLEAR`. The plan is ready for user approval; this log-only commit
  records the final clearance.
- 2026-11-28: User approved the plan; implementation begins in three
  reviewable chunks (core, GUI, docs/plan completion).
- 2026-11-28: Implemented and archived. Core: `1a7d2fe` plus test
  ordering `9b0206d`; GUI: `a45c594` plus throttle coverage `0f69d84`; this
  commit completes the docs and archives the plan. HungerG Free and HY4 Flash
  Free cleared both chunks; the full-branch Muse review is the final gate
  before the PR.
