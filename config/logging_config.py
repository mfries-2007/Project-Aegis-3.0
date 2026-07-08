"""
Logging Configuration
"""

import logging

from logging.handlers import RotatingFileHandler

from core.paths import LOG_DIR

from config.constants import (
    LOG_FILE_NAME,
)

from config.settings import settings


def configure_logging():

    LOG_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    log_file = LOG_DIR / LOG_FILE_NAME

    logger = logging.getLogger()

    logger.setLevel(settings.log_level)

    logger.handlers.clear()

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    )

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )

    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler()

    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    return logger