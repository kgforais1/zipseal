# The zipseal window

Last reviewed: 2026-12-28

`zipseal-gui` opens a window that does the same job as the `zipseal` command.
The archives are the same either way, and the same rules apply. Options the
window does not show keep their usual defaults.

## Get the app

Download the files from the
[latest release](https://github.com/kgforais1/zipseal/releases/latest). The
frozen app needs no Python and no `uv`.

| Platform | Download | First run |
|---|---|---|
| macOS (Apple silicon) | `zipseal-gui-<version>-macos-arm64.dmg` | Open the DMG, drag `zipseal-gui.app` to Applications, and launch it. The app is signed and notarized; macOS 11 or later. |
| Linux (x86_64, v0.3.0 or later) | `zipseal-gui-<version>-linux-x86_64.AppImage` or `.tar.gz` | `chmod +x` the AppImage and run it. Without FUSE, run it with `--appimage-extract-and-run` (see [app troubleshooting](troubleshooting-app.md)). The tarball extracts to a `zipseal-gui/` folder and runs from anywhere. Needs glibc 2.35 or later. |
| Windows (x64, v0.4.0 or later) | `zipseal-gui-<version>-windows-x64.zip` | Unzip it and run `zipseal-gui.exe`. Unsigned, so SmartScreen warns; see [app troubleshooting](troubleshooting-app.md). |

The Linux artifacts are published starting with v0.3.0 and the Windows
artifacts starting with v0.4.0. The
[CLI](../README.md#install-the-cli) is published on PyPI and remains
source-installable. Use `uvx zipseal`, or `uv tool install zipseal`, which also
puts `zipseal-gui` on your `PATH`.

The window needs Tk. The frozen app bundles it, and uv's managed Pythons
include it; a Linux distribution Python may need its Tk package, such as
`python3-tk` on Debian and Ubuntu. The CLI works without Tk.

`<version>` is the release you downloaded, such as `0.3.0`. The frozen window
does not show a version; the download filename and the release page do. See
[app troubleshooting](troubleshooting-app.md) if a download will not start.

### Run from a clone (macOS)

On macOS, double-click `zipseal-gui.command` in a clone of the project. Finder
opens Terminal, and Terminal opens the zipseal window. Leave the Terminal
window open: it shows any error, and closing it closes zipseal. The first run
gives the file the zipseal icon. It runs zipseal on a Python that uv
manages, because those always include Tk, so the first run may pause while uv
downloads one. On that Python, the window shows the zipseal icon in the Dock
or taskbar.

If the copy came from a downloaded ZIP rather than `git clone`, macOS may
refuse to open it. Open System Settings → Privacy & Security, and press
`Open Anyway` next to the message about `zipseal-gui.command`
([Apple's guide](https://support.apple.com/en-ie/102445)). From a terminal,
`xattr -d com.apple.quarantine zipseal-gui.command` does the same.

From a terminal in a clone of the project:

```sh
uv run zipseal-gui
```

That runs it without installing anything. To put it on your `PATH`, next to
the `zipseal` command:

```sh
scripts/install.sh
```

That installs `zipseal-gui` as an editable tool, so it picks up changes to the
project. On macOS it also gives `zipseal-gui.command` its icon. `scripts/install.sh --release` installs a snapshot instead, and
`scripts/install.sh --uninstall` removes both commands. You need Python 3.11
or later and [`uv`](https://docs.astral.sh/uv/). The window needs a display:
over an SSH session, use the CLI.

## Add what you want to archive

`Add files…` picks individual files. `Add folder…` picks a folder, and
everything inside it is included. `Remove` takes the selected rows out of the
list. A folder is stored under its own name, so `~/data/reports` becomes
`bundle.zip` → `reports/…`; a file is stored at the top level under its own
name.

Add as many files and folders as you like. A file already in the list is not
added twice.

## Choose where it goes

Type the output name, or press `Save as…` and pick one. The name usually ends
in `.zip`. zipseal checks the folder can hold the output before it writes
anything.

## Options

| Control | What it does |
|---|---|
| `Max part size` | The cap for each part. `no limit` writes one zip. The presets run from 10 MB to 20 GB. Choose `Custom…` to type your own. |
| `Custom size (MB)` | Used only with `Custom…`. A number of megabytes, where 1 MB is 1,000,000 bytes, as in the CLI. Decimals such as `7.5` work. |
| `Compression level` | `0` to `9`. `6` is the default and `0` stores files without compressing them. |
| `Hide names` | Nest each part's files inside one encrypted `payload.zip`, so names, sizes and dates are not readable without the password. |
| `Follow symlinks` | Follow symlinks. Without it, they are skipped with a note in the log. |
| `Overwrite existing files` | Replace outputs from an earlier run. zipseal tries to restore old outputs if this run fails; a failed restore warns and leaves a backup that may be the only copy of the old output—recover it before deleting. |
| `Excludes` | One glob per line, such as `*.tmp`. `.DS_Store`, files starting with `._` and `Thumbs.db` are always skipped. |

With several parts, they are named `bundle-volume01-of-03.zip` and so on. Every
part opens on its own, with the same password.

## Password

Type the password twice, or tick `Generate a password` and let zipseal make a
random 24-character one. Both fields are always masked, and there is no button
to reveal what you typed. The two boxes are switched off while
`Generate a password` is ticked.

An empty password is refused, and a short one is warned about in the log,
before anything is written. AES-256 (AE-2) derives its key with PBKDF2 at only
1,000 iterations, so a guessable password is the weak point. Prefer a generated
one. Send it through a different channel than the zip, such as a phone call.

## Run it

`Dry run` lists what would be archived and the most parts it could take. It
writes nothing and asks for no password.

`zipseal-gui --self-test` (run from a terminal) checks the app end to end
without opening a window, including that Tk is bundled, and prints one
line. `zipseal-gui --gui-smoke` needs a display and instead drives the real
window through one create-and-reopen round trip.

`Create archive` does the work. The bar moves while parts are written, the
status line says which part is being written or verified, and the log area
collects the notes the command prints on stderr. Warnings, such as a skipped
symlink or a password shorter than 12 characters, appear there too.

Both fields are cleared after every run, whether it worked or not.

### The generated password

After a successful run, a window shows the generated password once. Copy it
with the `Copy` button or with your keyboard, then close the window.

Either way of copying puts the password on your clipboard, and other apps
can read a clipboard. zipseal tries to clear it when you close that window or
60 seconds after the most recent copy, whichever comes first, but only if the
clipboard still holds the password. Other apps can still take it in between,
so copy it and move on. The password is never written to the log area.

You cannot close the main window while an archive is being written. That
keeps a generated password from being lost before it is shown.

### If something goes wrong

A dialog says what happened, in the same words the command would use. Nothing
is written: parts are made under a temporary name ending in `.temp`, and only
renamed after they are verified. zipseal tries to remove every `.temp` file
when a run fails, and the log area lists any it could not delete. The log area says when they appear. Do not rename, move or open them
while the run works. If an earlier run was killed and left `.temp` files in
the way, the next run stops and lists them. Delete those, then try again.

Press Cancel to stop a run. It takes effect at the next progress checkpoint.
While a part is being verified, the status line counts the bytes checked. A
cancel lands within a non-empty data chunk; zero-byte entries and the
metadata/structural checks that follow the data are not chunked, so a cancel
there lands at the next part check. Then zipseal writes no archive and says so
in the log area. It tries to remove its `.temp` files, and the log area lists
any it could not delete. If zipseal is already publishing the parts, the run
finishes, the archive stays, and the status says `done`. The window cannot
close while a run works, so cancel it first. A dry run cannot be cancelled,
so wait for it to finish.

## What the window keeps

Nothing. No settings are saved, so your password, output name and options
last as long as the window does.

## See also

- [Quick start](quick-start.md) for the same job from a terminal.
- [CLI reference](cli.md) for every option.
- [App troubleshooting](troubleshooting-app.md) for downloads, Linux FUSE and
  missing versions.
- [Security notes](security.md) for what is protected and what is visible.
