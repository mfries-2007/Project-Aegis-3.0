"""Multi-slot engine behaviour (D9, 2026-10-23, ETH swing procedure).

The backtest engine gained up to MAX_OPEN_POSITIONS concurrent
positions plus a candle-day daily loss cap (operator-approved, see
docs/ETH_SWING_PROCEDURE_2026_10_22.md row D9 setup). The single-slot
funnel counter (FUNNEL["approved_blocked_in_position"]) was the
measuring stick that proved the frequency shortfall, so the three
behaviours that changed are pinned here:

1. a second approved signal OPENS while the first is still live;
2. the third approved bar while both slots are full is blocked exactly
   once per bar (the counter still measures supply loss, now at
   MAX_OPEN_POSITIONS, not 1);
3. the daily loss cap stops new opens after a losing day and releases
   exactly on the next candle-day boundary.
"""

import pytest

from backtesting import backtest_engine as engine_module
from backtesting.backtest_engine import BacktestEngine
from decision.decision_engine import FUNNEL

# 2023-11-14 22:13:20 UTC. Day boundaries on a 60-second grid are at
# t//86400 changes: index 107 (1700006400) and index 1547
# (1700092800). The engine loop starts at index 100 but only calls
# analyze() once 60x5m and 60x15m buckets exist -- ~index 872 -- so
# every emit index below is in the 900-1600 range.
BASE_TIME = 1700000000


def _candles(n):
    return [
        {
            "time": BASE_TIME + i * 60,
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": 1.0,
        }
        for i in range(n)
    ]


class _EmittingAnalysis:
    """Valid BUY decision for PHYSICAL candle indices in `emit_at`.

    The physical index is recovered from the last candle of the
    visible window (analyze() always ends at the current candle),
    because analyze-call order does not start at candle 0 -- the
    engine requires ~872 candles of warm-up before the first call.
    """

    def __init__(self, emit_at, stop=90.0, tp=110.0, lots=1,
                 confidence=80):
        self.emit_at = set(emit_at)
        self.stop = stop
        self.tp = tp
        self.lots = lots
        self.confidence = confidence
        # The engine run loop resets live trade-manager state and
        # builds HTF summaries; the fake must satisfy both, matching
        # tests/test_backtest_progress._FakeAnalysis.
        self.decision = type(
            "Decision",
            (),
            {"trade_manager": type("TM", (), {"active_trade": None})()},
        )()

    def timeframe_summary(
        self, candles_arg, timeframe, symbol=None, indicator_data=None
    ):
        return {"trend": "FLAT"}

    def analyze(self, candles_arg, **kwargs):
        i = (candles_arg[-1]["time"] - BASE_TIME) // 60
        emit = i in self.emit_at
        return {
            "indicators": {"rsi14": 50.0},
            "decision": {
                "side": "BUY" if emit else "WAIT",
                "valid": emit,
                "entry": 100.0 if emit else None,
                "stop_loss": self.stop if emit else None,
                "take_profit": self.tp if emit else None,
                "lots": self.lots,
                "position_size": self.lots,
                "confidence": self.confidence,
                "market_state": {"state": "TRENDING"},
                "analysis": {"candles": candles_arg},
            },
        }


@pytest.fixture()
def _clean_funnel():
    for key in (
        "approved_blocked_in_position",
        "open_refused_zero_quantity",
        "open_refused_daily_cap",
        "open_refused_low_confidence",
    ):
        FUNNEL[key] = 0
    yield
    for key in (
        "approved_blocked_in_position",
        "open_refused_zero_quantity",
        "open_refused_daily_cap",
        "open_refused_low_confidence",
    ):
        FUNNEL[key] = 0


def test_second_slot_opens_and_third_bar_is_blocked_once(
    _clean_funnel, monkeypatch
):
    monkeypatch.setattr(engine_module, "MAX_OPEN_POSITIONS", 2)
    analysis = _EmittingAnalysis(emit_at=(905, 910, 915))
    engine = BacktestEngine(analysis)
    result = engine.run(
        _candles(1000),
        balance=50.0,
        symbol="ETHUSD",
        trade_mode="SWING",
    )
    # Candle 905 opens slot 1, candle 910 opens slot 2, candle 915
    # finds both slots full -- exactly one blocked bar.
    assert FUNNEL["approved_blocked_in_position"] == 1
    assert FUNNEL["open_refused_zero_quantity"] == 0
    assert FUNNEL["open_refused_daily_cap"] == 0
    # No candle ever touched stop or target: both slots are still live
    # at the end of the window.
    assert result["completed_trades"] == []
    assert result["open_position"] is not None


def test_single_slot_control_blocks_both_extra_bars(
    _clean_funnel, monkeypatch
):
    """Control for the test above: at one slot the SAME signal stream
    is blocked twice -- the delta of 1 IS slot 2 accepting exactly one
    extra signal."""
    monkeypatch.setattr(engine_module, "MAX_OPEN_POSITIONS", 1)
    analysis = _EmittingAnalysis(emit_at=(905, 910, 915))
    engine = BacktestEngine(analysis)
    engine.run(
        _candles(1000),
        balance=50.0,
        symbol="ETHUSD",
        trade_mode="SWING",
    )
    assert FUNNEL["approved_blocked_in_position"] == 2


def test_daily_loss_cap_blocks_same_day_and_releases_next_day(
    _clean_funnel, monkeypatch
):
    monkeypatch.setattr(engine_module, "MAX_OPEN_POSITIONS", 2)
    # Any loss trips this cap (0.01%): the point is the gate, not the
    # threshold's realism -- Phase B fixed 5% in production config.
    monkeypatch.setattr(engine_module, "DAILY_LOSS_CAP", 0.0001)

    candles = _candles(1700)
    # Candle 950 crashes through the 90.0 stop: the candle-905
    # position closes at a loss, spending today's budget (day
    # 1700006400, which the loop entered at index 107).
    candles[950] = dict(candles[950], low=80.0, high=101.0, close=82.0)

    # Candle 960 re-fires the same setup -- must be refused by the
    # cap. Candle 1560 is past the NEXT day boundary (index 1547,
    # t//86400 = 1700092800) -- must open.
    analysis = _EmittingAnalysis(emit_at=(905, 960, 1560))
    engine = BacktestEngine(analysis)
    result = engine.run(
        candles,
        balance=50.0,
        symbol="ETHUSD",
        trade_mode="SWING",
    )

    assert FUNNEL["open_refused_daily_cap"] == 1
    # One completed trade (the stop-out) and the next-day position is
    # live at the end of the window. The 915 emit does not exist in
    # this stream, so the cap refusal count is exactly the 960 bar.
    assert len(result["completed_trades"]) == 1
    assert result["completed_trades"][0]["exit_reason"] == "STOP LOSS"
    assert result["open_position"] is not None
    assert result["open_position"]["signal_id"].endswith(
        str(BASE_TIME + 1560 * 60)
    )


def test_per_slot_split_halves_quantity(
    _clean_funnel, monkeypatch
):
    """D10: each slot carries decision_lots / MAX_OPEN_POSITIONS, so
    enabling slot 2 does NOT raise per-signal risk. Control run at
    one slot pins the full quantity; the split run must halve it
    (lot floor 1 -- the fixture's lots=20 splits cleanly, matching
    D9's measured lots min=2 cell)."""
    crash = dict(
        {
            "time": BASE_TIME + 950 * 60,
            "open": 100.0,
            "high": 101.0,
            "low": 80.0,
            "close": 82.0,
            "volume": 1.0,
        }
    )

    def _run(max_positions):
        monkeypatch.setattr(engine_module, "MAX_OPEN_POSITIONS", max_positions)
        candles = _candles(1700)
        candles[950] = crash
        engine = BacktestEngine(_EmittingAnalysis(emit_at=(905,), lots=20))
        result = engine.run(
            candles,
            balance=50.0,
            symbol="ETHUSD",
            trade_mode="SWING",
        )
        trades = result["completed_trades"]
        assert len(trades) == 1  # the crash closed the only slot
        return trades[0]["quantity"]

    control_qty = _run(1)          # one slot: full decision quantity
    split_qty = _run(2)            # one slot of two: half quantity

    assert abs(split_qty - control_qty / 2.0) < 1e-9
    # ETHUSD lot floor is 0.01: 20 lots -> 10, exact here.
    assert abs(control_qty - 20 * 0.01) < 1e-9


def test_low_confidence_open_is_refused_and_counted(
    _clean_funnel, monkeypatch
):
    """D11: opens below MIN_ENTRY_CONFIDENCE are refused before any
    sizing happens, and the refusal is counted as blocked supply.
    The conf-80 signal that follows still opens -- the gate is a
    threshold, not a latch."""
    monkeypatch.setattr(engine_module, "MAX_OPEN_POSITIONS", 2)
    monkeypatch.setattr(engine_module, "MIN_ENTRY_CONFIDENCE", 80)

    analysis = _EmittingAnalysis(emit_at=(905, 910), confidence=70)
    # The fixture carries one confidence for all signals; the 910
    # signal is swapped to conf-80 by physical candle index (the
    # fixture keys emissions off it too).
    orig = analysis.analyze

    def wrapper(candles_arg, **kwargs):
        result = orig(candles_arg, **kwargs)
        idx = (candles_arg[-1]["time"] - BASE_TIME) // 60
        if idx == 910:
            result["decision"]["confidence"] = 80
        return result

    analysis.analyze = wrapper

    engine = BacktestEngine(analysis)
    result = engine.run(
        _candles(1000),
        balance=50.0,
        symbol="ETHUSD",
        trade_mode="SWING",
    )

    assert FUNNEL["open_refused_low_confidence"] == 1
    # Only the conf-80 signal opened, and it is still live at the
    # end of the window (no candle touched its stop/target).
    assert result["open_position"] is not None
    assert result["completed_trades"] == []
