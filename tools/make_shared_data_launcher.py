"""
Generate the shared-data launcher for the packaged AEGIS exe.

Writes dist/AEGIS/run_aegis.bat which starts AEGIS.exe with
AEGIS_BASE_DIR pointing at the project folder, so the exe and dev runs
share one data directory (candles, trades, learning database).

Usage: python tools/make_shared_data_launcher.py   (or imported by
tools/build_exe.py, which runs it automatically)
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "dist" / "AEGIS"
BAT_NAME = "run_aegis.bat"


def project_dir() -> Path:
    return Path(os.environ.get("AEGIS_PROJECT_DIR", ROOT)).resolve()


def generate() -> Path:
    base = project_dir()
    app_dir = APP_DIR
    app_dir.mkdir(parents=True, exist_ok=True)
    content = (
        "@echo off\n"
        "rem AEGIS launcher - runs the packaged exe against the PROJECT FOLDER's\n"
        "rem data directory, so the exe and `python main.py` share candles,\n"
        "rem trades, and the learning database.\n"
        "setlocal\n"
        f'set "AEGIS_BASE_DIR={base}"\n'
        'start "" "%~dp0AEGIS.exe"\n'
        "endlocal\n"
    )
    path = app_dir / BAT_NAME
    # newline translation turns \n into \r\n on Windows - do not pre-mangle.
    path.write_text(content, encoding="utf-8")
    return path


if __name__ == "__main__":
    print(f"Launcher written: {generate()}")
    sys.exit(0)
