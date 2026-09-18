"""
Build the AEGIS desktop executable.

Usage:
    python tools/build_exe.py            # clean + build + verify
    python tools/build_exe.py --no-clean # skip cleaning build/ dist/

Prerequisites: pip install pyinstaller (see requirements-dev note in the
spec header). Output: dist/AEGIS/AEGIS.exe plus its runtime folder,
then deployed to the PROJECT ROOT (AEGIS.exe + _internal), where
core/paths.py resolves BASE_DIR = the exe folder = the project root -
so the exe shares the root's data folder and .env with dev runs with no
launcher or AEGIS_BASE_DIR wiring needed.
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


def deploy_to_root() -> int:
    """Copy AEGIS.exe and the _internal folder into the project root."""

    import os

    internal_src = APP_DIR / "_internal"
    exe_target = ROOT / "AEGIS.exe"
    internal_target = ROOT / "_internal"
    if not internal_src.exists():
        print(f"FAILED: {internal_src} missing — unexpected build layout")
        return 1
    if internal_target.exists():
        shutil.rmtree(internal_target)
    shutil.copytree(internal_src, internal_target)
    shutil.copy2(EXE, exe_target)

    # Ensure .env is present in the root (the exe reads the root's copy;
    # never print or commit it).
    env_src = ROOT / ".env"
    env_dist = APP_DIR / ".env"
    if not env_src.exists() and env_dist.exists():
        shutil.copy2(env_dist, env_src)
    size_mb = exe_target.stat().st_size / 1_000_000
    print(f"Deployed: {exe_target} ({size_mb:.1f} MB) + _internal\\")
    print("  -> frozen BASE_DIR = project root: shares root data\\ and .env")
    return 0


def verify() -> int:
    if not EXE.exists():
        print(f"FAILED: {EXE} was not produced")
        return 1
    size_mb = EXE.stat().st_size / 1_000_000
    print(f"OK: {EXE} ({size_mb:.1f} MB)")

    code = deploy_to_root()
    if code != 0:
        return code

    print("\nDeployment checklist:")
    print("  1. AEGIS.exe now lives in the PROJECT ROOT — double-click it")
    print("  2. It reads/writes the SAME data\\ and .env as python main.py")
    print("  3. Keep AEGIS.exe next to _internal\\ (do not move one alone)")
    for hint in DATA_HINTS:
        target = ROOT / hint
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
