"""The workshop path: a new strategy needs a file and one roster line.

These tests pin the two halves that used to require manual edits:

    strategy/discovery.py   -- a class in a symbol package is found by name
    strategy/workshop.py    -- a name listed there is enabled, backtests only

The failure mode being guarded is silence: a strategy that exists but is
unreachable never errors, it just never fires, which is indistinguishable
from "no edge" on a results page.
"""

from __future__ import annotations

import strategy.workshop as workshop
from config.strategy_config import is_strategy_enabled
from strategy.discovery import discovered_classes
from strategy.registry import base_strategy_name, classes_for_symbol


def _assert_backtest_mode(monkeypatch):
    monkeypatch.setenv("AEGIS_BACKTEST_ACTIVE", "1")


def _assert_live_mode(monkeypatch):
    monkeypatch.delenv("AEGIS_BACKTEST_ACTIVE", raising=False)


def test_discovery_finds_package_classes_and_does_not_duplicate():
    classes = discovered_classes("XRPUSD")
    assert classes, "XRP packages must yield classes"

    bases = [base_strategy_name(getattr(c, "name", "") or "") for c in classes]
    assert all(bases), "every discovered class must define a base name"
    assert len(bases) == len(set(bases)), "discovery must dedupe by base name"

    # Nothing discovered may shadow a class the registry already lists.
    registry_bases = {
        base_strategy_name(getattr(c, "name", "") or "")
        for c in classes_for_symbol("XRPUSD")
    }
    assert set(bases) <= registry_bases


def test_unknown_symbol_discovers_nothing():
    assert discovered_classes("PAXGUSD") == []


def test_workshop_name_is_ignored_by_live(monkeypatch):
    _assert_live_mode(monkeypatch)
    monkeypatch.setitem(workshop.WORKSHOP, "XRPUSD", ["Micro Reversion"])

    assert not is_strategy_enabled("XRPUSD", "Micro Reversion", "SWING")


def test_workshop_name_enables_inside_a_backtest(monkeypatch):
    _assert_backtest_mode(monkeypatch)
    monkeypatch.setitem(workshop.WORKSHOP, "XRPUSD", ["Micro Reversion"])

    assert is_strategy_enabled("XRPUSD", "Micro Reversion", "SWING")
    # The per-symbol spelling normalises to the same base name.
    assert is_strategy_enabled("XRPUSD", "XRP Micro Reversion", "SWING")


def test_workshop_does_not_enable_unlisted_names(monkeypatch):
    _assert_backtest_mode(monkeypatch)
    monkeypatch.setitem(workshop.WORKSHOP, "XRPUSD", ["Micro Reversion"])

    assert not is_strategy_enabled("XRPUSD", "Not A Strategy", "SWING")


def test_retirements_still_beat_the_workshop(monkeypatch):
    _assert_backtest_mode(monkeypatch)
    # Swing VWAP Reversion is mode_disabled on SCALP; the workshop must not
    # resurrect it there.
    monkeypatch.setitem(workshop.WORKSHOP, "XRPUSD", ["Swing VWAP Reversion"])

    assert not is_strategy_enabled("XRPUSD", "Swing VWAP Reversion", "SCALP")
