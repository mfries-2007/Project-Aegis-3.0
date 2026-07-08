"""
General Utility Functions
"""

from datetime import datetime


def timestamp() -> str:
    """
    Returns current timestamp.
    """

    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def banner(app_name: str, version: str) -> str:
    """
    Returns application startup banner.
    """

    return f"""
============================================================
                     {app_name}
          Professional Trading Assistant
                 Version {version}
============================================================
"""