"""
Delta Exchange REST Client
"""

from __future__ import annotations

import json
import logging
from typing import Any

import requests

from config.constants import (
    DELTA_REST_URL,
    REQUEST_TIMEOUT,
)

from core.exceptions import APIError

from exchange.auth import AuthenticationManager
from exchange.retry import retry


class RestClient:
    """
    Authenticated REST client for Delta Exchange.
    """

    def __init__(self) -> None:

        self.logger = logging.getLogger(__name__)

        self.session = requests.Session()

        self.auth = AuthenticationManager()

    @retry((requests.RequestException,))
    def _request(
        self,
        method: str,
        endpoint: str,
        payload: dict | None = None,
        params: dict | None = None,
    ) -> dict[str, Any]:

        body = ""

        if payload is not None:
            body = json.dumps(
                payload,
                separators=(",", ":"),
            )

        headers = self.auth.build_headers(
            method=method,
            path=endpoint,
            body=body,
            params=params,
        )

        url = DELTA_REST_URL + endpoint

        response = self.session.request(
            method=method,
            url=url,
            headers=headers,
            params=params,
            data=body if body else None,
            timeout=REQUEST_TIMEOUT,
        )

        self.logger.info(
            "%s %s -> %s",
            method,
            endpoint,
            response.status_code,
        )

        try:
            data = response.json()
        except ValueError:
            data = {
                "status_code": response.status_code,
                "text": response.text,
            }

        if response.status_code >= 400:
            raise APIError(
                f"HTTP {response.status_code}: {data}"
            )

        return data

    def get(
        self,
        endpoint: str,
        params: dict | None = None,
    ) -> dict[str, Any]:

        return self._request(
            method="GET",
            endpoint=endpoint,
            params=params,
        )

    def post(
        self,
        endpoint: str,
        payload: dict | None = None,
    ) -> dict[str, Any]:

        return self._request(
            method="POST",
            endpoint=endpoint,
            payload=payload,
        )

    def put(
        self,
        endpoint: str,
        payload: dict | None = None,
    ) -> dict[str, Any]:

        return self._request(
            method="PUT",
            endpoint=endpoint,
            payload=payload,
        )

    def delete(
        self,
        endpoint: str,
        payload: dict | None = None,
    ) -> dict[str, Any]:

        return self._request(
            method="DELETE",
            endpoint=endpoint,
            payload=payload,
        )

    def close(self) -> None:
        self.session.close()