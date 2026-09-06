"""
AEGIS HTTP Client
"""

from __future__ import annotations

import time
import json
from urllib.parse import urlencode

import requests

from config.settings import settings

from exchange.endpoints import BASE_URL
from exchange.signer import sign


class ExchangeClient:

    def __init__(self):

        self.session = requests.Session()

        self.base_url = BASE_URL

        self.api_key = settings.delta_api_key

        self.api_secret = settings.delta_api_secret

    def _ensure_credentials(self):
        if not self.api_key or not self.api_secret:
            raise RuntimeError(
                "Delta Exchange credentials are missing. "
                "Set DELTA_API_KEY and DELTA_API_SECRET in .env."
            )

    def _headers(

        self,

        method: str,

        path: str,

        params: dict | None = None,

        body: str = "",

    ):

        self._ensure_credentials()
        timestamp = str(int(time.time()))

        query = ""

        if params:

            query = "?" + urlencode(params)

        payload = (
            method.upper()
            + timestamp
            + path
            + query
            + body
        )

        signature = sign(
            self.api_secret,
            payload,
        )

        return {
            "api-key": self.api_key,
            "timestamp": timestamp,
            "signature": signature,
            "Content-Type": "application/json",
        }

    def _request(self, method, path, params=None, body=None):
        body_string = ""
        if body is not None:
            body_string = json.dumps(body, separators=(",", ":"))
        headers = self._headers(method, path, params=params, body=body_string)
        request = self.session.request(
            method,
            self.base_url + path,
            headers=headers,
            params=params,
            data=body_string or None,
            timeout=10,
        )
        try:
            request.raise_for_status()
        except requests.HTTPError as exc:
            raise RuntimeError(
                f"Delta Exchange HTTP {request.status_code}: {request.text[:500]}"
            ) from exc
        try:
            payload = request.json()
        except ValueError as exc:
            raise RuntimeError("Delta Exchange returned invalid JSON") from exc
        if isinstance(payload, dict) and payload.get("success") is False:
            raise RuntimeError(
                f"Delta Exchange rejected request: "
                f"{payload.get('error', payload.get('message', 'unknown error'))}"
            )
        return payload

    def get(

        self,

        path: str,

        params: dict | None = None,

    ):

        print("\nURL:", self.base_url + path)
        return self._request("GET", path, params=params)

    def post(

        self,

        path: str,

        body: dict | None = None,

    ):

        return self._request("POST", path, body=body)

    def sdk(self):
        """Compatibility adapter for the legacy account service."""
        return self

    def get_balances(self):
        return self.get("/v2/wallet/balances")

    def get_positions(self):
        return self.get("/v2/positions")

    def get_live_orders(self):
        return self.get("/v2/orders", params={"state": "open"})

    def get_fills(self):
        return self.get("/v2/fills")

    def public_get(

        self,

        path: str,

        params: dict | None = None,

    ):

        response = self.session.get(
            self.base_url + path, params=params, timeout=10
        )

        if not response.ok:
            print("\n==========Delta API ERROR==========")
            print("STATUS :", response.status_code)
            print("BODY   :", response.text)
            print("=====================================\n")

        response.raise_for_status()

        try:
            return response.json()
        except ValueError as exc:
            raise RuntimeError("Delta Exchange returned invalid JSON") from exc