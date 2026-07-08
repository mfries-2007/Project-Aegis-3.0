"""
Delta Exchange Authentication Manager
"""

from __future__ import annotations

from urllib.parse import urlencode

from config.settings import settings
from core.exceptions import AuthenticationError

from exchange.delta_time import DeltaTime
from exchange.signer import RequestSigner


class AuthenticationManager:
    """
    Manages API authentication for Delta Exchange.
    """

    def __init__(self) -> None:

        self.api_key = settings.delta_api_key
        self.api_secret = settings.delta_api_secret

        if not self.api_key:
            raise AuthenticationError(
                "DELTA_API_KEY not found in .env"
            )

        if not self.api_secret:
            raise AuthenticationError(
                "DELTA_API_SECRET not found in .env"
            )

        self.signer = RequestSigner(self.api_secret)

    def build_headers(
        self,
        method: str,
        path: str,
        body: str = "",
        params: dict | None = None,
    ) -> dict:
        
        timestamp = DeltaTime.timestamp()

        query_string = ""

        if params:
            query_string = "?" + urlencode(params)

        signature = self.signer.sign(
            method=method,
            timestamp=timestamp,
            path=path,
            query_string=query_string,
            body=body,
        )

        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "AEGIS/0.1.0",
            "api-key": self.api_key,
            "timestamp": timestamp,
            "signature": signature,
        }

    def websocket_auth(self):
        
        timestamp = DeltaTime.timestamp()

        signature = self.signer.websocket_signature(
            timestamp
        )

        return {
            "type": "auth",
            "payload": {
                "api-key": self.api_key,
                "timestamp": timestamp,
                "signature": signature,
            },
        }