"""Tests for tools/prod_product_probe.py (checklist 2.6).

The probe is read-only against the public products endpoint. These tests
pin its three outcomes WITHOUT network: match -> 0, mismatch -> 1, and the
fail-soft unreachable path -> 2 (never a crash, never a pass).
"""

import urllib.error

import pytest

import tools.prod_product_probe as probe
from config.instruments import get_spec
from execution.order_manager import PRODUCT_IDS


def _venue_rows(overrides=None):
    """A venue response whose ids/specs match config, optionally overridden."""
    overrides = overrides or {}
    rows = []
    for sym in PRODUCT_IDS:
        spec = get_spec(sym)
        rows.append(
            {
                "symbol": sym,
                "id": overrides.get(sym, PRODUCT_IDS[sym]),
                "contract_type": "perpetual_futures",
                "contract_value": spec.lot_size if spec else None,
                "tick_size": spec.tick_size if spec else None,
            }
        )
    return rows


def test_match_returns_zero(monkeypatch, capsys):
    monkeypatch.setattr(probe, "fetch_products", lambda: (_venue_rows(), 120.0))
    assert probe.main() == 0
    out = capsys.readouterr().out
    assert "VERDICT: OK" in out


def test_id_mismatch_returns_one(monkeypatch, capsys):
    rows = _venue_rows(overrides={"BTCUSD": 999999})  # wrong prod id
    monkeypatch.setattr(probe, "fetch_products", lambda: (rows, 90.0))
    assert probe.main() == 1
    out = capsys.readouterr().out
    assert "MISMATCH" in out
    assert "VERDICT: FAIL" in out


def test_missing_symbol_returns_one(monkeypatch, capsys):
    rows = [r for r in _venue_rows() if r["symbol"] != "XRPUSD"]
    monkeypatch.setattr(probe, "fetch_products", lambda: (rows, 50.0))
    assert probe.main() == 1
    assert "not on prod" in capsys.readouterr().out


def test_unreachable_fails_soft_not_a_pass(monkeypatch, capsys):
    """The endpoint was DNS-broken in the 2026-10 session. Unreachable must
    exit 2 (not 0, not a crash): nothing was verified."""
    def _boom():
        raise urllib.error.URLError("getaddrinfo failed")

    monkeypatch.setattr(probe, "fetch_products", _boom)
    assert probe.main() == 2
    out = capsys.readouterr().out
    assert "UNREACHABLE" in out
    assert "NOT a pass" in out


def test_probe_needs_no_credentials(monkeypatch):
    """Guard the 2.6 contract: the probe is public and must run with every
    credential env var removed (no secret is read or required)."""
    for var in ("DELTA_API_KEY", "DELTA_API_SECRET", "AEGIS_EXEC_ARMED",
                "AEGIS_LIVE_CONFIRM", "AEGIS_EXEC_ENV"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(probe, "fetch_products", lambda: (_venue_rows(), 1.0))
    # Runs and passes with no credentials present at all.
    assert probe.main() == 0

