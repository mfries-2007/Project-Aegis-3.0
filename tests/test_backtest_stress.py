"""§4.2 stress knobs on the backtest engine (lines 8-9).

The invariant that matters most here is IDENTITY: every knob defaults
off, and an unstressed run must be byte-identical to the pre-knob
engine. A knob that silently changes normal runs would corrupt every
saved export comparison in the tree.

The runs below drive BacktestEngine.run() directly with a stub
analysis service, on a synthetic 1m path where one BUY signal enters
at 100 and takes target at 106. No indicators, no archive, no network.
"""

from types import SimpleNamespace

import pytest

from backtesting.backtest_engine import BacktestEngine

BTC = "BTCUSD"
T0 = 1_700_000_000
CANDLE_STEP = 60


class StubAnalysis:
    """Returns a canned decision on the candles its signals name."""

    def __init__(self, signals):
        self.signals = {int(t): d for t, d in (signals or {}).items()}
        self.calls = 0
        # The engine resets trade-manager state on run(); the stub
        # only needs somewhere to put it.
        self.decision = SimpleNamespace(
            trade_manager=SimpleNamespace(active_trade=None)
        )

    def analyze(self, visible, **kwargs):
        self.calls += 1
        candle = visible[-1]
        decision = dict(self.signals.get(int(candle["time"]), {}))
        if "valid" not in decision:
            decision["valid"] = False
        return {"decision": decision}

    def timeframe_summary(self, candles, timeframe, symbol,
                          indicator_data=None):
        # The engine builds 5m/15m HTF summaries per candle; the stub
        # returns an empty summary — decisions never read it.
        return {"timeframe": timeframe, "bars": len(candles or [])}


def buy_signal(entry=100.0, stop=98.0, target=106.0):
    return {
        "valid": True,
        "side": "BUY",
        "entry": entry,
        "stop_loss": stop,
        "take_profit": target,
        "strategy": "stub",
        "lots": 1,
    }


# The engine analyzes only once it has 60 aggregated 5m AND 15m bars
# (60 x 15m = 900 1m candles), plus its own 100-candle warmup, so the
# synthetic window must clear ~1000 candles with the signal after both.
SIGNAL_INDEX = 950
TOTAL_CANDLES = 1000


def make_candles(signal_index=SIGNAL_INDEX, n=TOTAL_CANDLES):
    """Flat 100 until the signal, then +1/candle so TP 106 is hit.

    Candle shape: rising candles open at the previous close, close one
    point higher, with small wicks that never touch the stop at 98.
    Target 106 is crossed by the HIGH of the candle that closes 106.
    """
    candles = []
    price = 100.0
    for i in range(n):
        t = T0 + i * CANDLE_STEP
        if i <= signal_index or i > signal_index + 6:
            o = h = l = c = 100.0 if i <= signal_index else price
        else:
            o = price
            c = price + 1.0
            h = c + 0.3
            l = o - 0.3
            price = c
        candles.append({
            "time": t, "open": o, "high": h, "low": l,
            "close": c, "volume": 100.0,
        })
    return candles


def run(stress, signals=None, candles=None, balance=100.0):
    candles = candles if candles is not None else make_candles()
    signals = signals if signals is not None else {
        candles[SIGNAL_INDEX]["time"]: buy_signal(),
    }
    engine = BacktestEngine(StubAnalysis(signals), stress=stress)
    result = engine.run(
        candles=candles,
        balance=balance,
        symbol=BTC,
        trade_mode="SWING",
    )
    return engine, result


def test_normalize_stress_identity_and_validation():
    assert BacktestEngine._normalize_stress(None) == (1.0, 0, 0)
    assert BacktestEngine._normalize_stress({}) == (1.0, 0, 0)
    assert BacktestEngine._normalize_stress(
        {"fee_multiplier": 1.5, "slippage_ticks": 1, "signal_delay": 2}
    ) == (1.5, 1, 2)
    with pytest.raises(ValueError):
        BacktestEngine._normalize_stress({"fees_x": 1.5})   # typo must not default
    with pytest.raises(ValueError):
        BacktestEngine._normalize_stress({"slippage_ticks": -1})
    with pytest.raises(ValueError):
        BacktestEngine._normalize_stress({"signal_delay": -1})
    with pytest.raises(ValueError):
        BacktestEngine._normalize_stress("1.5x")


def test_identity_run_trades_and_reports_no_stress():
    _, result = run(stress=None)
    trades = result["completed_trades"]
    assert len(trades) == 1
    trade = trades[0]
    assert trade["entry"] == 100.0
    assert trade["exit"] == 106.0
    assert trade["pnl"] > 0
    assert result["stress"] == {
        "fee_multiplier": 1.0,
        "slippage_ticks": 0,
        "signal_delay": 0,
        "active": False,
    }


def test_zeroed_stress_block_is_byte_identical_to_none():
    _, bare = run(stress=None)
    _, zeroed = run(stress={
        "fee_multiplier": 1.0, "slippage_ticks": 0, "signal_delay": 0,
    })
    assert bare["completed_trades"] == zeroed["completed_trades"]
    assert bare["stress"]["active"] is False


def test_fee_multiplier_doubles_total_fees_exactly():
    _, base = run(stress=None)
    _, stressed = run(stress={"fee_multiplier": 2.0})
    b, s = base["completed_trades"][0], stressed["completed_trades"][0]
    # Same fill prices — the fee knob is pricing only.
    assert (s["entry"], s["exit"]) == (b["entry"], b["exit"])
    assert s["total_fees"] == pytest.approx(2.0 * b["total_fees"])
    # Net PnL drops by exactly the extra (one x) fees.
    assert s["pnl"] == pytest.approx(b["pnl"] - b["total_fees"])
    assert stressed["stress"]["active"] is True


def test_slippage_moves_both_fills_one_tick_against_us():
    _, base = run(stress=None)
    _, stressed = run(stress={"slippage_ticks": 1})
    b, s = base["completed_trades"][0], stressed["completed_trades"][0]
    tick = 0.5  # BTCUSD tick size
    assert b["entry"] == 100.0 and b["exit"] == 106.0
    assert s["entry"] == pytest.approx(100.0 + tick)
    assert s["exit"] == pytest.approx(106.0 - tick)
    # Gross PnL shrinks by 2 ticks × quantity.
    assert s["gross_pnl"] == pytest.approx(
        b["gross_pnl"] - 2 * tick * s["quantity"]
    )
    # Risk per unit grew: entry is higher, stop unchanged.
    assert (
        s["entry"] - s["stop_loss"]
    ) > (b["entry"] - b["stop_loss"])


def test_signal_delay_fills_at_the_late_candles_close():
    candles = make_candles()
    signal_time = candles[SIGNAL_INDEX]["time"]
    _, base = run(stress=None, candles=candles)
    _, delayed = run(stress={"signal_delay": 1}, candles=candles)
    b = base["completed_trades"][0]
    d = delayed["completed_trades"][0]
    # Un-delayed: opens on the signal candle at the signal price.
    assert b["entry"] == 100.0
    # Delayed: opens on the NEXT candle at that candle's close.
    assert d["entry"] == pytest.approx(101.0)
    assert d["opened_at"] == signal_time + CANDLE_STEP
    # Same absolute target, so it still exits at 106 — later.
    assert d["exit"] == 106.0
    assert d["opened_at"] > b["opened_at"]


def test_signal_delay_neutral_gate_opens_nothing_when_signal_is_last_candle():
    candles = make_candles()
    # Put the ONLY signal on the final candle: with delay=1 the run
    # ends before it is ever applied, so nothing may open.
    late_signals = {candles[-1]["time"]: buy_signal()}
    _, result = run(stress={"signal_delay": 1}, signals=late_signals)
    assert result["completed_trades"] == []
    assert result["open_position"] is None


def test_queue_resets_between_runs_on_one_engine():
    candles = make_candles()
    signals = {candles[SIGNAL_INDEX]["time"]: buy_signal()}
    engine = BacktestEngine(StubAnalysis(signals), stress={"signal_delay": 1})
    first = engine.run(
        candles=candles, balance=100.0, symbol=BTC, trade_mode="SWING",
    )
    second = engine.run(
        candles=candles, balance=100.0, symbol=BTC, trade_mode="SWING",
    )
    # Same window, same signals: the second run must trade the same
    # way, not inherit a one-candle-offset queue from the first.
    assert [t["opened_at"] for t in first["completed_trades"]] == [
        t["opened_at"] for t in second["completed_trades"]
    ]
    assert [t["entry"] for t in first["completed_trades"]] == [
        t["entry"] for t in second["completed_trades"]
    ]


def test_runner_passes_stress_through():
    from backtesting.backtest_runner import BacktestRunner

    runner = BacktestRunner(StubAnalysis({}), stress={"fee_multiplier": 1.5})
    assert runner.engine.stress_describe() == {
        "fee_multiplier": 1.5,
        "slippage_ticks": 0,
        "signal_delay": 0,
        "active": True,
    }
    plain = BacktestRunner(StubAnalysis({}))
    assert plain.engine.stress_describe()["active"] is False
