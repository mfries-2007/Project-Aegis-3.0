"""
AEGIS HTTP Client
"""

from __future__ import annotations

import time
from urllib import response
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

    def _headers(

        self,

        method: str,

        path: str,

        params: dict | None = None,

        body: str = "",

    ):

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

    def get(

        self,

        path: str,

        params: dict | None = None,

    ):

        headers = self._headers(
            "GET",
            path,
            params=params,
        )

        print("\nURL:", self.base_url + path)

        response = self.session.get(
            self.base_url + path,
            headers=headers,
            params=params,
            timeout=10,
        )

        response.raise_for_status()

        return response.json()

    def post(

        self,

        path: str,

        body: dict | None = None,

    ):

        import json

        body_string = ""

        if body is not None:
            body_string = json.dumps(
                body,
                separators=(",", ":"),
            )

        headers = self._headers(
            "POST",
            path,
            body=body_string,
        )

        response = self.session.post(
            self.base_url + path,
            headers=headers,
            data=body_string,
            timeout=10,
        )

        response.raise_for_status()

        return response.json()

    def public_get(

        self,

        path: str,

        params: dict | None = None,

    ):

        response = self.session.get(
            self.base_url + path,
            params=params,
            timeout=10,
        )

        if not response.ok:
            print("\n==========Delta API ERROR==========")
            print("STATUS :", response.status_code)
            print("BODY   :", response.text)
            print("=====================================\n")

        response.raise_for_status()

        return response.json()