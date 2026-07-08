"""
Delta Exchange Request Signer
"""

from __future__ import annotations

import hashlib
import hmac


class RequestSigner:
    """
    Creates request signatures for Delta Exchange.
    """

    def __init__(self, api_secret: str):
        self.api_secret = api_secret.encode("utf-8")

    def sign(
        self,
        method: str,
        timestamp: str,
        path: str,
        query_string: str = "",
        body: str = "",
    ) -> str:
        """
        Official signing payload:

        METHOD + TIMESTAMP + PATH + QUERY_STRING + BODY
        """

        payload = (
            method.upper()
            + timestamp
            + path
            + query_string
            + body
        )

        return hmac.new(
            self.api_secret,
            payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def websocket_signature(self, timestamp: str) -> str:
        """
        WebSocket authentication signature.
        """

        payload = "GET" + timestamp + "/live"

        return hmac.new(
            self.api_secret,
            payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()