"""
Tests for the headless demo autopilot runner.

The properties defended here are the ones that make an unattended
trader safe to leave running:

1. It must NOT arm while the authenticated endpoint is unreachable.
   Public reads stay green in exactly that situation, so a runner that
   only checks the public API would report "running" and place nothing.
2. Caps and the kill switch must be enforced IN CODE. A trader left
   unattended stops being safe the moment a cap depends on the operator
   remembering it.
3. Shadow/collection modes must place no orders, whatever else happens.
"""

import json
import os

import pytest

from tools import demo_autopilot as ap


# -------------------------------------------------------------------
# Roster / policy
# -------------------------------------------------------------------


class TestRoster:
    def test_default_roster_is_all_six_live_perpetuals(self):
        assert set(ap.DEFAULT_SYMBOLS) == {
            "BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD", "XRPUSD", "PAXGUSD",
        }

    def test_symbol_allowed_honours_roster(self):
        run = ap.AutopilotRun(symbols=["BTCUSD"], mode="shadow")
        assert run.symbol_allowed("BTCUSD", "SCALP")[0] is True
        allowed, why = run.symbol_allowed("DOGEUSD", "SCALP")
        assert allowed is False
        assert why == "not_in_roster"

    def test_require_positive_excludes_unmeasured_cells(self):
        run = ap.AutopilotRun(mode="shadow", require_positive=True)
        # Measured positive on the backtest exports.
        assert run.symbol_allowed("SOLUSD", "SCALP")[0] is True
        assert run.symbol_allowed("DOGEUSD", "SWING")[0] is True
        # XRP: the only cells this account can trade — must not be skipped.
        assert run.symbol_allowed("XRPUSD", "SWING")[0] is True
        assert run.symbol_allowed("XRPUSD", "SCALP")[0] is True
        # Measured NEGATIVE -- must be excluded.
        allowed, why = run.symbol_allowed("BTCUSD", "SCALP")
        assert allowed is False
        assert why == "cell_not_measured_positive"

    def test_positive_cell_set_only_contains_measured_positives(self):
        """Guard against the roster drifting back to a losing cell."""
        measured_positive = {
            ("SOLUSD", "SCALP"), ("DOGEUSD", "SWING"),
            ("BTCUSD", "SWING"), ("ETHUSD", "SWING"),
            # 2026-10-10: XRP added — without these the only instrument
            # a sub-$5 account can trade was skipped by --require-positive
            # and the funnel starved upstream of every strategy gate.
            ("XRPUSD", "SWING"), ("XRPUSD", "SCALP"),
        }
        assert set(ap.MEASURED_POSITIVE_CELLS) == measured_positive
        # The four net-negative cells from data/backtests/*_latest.json.
        for cell in (("DOGEUSD", "SCALP"), ("SOLUSD", "SWING"),
                     ("BTCUSD", "SCALP"), ("ETHUSD", "SCALP")):
            assert cell not in ap.MEASURED_POSITIVE_CELLS

    def test_unknown_mode_rejected(self):
        with pytest.raises(ValueError):
            ap.AutopilotRun(mode="live")


# -------------------------------------------------------------------
# Caps and the kill switch
# -------------------------------------------------------------------


class TestCaps:
    def test_trade_budget_counts_down_and_floors_at_zero(self):
        run = ap.AutopilotRun(mode="demo", max_trades=2)
        assert run.trade_budget_left == 2
        run.note_trade(net=1.0)
        assert run.trade_budget_left == 1
        run.note_trade(net=-1.0)
        assert run.trade_budget_left == 0
        run.note_trade(net=1.0)
        assert run.trade_budget_left == 0

    def test_zero_max_trades_means_uncapped(self):
        run = ap.AutopilotRun(mode="demo", max_trades=0)
        for _ in range(50):
            run.note_trade(net=1.0)
        assert run.trade_budget_left is None

    def test_consecutive_loss_halt(self):
        run = ap.AutopilotRun(mode="demo", max_consecutive_losses=3)
        run.note_trade(net=-1.0)
        assert run.check_halt() is None
        run.note_trade(net=1.0)          # a win resets the streak
        assert run.check_halt() is None
        for _ in range(3):
            run.note_trade(net=-1.0)
        reason = run.check_halt()
        assert reason and "consecutive losses" in reason

    def test_daily_drawdown_halt(self):
        run = ap.AutopilotRun(mode="demo", daily_drawdown_limit=0.10)
        run._day_start_balance = 100.0
        reason = run.check_halt(balance=89.0)
        assert reason and "drawdown" in reason

    def test_drawdown_within_limit_does_not_halt(self):
        run = ap.AutopilotRun(mode="demo", daily_drawdown_limit=0.10)
        run._day_start_balance = 100.0
        assert run.check_halt(balance=95.0) is None

    def test_halt_is_sticky_once_set(self):
        run = ap.AutopilotRun(mode="demo", max_consecutive_losses=1)
        run.note_trade(net=-1.0)
        assert run.check_halt() is not None
        # Balance recovering must NOT silently resume trading.
        assert run.check_halt(balance=1_000_000.0) is not None

    def test_new_day_resets_counters(self):
        run = ap.AutopilotRun(mode="demo", max_trades=1)
        run.note_trade(net=1.0)
        assert run.trade_budget_left == 0
        run._day = "19990101"          # force a day rollover
        run._roll_day()
        assert run.trade_budget_left == 1


# -------------------------------------------------------------------
# Preflight
# -------------------------------------------------------------------


class TestPreflight:
    def test_refuses_to_arm_without_authenticated_api(self, monkeypatch):
        """The core safety property.

        Simulates the exact production failure: public reads work,
        signed reads are IP-rejected.
        """
        from tools.demo_autopilot import PreflightError

        def fake_client():
            class C:
                base_url = ""
                api_key = "k"
                api_secret = "s"

                def get(self, path, *a, **kw):
                    if "wallet" in path:
                        raise RuntimeError(
                            "HTTP 401 ip_not_whitelisted_for_api_key"
                        )
                    return {"result": [
                        {"symbol": s, "id": 1}
                        for s in ap.DEFAULT_SYMBOLS
                    ]}
            return C()

        monkeypatch.setenv("DELTA_TESTNET_API_KEY", "k")
        monkeypatch.setenv("DELTA_TESTNET_API_SECRET", "s")
        monkeypatch.setattr(
            "exchange.client.ExchangeClient", fake_client, raising=True
        )
        with pytest.raises(PreflightError) as excinfo:
            ap.preflight(require_auth=True, symbols=("BTCUSD",))
        assert "ip_not_whitelisted" in str(excinfo.value)

    def test_shadow_mode_does_not_require_auth(self, monkeypatch):
        """Shadow runs place no orders, so they must not need the wallet."""
        from tools.demo_autopilot import PreflightError

        def fake_client():
            class C:
                base_url = ""
                api_key = ""
                api_secret = ""

                def get(self, path, *a, **kw):
                    if "wallet" in path:
                        raise RuntimeError("HTTP 401")
                    return {"result": [
                        {"symbol": s, "id": 1} for s in ap.DEFAULT_SYMBOLS
                    ]}
            return C()

        monkeypatch.delenv("DELTA_TESTNET_API_KEY", raising=False)
        monkeypatch.delenv("DELTA_TESTNET_API_SECRET", raising=False)
        monkeypatch.setattr(
            "exchange.client.ExchangeClient", fake_client, raising=True
        )
        # Must NOT raise.
        checks = ap.preflight(require_auth=False, symbols=("BTCUSD",))
        assert "authenticated_api" in checks
        assert checks["authenticated_api"][0] is False

    def test_unlisted_symbol_is_reported(self, monkeypatch):
        def fake_client():
            class C:
                base_url = ""
                api_key = "k"
                api_secret = "s"

                def get(self, path, *a, **kw):
                    if "wallet" in path:
                        return {"result": [
                            {"asset_symbol": "USD", "available_balance": 100}
                        ]}
                    return {"result": [{"symbol": "BTCUSD", "id": 1}]}
            return C()

        monkeypatch.setenv("DELTA_TESTNET_API_KEY", "k")
        monkeypatch.setenv("DELTA_TESTNET_API_SECRET", "s")
        monkeypatch.setattr(
            "exchange.client.ExchangeClient", fake_client, raising=True
        )
        checks = ap.preflight(require_auth=False, symbols=("BTCUSD", "FAKE"))
        ok, detail = checks["symbols_listed"]
        assert ok is False
        assert "FAKE" in detail

    def test_every_roster_symbol_has_an_instrument_spec(self):
        """A symbol without a lot size mis-sizes every position."""
        from config.instruments import get_spec

        for symbol in ap.DEFAULT_SYMBOLS:
            spec = get_spec(symbol)
            assert spec is not None, symbol
            assert spec.lot_size > 0, symbol
            assert spec.tick_size > 0, symbol

    def test_every_roster_symbol_is_in_default_symbols(self):
        """The scanner's rotation reads DEFAULT_SYMBOLS.

        A symbol registered in instruments.py but absent here is never
        visited, so it silently never trades.
        """
        from config.constants import DEFAULT_SYMBOLS

        for symbol in ap.DEFAULT_SYMBOLS:
            assert symbol in DEFAULT_SYMBOLS, symbol

    def test_new_symbol_candle_archives_exist(self):
        from core.paths import DATA_DIR

        for symbol in ("XRPUSD", "PAXGUSD"):
            for resolution in ("1m", "5m", "15m"):
                path = (
                    DATA_DIR / "candles" / symbol / f"{resolution}.json"
                )
                assert path.exists(), path


# -------------------------------------------------------------------
# Demo-mode arming
# -------------------------------------------------------------------


class TestArming:
    def test_demo_mode_requires_explicit_acknowledgement(self, capsys):
        rc = ap.main([
            "--mode", "demo",
            "--symbols", "BTCUSD",
        ])
        assert rc == 2
        assert "REFUSING to arm" in capsys.readouterr().out

    def test_collection_mode_sets_the_env_var(self, monkeypatch):
        monkeypatch.delenv("AEGIS_COLLECTION_MODE", raising=False)
        ap.main(["--mode", "collection", "--preflight-only"])
        # Set before any engine module could have cached it.
        assert os.environ.get("AEGIS_COLLECTION_MODE") == "1"

    def test_invalid_mode_rejected_by_argparse(self):
        with pytest.raises(SystemExit):
            ap.main(["--mode", "not-a-mode"])


# -------------------------------------------------------------------
# Run logging
# -------------------------------------------------------------------


class TestLogging:
    def test_log_event_writes_a_jsonl_row(self, tmp_path, monkeypatch):
        target = tmp_path / "runs.jsonl"
        monkeypatch.setattr(ap, "AUTOPILOT_LOG", target)
        ap.log_event({"ts": 1, "mode": "shadow", "results": []})
        row = json.loads(target.read_text(encoding="utf-8").strip())
        assert row["mode"] == "shadow"
        assert row["results"] == []

    def test_log_event_never_raises_on_unwritable_path(self, monkeypatch):
        monkeypatch.setattr(
            ap, "AUTOPILOT_LOG", os.path.join("Z:\\nope", "x", "y.jsonl")
        )
        ap.log_event({"ts": 1})  # must not raise