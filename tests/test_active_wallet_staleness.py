"""Regression tests for the active-wallet staleness model (event-driven re-confirmation).

Covers the three staleness triggers and the re-confirmation reset, plus
the persistence of reconfirm_tolerance and loss_threshold, and the rule
that a config without a baseline is never stale (the staleness model is
opt-in: the operator first sets the cap, then opts in).
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from app.services.active_wallet_service import ActiveWalletService


@pytest.fixture
def tmp_dir(tmp_path):
    return tmp_path


def make_svc(tmp_dir, config=None):
    svc = ActiveWalletService(path=tmp_dir / "active_wallet.json")
    svc.clear_baseline()
    if config:
        svc.set_allocation(**config)
    return svc


class TestNoConfigNeverStale:
    def test_no_config_returns_fresh(self, tmp_dir):
        svc = ActiveWalletService(path=tmp_dir / "x.json")
        assert svc.config() is None
        assert svc._baseline is None
        assert svc.is_stale(total_balance=1000, mode="PAPER", realized_pnl=-5) == {}


class TestConfigWithoutBaselineNeverStale:
    def test_config_without_baseline_is_fresh(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40})
        assert svc.config() is not None
        assert svc._baseline is None
        stale = svc.is_stale(total_balance=13279, mode="ANALYSIS", realized_pnl=3279)
        assert stale == {}, stale


class TestSameConditionsAfterBaselineAreFresh:
    def test_same_balance_mode_pnl_is_fresh(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40})
        svc._baseline = {
            "balance": 1000.0, "mode": "PAPER", "realized_pnl": 0.0,
            "confirmed_at": "2026-01-01T00:00:00+00:00",
        }
        stale = svc.is_stale(total_balance=1000, mode="PAPER", realized_pnl=0)
        assert stale == {}, stale


class TestBalanceTrigger:
    def test_balance_drift_above_tolerance_is_stale(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40, "reconfirm_tolerance": 0.05})
        svc._baseline = {
            "balance": 1000.0, "mode": "PAPER", "realized_pnl": 0.0,
            "confirmed_at": "2026-01-01T00:00:00+00:00",
        }
        stale = svc.is_stale(total_balance=1100, mode="PAPER", realized_pnl=0)
        assert stale.get("stale") is True
        assert "balance moved" in stale["reason"]

    def test_balance_drift_below_tolerance_is_fresh(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40, "reconfirm_tolerance": 0.05})
        svc._baseline = {
            "balance": 1000.0, "mode": "PAPER", "realized_pnl": 0.0,
            "confirmed_at": "2026-01-01T00:00:00+00:00",
        }
        stale = svc.is_stale(total_balance=1040, mode="PAPER", realized_pnl=0)
        assert stale == {}, stale

    def test_default_tolerance_is_5_percent(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40})
        svc._baseline = {
            "balance": 1000.0, "mode": "PAPER", "realized_pnl": 0.0,
            "confirmed_at": "2026-01-01T00:00:00+00:00",
        }
        # 6% drift should trip the default 5% tolerance
        stale = svc.is_stale(total_balance=1060, mode="PAPER", realized_pnl=0)
        assert stale.get("stale") is True


class TestModeTrigger:
    def test_mode_change_is_stale(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40})
        svc._baseline = {
            "balance": 1000.0, "mode": "PAPER", "realized_pnl": 0.0,
            "confirmed_at": "2026-01-01T00:00:00+00:00",
        }
        stale = svc.is_stale(total_balance=1000, mode="DEMO", realized_pnl=0)
        assert stale.get("stale") is True
        assert "execution mode changed" in stale["reason"]

    def test_same_mode_is_fresh(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40})
        svc._baseline = {
            "balance": 1000.0, "mode": "PAPER", "realized_pnl": 0.0,
            "confirmed_at": "2026-01-01T00:00:00+00:00",
        }
        stale = svc.is_stale(total_balance=1000, mode="PAPER", realized_pnl=0)
        assert stale == {}, stale


class TestLossTrigger:
    def test_loss_above_threshold_is_stale(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40, "loss_threshold": 50.0})
        svc._baseline = {
            "balance": 1000.0, "mode": "PAPER", "realized_pnl": 0.0,
            "confirmed_at": "2026-01-01T00:00:00+00:00",
        }
        stale = svc.is_stale(total_balance=1000, mode="PAPER", realized_pnl=-60)
        assert stale.get("stale") is True
        assert "realized loss" in stale["reason"]

    def test_loss_below_threshold_is_fresh(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40, "loss_threshold": 50.0})
        svc._baseline = {
            "balance": 1000.0, "mode": "PAPER", "realized_pnl": 0.0,
            "confirmed_at": "2026-01-01T00:00:00+00:00",
        }
        stale = svc.is_stale(total_balance=1000, mode="PAPER", realized_pnl=-30)
        assert stale == {}, stale

    def test_no_threshold_means_loss_never_stales(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40})
        svc._baseline = {
            "balance": 1000.0, "mode": "PAPER", "realized_pnl": 0.0,
            "confirmed_at": "2026-01-01T00:00:00+00:00",
        }
        stale = svc.is_stale(total_balance=1000, mode="PAPER", realized_pnl=-9999)
        assert stale == {}, stale


class TestReconfirmResetsBaseline:
    def test_reconfirm_restarts_the_staleness_clock(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40, "reconfirm_tolerance": 0.05})
        svc._baseline = {
            "balance": 1000.0, "mode": "PAPER", "realized_pnl": 0.0,
            "confirmed_at": "2026-01-01T00:00:00+00:00",
        }
        new = svc.reconfirm(total_balance=13279, mode="ANALYSIS", realized_pnl=3279)
        assert new["balance"] == 13279.0
        assert new["mode"] == "ANALYSIS"
        assert new["realized_pnl"] == 3279.0
        stale = svc.is_stale(total_balance=13279, mode="ANALYSIS", realized_pnl=3279)
        assert stale == {}, stale


class TestStalenessConfigPersists:
    def test_tolerance_and_threshold_persist_in_config(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40, "reconfirm_tolerance": 0.10, "loss_threshold": 100.0})
        cfg = svc.config()
        assert cfg["reconfirm_tolerance"] == 0.10
        assert cfg["loss_threshold"] == 100.0


class TestInvalidStalenessConfigRaises:
    def test_tolerance_of_zero_raises(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40})
        with pytest.raises(ValueError, match="reconfirm_tolerance"):
            svc.set_allocation(amount=0.40, reconfirm_tolerance=0.0)

    def test_negative_tolerance_raises(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40})
        with pytest.raises(ValueError, match="reconfirm_tolerance"):
            svc.set_allocation(amount=0.40, reconfirm_tolerance=-0.01)

    def test_tolerance_above_one_raises(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40})
        with pytest.raises(ValueError, match="reconfirm_tolerance"):
            svc.set_allocation(amount=0.40, reconfirm_tolerance=1.5)

    def test_loss_threshold_of_zero_raises(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40})
        with pytest.raises(ValueError, match="loss_threshold"):
            svc.set_allocation(amount=0.40, loss_threshold=0)

    def test_negative_loss_threshold_raises(self, tmp_dir):
        svc = make_svc(tmp_dir, {"amount": 0.40})
        with pytest.raises(ValueError, match="loss_threshold"):
            svc.set_allocation(amount=0.40, loss_threshold=-10)
