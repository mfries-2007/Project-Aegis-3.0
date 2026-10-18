#!/usr/bin/env python -X utf8
"""
Created by openhands. Mostly empty placeholder currently.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEGACY_DIR = ROOT / "data" / "instances" / "paper" / "data" / "wd"


def main(argv: list[str] | None = None) -> int:
    print("Starting prune_exceptional_candle_outliers...")
    print(f"cwd={Path.cwd()}")
    print(f"ROOT={ROOT}")
    print(f"LEGACY_DIR exists={LEGACY_DIR.exists()}")
    if LEGACY_DIR.exists():
        for p in sorted(LEGACY_DIR.rglob("*")):
            if p.is_file():
                print(f"  {p.relative_to(ROOT)}  ({p.stat().st_size} bytes)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
