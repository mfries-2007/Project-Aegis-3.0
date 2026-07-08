"""
Custom Exceptions
"""


class AEGISError(Exception):
    """Base exception."""


class ConfigurationError(AEGISError):
    """Configuration error."""


class AuthenticationError(AEGISError):
    """Authentication error."""


class APIError(AEGISError):
    """REST API error."""


class WebSocketError(AEGISError):
    """WebSocket error."""


class ValidationError(AEGISError):
    """Validation error."""