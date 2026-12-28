# Privacy

Last reviewed: 2026-12-28

`zipseal` and `zipseal-gui` run entirely on your computer. They do not
connect to the network, collect usage data, send telemetry, or transmit your
files, passwords, archive names or paths anywhere.

The apps read the inputs you choose and check the output folder you choose
for existing files and leftover temporary files. They write the archive files
and short-lived working files there, such as `.temp` files during a run.
With `--force`, existing outputs are renamed to backup files (named like
`.<output>.zipseal-backup-<token>`) that retain their previous permissions.
zipseal tries to restore the backups if the run fails before publication; if a
restore fails, it warns and leaves that backup file in place. That backup may
be the only remaining copy of the old output, so preserve it and recover the
old output before deleting the backup. After a
successful publication zipseal tries to delete the backups; if that cleanup
fails, any leftover backups are old versions and can be removed manually if
no longer needed.
`--self-test` (and the GUI smoke) creates and deletes test archives in the
system temp folder.

Passwords are handled in memory or read from the source you choose. With
`--generate-password`, the CLI prints the generated password once to standard
error (stderr) for you to copy; if you redirect or collect stderr, protect
that captured output because it can retain the password. The GUI shows the
generated password once in a dialog. If you click Copy in that dialog (or use
the entry's standard Copy command), the password goes on your system
clipboard. zipseal tries to clear the clipboard when you close the password
dialog or 60 seconds after the most recent copy, whichever comes first, but
only if it still holds the password. Other apps, or your operating system's
clipboard history or sync, may read or keep it before then.

zipseal never logs passwords and never writes them into the archive files;
only the encrypted archive is written to disk.

The Microsoft Store, PyPI, GitHub and your operating system have their own
privacy policies when you use those services; they are not part of zipseal.
Questions or reports can go to the project's GitHub Issues page:
<https://github.com/kgforais1/zipseal/issues>. GitHub Issues are public, so
please don't post passwords or private file contents there.
