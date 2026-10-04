"""
The maker trial's gate: 30 filled rests per strategy, then a verdict.

The whole value of this module is that it says nothing until the
evidence exists, so the tests below spend most of their weight on the
SUPPRESSED path -- a cell with a perfect 100% fill rate and one fill
must still refuse to produce a verdict, because that is precisely the
case a 10-placed-rests threshold gets wrong.
"""

from __future__ import annotations

import json

import pytest

from decision.maker_evidence import (
    adverse_selection,
    realized_fee_drag,
    rest_seconds_stats,
    slippage_stats,
)
from decision.maker_trial import (
    ADVERSE_TOLERANCE_ATR,
    FILL_RATE_PROMOTE_PCT,
    MIN_FILLS_PER_STRATEGY,
    STATUS_ADVERSE,
    STATUS_LOW_FILL,
    STATUS_OVERFILLED,
    STATUS_PROMOTING,
    STATUS_SUPPRESSED,
    accrual,
    load_candles,
    strategy_key,
    trial_rows,
    verdict_for,
)


def _placed(strategy="FVG", side="BUY", symbol="BTCUSD", price=64000.0):
    return {
        "event": "REST_PLACED",
        "strategy": strategy,
        "side": side,
        "symbol": symbol,
        "limit_price": price,
        "post_only": True,
    }


def _filled(strategy="FVG", side="BUY", symbol="BTCUSD", price=64000.0,
            at="2026-10-01T00:00:00+00:00", fill=None):
    return {
        "event": "REST_FILLED",
        "strategy": strategy,
        "side": side,
        "symbol": symbol,
        "limit_price": price,
        "fill_price": fill if fill is not None else price,
        "intended_entry_price": price,
        "rest_seconds": 90.0,
        "at": at,
    }


def _terminal(kind="REST_CANCELLED_TIMEOUT", strategy="FVG", side="BUY",
              symbol="BTCUSD"):
    return {
        "event": kind,
        "strategy": strategy,
        "side": side,
        "symbol": symbol,
        "rest_seconds": 300.0,
    }


def _cell_events(strategy, placed, filled, crossed=0, timeout=0):
    """A cell with exactly `placed` rests, `filled` of which filled."""
    events = [_placed(strategy=strategy) for _ in range(placed)]
    for _ in range(filled):
        events.append(_filled(strategy=strategy))
    for _ in range(crossed):
        events.append(_terminal("REST_CANCELLED_CROSSED", strategy=strategy))
    for _ in range(timeout):
        events.append(_terminal("REST_CANCELLED_TIMEOUT", strategy=strategy))
    return events


class TestSuppressionIsTheDefault:
    def test_gate_constant_is_thirty_filled_rests(self):
        assert MIN_FILLS_PER_STRATEGY == 30

    def test_perfect_fill_rate_still_suppressed_below_the_gate(self):
        # 1 placed, 1 filled = 100%. The old 10-placed-rests rule would
        # still be collecting here, but so would a naive ">= 1 fill"
        # rule, and both would be reporting noise as a rate.
        rows = trial_rows(_cell_events("FVG", placed=1, filled=1))
        assert rows[0]["status"] == STATUS_SUPPRESSED
        assert rows[0]["fill_rate_pct"] == 100.0
        assert rows[0]["fills_remaining"] == 29

    def test_exactly_at_the_gate_is_not_suppressed(self):
        rows = trial_rows(_cell_events("FVG", placed=30, filled=30))
        assert rows[0]["gate_satisfied"] is True
        assert rows[0]["fills_remaining"] == 0
        assert rows[0]["status"] != STATUS_SUPPRESSED

    def test_one_short_of_the_gate_is_still_suppressed(self):
        rows = trial_rows(_cell_events("FVG", placed=30, filled=29))
        assert rows[0]["status"] == STATUS_SUPPRESSED
        assert rows[0]["fills_remaining"] == 1

    def test_reason_names_the_remaining_fills(self):
        status, reason = verdict_for(filled=7, rate=90.0, adverse_atr=0.0)
        assert status == STATUS_SUPPRESSED
        assert "7/30" in reason

    def test_adverse_cannot_rescue_an_underfilled_cell(self):
        # Even a flawless adverse reading must not unblock the gate.
        status, _ = verdict_for(filled=3, rate=100.0, adverse_atr=-99.0)
        assert status == STATUS_SUPPRESSED

    def test_custom_gate_is_honoured(self):
        rows = trial_rows(_cell_events("FVG", placed=2, filled=2), min_fills=2)
        assert rows[0]["status"] != STATUS_SUPPRESSED


class TestVerdictBranches:
    def test_promotes_on_a_good_rate_and_quiet_selection(self):
        status, reason = verdict_for(
            filled=30, rate=60.0, adverse_atr=0.10)
        assert status == STATUS_PROMOTING
        assert "60.0%" in reason

    def test_holds_a_high_rate_when_selection_is_too_costly(self):
        # The case a fill rate alone cannot see: fills arrive, but only
        # when price is already leaving.
        status, reason = verdict_for(
            filled=30, rate=80.0, adverse_atr=0.90)
        assert status == STATUS_ADVERSE
        assert "adverse" in reason.lower()

    def test_adverse_tolerance_is_inclusive_at_the_boundary(self):
        status, _ = verdict_for(
            filled=30, rate=60.0, adverse_atr=ADVERSE_TOLERANCE_ATR)
        assert status == STATUS_PROMOTING

    def test_low_fill_holds_even_with_clean_selection(self):
        status, reason = verdict_for(
            filled=30, rate=40.0, adverse_atr=0.0)
        assert status == STATUS_LOW_FILL
        assert "40.0%" in reason

    def test_rate_exactly_at_the_promote_bar_promotes(self):
        status, _ = verdict_for(
            filled=30, rate=FILL_RATE_PROMOTE_PCT, adverse_atr=0.0)
        assert status == STATUS_PROMOTING

    def test_one_point_below_the_promote_bar_holds(self):
        status, _ = verdict_for(
            filled=30, rate=FILL_RATE_PROMOTE_PCT - 1.0, adverse_atr=0.0)
        assert status == STATUS_LOW_FILL

    def test_implausible_rate_is_flagged_not_promoted(self):
        # 100% of rests filling means the rests are not resting.
        status, reason = verdict_for(
            filled=30, rate=99.0, adverse_atr=0.0)
        assert status == STATUS_OVERFILLED
        assert "resting" in reason

    def test_unmeasured_selection_never_passes_silently(self):
        status, reason = verdict_for(
            filled=30, rate=60.0, adverse_atr=None)
        assert status == STATUS_ADVERSE
        assert "UNMEASURED" in reason

    def test_no_rate_is_suppressed_not_failed(self):
        # Defensive path: a cell claiming 30 fills but carrying no rate
        # (placed == 0, or a malformed row). No rate is not a failing
        # rate, so it must not report FAIL either.
        status, reason = verdict_for(filled=30, rate=None, adverse_atr=0.0)
        assert status == STATUS_SUPPRESSED
        assert "no rests" in reason

    def test_the_gate_outranks_a_missing_rate(self):
        # filled=0 short-circuits on the gate before the missing-rate
        # branch is ever consulted, so the reason names the gate.
        status, reason = verdict_for(filled=0, rate=None, adverse_atr=None)
        assert status == STATUS_SUPPRESSED
        assert "0/30" in reason


class TestTrialRows:
    def test_per_strategy_cells_are_kept_separate(self):
        events = _cell_events("FVG", placed=30, filled=30) + \
            _cell_events("CHOCH", placed=40, filled=10)
        rows = {row["strategy"]: row for row in trial_rows(events)}
        assert rows["FVG"]["filled"] == 30
        assert rows["CHOCH"]["filled"] == 10
        assert rows["CHOCH"]["fill_rate_pct"] == 25.0

    def test_sides_are_pooled_into_one_cell(self):
        events = (
            _cell_events("FVG", placed=15, filled=15)
            + [_filled(side="SELL") for _ in range(15)]
        )
        rows = trial_rows(events)
        assert len(rows) == 1
        assert rows[0]["filled"] == 30

    def test_crossed_and_timeout_are_counted_separately(self):
        events = _cell_events("FVG", placed=40, filled=30,
                              crossed=5, timeout=5)
        row = trial_rows(events)[0]
        assert (row["placed"], row["filled"], row["crossed"],
                row["timeout"]) == (40, 30, 5, 5)

    def test_slippage_and_rest_seconds_ride_along(self):
        row = trial_rows(_cell_events("FVG", placed=30, filled=30))[0]
        assert row["mean_slippage"] == 0.0
        assert row["mean_rest_seconds"] > 0

    def test_slippage_measures_the_fill_against_the_intent(self):
        events = [_filled(fill=63990.0) for _ in range(30)]
        row = trial_rows(events)[0]
        assert row["mean_slippage"] == pytest.approx(-10.0)

    def test_unknown_strategy_is_named_not_dropped(self):
        rows = trial_rows([{"event": "REST_PLACED"}, _filled()])
        assert "unknown" in {row["strategy"] for row in rows}

    def test_empty_events_produce_no_rows(self):
        assert trial_rows([]) == []

    def test_strategy_key_tolerates_missing_fields(self):
        assert strategy_key({}) == "unknown"
        assert strategy_key({"strategy": "FVG"}) == "FVG"


class TestAccrual:
    def test_accrual_counts_ready_strategies(self):
        events = _cell_events("FVG", placed=30, filled=30) + \
            _cell_events("CHOCH", placed=40, filled=10)
        ready, total = accrual(events)
        assert (ready, total) == (1, 2)

    def test_accrual_is_zero_ready_on_the_real_archive_shape(self):
        ready, total = accrual(_cell_events("FVG", placed=1, filled=0))
        assert (ready, total) == (0, 1)

    def test_accrual_on_no_events(self):
        assert accrual([]) == (0, 0)


def _candles(start_epoch, count, high=101.0, low=99.0, close=100.0):
    return [{
        "time": start_epoch + i * 60,
        "open": close, "high": high, "low": low, "close": close,
        "volume": 1.0,
    } for i in range(count)]


class TestAdverseSelection:
    # Epoch seconds for 2026-10-01T00:00:00+00:00, which is the `at`
    # stamped on the synthetic fills below. _candles_after is strict
    # (candle time > fill time), so the first bar of the window is the
    # one after this instant.
    FILL_EPOCH = 1_790_812_800

    def test_no_candles_reports_empty_rather_than_zero(self):
        # Reporting 0.0 here would let an unmeasured strategy pass.
        assert adverse_selection([_filled()], candles=None) == {}

    def test_buy_fill_and_downward_move_is_adverse(self):
        candles = {"BTCUSD": _candles(self.FILL_EPOCH, 10)}
        row = _filled(price=100.0)
        result = adverse_selection([row], candles=candles)
        cell = result["FVG"]
        assert cell["fills"] == 1
        # low 99 vs fill 100 over a window ATR of 2 -> 0.5 ATR adverse.
        assert cell["mean_adverse_atr"] == pytest.approx(0.5, abs=1e-3)

    def test_sell_fill_and_upward_move_is_adverse(self):
        candles = {"BTCUSD": _candles(self.FILL_EPOCH, 10)}
        row = _filled(side="SELL", price=100.0)
        cell = adverse_selection([row], candles=candles)["FVG"]
        # high 101 vs fill 100 over a window ATR of 2 -> 0.5 ATR adverse.
        assert cell["mean_adverse_atr"] == pytest.approx(0.5, abs=1e-3)

    def test_adverse_move_with_the_position_is_negative(self):
        candles = {"BTCUSD": [
            {**c, "low": 101.0} for c in _candles(self.FILL_EPOCH, 10)
        ]}
        row = _filled(side="BUY", price=100.0)
        cell = adverse_selection([row], candles=candles)["FVG"]
        assert cell["mean_adverse_atr"] < 0

    def test_fill_after_the_archive_ends_is_skipped_not_zeroed(self):
        candles = {"BTCUSD": _candles(1_000_000_000, 10)}
        assert adverse_selection([_filled()], candles=candles) == {}

    def test_unknown_symbol_is_skipped(self):
        row = _filled(symbol="XYZUSD")
        assert adverse_selection([row], candles={"BTCUSD": []}) == {}

    def test_worst_is_reported_alongside_the_mean(self):
        candles = {"BTCUSD": _candles(self.FILL_EPOCH, 10)}
        cell = adverse_selection(
            [_filled(price=100.0), _filled(price=99.5)], candles=candles
        )["FVG"]
        assert cell["fills"] == 2
        assert cell["worst_adverse_atr"] >= cell["mean_adverse_atr"]


class TestRealizedFeeDrag:
    def test_drag_is_positive_when_fills_beat_taker(self):
        drag = realized_fee_drag([_filled()], symbol="BTCUSD")["FVG"]
        # (0.00059 - 0.000236) * 64000
        assert drag["mean_drag"] > 0
        assert drag["total_drag"] == pytest.approx(drag["mean_drag"])

    def test_drag_is_per_fill_not_per_placed_rest(self):
        # 10 placed, 5 filled. Averaging over placed would understate
        # the saving by half; the denominator here is fills.
        events = _cell_events("FVG", placed=10, filled=5)
        drag = realized_fee_drag(events, symbol="BTCUSD")["FVG"]
        one = realized_fee_drag([_filled()], symbol="BTCUSD")["FVG"]
        assert drag["fills"] == 5
        assert drag["mean_drag"] == pytest.approx(one["mean_drag"])

    def test_timeouts_contribute_nothing(self):
        events = _cell_events("FVG", placed=10, filled=0, timeout=10)
        assert realized_fee_drag(events, symbol="BTCUSD") == {}

    def test_symbol_scales_the_drag(self):
        btc = realized_fee_drag([_filled(price=100.0)], symbol="BTCUSD")["FVG"]
        eth = realized_fee_drag([_filled(price=100.0)], symbol="ETHUSD")["FVG"]
        assert btc["mean_drag"] > 0 and eth["mean_drag"] > 0


class TestLoadCandles:
    def test_missing_archive_is_skipped_not_raised(self, tmp_path):
        assert load_candles(["NOPE"], root=tmp_path) == {}

    def test_bare_list_archive_is_accepted(self, tmp_path):
        directory = tmp_path / "candles" / "BTCUSD"
        directory.mkdir(parents=True)
        (directory / "1m.json").write_text(
            json.dumps([{"time": 1, "high": 2, "low": 1, "close": 1.5}]),
            encoding="utf-8",
        )
        candles = load_candles(["BTCUSD"], root=tmp_path)
        assert "BTCUSD" in candles
        assert len(candles["BTCUSD"]) == 1

    def test_wrapped_archive_is_accepted(self, tmp_path):
        directory = tmp_path / "candles" / "BTCUSD"
        directory.mkdir(parents=True)
        (directory / "1m.json").write_text(
            json.dumps({"candles": [{"time": 1, "high": 2, "low": 1}]}),
            encoding="utf-8",
        )
        assert "BTCUSD" in load_candles(["BTCUSD"], root=tmp_path)


class TestRealArchiveStaysSilent:
    def test_live_event_file_produces_no_verdict(self):
        # The shipped archive holds rests that never filled. It must
        # not promote anything, whatever its size.
        from decision.maker_evidence import MAKER_EVENTS_PATH, load_events

        events = load_events()
        rows = trial_rows(events)
        for row in rows:
            assert row["status"] == STATUS_SUPPRESSED