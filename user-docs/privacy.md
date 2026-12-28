# Privacy

Last reviewed: 2026-12-27

`zipseal` and `zipseal-gui` run entirely on your computer. They do not
connect to the network, collect usage data, send telemetry, or transmit your
files, passwords, archive names or paths anywhere.

The apps read only the inputs you choose and write only the archive files and
temporary `.temp` files you ask them to create in the output folder you
choose. Passwords are handled in memory or read from the source you choose.
With `--generate-password`, the CLI prints the generated password once to
standard error (stderr) for you to copy; if you redirect or collect stderr,
protect that captured output because it can retain the password. The GUI
shows the generated password once in a dialog. zipseal never logs passwords
and never writes them into the archive files; only the encrypted archive is
written to disk.

The Microsoft Store, PyPI, GitHub and your operating system have their own
privacy policies when you use those services; they are not part of zipseal.
Questions or reports can go to the project's GitHub Issues page:
<https://github.com/kgforais1/zipseal/issues>.
