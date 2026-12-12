# S-Timer

A shutdown timer for Linux with a glassy, skeuomorphic look. Pick a time, press Start, and
S-Timer shuts the computer down when the countdown ends.

S-Timer is a single Python file built with PySide6 (Qt 6). It asks your desktop session to shut
down, the same way the "Shut Down" item in your menu does, so open apps get the chance to save
their work. It has no telemetry and needs no network connection.

<p align="center">
  <img src="screenshots/main.png" width="300" alt="S-Timer set to 2 hours 30 minutes">
  <img src="screenshots/countdown.png" width="300" alt="S-Timer counting down">
</p>
<p align="center">
  <img src="screenshots/mini-window.png" width="300" alt="The S-Timer mini window">
</p>

S-Timer is free and open source software, developed by **Sheolware** and released under the
[GNU General Public License v3.0 or later](LICENSE).

- Website: https://www.sheolware.com/s-timer/
- Email: sheolmustafa@gmail.com
- Contributing: [CONTRIBUTING.md](CONTRIBUTING.md)
- Security reports: [SECURITY.md](SECURITY.md)

---

## Features

- Slider from 1 minute to 3 hours, presets from 15 minutes to 3 hours, and a Custom box for up to
  24 hours
- Custom time as minutes (`75`), hours and minutes (`2:15`), or a clock time to shut down at
  (`23:30`)
- Pause, resume, and **+ 5 min** while the countdown runs, also from the last-minute notification
- A warning one minute before shutdown
- Mini window in the bottom-right corner of the screen
- Keeps the computer awake while the countdown runs, so it does not go to sleep before the
  shutdown
- Test mode that runs the countdown without shutting anything down

### Keyboard

| Key | Action |
|-----|--------|
| Space | start, pause and resume |
| Esc | switch to the mini window |
| Mouse wheel on the slider | change the time in 5-minute steps |

### Supported desktops

Shutdown and the sleep lock go through D-Bus to the desktop session:

- KDE Plasma
- Xfce
- GNOME and desktops that use the GNOME session manager

Notifications use the freedesktop notification standard, so they work on KDE, GNOME, Xfce, MATE,
Cinnamon, LXQt, Budgie, dunst, mako and others.

---

## Install

```sh
bash install.sh               # install, or update / remove an existing install
bash install.sh --uninstall   # remove
```

The installer:

- installs for the current user only, in `~/.local/share/s-timer`, with no administrator password
- adds S-Timer to the application menu and puts a shortcut on the desktop
- installs Python 3 with the system package manager if it is missing (pacman, apt, dnf or
  zypper; this step asks for your password)
- downloads PySide6 from PyPI into the app folder if your system does not have it, and removes it
  again when you uninstall

You can also double-click `install.sh`. It then opens a terminal window so you can follow the
download.

## Run without installing

Requirements: Python 3.9 or newer and PySide6 (`pip install PySide6-Essentials`, or your
distribution's PySide6 package with QtDBus).

```sh
python3 kapatici.py           # shuts the computer down when the countdown ends
python3 kapatici.py --test    # test mode: nothing is shut down
```

Settings are saved in `~/.config/S-Timer/S-Timer.conf`.

---

## License

Copyright © 2026 Sheolware

S-Timer is free software: you can redistribute it and/or modify it under the terms of the GNU
General Public License as published by the Free Software Foundation, either version 3 of the
License, or (at your option) any later version.

S-Timer is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even
the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
[GNU General Public License](LICENSE) for more details.

### Trademarks

The names "S-Timer" and "Sheolware", the SHEOLWARE wordmark and the S-Timer icon are not covered by
the code license. Modified versions must use a different name and icon and must not look so close
to the official app that users could mistake one for the other. See [TRADEMARKS.md](TRADEMARKS.md).

Linux distributions and app stores such as Flathub, Debian, Fedora, Arch, Homebrew and winget
are welcome to package S-Timer under its own name and icon; see
[TRADEMARKS.md](TRADEMARKS.md#packages-from-distributions-and-app-stores).

### Third-party components

| Component | License |
|-----------|---------|
| [PySide6 / Qt for Python](https://www.qt.io/qt-for-python) (not included, installed separately) | LGPL-3.0 |
| [Michroma](https://fonts.google.com/specimen/Michroma) letter shapes, used for the SHEOLWARE wordmark | SIL Open Font License 1.1, see [licenses/Michroma-OFL.txt](licenses/Michroma-OFL.txt) |

---

**Sheolware** · https://www.sheolware.com · sheolmustafa@gmail.com
