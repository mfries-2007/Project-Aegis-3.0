"""
Market Service

Provides market data to the desktop application.
"""

from __future__ import annotations

import time

from market_data.candle_service import CandleService
from app.services.symbol_service import symbol_service


class MarketService:

    # Panels repaint far more often than a 1m bar closes; two seconds is
    # short enough to stay visually live and long enough that a repaint
    # storm collapses to one archive read.
    _CACHE_TTL_SECONDS = 2.0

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
        # repaint cost one lookup. The network is used ONLY when the archive
        # has nothing for the requested window.
        self._cache = {}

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
        cached = self._cache.get(key)
        if cached is not None and now - cached[0] < self._CACHE_TTL_SECONDS:
            return cached[1]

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
        self._cache[key] = (now, data)
        return data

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
