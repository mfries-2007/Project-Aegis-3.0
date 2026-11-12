"""MarketService cache contract (2026-11-12).

Three properties the UI depends on, none of which is visible from a repaint:

1. COPY-ON-READ — the 2 s cache is shared by the chart, the pulse, the indicator
   panel and the terminal state. They must not receive the same list OR the same
   candle dicts, or one panel sorting / appending / rewriting a bar silently
   corrupts what the other three draw.
2. STALE ARCHIVE — if the scanner or the feed collector stops landing bars, the
   archive goes quiet and the panels keep painting frozen candles with no sign
   anything is wrong. The service must notice, and it must NOT fix it by calling
   the exchange on the GUI thread: it returns the bars it has, kicks ONE
   background fetch, and throttles the next attempt.
3. FRESH ARCHIVE — no fetch at all. A freshness check that polls the network on
   every repaint would put back the blocking call the cache was built to remove.

Only the data source is stubbed; the service under test is the real one.
"""
import threading
import time

import pytest

from app.services.market_service import MarketService


class _StubCandles:
    """Stands in for CandleService: archive rows from load(), network from history()."""

    def __init__(self, lag_seconds, history_delay=0.0):
        self.lag = lag_seconds
        self.history_delay = history_delay
        self.load_calls = 0
        self.history_calls = 0
        self.history_started = threading.Event()
        self.release = threading.Event()
        self._lock = threading.Lock()

    def _rows(self, lag):
        now = int(time.time())
        rows = [
            {
                "time": now - lag - i * 60,
                "open": 1.0,
                "high": 1.0,
                "low": 1.0,
                "close": 1.0,
                "volume": 1.0,
            }
            for i in range(60)
        ]
        return list(reversed(rows))

    def load(self, symbol, resolution, start, end):
        with self._lock:
            self.load_calls += 1
        return self._rows(self.lag)

    def history(self, symbol, resolution, start, end):
        with self._lock:
            self.history_calls += 1
        self.history_started.set()
        # A slow exchange, and in the stale test the caller releases it only
        # after proving the read did not wait.
        if self.history_delay:
            time.sleep(self.history_delay)
        self.release.wait(timeout=5.0)
        return self._rows(0)


def _service(stub):
    svc = MarketService()
    svc.candles = stub
    svc._cache.clear()
    svc._refresh_attempts.clear()
    svc._refresh_active.clear()
    return svc


def test_two_callers_get_separate_lists_and_dicts():
    svc = _service(_StubCandles(lag_seconds=0))

    first = svc.latest_candles(symbol="TESTUSD", minutes=60)
    second = svc.latest_candles(symbol="TESTUSD", minutes=60)

    assert first is not second
    assert all(a is not b for a, b in zip(first, second))
    assert len(first) == len(second) > 0

    original_close = second[0]["close"]
    first.reverse()
    first.append({"time": 0, "open": -1, "high": -1, "low": -1, "close": -1})
    first[0]["close"] = -999.0

    third = svc.latest_candles(symbol="TESTUSD", minutes=60)
    assert third[0]["close"] == original_close
    assert len(third) == len(second)
    assert third[-1]["time"] > 0
    assert len(svc._cache) == 1, "cache must hold one entry, not one per read"


def test_stale_archive_refreshes_once_in_background_without_blocking():
    stub = _StubCandles(lag_seconds=3600)
    svc = _service(stub)

    started = time.perf_counter()
    rows = svc.latest_candles(symbol="TESTUSD", minutes=60)
    elapsed = time.perf_counter() - started

    # The read must not have waited on the (slow, blocked) network call.
    assert elapsed < 0.5, f"stale read blocked for {elapsed:.3f}s"
    assert rows, "the stale bars are still served"
    assert time.time() - rows[-1]["time"] > 300, "fixture is genuinely stale"

    assert stub.history_started.wait(timeout=2.0), "no background refresh started"

    # A repaint storm must not launch a fetch per read.
    for _ in range(10):
        svc.latest_candles(symbol="TESTUSD", minutes=60)
    assert stub.history_calls == 1, f"{stub.history_calls} refreshes, expected 1"

    # Let the fetch land, then the cache serves fresh bars.
    stub.release.set()
    deadline = time.time() + 3.0
    while time.time() < deadline:
        current = svc.latest_candles(symbol="TESTUSD", minutes=60)
        if time.time() - current[-1]["time"] < 300:
            break
        time.sleep(0.05)
    else:
        pytest.fail("background refresh never landed in the cache")

    health = svc.cache_health()[("TESTUSD", "1m", 60)]
    assert health["newest_bar_age_seconds"] < 300
    assert health["refresh_in_flight"] is False


def test_fresh_archive_triggers_no_network_call():
    stub = _StubCandles(lag_seconds=0)
    svc = _service(stub)

    for _ in range(5):
        svc.latest_candles(symbol="TESTUSD", minutes=60)

    assert stub.history_calls == 0
    assert stub.load_calls == 1, "one archive read, then the cache"
