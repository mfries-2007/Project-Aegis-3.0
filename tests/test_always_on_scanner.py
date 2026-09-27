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
