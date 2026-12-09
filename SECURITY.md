# Security Policy

S-Timer shuts the computer down and its installer downloads packages and can install Python with
the system package manager. Security reports are taken seriously and handled with priority by
**Sheolware**.

## Supported versions

Security fixes are released for the latest published version only. Please update before you
report a problem.

## Reporting a vulnerability

**Do not open a public issue for security problems.**

Report privately through one of these channels:

- the **Report a vulnerability** button in the repository's Security tab (GitHub private
  vulnerability reporting)
- email: sheolmustafa@gmail.com
- the contact options on https://www.sheolware.com

Please include:

- your distribution, desktop environment and S-Timer version
- a description of the problem and its impact
- steps to reproduce, or a proof of concept

## What to expect

- Acknowledgement of your report within **3 working days**
- An initial assessment within **10 working days**
- A fix, release and public advisory, coordinated with you

You are credited in the advisory unless you ask not to be.

## Scope

In scope:

- another local user or program controlling a running S-Timer, for example starting, changing or
  cancelling a shutdown
- `install.sh` writing outside its own install locations, or installing something other than
  Python 3, pip and PySide6
- downloads by `install.sh` that could be replaced by an attacker

Out of scope:

- the computer shutting down when the countdown the user started ends
- problems that need an attacker who already controls the user's account
- issues in third-party software (Qt, PySide6, the desktop session) that should be reported to
  those projects
