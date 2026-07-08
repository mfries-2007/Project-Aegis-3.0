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

        print("Initialization successful.")

    def run(self):

        self.initialize()

        logging.info("Application started.")

        print()

        print("AEGIS is ready.")