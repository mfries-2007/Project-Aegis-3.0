"""
Delta Exchange Time Utilities
"""

from __future__ import annotations

import time


class DeltaTime:
    """
    Timestamp provider.
    """

    @staticmethod
    def timestamp() -> str:
        return str(int(time.time()))