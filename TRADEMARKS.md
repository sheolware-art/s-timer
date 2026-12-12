# Trademarks

The source code of S-Timer is free software under the
[GNU General Public License v3.0 or later](LICENSE). You may use, study, modify and share it under
the terms of that license.

The license covers the code. It does **not** grant rights to the following, which belong to
**Sheolware** (https://www.sheolware.com):

- the name **S-Timer**
- the name and logo of **Sheolware**, including the red SHEOLWARE wordmark drawn in the app
- the S-Timer application icon

## Allowed without asking

- Using the unmodified software under its original name.
- Redistributing the unmodified, official release under the original name, for example in a
  distribution repository, as long as it is not presented as endorsed by Sheolware.
- Referring to the project by name, for example "based on S-Timer" or "a fork of S-Timer".

## Packages from distributions and app stores

Linux distributions, app stores and package managers that people trust are welcome to package
S-Timer **under its own name, with the S-Timer icon and the SHEOLWARE wordmark**. This covers, among others:

- Flathub and other Flatpak repositories, and the Snap Store
- Debian, Ubuntu, Fedora, openSUSE, Arch Linux and the AUR, NixOS, Gentoo, Alpine, Void, Solus,
  and the distributions built on them
- Homebrew, MacPorts, winget, Scoop, Chocolatey
- FreeBSD ports and other BSD package collections

You may build S-Timer from the source yourself, and you may make the changes a package needs:

- build fixes and changes to install paths
- using the system's copies of libraries instead of the bundled ones
- turning off the app's own updater, if it has one, so updates come from your package manager
- security fixes and fixes backported from newer versions
- the packaging files themselves (manifests, spec files, desktop files, metainfo, sandbox
  permissions)

In return, please:

1. Keep the features, the name, the icon and the look as they are. A package that adds, removes
   or changes features is a fork, and needs its own name.
2. Make it clear where the package comes from, for example "packaged by the Debian team", so
   people know it is not an official Sheolware build. Send bug reports that are about your
   packaging to your own tracker.
3. Keep the license file and the copyright notices.

You do not need to ask first. We are glad to hear about your package, though: open an issue in
this repository and we will list it and help where we can.

## Not allowed without written permission

- Publishing a modified version under the name "S-Timer", or with the S-Timer icon or the
  SHEOLWARE wordmark. (Packages from distributions and app stores, as described
  above, are welcome.)
- Using the names or logos in a way that suggests Sheolware made, endorses or supports a product
  or service it does not.
- Publishing a modified version whose overall appearance (name, icon, colors, layout and theme
  together) is so close to the official S-Timer that users could mistake it for the official app
  or for a release by Sheolware.

## Look and feel

The interface code is covered by the GPL like the rest of the source, so you may reuse parts of
it. We ask that forks and derived apps give themselves their own visual identity, with their own
colors and theme, instead of shipping the S-Timer look unchanged.

## Forks

If you publish a modified version, please:

- give it a different name and icon
- remove the SHEOLWARE wordmark (`SHEOLWARE_GLYPHS` and the code that draws it in `kapatici.py`)
- change `APP_NAME` and `DESKTOP_ID` in `kapatici.py`, and `APP_ID` and `APP_NAME` in
  `install.sh`, so your version keeps its settings and install folder apart from the official one

This protects users from modified builds that look like the official one.

For permission requests, contact Sheolware at sheolmustafa@gmail.com or through https://www.sheolware.com.
