# Changelog

All notable user-facing changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/), and this project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `zipseal-gui --gui-smoke` needs a display and drives the real window through
  a synthetic create-and-reopen round trip with an internal random password.

### Changed

- A source whose size or modification time changed since collection
  (including a source rewritten in place at the same size or only `touch`ed)
  now stops the run
  ([plan](dev-docs/plans/archive/2026-12-26-source-rewrite-detection.md)).

## [0.4.0] - 2026-12-26

### Added

- On Windows, `--password-file` now warns when the file's permissions let other
  users read it, as the mode-bit warning already did on macOS and Linux.

- The Windows app ships as an unsigned x64 zip (`zipseal-gui-<version>-windows-x64.zip`):
  unzip it and run `zipseal-gui.exe`. The CLI also works on Windows. SmartScreen
  warns about the unsigned build; the release includes `SHA256SUMS` and the
  build-provenance attestations for every artifact.
- `zipseal --self-test` checks an installation end to end (and
  `zipseal-gui --self-test` also checks that Tk is bundled), printing one
  line and exiting 0 or 3. The frozen-app release smokes run it.

## [0.3.1] - 2026-12-10

### Changed

- In the GUI, Cancel now stops a run while a part is being verified, and the
  status line reports the plaintext bytes checked so far. The CLI output is
  unchanged
  ([plan](dev-docs/plans/archive/2026-11-28-gui-cancel-verification.md)).
- The PyPI package page now carries the README and project links from this
  release onward
  ([plan](dev-docs/plans/2026-11-02-gui-executables.md)).

## [0.3.0] - 2026-11-24

### Added

- A Linux app, `zipseal-gui-0.3.0-linux-x86_64.AppImage` and
  `zipseal-gui-0.3.0-linux-x86_64.tar.gz`, needs no Python, no `uv` and no
  terminal. It targets x86_64 and glibc 2.35 or later. The AppImage uses FUSE
  and falls back to `--appimage-extract-and-run`; the tarball runs from any
  folder.
- The CLI is published on PyPI as `zipseal` (0.3.0 uploaded 2026-11-28).
  `uvx zipseal` runs it without an install; `uv tool install zipseal` adds
  `zipseal` and `zipseal-gui` to `PATH`. The GitHub source install remains
  available
  ([plan](dev-docs/plans/2026-11-02-gui-executables.md)).
- macOS and Linux download, first-run and troubleshooting docs, including the
  measured glibc floor, AppImage FUSE and generated-password recovery.
- The tag-to-draft release workflow builds, smoke-tests and attaches the Linux
  AppImage and tarball, with the measured glibc floor and build info in the
  release notes.

### Changed

- The macOS app remains signed and notarized. The Windows app remains
  deferred until the core filesystem port lands.

## [0.2.0] - 2026-11-19

### Added

- A signed and notarized macOS app, `zipseal-gui-0.2.0-macos-arm64.dmg`,
  needs no Python, no `uv` and no terminal: open the disk image and drag
  `zipseal-gui.app` to Applications. The CLI stays source-installable.
  Windows and Linux builds follow.
- `zipseal-gui.command`: double-click it in Finder to open the zipseal window
  from a clone, with no install step. It finds `uv` even when Finder's shell
  has it off `PATH`, and gives itself the zipseal icon on first run.
  `scripts/install.sh` sets the icon too (`user-docs/gui.md`,
  [plan](dev-docs/plans/archive/2026-10-18-gui-command-launcher.md)).
- The window's `Max part size` now offers presets from 10 MB to 20 GB, plus
  `Custom…` with a clearly labeled `Custom size (MB)` box. The list no longer
  accepts free text.
- The zipseal window shows the project icon in the macOS Dock, the Windows
  taskbar and the title bar. Tk 9 reads the SVG directly; an older Tk uses a
  sibling PNG when one is present. A window whose icon cannot be loaded at
  all keeps Tk's default icon instead of failing to open.
- A project icon (`src/zipseal/icon.svg`) and CI, audit, Python, AES-256 and
  license badges at the top of the README.

- Password guidance in `user-docs/security.md`: concrete minimums (16+
  characters drawn from the 62 letters and digits, or five unrelated words)
  for people who must choose their own password instead of using
  `--generate-password`, with the reasoning behind them and how they compare
  to a generated password.

- `zipseal-gui`, a Tkinter window over the same core. It adds files and
  folders, sets the part size, level, excludes and name hiding, runs a dry
  run, and shows progress and warnings in a log area (`user-docs/gui.md`).
- A generated password is shown once in a modal after a successful run, never
  in the log area, and the clipboard it may be copied to is cleared soon
  after.
- The window asks before replacing outputs from an earlier run, instead of
  stopping, and nothing is saved between sessions.

### Fixed

- `zipseal --version` reports the package version, so an upgrade to 0.2.0 no
  longer prints 0.1.0.
- The window keeps its icon when Tk uses the PNG fallback. The image used to
  disappear as soon as it was set, because Tkinter deletes a `PhotoImage`
  once nothing in Python still refers to it. If Tk cannot apply the icon,
  the window still opens with the default icon.
- `Save as…` now opens in the output's folder with only its file name filled
  in. Before, the name field held the whole old path, so a typed name was
  added to it.

### Changed

- Split outputs are now named `NAME-volumeNN-of-MM.zip` instead of
  `NAME-partNN-of-MM.zip`. The existing-output check and `--force` match the
  new names only, so old `-part` files are left alone. Old `-part` archives
  are still skipped as inputs, and a run lists old `-part` archives in a warning.
- Temporary files are now named `NAME-volumeNN.zip.temp` instead of
  `.partial`. Leftover temporary files from older versions
  (`NAME-volumeNN.zip.partial` and `NAME-partNN.zip.partial`) still stop a run
  and are still skipped as inputs. Other files ending in `.partial` or `.temp`
  are archived like any other file.
- The window has a Cancel button while a run works. It stops the run at the
  next progress checkpoint, with no error dialog. zipseal tries to remove the
  run's `.temp` files, and warns about any it could not delete. A run that is
  already publishing its parts finishes.
- In a terminal, a run says that Ctrl-C cancels it. zipseal then tries to
  remove the run's temporary files, and warns about any it could not delete.
- A run now prints a notice before its `.temp` files appear, asking you not
  to rename, move or open them until it finishes.

## [0.1.0] - 2026-10-08

### Added

- `zipseal PATH... -o OUT.zip` writes one AES-256 (WinZip AE-2) zip,
  verifies it, and publishes it without overwriting existing files.
- Password from a prompt, an environment variable, a file, or
  `--generate-password`.
- `--max-size` splits output into parts that each open on their own and
  never exceed the cap. `--order size` packs into fewer parts.
- `--hide-names` nests each part's files in an inner zip inside one encrypted
  `payload.zip`, so names, sizes and dates are hidden without the password.
- `--manifest` adds `MANIFEST.txt` to every part, listing which part holds
  each file.
- `--dry-run`, `--exclude`, `--follow-symlinks`, `--level`, `--force` and
  `--no-verify`.

### Fixed

- A file name containing bytes that look like a Zip64 locator no longer makes verification fail.
