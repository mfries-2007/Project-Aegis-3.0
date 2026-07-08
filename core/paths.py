"""
Project Path Management
"""

from pathlib import Path


# Project Root
PROJECT_ROOT = Path(__file__).resolve().parent.parent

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