"""Venue clock-skew correction for signed requests.

Measured 2026-10-19: 15/15 signed testnet calls were rejected with
`expired_signature` and `request_time` exactly 11 s behind `server_time`.
The retry must re-sign on the venue's clock, not merely wait a second.
"""

from exchange.client import ExchangeClient

BODY = (
    '{"error":{"code":"expired_signature","context":'
    '{"request_time":1792431711,"server_time":1792431722}},"success":false}'
)


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload
        self.text = (
            BODY if status_code == 401
            else '{"success":true,"result":{}}'
        )

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self):
        self.calls = []

    def request(self, method, url, headers=None, params=None, data=None,
                timeout=None):
        self.calls.append(headers["timestamp"])
        if len(self.calls) == 1:
            return FakeResponse(401, {})
        return FakeResponse(200, {"success": True, "result": {}})


def _client():
    client = ExchangeClient()
    client.api_key = "test-key"
    client.api_secret = "test-secret"
    client._server_time_offset = 0.0
    return client


def test_observe_clock_learns_the_constant_skew():
    client = _client()
    client._observe_clock(BODY)
    assert client._server_time_offset == 11.0


def test_headers_are_signed_with_the_corrected_clock(monkeypatch):
    client = _client()
    client._server_time_offset = 11.0
    monkeypatch.setattr("exchange.client.time.time", lambda: 1000.9)
    headers = client._headers("GET", "/v2/wallet/balances")
    assert headers["timestamp"] == "1011"


def test_malformed_refusal_does_not_guess():
    client = _client()
    client._observe_clock("not-json")
    assert client._server_time_offset == 0.0
    client._observe_clock('{"error":{"code":"expired_signature"}}')
    assert client._server_time_offset == 0.0


def test_retry_re_signs_with_the_venue_clock(monkeypatch):
    client = _client()
    client.session = FakeSession()
    monkeypatch.setattr("exchange.client.time.time", lambda: 1000.0)
    monkeypatch.setattr("exchange.client.time.sleep", lambda seconds: None)

    payload = client._request("GET", "/v2/wallet/balances")

    assert payload == {"success": True, "result": {}}
    assert client.session.calls == ["1000", "1011"], (
        "the retry must use the offset learned from the 401, "
        "not another behind-the-clock timestamp"
    )
    assert client._server_time_offset == 11.0
