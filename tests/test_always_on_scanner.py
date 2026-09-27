"""Rotation scanner contract: rotation order, dormancy, liveness rows.

The liveness rows exist because a healthy-but-quiet scanner is
indistinguishable from a dead timer — the 2026-09-26 debugging session
proved that gap costs real diagnosis time.
"""
import json

import app.services.always_on_scanner as scanner
from app.services.always_on_scanner import (
    DORMANT_SYMBOLS,
    _pairs,
    _liveness,
)


def _ledger_rows():
    rows = []
    path = scanner._ledger_path()
    if path.exists():
        rows = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    return rows


def setup_function(_):
    scanner.reset_for_tests()


def teardown_function(_):
    scanner.reset_for_tests()


def test_max_age_rebuild_skips_one_tick(monkeypatch):
    scanner._services = object()
    scanner._services_built_at = 0.0  # ancient
    rebuilt = []
    monkeypatch.setattr(
        scanner, "_rebuild_services", lambda why: rebuilt.append(why)
    )
    fake_paper = type(
        "P", (), {"automation_enabled": staticmethod(lambda: True)}
    )
    monkeypatch.setattr(scanner, "paper_trading_service", fake_paper)
    assert scanner.scan_once() == {"skipped": "services_rebuild"}
    assert rebuilt == ["max_age"]


def test_pairs_exclude_dormant_symbols():
    pairs = _pairs()
    symbols = {s for s, _ in pairs}
    assert symbols.isdisjoint(DORMANT_SYMBOLS)
    assert set(symbols) == {"BTCUSD", "ETHUSD"}
    # Both modes per active symbol.
    assert {m for _, m in pairs} == {"SCALP", "SWING"}


def test_liveness_fires_once_per_hour_not_per_tick():
    before = sum(
        1 for r in _ledger_rows() if r.get("event") == "LIVENESS"
    )
    _liveness({})
    _liveness({})
    live = [r for r in _ledger_rows() if r.get("event") == "LIVENESS"]
    assert len(live) - before == 1
    row = live[-1]
    assert row["interval_s"] == scanner.INTERVAL_SECONDS
    # Two active symbols x one mode each (opposite-mode rotation):
    # one pair per symbol, not symbol x mode.
    assert row["pairs"] == len(_pairs()) == 2


def test_pairs_assign_opposite_modes():
    pairs = _pairs()
    modes = {s: m for s, m in pairs}
    assert modes["BTCUSD"] != modes["ETHUSD"]
    assert set(modes.values()) == {"SCALP", "SWING"}


def test_liveness_refires_after_window(monkeypatch):
    before = sum(
        1 for r in _ledger_rows() if r.get("event") == "LIVENESS"
    )
    _liveness({})
    # Push the window back beyond the hour.
    monkeypatch.setattr(scanner, "_last_liveness_at", 0)
    _liveness({})
    live = [r for r in _ledger_rows() if r.get("event") == "LIVENESS"]
    assert len(live) - before == 2


def test_scan_feeds_engine_price_for_scanned_symbol(monkeypatch):
    """SL/TP exits evaluate per SCANNED symbol (2026-09-27 tracker bug).

    engine.update_price ran only for the GUI's current symbol, so a
    PAPER_SYSTEM position on a non-selected symbol never hit its
    stop/target — it stayed open forever and the efficiency/phase
    trackers never saw a close. The scanner must feed the engine the
    scanned symbol's own live price each tick (never a cross-symbol
    price — BTCUSD 84000 fed to an ETHUSD short is an instant fake
    stop-out).
    """
    import time as _time

    calls = []

    class _FakePaper:
        @staticmethod
        def automation_enabled():
            return True

        @staticmethod
        def update_price(symbol, price):
            calls.append((symbol, price))

        @staticmethod
        def automation_tick(payload):
            return None

    class _Candles:
        @staticmethod
        def history(symbol, tf, start, end):
            return [{"time": 1, "open": 1, "high": 1, "low": 1,
                     "close": 1, "volume": 1}]

    class _Ticker:
        @staticmethod
        def price(symbol):
            return {"BTCUSD": 84000.0, "ETHUSD": 3000.0}[symbol]

    class _Bal:
        balance = 10000.0

    class _Portfolio:
        @staticmethod
        def build():
            return _Bal()

    class _Positions:
        @staticmethod
        def build():
            return []

        @staticmethod
        def for_symbol(positions, symbol):
            return None

    class _FakeTerminal:
        market = type("M", (), {"candles": _Candles})()
        ticker = _Ticker
        portfolio = _Portfolio
        positions = _Positions

    monkeypatch.setattr(scanner, "paper_trading_service", _FakePaper)
    monkeypatch.setattr(scanner, "_services", _FakeTerminal())
    monkeypatch.setattr(
        scanner, "_services_built_at", _time.time()
    )
    # Freeze time inside the bar-close window (end % 60 <= 10).
    monkeypatch.setattr(scanner.time, "time", lambda: 1_000_000_025)
    monkeypatch.setattr(
        scanner,
        "validate_decision_payload",
        lambda decision: None,
    )
    # Skip the real analysis; the price feed is what we are pinning.
    monkeypatch.setattr(
        scanner._analysis,
        "analyze",
        lambda *a, **k: {"decision": {"trade_candidate": {},
                                      "reasons": [],
                                      "timestamp": 1},
                         "analysis": {"symbol": "BTCUSD",
                                      "indicators": {"atr14": 1}}},
    )

    res = scanner.scan_once()
    print("SCAN_RESULT:", res)

    assert any(
        s == "BTCUSD" and p == 84000.0 for s, p in calls
    ), calls
    assert all(p == 84000.0 for s, p in calls), calls  # no cross-feed
