"""
AEGIS Delta SDK Client
"""

from __future__ import annotations

from delta_rest_client import DeltaRestClient

from config.settings import settings


class DeltaClient:

    """
    Wrapper around the official Delta SDK.
    """

    def __init__(self) -> None:

        self.client = DeltaRestClient(
            base_url="https://api.delta.exchange",
            api_key=settings.delta_api_key,
            api_secret=settings.delta_api_secret,
        )

    def sdk(self) -> DeltaRestClient:
        return self.client