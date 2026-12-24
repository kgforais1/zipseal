# Quick start

Last reviewed: 2026-12-10

## Install

zipseal runs on macOS, Linux and Windows and needs Python 3.11 or later and
[`uv`](https://docs.astral.sh/uv/). The published package (0.3.1) predates
Windows support, so on Windows install from source until the next release
(this also needs [Git](https://git-scm.com/) on your `PATH`):
`uv tool install git+https://github.com/kgforais1/zipseal.git`.

The CLI is published on PyPI and remains source-installable. Run it without
installing:

```sh
uvx zipseal --help
```

Or install it:

```sh
uv tool install zipseal
```

The source install remains available for unreleased code:

```sh
uv tool install git+https://github.com/kgforais1/zipseal.git
```

`uvx` runs the CLI without an install; `uv tool install` puts `zipseal` on
your `PATH`. From a clone, `uv tool install .` does the same, and
`uv run zipseal …` runs it without installing.

## Make one encrypted zip

```sh
zipseal reports/ notes.txt -o bundle.zip --generate-password
```

zipseal prints the generated password once, on stderr. Send it to the
recipient through a different channel than the zip, such as a phone call or
a separate message.

## Split into parts for email

```sh
zipseal reports/ -o bundle.zip --max-size 20MB --generate-password
```

This writes `bundle-volume01-of-03.zip`, `bundle-volume02-of-03.zip` and so on.
Every part is a complete zip that opens on its own, and no part is larger
than 20 MB. All parts use the same password.

## Hide the file names too

```sh
zipseal reports/ -o bundle.zip --max-size 20MB --hide-names --generate-password
```

Without `--hide-names`, anyone can list the file names, sizes and dates in a
zip without the password. With it, each part holds a single encrypted
`payload.zip`. The recipient opens the part with the password, then opens
`payload.zip`, which needs no password.

## Check before writing

```sh
zipseal reports/ -o bundle.zip --max-size 20MB --dry-run
```

`--dry-run` lists what would be archived and the most parts it could take.
It writes nothing and asks for no password.

The same job, with a window instead of a command line, is in
[the GUI guide](gui.md).

Next: [CLI reference](cli.md), [opening the archives](opening-archives.md),
and [security notes](security.md).
