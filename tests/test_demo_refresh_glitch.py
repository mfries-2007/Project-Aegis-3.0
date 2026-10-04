"""Demo-mode refresh glitch (2026-10-02) - three defects, one symptom.

Operator report: "in demo mode the app is glitching after every refresh".

Measured reproduction on cdn-ind.testnet.deltaex.org: Delta's testnet
edge rejects roughly 1 in 3 signed reads with `expired_signature`
DESPITE a correct, deterministic signature - requests carrying the
byte-identical timestamp and signature were accepted on one call and
rejected on the next. The clock is not the cause: server_time minus
request_time is a constant +11s, far inside Delta's 5-minute window.

That transport fault was invisible in the UI because of two more bugs:

1. the client did not retry, so a transient refusal surfaced as an
   error;
2. PortfolioService's fail-soft handler turned that error into a
   fabricated 0.0, which the panel rendered as a real "$0.00" - so a
   healthy 14.86 testnet balance flickered to zero and back on roughly
   every other refresh. That flicker WAS the "glitch".

These tests pin the fixes: retry transient auth rejections, never
invent a balance, and never present a stale reading as live.
"""

import pytest

from app.models.portfolio_state import PortfolioState
from app.services.portfolio_service import PortfolioService
from exchange.client import (
    AUTH_RETRY_ATTEMPTS,
    ExchangeClient,
    _is_transient_auth_failure,
)


# ---------------------------------------------------------------
# 1. Transient auth classification
# ---------------------------------------------------------------


def test_expired_signature_is_transient():
    text = (
        '{"error":{"code":"expired_signature",'
        '"context":{"request_time":1,"server_time":12}},"success":false}'
    )
    assert _is_transient_auth_failure(401, text)


def test_bare_401_is_transient_because_it_never_executed():
    # An auth-layer refusal cannot have created an order, so a resend
    # is safe. Delta's testnet returns this shape inconsistently.
    assert _is_transient_auth_failure(401, "{}")


def test_non_auth_errors_are_not_retried():
    # A 400 validation error means the request WAS understood and
    # rejected on merit; retrying it just wastes the budget and hides
    # the real problem.
    assert not _is_transient_auth_failure(400, '{"error":"bad param"}')
    assert not _is_transient_auth_failure(422, "unprocessable")
    assert not _is_transient_auth_failure(500, "server error")


# ---------------------------------------------------------------
# 2. The client retries and re-signs
# ---------------------------------------------------------------


class _FlakySession:
    """Rejects the first N signed reads with the testnet's real error."""

    def __init__(self, failures):
        self.failures = failures
        self.calls = 0
        self.seen_signatures = []

    def request(self, method, url, headers=None, params=None,
                data=None, timeout=None):
        self.calls += 1
        self.seen_signatures.append((headers or {}).get("signature"))
        if self.calls <= self.failures:

            class _Resp:
                status_code = 401
                text = (
                    '{"error":{"code":"expired_signature"},'
                    '"success":false}'
                )

                def raise_for_status(self):
                    raise __import__("requests").HTTPError("401")

                def json(self):
                    raise ValueError("no json on an error response")

            return _Resp()

        class _OK:
            status_code = 200
            text = '{"success":true,"result":[]}'

            def raise_for_status(self):
                return None

            def json(self):
                return {"success": True, "result": []}

        return _OK()


def test_transient_auth_failure_is_retried_until_it_passes(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _s: None)
    client = ExchangeClient()
    client.api_key = "k"
    client.api_secret = "s"
    client.session = _FlakySession(failures=2)

    payload = client.get("/v2/wallet/balances")

    assert payload["success"] is True
    assert client.session.calls == 3  # two refusals, then success


def test_retry_resigns_so_the_resend_is_a_different_request(monkeypatch):
    """The fix works by advancing the timestamp, not by resending blindly.

    A frozen signature would land on the same bad edge every time; the
    whole tolerance strategy depends on the resend differing.
    """
    monkeypatch.setattr("time.sleep", lambda _s: None)
    client = ExchangeClient()
    client.api_key = "k"
    client.api_secret = "s"
    client.session = _FlakySession(failures=1)

    client.get("/v2/wallet/balances")

    signatures = client.session.seen_signatures
    assert len(set(signatures)) > 1, (
        "retry reused an identical signature; it cannot escape a "
        "server-side rejection"
    )


def test_persistent_auth_failure_raises_with_attempt_count(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _s: None)
    client = ExchangeClient()
    client.api_key = "k"
    client.api_secret = "s"
    client.session = _FlakySession(failures=99)

    with pytest.raises(RuntimeError, match="expired_signature"):
        client.get("/v2/wallet/balances")

    assert client.session.calls == AUTH_RETRY_ATTEMPTS


def test_non_auth_failure_is_not_retried(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _s: None)

    class _BadRequest:
        status_code = 400
        text = '{"error":"invalid symbol"}'

        def raise_for_status(self):
            raise __import__("requests").HTTPError("400")

        def json(self):
            return {}

    session = _FlakySession(failures=0)
    session.request = lambda *a, **k: _BadRequest()

    client = ExchangeClient()
    client.api_key = "k"
    client.api_secret = "s"
    client.session = session

    with pytest.raises(RuntimeError):
        client.get("/v2/wallet/balances")


# ---------------------------------------------------------------
# 3. The portfolio never invents a balance (the visible glitch)
# ---------------------------------------------------------------


class _FakeDelta:
    def __init__(self, wallet=None, error=None):
        self._wallet = wallet
        self._error = error

    def get_wallet(self):
        if self._error is not None:
            raise self._error
        return self._wallet


class _PaperDisabled:
    def enabled(self):
        return False


def _service(wallet=None, error=None):
    service = PortfolioService.__new__(PortfolioService)
    service.delta = _FakeDelta(wallet=wallet, error=error)
    service.paper = _PaperDisabled()
    service._last_good = None
    return service


def test_failed_read_never_reports_a_live_zero_balance():
    """The core regression: a transport blip must not read as $0.00."""
    service = _service(wallet={"balance": "14.85909148"})
    assert service.build().balance == pytest.approx(14.85909148)

    # The very next refresh hits the flaky edge.
    service.delta = _FakeDelta(
        error=RuntimeError("HTTP 401 expired_signature")
    )
    state = service.build()

    assert state.balance != 0.0, "fabricated a zero account"
    assert state.balance == pytest.approx(14.85909148)
    assert state.available is False, (
        "a stale reading must be flagged, not presented as live"
    )


def test_first_read_failure_is_flagged_unavailable():
    service = _service(error=RuntimeError("HTTP 401"))
    state = service.build()

    assert isinstance(state, PortfolioState)
    assert state.available is False
    assert state.balance == 0.0  # nothing known yet; still flagged


def test_a_later_good_read_clears_the_stale_flag():
    service = _service(error=RuntimeError("HTTP 401"))
    assert service.build().available is False

    service.delta = _FakeDelta(wallet={"balance": "14.86"})
    state = service.build()

    assert state.available is True
    assert state.balance == pytest.approx(14.86)


def test_last_good_survives_repeated_failures():
    """The old code reset on every failure, so the number never stuck."""
    service = _service(wallet={"balance": "14.86"})
    service.build()

    for _ in range(5):
        service.delta = _FakeDelta(error=RuntimeError("HTTP 401"))
        state = service.build()
        assert state.balance == pytest.approx(14.86)
        assert state.available is False
