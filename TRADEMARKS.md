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

## Not allowed without written permission

- Publishing a modified version under the name "S-Timer", or with the S-Timer icon or the
  SHEOLWARE wordmark.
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
