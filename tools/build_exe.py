"""
Build the AEGIS desktop executable.

Usage:
    python tools/build_exe.py            # clean + build + verify
    python tools/build_exe.py --no-clean # skip cleaning build/ dist/

Prerequisites: pip install pyinstaller (see requirements-dev note in the
spec header). Output: dist/AEGIS/AEGIS.exe plus its runtime folder.
"""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "AEGIS.spec"
DIST = ROOT / "dist"
BUILD = ROOT / "build"
APP_DIR = DIST / "AEGIS"
EXE = APP_DIR / "AEGIS.exe"
DATA_HINTS = [
    "data",
    ".env",
]


def clean() -> None:
    for folder in (BUILD, DIST):
        if folder.exists():
            print(f"removing {folder}")
            shutil.rmtree(folder)


def build() -> int:
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        str(SPEC),
        "--noconfirm",
        "--distpath",
        str(DIST),
        "--workpath",
        str(BUILD),
    ]
    print(">", " ".join(command))
    return subprocess.call(command, cwd=str(ROOT))


def verify() -> int:
    if not EXE.exists():
        print(f"FAILED: {EXE} was not produced")
        return 1
    size_mb = EXE.stat().st_size / 1_000_000
    print(f"OK: {EXE} ({size_mb:.1f} MB)")

    # Shared-data launcher: start the exe via run_aegis.bat and it uses
    # the PROJECT FOLDER's data directory (AEGIS_BASE_DIR).
    try:
        from tools.make_shared_data_launcher import generate

        launcher = generate()
        print(f"Shared-data launcher: {launcher}")
        print("  -> double-click run_aegis.bat so the exe shares the")
        print("     project folder's data (candles, trades, learning DB)")
    except Exception as error:  # noqa: BLE001 - build must not fail here
        print(f"Launcher generation skipped: {error}")

    print("\nDeployment checklist:")
    print("  1. Keep the WHOLE dist/AEGIS folder together")
    print("  2. Copy your .env next to AEGIS.exe (never committed)")
    print("  3. Start via run_aegis.bat to share the project data dir")
    for hint in DATA_HINTS:
        target = APP_DIR / hint
        print(
            f"     - {target} "
            f"{'present' if target.exists() else '(will be created on first run)'}"
        )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-clean", action="store_true")
    args = parser.parse_args()

    if not args.no_clean:
        clean()
    code = build()
    if code != 0:
        return code
    return verify()


if __name__ == "__main__":
    sys.exit(main())
