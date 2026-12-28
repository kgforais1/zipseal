# zipseal — plan and design specification

Status: implemented; v0.4.0 released 2026-12-26 (macOS, Linux and Windows);
the CLI is published on PyPI. The Windows app ships as an unsigned zip.
Drafted 2026-10-07.
Last reviewed: 2026-12-28

`zipseal` is a CLI that takes files and folders and writes them into one
password-protected zip, or into several zips that each stay under a size cap.
A Tkinter front end, `zipseal-gui`, covers the same core (§5.1).

## 1. Goals and non-goals

Goals:

- Accept any mix of file and folder paths.
- Encrypt with AES-256. Never default to the broken legacy ZipCrypto scheme.
- Optionally split output into several zips, each no larger than `--max-size`.
- Make each part **self-contained**. A recipient can open part 2 without part 1.
  This is the main thing existing tools do not do (see §2).
- Verify every archive after writing it, by decrypting it and checking CRCs.
- Keep passwords out of shell history and the process list.
- Optionally hide file names with `--hide-names` (see §6.7).
- Offer the same job through a GUI, for people who do not want a terminal
  (see §5.1).

Non-goals for v1:

- Extracting archives. Recipients use 7-Zip, Keka, or similar.
- Splitting a single file across parts. A file larger than `--max-size` is an
  error in v1 (see §6.4).

## 2. Existing tools

| Tool | AES-256 | Size cap | Parts independent? | Notes |
|---|---|---|---|---|
| 7-Zip (`7zz`, `brew install sevenzip`) | Yes | Yes, `-v25m` | **No.** It writes one archive spanned across `.001`, `.002`… All parts are needed. | `7zz a -tzip -mem=AES256 -p -v25m out.zip dir/` gives AES zip volumes. `-t7z -mhe=on` also hides file names, but recipients need 7-Zip. |
| Info-ZIP `zip` (ships with macOS) | **No.** It only does ZipCrypto. | Yes, `-s 25m` | No. It writes a spanned `.z01`/`.zip` set. | ZipCrypto falls to known-plaintext attacks (for example `bkcrack`). Avoid it for sensitive data. |
| Info-ZIP `zipsplit` | No encryption of its own | Yes | Yes | It splits an *existing* zip. It does not create encrypted ones. |
| Keka (macOS GUI) | Yes | Yes | No (spanned) | Fine for one-off manual use. |

If the recipient can reassemble spanned volumes, the 7-Zip one-liner is enough
and this tool is unnecessary. The tool is worth building when each part must
stand alone. Email attachment limits and upload caps are the usual reasons.

## 3. Libraries

| Library | Role | Assessment |
|---|---|---|
| [`stream-zip`](https://pypi.org/project/stream-zip/) | Writing | **Recommended.** It writes WinZip AE-2 AES-256 and supports Zip64. It is maintained by the UK Department for Business and Trade. It yields output as byte chunks, so the tool can count exactly how many bytes each part holds. |
| [`stream-unzip`](https://pypi.org/project/stream-unzip/) | Verification | Recommended. Same maintainers. It decrypts AES entries and checks CRCs while streaming. |
| [`pyzipper`](https://pypi.org/project/pyzipper/) | Read + write | Fallback. It has a familiar `zipfile`-style API and AES 128/192/256. Its last release was 0.3.6 in July 2022, so it is effectively unmaintained. |
| `pyminizip` | Write | Not recommended. It is a C extension with a narrow API. |
| `7zz` subprocess | Optional backend | Useful later for a spanned-volume mode or a 7z mode with hidden names. |

Other languages have equivalents if Python is a poor fit. Go has
`github.com/yeka/zip`. Rust has the `zip` crate, which supports AES writes.
Python is recommended here because the author's related tools are Python
and `uv` is installed.

## 4. CLI

```
zipseal [OPTIONS] PATH [PATH ...] -o OUTPUT
```

| Option | Default | Meaning |
|---|---|---|
| `-o, --output PATH` | required | Output name, such as `bundle.zip`. Parts become `bundle-volume01-of-03.zip`. |
| `--max-size SIZE` | none (one zip) | Cap per part. Accepts raw bytes, decimal suffixes `KB`/`MB`/`GB`/`TB` (and bare `K`/`M`/`G`/`T`), or binary suffixes `KiB`/`MiB`/`GiB`/`TiB`. Suffixes are case-insensitive. Anything else is a usage error. |
| `--password-prompt` | default | Prompt twice with `getpass` and require a match. If `getpass` cannot turn off echo, it would fall back to visible input. That warning (`GetPassWarning`) is treated as an error, and the run stops before reading anything. |
| `--password-env VAR` | — | Read the password from an environment variable. |
| `--password-file PATH` | — | Read the first line of a file. Warn if the file is group- or world-readable (POSIX mode bits), or on Windows if the DACL lets another user read file data (the process user, the owner, SYSTEM, Administrators and OWNER RIGHTS are trusted; a DACL that cannot be read skips the warning). |
| `--generate-password` | off | Make a random password with `secrets` (default 24 characters) and print it once to stderr. |
| `--level 0-9` | 6 | Deflate level. `0` stores without compression. |
| `--exclude GLOB` | `.DS_Store`, `._*`, `Thumbs.db` | Repeatable. `--no-default-excludes` turns off the defaults. |
| `--follow-symlinks` | off | By default, symlinks are skipped with a warning. Not supported on Windows. |
| `--order {path,size}` | `path` | `path` keeps related files together. `size` packs largest-first for fewer parts. |
| `--hide-names` | off | Nest each part's real zip inside an encrypted outer zip, so names are unreadable without the password (see §6.7). |
| `--manifest` | off | Add `MANIFEST.txt` inside each part. It lists every file and which part holds it. Part numbers are zero-padded to the width of the largest possible part count (the number of entries), so the manifest's size is known before packing and is the same in every part. |
| `--no-verify` | verify on | Skip the post-write decrypt check. |
| `--force` | off | Overwrite existing output files. |
| `--dry-run` | off | Print the planned parts and their contents. Write nothing. |
| `--self-test` | off | Run alone. Create, verify and reopen small archives (plain, split, hidden names, manifest) in a temporary folder, compare them in memory, delete them, and print one line. The exit code is `0` on success, `1` for a usage error, `3` on failure. The window's `zipseal-gui --self-test` also checks that Tk is bundled. |

There is deliberately no `--password VALUE` flag. A value on the command line
lands in shell history and is visible to other users through `ps`.

Exit codes: `0` success, `1` usage error, `2` input error (missing path,
oversized file), `3` write or verify failure. `--self-test` and `--gui-smoke`
use `0`, `1` and `3`.

## 5. Architecture

The built modules add `sources.py` (safe source reads), `zipcheck.py`
(structural verification), `output.py` (naming and publication),
`pipeline.py` (orchestration) and `passwords.py`. Three modules make the core
shareable between the two front ends: `options.py` (the typed `Options` every
front end builds), `job.py` (`run_job`, the body of a whole job) and
`progress.py` (the `Progress` protocol). The original sketch:

```
cli.py        argument parsing, password acquisition, exit codes
collect.py    walk inputs → ordered list of FileEntry(src, arcname, size, mtime, mode)
plan.py       size bound per entry; assigns entries to parts
write.py      streams one part through stream-zip, counting bytes
verify.py     re-reads each part with stream-unzip and checks names + CRCs
```

Packaging: a `pyproject.toml` with `zipseal` and `zipseal-gui` console scripts.
Run them with `uv run zipseal …` and `uv run zipseal-gui`. Run the CLI without
installing it with `uvx zipseal`, which uses a temporary environment, or
install it for later use with `uv tool install zipseal`, which puts `zipseal`
and `zipseal-gui` on `PATH`.
From a clone, `uv tool install .` installs both. On macOS,
`zipseal-gui.command` at the repo root
runs `uv run --managed-python zipseal-gui` from the clone when double-clicked in Finder, and
`scripts/set-icon.sh` gives it the `src/zipseal/icon.svg` icon.

Frozen downloads need neither Python nor `uv`. A `v*` tag builds the macOS
DMG, the Linux AppImage and tarball, and the Windows zip, smoke-tests them,
and creates a draft release; the maintainer accepts the draft and publishes
it. The CLI is published on PyPI and remains source-installable.

| Platform | Artifact | Install |
|---|---|---|
| macOS (Apple silicon) | `zipseal-gui-<version>-macos-arm64.dmg` | Open the DMG and drag `zipseal-gui.app` to Applications. Signed and notarized; macOS 11 or later. |
| Linux (x86_64, v0.3.0+) | `zipseal-gui-<version>-linux-x86_64.AppImage` and `.tar.gz` | `chmod +x` the AppImage; without FUSE use `--appimage-extract-and-run`. The tarball runs from any folder. glibc 2.35 or later. |
| Windows (x64, v0.4.0+) | `zipseal-gui-<version>-windows-x64.zip` | Unzip and run `zipseal-gui.exe`. Unsigned: SmartScreen warns. |

Linux artifacts are published starting with v0.3.0 and Windows artifacts
starting with v0.4.0. The CLI is published on PyPI and remains
source-installable.

`dev-docs/plans/2026-11-02-gui-executables.md` is the plan, and
`dev-docs/releasing.md` is the operator's runbook.

### 5.1 The GUI

The GUI is a second front end over the same core. It holds no archive logic,
and the CLI holds none either: both build an `Options` and call `run_job`.

**The window** (top to bottom) is the input list with `Add files…`,
`Add folder…` and `Remove`; the output name with a `Save as…` picker; options
for the maximum part size (presets from 10 MB to 20 GB, plus a custom value in MB), compression level,
`Hide names`, excludes (one glob per line), `Follow symlinks` and
`Overwrite existing files`; two masked password fields, or a `Generate a
password` checkbox; `Dry run`, `Create archive` and `Cancel`; an indeterminate progress
bar with a status line; and a log area.

The window maps to the CLI's flags: the size box to `--max-size`, the level
box to `--level`, and the overwrite checkbox to `--force`. The defaults the
window does not offer stay as they are for the CLI: `default_excludes` on,
`--order path`, no manifest and no `--no-verify`.

**The controller and the view** are separate. `gui.py` holds `Controller`,
which builds the `Options` from the window's plain values, checks that the two
password fields match, generates a password on the calling thread, and runs
one job in a daemon thread. It reports through a `queue.Queue` of small events
(`Log`, `ProgressUpdate`, `Error`, `Stopped`, `Done`), and imports no Tk, so it is
testable without a display. `gui_view.py` is the Tk window and the only module
that imports Tk; `gui.main` imports it, so importing `zipseal.gui` needs no
display. The view reads the window into a `JobSpec`, calls the controller, and
drains the queue with `after()`. The worker never touches a widget.

`zipseal-gui --self-test` runs the headless core check and proves Tk imports.
`zipseal-gui --gui-smoke` needs a display and drives the real window through a
synthetic create-and-reopen round trip with a random password that is never
printed; the Linux and Windows release smokes run it on the frozen artifacts.

**Overwrite.** When the output name or one of its old part names exists and
`Overwrite existing files` is unticked, the window asks before running
instead of failing (§6.5). A yes runs with `force`; a no does nothing.

**The password sink.** The core prints a generated password once, to a
`password_out` stream given by the front end, just before publication. It is
not part of `run_job`'s four positional parameters: the CLI points it at
stderr, and a front end with a log of its own passes nothing, so the core has
nowhere to put it. The GUI passes nothing, so a generated password never
reaches the log area.

**Security rules for the GUI:**

- Both password fields are always masked. There is no show-password toggle.
- A generated password is made on the main thread, before the worker exists,
  and reaches the worker only through the `get_password` callback. It is held
  nowhere else, and the controller drops it when a run fails.
- It is shown only in a modal, after every part has verified, with a `Copy`
  button and a warning that other apps can read the clipboard.
- Clearing the clipboard is best effort: a timer clears it 60 seconds after
  the most recent copy (restarted on each copy), or the modal closing clears
  it earlier, whichever comes first, and the root closing clears what remains.
  Each clear compares `clipboard_get()` inside a `TclError` guard and clears
  only if it still holds the password.
- Both password fields are cleared after every run, successful or not.
- Nothing is persisted: no settings, no history, no recent files.
- Error dialogs show `ZipsealError` messages only. An unexpected exception
  shows one generic line, not a traceback with locals.

The GUI has a Cancel button while a run works. It stops the job at the next
progress event, and the usual cleanup removes the run's `.temp` files. A
cancel is not an error, so it gets a log line and no dialog. A run that is
already publishing its parts finishes. Verification reports the plaintext
bytes hashed so far, and a cancel lands within one non-empty chunk; the
metadata and structural checks after the entry data are not chunked, so a
cancel there lands at the next part check. A dry run reports no progress at
all, so Cancel stays disabled for one. The window has no drag-and-drop, and it
cannot close while a run works.

## 6. Key design decisions

### 6.1 Archive paths

- A folder input `~/data/reports` stores entries as `reports/…`. The top-level
  folder name is kept, which matches `zip -r` and Finder.
- A file input is stored at the archive root under its base name.
- Two inputs that map to the same archive path are an error. The tool lists
  the collisions. It never silently renames or overwrites.
- Archive paths always use `/` and never contain `..` or a leading `/`.
- Empty folders are stored as directory entries.

### 6.2 Staying under the size cap

The compressed size of a file is not known until it has been compressed. The
tool therefore uses a worst-case bound when it decides where a file goes, and
it counts the real bytes once the file is written.

Each entry is written with an explicit method. Files use `ZIP_32` and
directories use `NO_COMPRESSION_32(0, 0)`, unless one of these holds. Then
files use `ZIP_64` and directories use `NO_COMPRESSION_64(0, 0)`:

- the entry's bound, or the part's running offset plus that bound, could
  pass `0xFFFFFFFF`;
- the entry is the part's 65,535th entry or later. With explicit `ZIP_32`,
  `stream-zip` fails at 65,536 entries, whether they are files or
  directories. Switching later entries to a 64-bit method makes it write
  Zip64 end records instead (tested 2026-10-08);
- the reserved central directory could pass `0xFFFFFFFF` bytes.

`ZIP_AUTO` is not used, because it ignores the caller's compressor and does
not check the size it is given.

The compressor is fixed: raw deflate (`wbits=-15`), `memLevel=8`, at the
chosen level. For that configuration zlib guarantees this bound on the
compressed size of `n` input bytes, at every level including 0:

```
deflate_bound(n) = n + (n >> 12) + (n >> 14) + (n >> 25) + 7
```

Extended timestamps are disabled (`extended_timestamps=False`). `stream-zip`
packs them as signed 32-bit seconds, which fails after January 2038. Entries
carry DOS timestamps only, which cover 1980 to 2107 in local time at 2-second
resolution.

Each entry has two parts to its cost. The local part is written as the entry
streams. The central part is written only when the part closes:

```
local_bound(e) = local_header(e)         # 30 + len(name) + AES extra (11)
                                         #   + Zip64 extra (20) if ZIP_64
               + aes_overhead            # 16 salt + 2 verifier + 10 MAC
               + deflate_bound(e.size)
               + data_descriptor(e)      # 16, or 24 if ZIP_64
central(e)     = 46 + len(name) + extra fields   # AES, and Zip64 if needed
end_records    = 98                      # Zip64 end record + locator + EOCD
```

The writer admits the next entry into the current part only if

```
written_local + local_bound(next)
  + sum(central(e) for every admitted entry, plus next)
  + end_records  ≤  max_size
```

`written_local` is the exact byte count of the local parts already written.
The central entries of every admitted entry are reserved, because none of
them has been written yet. The end records are always reserved at their
Zip64 size, which wastes at most 76 bytes but covers parts with more than
65,535 entries. If the entry does not fit, the writer closes the part and
starts a new one.

This guarantees no part ever exceeds the cap. The only slack is the gap
between each file's bound and its real size. Already-compressed inputs
(JPEG, MP4, other zips) have almost no gap. Text can leave a part partly
unfilled. That is acceptable for v1. A later `--tight` mode could compress
each file to a temporary file first and use its exact size.

Under `--order path` without `--manifest`, part boundaries depend on real
compressed sizes, so the part count is only known at the end. In the
upfront-assignment modes of §6.3, the part count is known before writing.
Either way the writer uses temporary names and renames the parts to
`-volumeNN-of-MM.zip` only after every part verifies (§6.5).

### 6.3 Ordering

`--order path` (the default) sorts by archive path. Files from one folder
therefore end up in the same or adjacent parts. `--order size` uses
first-fit-decreasing and usually produces fewer parts, but it scatters
related files. Both orders are deterministic, so the same input gives the
same split.

`--order path` assigns parts while streaming. Each decision uses the exact
bytes written so far plus worst-case bounds for the next entry, per the
§6.2 rule.
`--order size` and `--manifest` instead assign every entry to a part from
bounds alone, before anything is written, and never re-split. First-fit
needs to see all parts at once, and a manifest must list every part before
part 1 is written. Packing is looser in those modes.

### 6.4 Files larger than the cap

In v1, the run stops before anything is written if any single entry cannot
fit in an empty part. "Fit" uses the full §6.2 admission total for that
entry alone in a new part. Under `--manifest` that total includes the
manifest's bound. Under `--hide-names` it includes the outer layer from §6.7.
So admission can never fail on an empty part. The error names the file and suggests the 7-Zip spanned
command from §2. A later version could add `--oversize=volumes`, which
delegates that file to `7zz -v`.

### 6.5 Safe writes

The OS primitives behind these guarantees live in `src/zipseal/fs.py`, an
internal backend with opaque handles and identities. The POSIX implementation
ships today and covers the whole archive path. The Windows implementation
(`src/zipseal/fs_windows.py`) covers collection, walking, source reads and the
output path: parts are created exclusively with a protected owner-only DACL
(the `0600` intent), verified through a reopen that refuses links, and
published by hard link. Remaining Windows limits: volumes without a usable
file identity (a zero serial or index) are refused, a DACL that cannot be set
(FAT/exFAT, some SMB shares) is refused rather than weakened, and the
owner-only DACL means another account cannot read the output. The Windows app
ships unsigned starting with v0.4.0; its manual acceptance is pending (see
`dev-docs/releasing.md`).

- Each part is written under a temporary name, such as
  `NAME-volume01.zip.temp`. No part is renamed until every part has been
  written and verified, or only size-checked under `--no-verify`. Then all
  parts are renamed, in order. A failure therefore never leaves a final-named
  part behind.
- On any failure, the run deletes its `.temp` files. A file it cannot delete
  is listed in a warning, and the original error still stands.
- Before the first `.temp` file is created, the warning sink gets one line
  telling the user not to rename, move or open those files during the run.
- `.temp` files are opened with `O_CREAT | O_EXCL | O_NOFOLLOW`, so a
  planted file or symlink is never written through.
- A source that changes between collection and reading stops the run.
  Collection records the identity and type of every file and of every
  directory on the path to it, plus each file's size and raw modification
  time. Reading starts from a directory descriptor held since collection. It
  opens the path one component at a time and `fstat`s each one against the
  record before going further. On POSIX the leaf is opened with `O_NONBLOCK`,
  so a file swapped for a FIFO is rejected by type instead of blocking the
  open; Windows has no `O_NONBLOCK` or `set_blocking`, so the leaf is opened
  blocking and a swap is caught by the identity and type checks. At the leaf
  the writer checks identity, type, size and modification time against the
  record, then counts the bytes it reads; after the last byte it checks size
  and modification time once more on the open handle. A swapped file or
  folder, a file replaced by a symlink or FIFO, a size change, or a
  modification-time change all fail. The check compares filesystem metadata,
  not contents, so an in-place rewrite that leaves both size and modification
  time unchanged is not detected: a rewrite within the timestamp resolution
  of the comparison (filesystem granularity or float rounding, whichever is
  coarser; about 238 ns at current epoch values), or one whose writer restores
  the old timestamp. A timestamp-only change such as `touch` also stops the
  run.
- Traversal has two policies. The folder that holds each input is opened
  by its path as given, so symlinks above the input (such as macOS's `/tmp`)
  resolve normally. From the input itself downwards, by default, every
  component is opened with `O_NOFOLLOW`, and an input that is itself a
  symlink is skipped with a warning. With `--follow-symlinks`,
  components are opened without `O_NOFOLLOW`, so symlinks resolve. The
  identity of what they resolve to is still checked against the record.
- Final names are published without clobbering. Each `.temp` file
  is hard-linked to its final name with `os.link`, which fails if the name
  exists, and then the `.temp` file is removed. A file that appears at a final
  name during the run is therefore never overwritten. If the filesystem does
  not support hard links, the run fails with exit 3 before writing.
- With `--force`, each existing final name is first renamed to a backup
  name in the same folder. Then the new part is published. If any step fails
  before every part is published, the run removes what it published and
  tries to restore every backup. A failed restore prints a warning and leaves
  that backup file in place; it may be the only remaining copy of the old
  output, so preserve it and recover the old output before deleting the
  backup. Otherwise the previous outputs are restored.
- Publishing the last part is the commit point. After it, nothing is rolled
  back. The run then deletes the backups. If a deletion fails, the run keeps
  the new outputs and any remaining backups, prints a warning naming the
  leftover backups, and still exits 0.
- Output files are created with mode `0600`.

### 6.6 Verification

After all parts are written, `verify.py` reopens each one with the password.
It allows only AE-2 AES-256 entries, so a ZipCrypto or AE-1 entry fails.
AE-2 stores a CRC of zero, so integrity comes from the AES HMAC, which
`stream-unzip` checks as it decrypts. Verification also compares the
SHA-256 of each decrypted entry with a SHA-256 taken while the source was
read. It confirms the
set of archive paths across all parts equals the planned set. It also checks
that each part's size on disk is at most `--max-size`.

`stream-unzip` reads only the local entries. It stops at the first
central-directory signature and ignores everything after it, so an archive
with a corrupt central directory or end record would still pass. Verification
therefore also checks the structure itself, with its own small parser in
`zipcheck.py`. The parser reads the end of central directory record, and the
Zip64 end record and locator when present. It checks that their entry counts
agree, and that the central directory ends exactly where the end records
begin. It then parses every central entry and checks it against the file
itself. The local header at the recorded offset must have the same name,
flags, method and AES field. The data descriptor after the data must have
the same CRC and sizes. Entries must be contiguous, from offset 0 to the
start of the central directory. Every entry must be AE-2 AES-256 with a zero
CRC. Finally, the list of names and uncompressed sizes must equal what the
writer recorded. Any difference fails verification. Checking the central
directory against the bytes on disk catches the same corruption as
predicting every field, without duplicating stream-zip's layout logic.

The standard library's `zipfile` is not enough on its own. It accepts a
central entry whose sizes or CRC were changed. Tests still use it as an
independent cross-check.

Under `--hide-names` the inner zip is checked the same way. Verification
keeps the inner stream's trailing bytes, which hold its central directory
and end records, and runs the same parser over them.

Verification reports `Progress.part_verifying` with the plaintext bytes
hashed for each part. The event is progress only; it does not change the
integrity checks. The structural parser and the outer-HMAC drain are not
chunked.

### 6.7 Hiding file names (`--hide-names`)

Zip encrypts file contents but stores names, sizes and timestamps in
plaintext headers. Anyone can list them without the password. `--hide-names`
fixes this by nesting:

```
bundle-volume01-of-03.zip        outer: AES-256, deflate level 0
└── payload.zip                  one entry with a fixed, generic name
    ├── reports/q3.xlsx          inner: deflate, no encryption
    └── reports/notes.txt
```

- **The inner zip is not encrypted.** The outer AES layer already protects
  it. A second password, or the same password twice, adds no real security.
  It would only make the recipient type a password twice.
- **The outer zip uses deflate level 0.** The inner zip is already
  compressed, so compressing again wastes time. A truly stored entry is not
  possible, because `stream-zip` needs a stored entry's size and CRC before
  it starts, and the inner zip is still being generated. Level 0 emits
  stored deflate blocks instead and needs neither value. The outer entry
  uses `ZIP_32`, or `ZIP_64` if the worst-case part could pass 4 GiB.
- **The outer entry hides its metadata.** Its name is always `payload.zip`.
  Its timestamp is fixed at 1980-01-01, so it does not reveal when the files
  were made.
- **No plaintext touches disk.** `stream-zip` yields the inner zip as chunks.
  Those chunks feed straight in as the content of the outer entry, so no
  temporary unencrypted file is written.
- **Splitting still works.** Each part gets its own inner zip that holds only
  that part's files. Every part still opens on its own. The size rule in
  §6.2 must reserve the outer layer. The inner zip's worst-case size is its
  local bounds plus its central entries plus its end records. The outer entry
  then costs `deflate_bound(inner)` plus the outer local header, AES
  overhead, data descriptor, central entry and end records. Level 0 does not
  always fill 65,535-byte blocks, so a fixed per-block figure is not safe.
  1,000,000 bytes fed in 64 KiB chunks produced 115 bytes of expansion, not
  80.
- **Verification checks both layers.** It decrypts the outer zip, opens the
  inner zip from the stream, and checks every inner SHA-256. Inner entries
  are not encrypted, so their CRCs are checked too.

An outside observer still sees each part's total size, the part count, and
the file's own timestamp on disk. Nothing else leaks.

Recipients extract twice. They open the outer zip with the password, then
open `payload.zip`, which needs no password.

The alternative is 7z format with `7zz -mhe=on`, which encrypts names
natively. It is cleaner, but it needs a 7-Zip binary for writing and
reading. macOS can open AES zips natively but not 7z files, so 7z puts more
burden on Mac recipients. It remains a reasonable later `--format 7z` backend. Nesting is the v1 choice because it
keeps the tool pure Python. Renaming files to random IDs was rejected. It
breaks the result for the recipient unless they also run a restore step.

### 6.8 Other behavior

- **Part names.** A run that produces one part writes exactly the `-o`
  name, even with `--max-size`. Two or more parts are named
  `NAME-volumeNN-of-MM.zip`. Part numbers have as many digits as the part count
  needs, and at least two, so the names sort in order.
- **Existing outputs.** Before writing, the run fails with exit 3 if the
  `-o` name exists, or any file named `NAME-volume` + digits + `-of-` +
  digits + `.zip`. `--force` lifts this, and replaces only the names this run
  produces (§6.5). Other old parts are listed in a warning, never deleted.
  Parts named `NAME-partNN-of-MM.zip` by older versions never block a run and
  are never replaced. They are listed in the same warning.
- **Output inside an input.** The walker skips the output name, any
  existing part name for it, and its `.temp` files.
- **Leftover temporary files.** A `NAME-volumeNN.zip.temp` file in the output
  folder stops the run before writing, with a list to check and delete. Older
  versions named these files `.partial`, so `NAME-volumeNN.zip.partial` and
  `NAME-partNN.zip.partial` stop it too, and the walker skips them as well.
- **Dry run.** `--dry-run` needs no password. It plans from worst-case
  bounds, so it reports "at most N parts".
- **Timestamps.** DOS timestamps in local time are clamped to 1980-01-01
  00:00:00 through 2107-12-31 23:59:58, with one warning per clamped file.
- **File names.** Names that do not decode as UTF-8 stop the run with exit 2.
  Archive paths are normalized to NFC. Two paths that are equal after
  `str.casefold()` are a collision, because they would clash when extracted
  on macOS or Windows.
- **Manifest collision.** If an input already maps to `MANIFEST.txt` at the
  archive root, `--manifest` fails with exit 2.
- **Interrupt.** Ctrl-C deletes this run's `.temp` files, warning about any it
  cannot delete (§6.5), and exits 130.
- **Generated password.** `--generate-password` prints the password once,
  to stderr, after every part has verified (or passed the size check under
  `--no-verify`) and just before publication. A run that fails earlier
  prints no password. If publication then fails and rolls back, the run
  says that no archive was written.
- **Password handling.** Passwords are encoded as UTF-8, as 7-Zip and
  libarchive expect. `stream-zip` hands a `str` password to pycryptodome,
  which encodes it as Latin-1, so zipseal passes the UTF-8 bytes decoded as
  Latin-1. Without that, non-ASCII passwords would not open elsewhere. Generated passwords
  use only ASCII letters and digits. A non-ASCII password, or one shorter
  than 12 characters, prints a warning. An empty password is an error.

## 7. Security notes for the README

- AES-256 (WinZip AE-2) protects file contents. It does **not** hide file
  names, sizes, or timestamps unless you use `--hide-names` (§6.7).
- macOS support for AES zips depends on the tool. Tested on macOS 26.6.2:
  `tar -xf x.zip --passphrase …` (libarchive) extracts AES-256 zips.
  `ditto -x -k` fails with "Unknown compression type", and `/usr/bin/unzip`
  fails with "unsupported compression method 99". Double-clicking in Finder
  (Archive Utility) prompts for the password and extracts the zip. That was
  confirmed manually on 2026-10-08. Releases before macOS 11 do not support
  AES zips.
- Windows Explorer support for AES zips is unreliable, so recommend 7-Zip on
  Windows.
- Strength depends on the password. AE-2 derives keys with
  PBKDF2-HMAC-SHA1 at only 1,000 iterations, so a weak password falls quickly
  to offline guessing. Recommend `--generate-password`, and send the password
  through a different channel than the zip.
- `--password-env` keeps the value off the command line. Other processes of
  the same user can still read a process's environment, so prefer the prompt
  or a `0600` password file on shared machines.
- Python cannot reliably wipe a password from memory. It lives for the run.
- All parts share one password. That is a convenience trade-off and is fine
  with AES-256.
- The GUI's log area is a log. A generated password is never printed there: it
  is shown once in a modal, and the clipboard it may be copied to is cleared
  best-effort soon after (§5.1).

## 8. Implementation plan

The detailed, tracked version of this plan is
[`dev-docs/plans/archive/2026-10-08-v1-implementation.md`](dev-docs/plans/archive/2026-10-08-v1-implementation.md).
This section is the summary.

1. **Scaffold.** Add `pyproject.toml` with `stream-zip`, `stream-unzip` and
   `pytest`. Add the `cli.py` skeleton, password acquisition and size parsing.
2. **Collect.** Walk the inputs and apply excludes, symlink rules and
   collision detection. Implement `--dry-run` listing.
3. **Single archive.** Write one AES-256 zip with no cap. Verify it opens in
   `7zz` and Keka.
4. **Split.** Add the bound function, the admit rule and part renaming.
5. **Verify and safe writes.** Add the `.temp` file → rename flow, cleanup on
   failure, and `0600` permissions.
6. **Polish.** Add the manifest, `--order size`, progress output on stderr,
   and the README.

Tests (pytest, using generated temporary files):

- A round trip of mixed files and nested folders extracts files identical to
  the inputs. The archives themselves differ on every run, because AES salts
  are random.
- Random incompressible data at caps of 1 MB, 5 MB and 25 MB never produces a
  part over the cap.
- Every part opens on its own, without the other parts.
- A wrong password fails verification.
- Archive path collisions, oversized files and existing outputs produce the
  documented exit codes.
- Unicode file names, empty files, empty folders and a file over 4 GiB
  (Zip64) all work. Mark the 4 GiB test slow.
- With `--hide-names`, `7zz l` on a part lists only `payload.zip`. The inner
  round trip also extracts identical files, and no part exceeds the cap.
- `7zz t -p…` accepts every part. Skip this test if `7zz` is not installed.

## 9. Open questions

These were decided on 2026-10-08 by adopting the plan's recommendations.
Reopen one if a real recipient needs something else.

- A single file over the cap stays an error in v1, with a 7-Zip hint (§6.4).
- There is no `--legacy-zipcrypto` in v1. ZipCrypto is broken, and no
  recipient has needed it yet.
- The manifest lives only inside the parts. A manifest beside the parts
  would leak the names that `--hide-names` hides.

## 10. References

- stream-zip, password protection (AES-256, WinZip AE-2, and its metadata
  caveats): <https://stream-zip.docs.trade.gov.uk/get-started/password-protection>
- stream-zip on PyPI: <https://pypi.org/project/stream-zip/>
- stream-unzip on PyPI: <https://pypi.org/project/stream-unzip/>
- Bandizip, Mac Finder and encrypted zips (AES support from macOS 11):
  <https://en.bandisoft.com/bandizip/help/cannot-extract-zip-with-password-on-mac/>
- pyzipper on PyPI (last release 0.3.6, 2022-07-31): <https://pypi.org/project/pyzipper/>
- 7-Zip AES-256 with header encryption (`-mhe`) and volumes (`-v`):
  <https://www.cnx-software.com/2011/02/22/aes-256-encryption-and-file-names-encryption-with-7-zip-7z/>
