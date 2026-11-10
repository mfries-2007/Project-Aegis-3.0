"""
AEGIS HTTP Client
"""

from __future__ import annotations

import copy
import os
import threading
import time
import json
from urllib.parse import urlencode

import requests

from config.settings import settings

from exchange.endpoints import BASE_URL, POSITIONS_MARGINED
from exchange.signer import sign

# ---------------------------------------------------------------
# PUBLIC-MARKET CACHE (UI lag, 2026-10-02)
#
# MEASURED: TerminalStateService.build() took 2.87 s, of which 2.55 s
# was 8 blocking HTTPS round-trips - and the terminal refreshes every
# 3 s. cProfile pinned all of it on `_ssl._SSLSocket.read` (1.95 s
# tottime). The worker therefore spent ~96% of its life inside one
# refresh, the Qt queue never drained, and because CPython holds the
# GIL across an SSL read the WHOLE app stuttered, not just the
# terminal. Worst single call: ticker_service.price() at 1.53 s for
# one price.
#
# The same public payload is re-fetched several times per refresh and
# again on the next refresh, by several ExchangeClient instances (the
# worker builds MarketService, AnalysisService, OrderBookService,
# TerminalStateService and each news up its own client), so no
# instance-local cache would ever hit.
#
# Fix: one PROCESS-WIDE cache shared by every client, keyed on
# (base_url, path, params). Market data at 3 s granularity is far
# finer than anything this system acts on, and the terminal itself
# only redraws every 3 s.
#
# SAFETY:
#   * Only SUCCESSFUL public reads are cached - a raise_for_status()
#     failure propagates and stores nothing, so a flaky edge is never
#     papered over with a stale body.
#   * Callers receive a DEEP COPY. The cached list is shared across
#     threads; indicator math mutating a candle dict in place would
#     otherwise silently corrupt the next reader's series.
#   * Signed/private paths never come through here (they use
#     _request/post), so no order or balance is ever cached.
#
# Set AEGIS_MARKET_CACHE_TTL=0 to disable (and to make any lag
# regression reproducible against the real network).
# ---------------------------------------------------------------

_MARKET_CACHE_TTL_DEFAULT = 3.0
_MARKET_CACHE_MAX_ENTRIES = 256

_market_cache_lock = threading.Lock()
_market_cache: dict = {}


def _market_cache_ttl() -> float:
    raw = os.environ.get("AEGIS_MARKET_CACHE_TTL", "").strip()
    if not raw:
        return _MARKET_CACHE_TTL_DEFAULT
    try:
        return max(0.0, float(raw))
    except ValueError:
        return _MARKET_CACHE_TTL_DEFAULT


def clear_market_cache():
    """Drop every cached public response (tests, symbol switch)."""
    with _market_cache_lock:
        _market_cache.clear()


# ---------------------------------------------------------------
# TRANSIENT AUTH REJECTION (demo-mode refresh glitch, 2026-10-02)
#
# Measured against cdn-ind.testnet.deltaex.org: identical request
# timestamp AND identical signature, accepted on one call and rejected
# with `expired_signature` on the next (8-call burst: 3 accept, 2
# reject on the SAME signature; 15-call sample: 10 accept, 5 reject).
# CORRECTED 2026-10-19: the +11 s offset is NOT harmless and NOT
# random. Three preflight runs, 15/15 signed calls, all rejected with
# request_time exactly 11 s behind server_time. The 5-minute window
# assumed here was wrong for this venue. The client now learns the
# offset from the 401 body (`_observe_clock`) and signs with the
# corrected clock, so the retry is a genuinely in-window request.
#
# The re-sign-and-resend retry is kept: it is still the right handling
# for a transient auth refusal, and an auth refusal is provably
# non-executing.
#
# SAFETY: retrying is only safe because an auth rejection means the
# request was refused BEFORE any order was created. We deliberately do
# NOT retry on timeouts/connection errors for non-idempotent methods -
# there, the order may have reached the exchange and a blind resend
# would double-place it.
# ---------------------------------------------------------------

AUTH_RETRY_ATTEMPTS = 4
AUTH_RETRY_BACKOFF_SECONDS = (0.4, 0.9, 1.6)

# ---------------------------------------------------------------
# TRANSPORT-ERROR RETRY FOR IDEMPOTENT READS (overnight outage audit,
# 2026-10-10)
#
# The rotation log's 19 NETWORK_OUTAGE rows in 24h were almost all one
# flavour: 16 read timeouts (`read timeout=10`) plus 2 remote resets
# (10054) and a handful of Max-retries on /v2/history — the request
# never got an ANSWER. A single such flap on a public read cost the
# scanner a full outage cycle (outage row, service-bundle rebuild,
# backoff, ~2 min blind) when one re-send would have been a normal tick.
#
# SAFETY: only GETs are retried. A GET is idempotent by construction
# (a market read, a history page — never an order), so a resend after
# a timeout cannot duplicate anything. POSTs are NEVER retried on a
# transport error: a timeout there may mean the order reached the
# venue, and a blind resend would double-place it. (The auth-rejection
# retry above is different: an auth refusal is provably non-executing,
# which is what makes even a POST resend safe there.)
# ---------------------------------------------------------------

READ_RETRY_ATTEMPTS = 2
READ_RETRY_BACKOFF_SECONDS = (0.4, 1.2)

_READ_TRANSPORT_ERRORS = (
    requests.exceptions.Timeout,
    requests.exceptions.ConnectionError,
)

# Delta error codes that mean "this request was never executed".
_TRANSIENT_AUTH_CODES = frozenset(
    {"expired_signature", "invalid_signature", "unauthorized"}
)


def _is_transient_auth_failure(status_code, text):
    """True when the exchange refused the request at the auth layer.

    An auth rejection is provably non-executing, so a resend cannot
    duplicate an order - that is what makes retry safe for POST here.
    """
    if status_code in (401, 403):
        if any(code in text for code in _TRANSIENT_AUTH_CODES):
            return True
        # A bare 401 with no recognised code is still an auth-layer
        # refusal: it never executed, and on this testnet it is the
        # same flaky edge. Treat it as transient rather than terminal.
        return True
    return False


class ExchangeClient:

    def __init__(self):

        self.session = requests.Session()

        self.base_url = BASE_URL

        self.api_key = settings.delta_api_key

        self.api_secret = settings.delta_api_secret

        # Measured 2026-10-19: every signed testnet call was rejected
        # with `expired_signature` at a CONSTANT request_time -> clock
        # offset of 11 s (15/15 attempts, three preflight runs). A
        # constant offset is not random: this venue's acceptance window
        # is tighter than the 5 minutes the note below assumed. The 401
        # body carries the venue's own `server_time`, so we learn the
        # offset from it and sign with the corrected clock.
        self._server_time_offset = 0.0

    def _ensure_credentials(self):
        if not self.api_key or not self.api_secret:
            raise RuntimeError(
                "Delta Exchange credentials are missing. "
                "Set DELTA_API_KEY and DELTA_API_SECRET in .env."
            )

    def _now(self):
        """Unix seconds corrected to the venue's clock."""
        return int(time.time() + self._server_time_offset)

    def _observe_clock(self, text):
        """Learn the venue clock offset from a signed-request refusal.

        The 401 body carries `request_time` (the timestamp we signed)
        and `server_time` (when the venue processed it). Their difference
        is the skew, independent of our own wall clock. A malformed body
        is ignored rather than guessed at.
        """
        try:
            payload = json.loads(text)
            context = (payload.get("error") or {}).get("context") or {}
            request_time = int(context["request_time"])
            server_time = int(context["server_time"])
        except (AttributeError, TypeError, ValueError, KeyError):
            return
        self._server_time_offset = float(server_time - request_time)

    def _headers(

        self,

        method: str,

        path: str,

        params: dict | None = None,

        body: str = "",

        timestamp: str | None = None,

    ):

        self._ensure_credentials()
        if timestamp is None:
            timestamp = str(self._now())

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

    def _next_timestamp(self, previous):
        """A timestamp string guaranteed to differ from ``previous``.

        int(time.time()) only has one-second granularity, so a fast
        retry can land inside the same second and reproduce a
        BYTE-IDENTICAL signature - a resend the flaky edge has every
        reason to reject exactly as it did the first time. Pinned by
        tests/test_demo_refresh_glitch.py: without this wait, "re-sign
        and resend" is a hope rather than a guarantee.

        The loop is bounded by the wall clock, not by how many times
        sleep returned, so a patched sleep cannot spin it forever.
        """
        timestamp = str(self._now())
        if previous is None or timestamp != previous:
            return timestamp
        # Advance past the previous signed second on the VENUE's clock;
        # waiting on our own clock would keep returning the same value
        # while the offset stays applied.
        start = time.time()
        while time.time() - start < 1.05:
            time.sleep(0.02)
        return str(self._now())

    def _request(self, method, path, params=None, body=None):
        body_string = ""
        if body is not None:
            body_string = json.dumps(body, separators=(",", ":"))

        last_error = None
        previous_timestamp = None

        for attempt in range(AUTH_RETRY_ATTEMPTS):

            # Every attempt is signed with a timestamp the previous one
            # did not use, so the resend is a genuinely different
            # request rather than a copy the server will refuse again.
            timestamp = self._next_timestamp(previous_timestamp)
            headers = self._headers(
                method,
                path,
                params=params,
                body=body_string,
                timestamp=timestamp,
            )
            previous_timestamp = timestamp

            try:
                request = self.session.request(
                    method,
                    self.base_url + path,
                    headers=headers,
                    params=params,
                    data=body_string or None,
                    timeout=10,
                )
            except _READ_TRANSPORT_ERRORS:
                # One re-signed resend for idempotent reads only (see
                # the module note). The resend loops back through
                # _next_timestamp above, so it is a genuinely new
                # request, not a byte-identical replay.
                if (
                    method.upper() != "GET"
                    or attempt >= READ_RETRY_ATTEMPTS - 1
                ):
                    raise
                time.sleep(
                    READ_RETRY_BACKOFF_SECONDS[
                        min(
                            attempt,
                            len(READ_RETRY_BACKOFF_SECONDS) - 1,
                        )
                    ]
                )
                continue

            if not _is_transient_auth_failure(
                request.status_code, request.text or ""
            ):
                return self._parse(request)

            self._observe_clock(request.text or "")
            last_error = (
                f"Delta Exchange HTTP {request.status_code}: "
                f"{request.text[:500]}"
            )
            if attempt < AUTH_RETRY_ATTEMPTS - 1:
                time.sleep(
                    AUTH_RETRY_BACKOFF_SECONDS[
                        min(attempt, len(AUTH_RETRY_BACKOFF_SECONDS) - 1)
                    ]
                )

        raise RuntimeError(
            f"{last_error} (retried {AUTH_RETRY_ATTEMPTS}x on a transient "
            "auth rejection)"
        )

    @staticmethod
    def _parse(request):
        """Turn a non-auth HTTP response into a payload or raise."""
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
            error = payload.get("error", payload.get("message", "unknown error"))
            if isinstance(error, dict):
                error = error.get("code", error)
            # Delta answers 200 with success=false for some auth-layer
            # refusals too; surface the code so the retry classification
            # above stays honest about what happened.
            raise RuntimeError(
                f"Delta Exchange rejected request: {error}"
            )
        return payload

    def get(

        self,

        path: str,

        params: dict | None = None,

    ):

        # Gated: an unconditional print on every private read was pure
        # console noise on each terminal refresh (the demo tick and the
        # panel both call this several times per cycle). Uses the
        # project's existing debug gate so AEGIS_DEBUG=1 still shows it.
        from decision.debug_gate import debug_enabled, maybe_print

        p = maybe_print(debug_enabled(False))
        p("\nURL:", self.base_url + path)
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
        # `/v2/positions/margined`, not the flat endpoint: Delta
        # refuses a bare `/v2/positions` with `400 bad_schema ("one
        # out of product_id or underlying_asset_symbol is
        # required")`, measured 2026-10-16. The margined endpoint
        # returns every position in one call, and the flat one
        # returns nothing at all.
        return self.get(POSITIONS_MARGINED)

    def get_live_orders(self):
        return self.get("/v2/orders", params={"state": "open"})

    def get_fills(self):
        return self.get("/v2/fills")

    def public_get(

        self,

        path: str,

        params: dict | None = None,

    ):
        """Public GET with a process-wide short-TTL cache.

        See the PUBLIC-MARKET CACHE note at the top of this module:
        this call was the app's dominant cost (2.55 s of a 2.87 s
        UI refresh, 8 blocking round-trips every 3 s).
        """
        ttl = _market_cache_ttl()
        key = (
            self.base_url + path,
            tuple(sorted((params or {}).items())),
        )
        if ttl > 0:
            now = time.time()
            with _market_cache_lock:
                hit = _market_cache.get(key)
                if hit is not None and now - hit[0] < ttl:
                    return copy.deepcopy(hit[1])

        response = None
        for attempt in range(READ_RETRY_ATTEMPTS):
            try:
                response = self.session.get(
                    self.base_url + path, params=params, timeout=10
                )
                break
            except _READ_TRANSPORT_ERRORS:
                if attempt >= READ_RETRY_ATTEMPTS - 1:
                    raise
                time.sleep(
                    READ_RETRY_BACKOFF_SECONDS[
                        min(
                            attempt,
                            len(READ_RETRY_BACKOFF_SECONDS) - 1,
                        )
                    ]
                )

        if not response.ok:
            print("\n==========Delta API ERROR==========")
            print("STATUS :", response.status_code)
            print("BODY   :", response.text)
            print("=====================================\n")

        response.raise_for_status()

        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError("Delta Exchange returned invalid JSON") from exc

        if ttl > 0:
            # Only a body that passed raise_for_status() reaches here.
            with _market_cache_lock:
                if len(_market_cache) >= _MARKET_CACHE_MAX_ENTRIES:
                    _market_cache.clear()
                _market_cache[key] = (time.time(), payload)
            return copy.deepcopy(payload)
        return payload