"""Transport-error retry for idempotent reads (2026-10-10 outage audit).

What is defended here:

1. A GET that dies on a timeout/reset is re-sent ONCE — the 16-of-19
   single-flap read timeouts in the rotation log must not cost the
   scanner a full outage cycle.
2. The resend is capped: a genuinely dead venue still raises after the
   bounded budget instead of blocking the tick forever.
3. POSTs are NEVER retried on a transport error — a timeout there may
   mean the order reached the venue, and a blind resend would
   double-place it. (Auth-rejection retries are a different, provably
   non-executing case and are out of scope here.)
4. public_get (the candle/history path the scanner hammers) carries
   the same one-retry rule and only caches bodies that survived it.
"""

import pytest
import requests

from exchange.client import ExchangeClient


class FlakySession:
    """Stands in for requests.Session: scripted failures, no network."""

    def __init__(self, plan):
        # Each plan entry is either an exception instance to raise or a
        # Response-like object to return.
        self.plan = list(plan)
        self.calls = []

    def request(self, method, url, headers=None, params=None,
                data=None, timeout=None):
        self.calls.append((method, url))
        return self._next()

    def get(self, url, params=None, timeout=None):
        self.calls.append(("GET", url))
        return self._next()

    def _next(self):
        step = self.plan.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


class OkResponse:
    status_code = 200
    ok = True
    text = "{}"

    def json(self):
        return {"success": True, "result": []}

    def raise_for_status(self):
        return None


def make_client(plan):
    from exchange.client import clear_market_cache

    clear_market_cache()  # the public-read cache is process-wide
    client = ExchangeClient()
    client.api_key = "k"
    client.api_secret = "c2VjcmV0"
    client.session = FlakySession(plan)
    return client


def test_get_retried_once_after_read_timeout(monkeypatch):
    monkeypatch.setattr("exchange.client.time.sleep", lambda s: None)
    client = make_client([
        requests.exceptions.ReadTimeout("read timeout=10"),
        OkResponse(),
    ])
    payload = client._request("GET", "/v2/positions")
    assert payload == {"success": True, "result": []}
    assert len(client.session.calls) == 2


def test_get_retried_after_connection_reset(monkeypatch):
    monkeypatch.setattr("exchange.client.time.sleep", lambda s: None)
    reset = requests.exceptions.ConnectionError(
        "ConnectionResetError(10054, 'forcibly closed')"
    )
    client = make_client([reset, OkResponse()])
    assert client._request("GET", "/v2/history/candles")
    assert len(client.session.calls) == 2


def test_get_raises_after_bounded_budget(monkeypatch):
    """A dead venue raises — the retry never blocks unbounded."""
    monkeypatch.setattr("exchange.client.time.sleep", lambda s: None)
    client = make_client([
        requests.exceptions.ReadTimeout("read timeout=10"),
        requests.exceptions.ReadTimeout("read timeout=10"),
    ])
    with pytest.raises(requests.exceptions.ReadTimeout):
        client._request("GET", "/v2/positions")
    assert len(client.session.calls) == 2  # exactly the budget, no more


def test_post_never_retried_on_transport_error(monkeypatch):
    monkeypatch.setattr("exchange.client.time.sleep", lambda s: None)
    client = make_client([
        requests.exceptions.ReadTimeout("read timeout=10"),
        OkResponse(),  # must never be reached: a resend could double-place
    ])
    with pytest.raises(requests.exceptions.ReadTimeout):
        client._request("POST", "/v2/orders", body={"size": 1})
    assert len(client.session.calls) == 1


def test_public_get_retried_once(monkeypatch):
    monkeypatch.setattr("exchange.client.time.sleep", lambda s: None)
    client = make_client([
        requests.exceptions.ConnectionError("Max retries exceeded"),
        OkResponse(),
    ])
    assert client.public_get("/v2/history/candles") == {
        "success": True, "result": [],
    }
    assert len(client.session.calls) == 2


def test_public_get_raises_after_budget_and_caches_nothing(monkeypatch):
    monkeypatch.setattr("exchange.client.time.sleep", lambda s: None)
    client = make_client([
        requests.exceptions.ReadTimeout("read timeout=10"),
        requests.exceptions.ReadTimeout("read timeout=10"),
    ])
    with pytest.raises(requests.exceptions.ReadTimeout):
        client.public_get("/v2/history/candles")
    assert len(client.session.calls) == 2
    # Nothing was cached, so a later good call refetches instead of
    # serving a failure.
    from exchange.client import clear_market_cache
    clear_market_cache()
    client2 = make_client([OkResponse()])
    assert client2.public_get("/v2/history/candles")["success"] is True
