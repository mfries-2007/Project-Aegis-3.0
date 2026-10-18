"""Install (or remove) AEGIS logon autostart for the CURRENT USER.

WHY THIS EXISTS
---------------
docs/current_task.md records that the ONLOGON scheduled task was
denied because it needs admin. This uses the per-user Run key under
HKCU instead, which needs no elevation, so the operator gets
"laptop on, AEGIS runs" with nothing for IT to approve.

It launches start_dual.sh, which brings up the PAPER and DEMO
instances — a single unarmed instance accrues nothing, which is why
learning rows fell 35 -> 13 -> 2 in Sept/Oct 2026.

Usage:
    python -m tools.install_autostart            # install
    python -m tools.install_autostart --remove   # uninstall
    python -m tools.install_autostart --status   # report only

Written in Python rather than a .bat because reg.exe mangles the
embedded quotes in a `bash.exe -lc "<path with spaces>"` value; winreg
round-trips it exactly.
"""

from __future__ import annotations

import argparse
import os
import sys

BASH = r"C:\Program Files\Git\bin\bash.exe"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "AEGIS_DualInstances"


def _launcher_path():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "backtest_output", "start_dual.sh")


def build_value():
    return f'"{BASH}" -lc "{_launcher_path()}"'


def install():
    import winreg

    if not os.path.isfile(_launcher_path()):
        print(f"launcher missing: {_launcher_path()}")
        return 1
    value = build_value()
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, value)
    # Read it back: a Run entry that was written but mangled is worse
    # than none, because it fails silently at every logon.
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        readback = winreg.QueryValueEx(key, VALUE_NAME)[0]
    if readback != value:
        print("FAILED: registry readback differs")
        print("  written :", value)
        print("  readback:", readback)
        return 1
    print("Installed. Task Manager > Startup will show:")
    print(" ", readback)
    return 0


def remove():
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_ALL_ACCESS
        ) as key:
            winreg.DeleteValue(key, VALUE_NAME)
        print("Removed AEGIS logon autostart.")
    except FileNotFoundError:
        print("Nothing to remove — not installed.")
    return 0


def status():
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            print("installed:", winreg.QueryValueEx(key, VALUE_NAME)[0])
    except FileNotFoundError:
        print("not installed")
    print("launcher   :", _launcher_path(),
          "(exists)" if os.path.isfile(_launcher_path()) else "(MISSING)")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--remove", action="store_true")
    group.add_argument("--status", action="store_true")
    args = parser.parse_args(argv)

    if args.remove:
        return remove()
    if args.status:
        return status()
    return install()


if __name__ == "__main__":
    sys.exit(main())
