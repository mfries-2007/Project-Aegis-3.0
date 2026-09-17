"""
Project Path Management

Works identically in development and in a frozen (PyInstaller) build:

- dev    : BASE_DIR is the repository root (parent of core/).
- frozen : BASE_DIR is the folder containing AEGIS.exe, so data,
           logs, .env, and the candle archive live next to the
           executable - portable, user-visible, backed up with it.

Override for any deployment: set AEGIS_BASE_DIR to a directory and
every path below derives from it.
"""

import os
import sys
from pathlib import Path


def _base_dir() -> Path:
    override = os.environ.get("AEGIS_BASE_DIR")
    if override:
        return Path(override).resolve()
    if getattr(sys, "frozen", False):
        # PyInstaller: the directory holding the launcher executable.
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


# Base directory: repository root in dev, .exe folder when frozen.
BASE_DIR = _base_dir()

# Project Root (kept as the historical name - many modules import it)
PROJECT_ROOT = BASE_DIR

# Configuration
CONFIG_DIR = PROJECT_ROOT / "config"

# Data
DATA_DIR = PROJECT_ROOT / "data"
LOG_DIR = DATA_DIR / "logs"
CACHE_DIR = DATA_DIR / "cache"
JOURNAL_DIR = DATA_DIR / "journal"
REPORT_DIR = DATA_DIR / "reports"

# Documentation
DOCS_DIR = PROJECT_ROOT / "docs"

# UI
UI_DIR = PROJECT_ROOT / "ui"


def create_directories() -> None:
    """
    Create required project directories if they do not exist.
    """

    directories = [
        DATA_DIR,
        LOG_DIR,
        CACHE_DIR,
        JOURNAL_DIR,
        REPORT_DIR,
    ]

    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)