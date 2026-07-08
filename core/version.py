"""
AEGIS Version Information
"""

APP_NAME = "AEGIS"
APP_DESCRIPTION = "Professional Trading Assistant"

VERSION_MAJOR = 0
VERSION_MINOR = 1
VERSION_PATCH = 0

VERSION = f"{VERSION_MAJOR}.{VERSION_MINOR}.{VERSION_PATCH}"


def get_version() -> str:
    """
    Returns the application version.
    """
    return VERSION