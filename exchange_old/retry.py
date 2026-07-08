"""
Retry Utilities
"""

from __future__ import annotations

import logging
import time
from functools import wraps

from config.constants import (
    MAX_RETRIES,
    RETRY_DELAY,
)


def retry(
    exceptions=(Exception,),
    retries: int = MAX_RETRIES,
    delay: float = RETRY_DELAY,
    backoff: float = 2.0,
):
    """
    Retry decorator with exponential backoff.
    """

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):

            current_delay = delay

            for attempt in range(1, retries + 1):

                try:
                    return func(*args, **kwargs)

                except exceptions as error:

                    logging.warning(
                        "Attempt %s/%s failed: %s",
                        attempt,
                        retries,
                        error,
                    )

                    if attempt == retries:
                        raise

                    time.sleep(current_delay)

                    current_delay *= backoff

        return wrapper

    return decorator