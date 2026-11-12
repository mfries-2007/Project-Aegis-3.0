"""
Market Service

Provides market data to the desktop application.
"""

from __future__ import annotations

import threading
import time

from market_data.candle_service import CandleService
from app.services.symbol_service import symbol_service


class MarketService:

    # Panels repaint far more often than a 1m bar closes; two seconds is
    # short enough to stay visually live and long enough that a repaint
    # storm collapses to one archive read.
    _CACHE_TTL_SECONDS = 2.0

    # How old the newest archived bar may be before the archive is treated as
    # lagging. A bar-length multiple keeps this honest across resolutions, and
    # the floor stops a 1m book from declaring staleness two bars into a normal
    # feed gap.
    _FRESH_TOLERANCE_BARS = 3
    _FRESH_TOLERANCE_SECONDS = 180

    # A failed or slow background fetch must not be re-launched on every
    # repaint: one attempt per key, then wait this long before the next.
    _REFRESH_RETRY_SECONDS = 30.0

    _RESOLUTION_SECONDS = {
        "1m": 60,
        "3m": 180,
        "5m": 300,
        "15m": 900,
        "30m": 1800,
        "1h": 3600,
        "2h": 7200,
        "4h": 14400,
        "1d": 86400,
    }

    def __init__(self):

        self.candles = CandleService()
        self.symbol = symbol_service
        # 2026-11-12 UI-STALL FIX. latest_candles() is called from GUI timers
        # (chart 5 s, pulse, indicator panel, terminal state) and it used to
        # call CandleService.history(), i.e. a BLOCKING HTTP REQUEST on the
        # GUI thread, every time, for every panel. Measured cold: 289 ms per
        # call, and unbounded whenever the exchange is slow or rate-limiting
        # -- which is exactly the "stuck while scrolling / changing symbol /
        # app not responding" symptom.
        #
        # Reads now come from the local archive (the scanner and the feed
        # collector keep it fresh on their own threads) and are memoised for
        # _CACHE_TTL_SECONDS so several panels painting the same bar in one
        # repaint cost one lookup.
        #
        # The cache holds a TUPLE of candle dicts and every caller is handed
        # its own list of its own dicts. Four panels read the same window, and
        # one of them sorting or appending to the list it was given would
        # silently re-order or extend what the next three see -- a data
        # corruption bug that would look like a strategy signal.
        self._cache = {}
        # key -> (monotonic time, tuple(candle dicts))
        self._lock = threading.Lock()
        self._refresh_attempts = {}
        # key -> monotonic time of the last background fetch attempt
        self._refresh_active = set()
        # keys with a fetch currently on the wire

    # ------------------------------------------------------------------
    # reads
    # ------------------------------------------------------------------

    def latest_candles(

        self,

        symbol: str | None = None,

        resolution: str = "1m",

        minutes: int = 200,

    ):

        if symbol is None:

            symbol = self.symbol.current()

        end = int(time.time())
        start = end - (minutes * 60)

        key = (symbol, resolution, minutes)
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(key)

        if cached is not None and now - cached[0] < self._CACHE_TTL_SECONDS:
            self._warn_if_stale(key, symbol, resolution, cached[1], now)
            return self._copy(cached[1])

        data = self.candles.load(
            symbol=symbol,
            resolution=resolution,
            start=start,
            end=end,
        )
        if not data:
            # Archive misses only (fresh symbol / just-installed build): pay
            # the network once, then cache it like any other read.
            data = self.candles.history(
                symbol=symbol,
                resolution=resolution,
                start=start,
                end=end,
            )
        data = data or []
        self._store(key, data, now)
        self._warn_if_stale(key, symbol, resolution, data, now)
        return self._copy(data)

    def latest_price(

        self,

        symbol: str | None = None,

    ):

        candles = self.latest_candles(

            symbol=symbol,

        )

        if not candles:

            return None

        return candles[-1]["close"]

    # ------------------------------------------------------------------
    # cache plumbing
    # ------------------------------------------------------------------

    @staticmethod
    def _copy(data):
        """A caller-owned list of caller-owned dicts.

        Shallow-copying the list alone would still let a caller mutate a
        candle dict in place, so the dicts are copied too. The cost is the
        reason the cache exists; see the timings in the report.
        """

        return [dict(candle) for candle in data or ()]

    def _store(self, key, data, now):
        with self._lock:
            self._cache[key] = (now, tuple(dict(c) for c in data))

    # ------------------------------------------------------------------
    # freshness
    # ------------------------------------------------------------------

    def _freshness_tolerance(self, resolution):
        seconds = self._RESOLUTION_SECONDS.get(str(resolution), 60)
        return max(seconds * self._FRESH_TOLERANCE_BARS, self._FRESH_TOLERANCE_SECONDS)

    def _warn_if_stale(self, key, symbol, resolution, data, now):
        """If the newest bar is too old, ask for a background fetch.

        Returns immediately either way. The archive going quiet is exactly what
        a stalled scanner or feed collector looks like, and the old behaviour
        was to keep painting the frozen bars with no indication anything was
        wrong. What must NOT happen is the fix being "call history() here": that
        is the blocking network read on the GUI thread this method exists to
        remove.
        """

        if not data:
            return

        latest = data[-1].get("time")
        if latest is None:
            return

        age = time.time() - float(latest)
        if age <= self._freshness_tolerance(resolution):
            return

        self._request_refresh(key, symbol, resolution, age)

    def _request_refresh(self, key, symbol, resolution, age):
        now = time.monotonic()
        with self._lock:
            last = self._refresh_attempts.get(key)
            if key in self._refresh_active:
                return
            if last is not None and now - last < self._REFRESH_RETRY_SECONDS:
                return
            self._refresh_attempts[key] = now
            self._refresh_active.add(key)

        thread = threading.Thread(
            target=self._refresh,
            args=(key, symbol, resolution),
            name=f"candle-refresh-{symbol}-{resolution}",
            daemon=True,
        )
        thread.start()

    def _refresh(self, key, symbol, resolution):
        """Fetch over the network on a worker thread, then re-cache.

        Single-flight per key: _request_refresh stamps the attempt time before
        the thread starts, so a slow or failing exchange produces one attempt
        per _REFRESH_RETRY_SECONDS instead of one per repaint.
        """

        try:
            minutes = key[2]
            end = int(time.time())
            start = end - (minutes * 60)
            fresh = self.candles.history(
                symbol=symbol,
                resolution=resolution,
                start=start,
                end=end,
            )
            if fresh:
                self._store(key, fresh, time.monotonic())
        except Exception:
            # A background refresh must never take the UI down; the stale
            # archive stays displayed and the next attempt waits out the
            # retry window.
            pass
        finally:
            with self._lock:
                self._refresh_active.discard(key)

    def cache_health(self):
        """Diagnostics for the operator: what is cached and how old it is."""

        with self._lock:
            entries = {
                key: {
                    "cached_seconds": round(time.monotonic() - stored, 2),
                    "bars": len(data),
                    "newest_bar_age_seconds": (
                        round(time.time() - float(data[-1]["time"]), 1)
                        if data and data[-1].get("time") is not None
                        else None
                    ),
                    "refresh_in_flight": key in self._refresh_active,
                    "last_refresh_attempt_seconds": (
                        round(time.monotonic() - self._refresh_attempts[key], 1)
                        if key in self._refresh_attempts
                        else None
                    ),
                }
                for key, (stored, data) in self._cache.items()
            }
        return entries
