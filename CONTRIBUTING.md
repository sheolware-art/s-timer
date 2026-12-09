# Contributing to S-Timer

Thank you for your interest in S-Timer. Bug reports and code contributions are welcome.

S-Timer is developed and maintained by **Sheolware** (https://www.sheolware.com, sheolmustafa@gmail.com).

## Before you start

- For security problems, do not open a public issue. Follow [SECURITY.md](SECURITY.md).
- For larger changes, open an issue first so the approach can be agreed before you write code.

## Reporting bugs

Include:

- distribution and version (for example Ubuntu 24.04, Fedora 41, Arch)
- desktop environment (KDE Plasma, GNOME, Xfce …) and whether it runs on Wayland or X11
- PySide6 version (`python3 -c "import PySide6; print(PySide6.__version__)"`)
- what you did, what you expected, and what happened

## Development

```sh
python3 kapatici.py --test    # nothing is shut down in test mode
```

Always use `--test` while you work on the code. Without it, the computer really shuts down when
the countdown ends.

## Pull requests

1. Fork the repository and create a branch from `main`.
2. Keep each pull request focused on one change.
3. Check the code before you open the pull request:

   ```sh
   ruff check kapatici.py
   bash -n install.sh
   ```

4. Describe what changed and on which desktops you tested it.

## Code style

- Match the style of the surrounding code. The interface text is English; code comments are
  Turkish.
- Keep S-Timer a single file with no dependencies besides PySide6.
- Shut down only through the desktop session over D-Bus, never with `systemctl` or `shutdown`
  directly, so open apps can save their work.

## License

By contributing, you agree that your contributions are licensed under the
[GNU General Public License v3.0 or later](LICENSE), the license of this project.

The names "S-Timer" and "Sheolware" and the SHEOLWARE wordmark are not covered by the code license.
See [TRADEMARKS.md](TRADEMARKS.md).
