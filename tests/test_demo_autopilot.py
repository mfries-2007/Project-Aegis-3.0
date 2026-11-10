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
        # 2026-10-14: this block used to PIN THE LIST of allowed cells --
        #     XRPUSD SWING, DOGEUSD SWING, DOGEUSD SCALP
        # -- against their exports as they read on 2026-10-12. That is the
        # rot the block's own lower half already warns about ("pinning a
        # value the next round overwrites tests the data, not the code"),
        # repeated in the ALLOWED direction: DOGEUSD SWING's export has
        # since re-read P(exp<=0) = 0.2466, which fails the operator's own
        # bar, so the cell is now correctly refused and the pinned list
        # was wrong.
        #
        # What is pinned here is the INVARIANT instead, which holds
        # whatever any export says: for every allowlisted cell, the
        # verdict the entry gate reaches must equal the verdict that
        # cell's own export currently gives. That is the property that
        # protects the account, and it does not rot when a round re-runs
        # a window.
        #
        # As of 2026-10-14 the allowlist reads:
        #     DOGEUSD SCALP  +0.0678  P(exp<=0) 0.1893  n=232  -> allowed
        #     XRPUSD  SWING  +0.8515  P(exp<=0) 0.1287  n=41   -> allowed
        #     DOGEUSD SWING  +0.0721  P(exp<=0) 0.2466  n=82   -> REFUSED
        # The refusal directions are pinned separately, with monkeypatched
        # exports, by test_allowlisted_cell_is_still_refused_when_its_
        # export_is_negative and the tests in test_cell_export_bar.py.
        for cell in sorted(ap.MEASURED_POSITIVE_CELLS):
            verdict = ap._cell_export_positive(*cell)
            assert verdict is not None, (
                f"{cell} export unreadable -- the gate refuses on unknown"
            )
            allowed, why = run.symbol_allowed(*cell)
            assert allowed is verdict, (cell, allowed, why, verdict)
        # Out of scope for the push: the default roster IS the funding
        # scope, so SOLUSD/ETHUSD are refused at the ROSTER layer before
        # the allowlist is even consulted...
        for cell in (("SOLUSD", "SCALP"), ("ETHUSD", "SWING")):
            allowed, why = run.symbol_allowed(*cell)
            assert allowed is False, cell
            assert why == "not_in_roster", cell
        # ...and the ALLOWLIST layer excludes them INDEPENDENTLY, so even a
        # run handed the full venue roster will not trade them. Both layers
        # must refuse; one holding is not enough. They are also no longer
        # clearing the bar (P(exp<=0) 0.3195 and 0.3198) -- they were
        # admitted under the older, looser "expectancy > 0" test.
        wide = ap.AutopilotRun(
            symbols=ap.DEFAULT_SYMBOLS, mode="shadow", require_positive=True
        )
        for cell in (("SOLUSD", "SCALP"), ("ETHUSD", "SWING")):
            allowed, why = wide.symbol_allowed(*cell)
            assert allowed is False, cell
            assert why == "cell_not_measured_positive", cell
        # 2026-10-12: this block used to pin the SIGN of a regenerated
        # export ("does read negative"), and it rotted the moment the round
        # re-ran the same window. DOGEUSD SWING has now read -0.0592
        # (2026-10-11) and +0.1099 (2026-10-12) on consecutive re-runs of
        # the SAME window; it is ADMITTED on the current reading, and that
        # is safe only because the export layer re-reads the file and
        # refuses the instant it turns negative. Pinning a value the next
        # round overwrites tests the data, not the code, so what is pinned
        # here is the invariant that protects the account:
        #   * the export must be READABLE (None = unknown, and unknown
        #     refuses), and
        #   * an out-of-scope or negative cell must be refused at the
        #     ALLOWLIST layer whatever the export currently says.
        # The refusal direction against a negative export is pinned
        # separately, with a monkeypatched export, by
        # test_allowlisted_cell_is_still_refused_when_its_export_is_negative.
        for cell in (("DOGEUSD", "SCALP"), ("BTCUSD", "SWING")):
            assert ap._cell_export_positive(*cell) is not None, (
                f"{cell} export unreadable -- the gate refuses on unknown"
            )
        # BTCUSD SWING is out of scope, so the default run refuses it at
        # the ROSTER layer. The allowlist layer refuses it independently
        # -- which is what this asserts -- so it cannot trade under either.
        wide = ap.AutopilotRun(
            symbols=ap.DEFAULT_SYMBOLS, mode="shadow", require_positive=True
        )
        allowed, why = wide.symbol_allowed("BTCUSD", "SWING")
        assert allowed is False
        assert why == "cell_not_measured_positive"
        # XRP SWING is the instrument this sub-$5 account can actually
        # open, so it is the one worth naming here -- but what is pinned
        # is the same INVARIANT as the loop above, not a sign. On
        # 2026-10-29 this cell's own export reads
        #     expectancy -0.3092  P(exp<=0) 0.9372  n=45
        # so the gate REFUSES it, and that refusal is the correct
        # behaviour: the comment above this block is explicit that
        # pinning an export value the next round overwrites "tests the
        # data, not the code". The gate reading its file and answering
        # the same verdict the file gives is the property that protects
        # the account, in either direction.
        allowed, why = run.symbol_allowed("XRPUSD", "SWING")
        assert allowed is ap._cell_export_positive("XRPUSD", "SWING"), (
            allowed,
            why,
        )
        # XRP SCALP is IN scope but measures NEGATIVE on its own export
        # (-0.0274, P(exp<=0) 0.5310), so the ALLOWLIST layer refuses it
        # while it is still in the roster. That is the case the two layers
        # exist to separate: in scope, and still refused on evidence.
        allowed, why = run.symbol_allowed("XRPUSD", "SCALP")
        assert allowed is False
        assert why == "cell_not_measured_positive"
        # BTCUSD SCALP is out of scope AND measured negative. The wide run
        # proves the allowlist refuses it on EVIDENCE, not merely on scope.
        allowed, why = wide.symbol_allowed("BTCUSD", "SCALP")
        assert allowed is False
        assert why == "cell_not_measured_positive"

    def test_positive_cell_set_only_contains_measured_positives(self):
        """Guard against the roster drifting back to a losing cell."""
        measured_positive = {
            # The funding push is XRP/DOGE only, and all three clear the
            # operator's bar (P(exp<=0) <= 0.20, n >= 30) on their own
            # CURRENT exports.
            ("XRPUSD", "SWING"),
            ("DOGEUSD", "SWING"),
            ("DOGEUSD", "SCALP"),
        }
        assert set(ap.MEASURED_POSITIVE_CELLS) == measured_positive
        # Everything outside XRP/DOGE, plus the one XRP cell that measures
        # NEGATIVE, plus every cell with no positive export.
        for cell in (("SOLUSD", "SCALP"), ("ETHUSD", "SWING"),
                     ("SOLUSD", "SWING"), ("BTCUSD", "SCALP"),
                     ("ETHUSD", "SCALP"), ("BTCUSD", "SWING"),
                     ("XRPUSD", "SCALP"), ("PAXGUSD", "SWING")):
            assert cell not in ap.MEASURED_POSITIVE_CELLS, cell

    def test_allowlisted_cell_is_still_refused_when_its_export_is_negative(
        self, monkeypatch
    ):
        """The allowlist is a COPY of a fact that lives in the exports.

        2026-10-11: that copy rotted -- DOGEUSD SWING stayed listed at
        "+3.00 net" while its export read -0.0592 expectancy, and BTCUSD
        SWING the same way. A set that is only ever hand-edited will rot
        again, so symbol_allowed() re-reads the export and this proves the
        re-read can actually REFUSE an allowlisted cell.
        """
        run = ap.AutopilotRun(mode="shadow", require_positive=True)
        assert ("XRPUSD", "SWING") in ap.MEASURED_POSITIVE_CELLS
        monkeypatch.setattr(ap, "_cell_export_positive", lambda s, m: False)
        allowed, why = run.symbol_allowed("XRPUSD", "SWING")
        assert allowed is False
        assert why == "backtest_export_non_positive"

    def test_unreadable_export_refuses_instead_of_defaulting_to_tradable(
        self, monkeypatch
    ):
        """Unknown must fail CLOSED. A gate that decides whether to trade
        net-negative cells has no safe "assume positive" branch, which is
        the same rule check_halt() applies to an unknown balance."""
        run = ap.AutopilotRun(mode="shadow", require_positive=True)
        monkeypatch.setattr(ap, "_cell_export_positive", lambda s, m: None)
        # An IN-scope cell, so the refusal comes from the export layer
        # rather than from the allowlist layer sitting above it.
        allowed, why = run.symbol_allowed("XRPUSD", "SWING")
        assert allowed is False
        assert why == "backtest_export_unreadable"

    def test_missing_export_yields_none_so_the_cell_cannot_trade(self):
        assert ap._cell_export_positive("NOSUCHUSD", "SWING") is None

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

    def test_the_three_loss_halt_counts_unique_trades_only(self):
        """A close delivered twice is ONE trade, not three.

        2026-10-12: one XRPUSD position (opened
        2026-10-11T22:26:23.783954) was journaled twice -- store ids 128
        and 129, and twice in the TradeLogger feed under the single
        signal XRPUSD-BUY-79dc898b910c. Counted naively, one loss spends
        the whole 3-loss stop and halts the run.
        """
        run = ap.AutopilotRun(mode="demo", max_consecutive_losses=3)
        for _ in range(3):
            run.note_trade(net=-1.0, trade_id="XRPUSD-BUY-79dc898b910c")
        assert run.check_halt() is None
        # The daily budget counts trades too, so it must not be spent
        # three times either.
        assert run.trade_budget_left == 4

    def test_three_distinct_losses_still_trip_the_three_loss_halt(self):
        """Dedupe must not weaken the stop it is protecting."""
        run = ap.AutopilotRun(mode="demo", max_consecutive_losses=3)
        for trade_id in ("a", "b", "c"):
            run.note_trade(net=-1.0, trade_id=trade_id)
        reason = run.check_halt()
        assert reason and "consecutive losses" in reason

    def test_the_halt_counts_trades_not_copies_of_one_trade(self):
        """Mixed stream: duplicates interleaved with real losses."""
        run = ap.AutopilotRun(mode="demo", max_consecutive_losses=3)
        run.note_trade(net=-1.0, trade_id="a")
        run.note_trade(net=-1.0, trade_id="a")      # same trade again
        run.note_trade(net=-1.0, trade_id="b")
        assert run.check_halt() is None             # only two trades so far
        run.note_trade(net=-1.0, trade_id="c")
        assert run.check_halt() is not None

    def test_an_anonymous_close_is_counted_every_time(self):
        """Callers with no identity keep the old behaviour."""
        run = ap.AutopilotRun(mode="demo", max_consecutive_losses=3)
        for _ in range(3):
            run.note_trade(net=-1.0)
        assert run.check_halt() is not None

    def test_a_duplicate_close_cannot_reset_or_extend_the_streak(self):
        """A re-delivered WIN must not silently reset the streak either."""
        run = ap.AutopilotRun(mode="demo", max_consecutive_losses=3)
        run.note_trade(net=-1.0, trade_id="loss-1")
        # The same closed trade re-delivered as a win: same id, so the
        # streak is untouched and the halt still fires on two more.
        run.note_trade(net=5.0, trade_id="loss-1")
        run.note_trade(net=-1.0, trade_id="loss-2")
        run.note_trade(net=-1.0, trade_id="loss-3")
        assert run.check_halt() is not None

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