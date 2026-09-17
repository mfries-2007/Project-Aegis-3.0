"""
Application Launcher
"""

import logging

from config.logging_config import configure_logging
from config.constants import APPLICATION_NAME
from core.paths import create_directories
from core.utils import banner
from core.version import VERSION


class Launcher:
    """
    Starts the AEGIS application.
    """

    def __init__(self):

        self.logger = None

    def initialize(self):

        print(banner(APPLICATION_NAME, VERSION))

        print("Loading configuration...")

        create_directories()

        print("Checking directories...")

        self.logger = configure_logging()

        print("Initializing logger...")

        logging.info("AEGIS initialized successfully.")

        self._ingest_learning_records()

        print("Initialization successful.")

    def _ingest_learning_records(self):
        """
        Sync closed trades into the file-based learning database.
        Deduplicated by trade id; failures must never block startup.
        """
        try:
            from learning.database import LearningDatabase

            summary = LearningDatabase().ingest_all()
            if summary["added"]:
                print(
                    "Learning records: "
                    f"{summary['added']} added, "
                    f"{summary['duplicate']} already stored"
                )
        except Exception as error:  # noqa: BLE001 - startup must not break
            logging.warning("Learning ingest skipped: %s", error)

    def run(self):

        self.initialize()

        logging.info("Application started.")

        print()

        print("AEGIS is ready.")