"""Regression tests for the boot-time health gate (five cheapest pre-mortem checks).

Tests the gate against temp stores so the checks are deterministic and
the production ledger is never touched.

The gate functions accept optional injectable store/path params. When omitted
they read the live data/ paths (boot use). When a temp store is passed (test
use) the check is deterministic. This file wires its fixtures through those
params.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.services.boot_health_gate import (
    MARGIN_CAP_FRACTION,
    _check_margin_cap,
    _check_boot_quarantine,
    _check_trades_per_symbol_per_day,
    _check_decision_to_ack_ms_present,
    _check_stale_open_rows,
    run_boot_health_gate,
)
from paper_trading.storage import PaperTradeStorage


@pytest.fixture
def store(tmp_path: Path):
    return PaperTradeStorage(tmp_path / "trades.jsonl")


@pytest.fixture
def latency_store(tmp_path: Path):
    path = tmp_path / "demo_latency.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    return path


class TestMarginCap:
    def test_no_trades_is_under_cap(self, store):
        result = _check_margin_cap(10_000.0, paper_store=store)
        assert result["exceeds_cap"] is False
        assert result["n_trades"] == 0
        assert result["max_margin"] == 0.0

    def test_a_trade_under_25_percent_is_ok(self, store):
        store.save({
            "id": "ok", "symbol": "BTCUSD", "status": "CLOSED",
            "entry_price": 80000.0, "quantity": 0.001, "leverage": 10.0,
            "realized_pnl": 10.0, "closed_at": "2026-10-08T12:00:00+00:00",
        })
        result = _check_margin_cap(10_000.0, paper_store=store)
        assert result["exceeds_cap"] is False
        assert result["max_margin"] == pytest.approx(8.0)

    def test_a_trade_above_25_percent_fails(self, store):
        # 15x DOGE short: entry 0.09216, qty 1626800 -> margin = 0.09216*1626800/15
        #                                  = 9995.0592 (this is the actual computed value)
        store.save({
            "id": "big", "symbol": "DOGEUSD", "status": "CLOSED",
            "entry_price": 0.09216, "quantity": 1626800.0, "leverage": 15.0,
            "realized_pnl": 3339.0, "closed_at": "2026-10-02T18:41:28+00:00",
        })
        result = _check_margin_cap(10_000.0, paper_store=store)
        assert result["exceeds_cap"] is True
        assert result["max_margin"] == pytest.approx(9995.0592, rel=1e-6)
        assert result["ratio"] > MARGIN_CAP_FRACTION

    def test_cap_uses_passed_balance(self, store):
        store.save({
            "id": "ok", "symbol": "BTCUSD", "status": "CLOSED",
            "entry_price": 80000.0, "quantity": 0.1, "leverage": 10.0,
            "realized_pnl": 0.0, "closed_at": "2026-10-08T12:00:00+00:00",
        })
        # margin = 80000*0.1/10 = 800. With balance 10000 that's 8% — ok.
        result = _check_margin_cap(10_000.0, paper_store=store)
        assert result["exceeds_cap"] is False
        # With balance 1000 that's 80% — over cap.
        result2 = _check_margin_cap(1_000.0, paper_store=store)
        assert result2["exceeds_cap"] is True


class TestBootQuarantine:
    def test_no_quarantine_rows_is_zero(self, store):
        store.save({"id": "ok", "symbol": "BTCUSD", "status": "CLOSED",
                    "realized_pnl": 0.0, "closed_at": "2026-10-08T12:00:00+00:00"})
        assert _check_boot_quarantine(paper_store=store) == 0

    def test_a_quarantine_row_is_counted(self, store):
        store.save({"id": "bad", "symbol": "SOLUSD", "status": "CLOSED",
                    "close_reason": "QUARANTINE", "realized_pnl": 0.0,
                    "closed_at": "2026-10-08T12:00:00+00:00"})
        assert _check_boot_quarantine(paper_store=store) == 1

    def test_open_rows_do_not_count(self, store):
        store.save({"id": "open", "symbol": "BTCUSD", "status": "OPEN",
                    "realized_pnl": 0.0})
        assert _check_boot_quarantine(paper_store=store) == 0


class TestStaleOpenRows:
    def test_open_rows_are_counted(self, store):
        store.save({"id": "open", "symbol": "BTCUSD", "status": "OPEN",
                    "realized_pnl": 0.0})
        assert _check_stale_open_rows(paper_store=store) == 1

    def test_closed_rows_are_not_counted(self, store):
        store.save({"id": "ok", "symbol": "BTCUSD", "status": "CLOSED",
                    "realized_pnl": 0.0, "closed_at": "2026-10-08T12:00:00+00:00"})
        assert _check_stale_open_rows(paper_store=store) == 0


class TestTradesPerSymbolPerDay:
    def test_today_only(self, store):
        # Derive today/yesterday from the SAME UTC clock the production
        # helper reads (datetime.now(timezone.utc).date()). Hardcoded
        # dates made this test pass only on that one calendar day.
        today = datetime.now(timezone.utc).date()
        yesterday = today - timedelta(days=1)
        store.save({"id": "a", "symbol": "BTCUSD", "status": "CLOSED",
                    "realized_pnl": 0.0, "closed_at": f"{today.isoformat()}T12:00:00+00:00"})
        store.save({"id": "b", "symbol": "BTCUSD", "status": "CLOSED",
                    "realized_pnl": 0.0, "closed_at": f"{yesterday.isoformat()}T12:00:00+00:00"})
        result = _check_trades_per_symbol_per_day(paper_store=store)
        assert result["total_closed"] == 1
        assert result["per_symbol"] == {"BTCUSD": 1}


class TestDecisionToAckMsPresent:
    def test_zero_when_no_latency_store(self, latency_store):
        # Empty latency file -> 0
        assert _check_decision_to_ack_ms_present(latency_store=latency_store) == 0

    def test_counts_non_null_ack_ms(self, latency_store):
        from execution.latency import append_latency
        from execution.latency import LatencyTrace

        t = LatencyTrace(symbol="XRPUSD", side="BUY", strategy="FVG",
                         decided_at_epoch_ms=1_791_098_400_000.0)
        t.mark_ack(order_id="123")
        t.mark_fill(exchange_created_at="2026-10-04T07:20:00.600+00:00")
        append_latency(t.as_record(), path=str(latency_store))
        assert _check_decision_to_ack_ms_present(latency_store=latency_store) == 1

    def test_excludes_null_ack_ms(self, latency_store):
        from execution.latency import append_latency
        from execution.latency import LatencyTrace

        t = LatencyTrace(symbol="XRPUSD", side="BUY", strategy="FVG",
                         decided_at_epoch_ms=None)
        t.mark_ack(order_id="123")
        append_latency(t.as_record(), path=str(latency_store))
        assert _check_decision_to_ack_ms_present(latency_store=latency_store) == 0


class TestEndToEndGate:
    def test_run_boot_health_gate_against_temp_state(self, store, latency_store):
        """Smoke test: the end-to-end gate runs against temp stores only."""
        gate = run_boot_health_gate(
            paper_store=store,
            latency_store=latency_store,
        )
        assert "per_trade_margin_cap" in gate
        assert "boot_quarantine_count" in gate
        assert "trades_per_symbol_per_day" in gate
        assert "decision_to_ack_ms_present" in gate
        assert "ledger_integrity" in gate
        assert isinstance(gate["boot_quarantine_count"], int)
        assert isinstance(gate["decision_to_ack_ms_present"], int)
        # With nothing saved, nothing should trip.
        assert gate["boot_quarantine_count"] == 0
        assert gate["decision_to_ack_ms_present"] == 0
        # hard_fail is only set when a blocking check actually fired; a
        # clean temp store sets no hard_fail key at all.
        assert "hard_fail" not in gate or gate["hard_fail"] is False
