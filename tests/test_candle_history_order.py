"""history() must normalize Delta's newest-first candle response.

Root cause of the 2026-09-29 no_side drought: Delta returns candles
NEWEST-FIRST with the FORMING bucket first, and CandleService.history()
passed them through verbatim. Every consumer reads candles[-1] as "the
latest completed bar", so live analysis evaluated a bar from hours ago
while the REJECT ledger recorded high-confidence no_side candidates.
Pinned here so the exchange boundary can never regress.
"""
from __future__ import annotations

from market_data.candle_service import CandleService


class _FakeMarket:
    """Stands in for exchange.market.MarketService (no network)."""

    def __init__(self, rows):
        self._rows = rows

    def candles(self, symbol, resolution, start, end):
        return self._rows

# Delta order: newest (forming) first, then descending. A 1m bar with
# time T covers [T, T+60). Requested at end=_NOW-30 (mid-bar, like every
# real request), the newest bucket T=_NOW-60 is still FORMING — its
# window extends to _NOW, past the request time.
_NOW = 1_000_000_000
_END = _NOW - 30
_RAW = [
    {"time": _NOW - 60, "open": 10, "high": 11, "low": 9, "close": 10.5},  # forming
    {"time": _NOW - 120, "open": 9, "high": 10, "low": 8, "close": 9.5},
    {"time": _NOW - 180, "open": 8, "high": 9, "low": 7, "close": 8.5},
]


def test_history_returns_ascending_complete_bars():
    svc = CandleService.__new__(CandleService)  # skip __init__ (no DB/HTTP)
    svc.market = _FakeMarket(list(_RAW))
    out = svc.history("ETHUSD", "1m", _NOW - 60000, _END)
    ts = [c["time"] for c in out]
    assert ts == sorted(ts), "history must return ascending bars"
    # The forming bar (incomplete at `end`) is dropped.
    assert ts[-1] == _NOW - 120, f"last bar must be complete, got {ts[-1]}"
    assert _NOW - 60 not in ts
    assert all(c["time"] + 60 <= _END for c in out)


def test_history_keeps_complete_bar_exactly_at_end():
    svc = CandleService.__new__(CandleService)
    complete = [
        {"time": _NOW - 120, "open": 9, "high": 10, "low": 8, "close": 9.5},
        {"time": _NOW - 180, "open": 8, "high": 9, "low": 7, "close": 8.5},
    ]
    svc.market = _FakeMarket(list(complete))
    out = svc.history("ETHUSD", "1m", _NOW - 60000, _NOW - 60)
    assert [c["time"] for c in out] == [_NOW - 180, _NOW - 120]
