"""
Application Settings
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv


# Freeze-aware: in a PyInstaller build this is the .exe folder.
from core.paths import PROJECT_ROOT

ENV_FILE = PROJECT_ROOT / ".env"

# Explicitly load the project's .env file
load_dotenv(dotenv_path=ENV_FILE, override=False)


class Settings:
    def __init__(self) -> None:

        self.environment = os.getenv(
            "APP_ENV",
            "development",
        )

        self.log_level = os.getenv(
            "LOG_LEVEL",
            "INFO",
        )

        self.delta_api_key = os.getenv(
            "DELTA_API_KEY",
            "",
        ).strip()

        self.delta_api_secret = os.getenv(
            "DELTA_API_SECRET",
            "",
        ).strip()

    @property
    def has_credentials(self) -> bool:
        return bool(
            self.delta_api_key and
            self.delta_api_secret
        )


settings = Settings()