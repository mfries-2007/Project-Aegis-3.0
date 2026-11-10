"""D6 stop-leg repricing (DOGE swing procedure, 2026-10-25).

AEGIS_SL_EXIT_LEG=maker prices STOP LOSS exits as the resting limit a
stop-limit places AT the stop price. The engine already fills stops by
touch; this knob only REPRICES that fill (maker vs taker), never the
fill decision. Default "taker" = legacy stamped-exit_fill behaviour,
identical to TP_EXIT_LEG's contract. The touch/gap p-band and the
paper-trade measurement obligation live in
docs/DOGE_SWING_PROCEDURE_2026_10_24.md (D6 row).
"""

import pytest

from backtesting import backtest_engine as engine_module
from backtesting.backtest_engine import BacktestEngine
from config.instruments import fee_rate

TAKER_RATE = fee_rate("ETHUSD", "taker")
MAKER_RATE = fee_rate("ETHUSD", "maker")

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


class _Analysis:
    """Valid BUY at physical candle 905; exit candle varies."""

    def __init__(self):
        self.decision = type(
            "D",
            (),
            {"trade_manager": type("TM", (), {"active_trade": None})()},
        )()

    def timeframe_summary(self, candles_arg, timeframe, symbol=None,
                          indicator_data=None):
        return {"trend": "FLAT"}

    def analyze(self, candles_arg, **kwargs):
        idx = (candles_arg[-1]["time"] - BASE_TIME) // 60
        emit = idx == 905
        return {
            "indicators": {"rsi14": 50.0},
            "decision": {
                "side": "BUY" if emit else "WAIT",
                "valid": emit,
                "entry": 100.0 if emit else None,
                "stop_loss": 90.0 if emit else None,
                "take_profit": 110.0 if emit else None,
                "lots": 20,
                "position_size": 20,
                "confidence": 80,
                "market_state": {"state": "TRENDING"},
                "analysis": {"candles": candles_arg},
            },
        }


def _run(monkeypatch, exit_candle):
    monkeypatch.setattr(engine_module, "MAX_OPEN_POSITIONS", 2)
    candles = _candles(1700)
    if exit_candle == "tp":
        candles[950] = dict(candles[950], high=115.0, close=112.0)
    else:
        candles[950] = dict(candles[950], low=80.0, close=82.0)
    engine = BacktestEngine(_Analysis())
    result = engine.run(
        candles, balance=50.0, symbol="ETHUSD", trade_mode="SWING"
    )
    trades = result["completed_trades"]
    assert len(trades) == 1
    return trades[0]


def test_sl_exit_priced_maker_when_enabled(monkeypatch):
    monkeypatch.setattr(engine_module, "SL_EXIT_LEG", "maker")
    trade = _run(monkeypatch, "sl")
    assert trade["exit_reason"] == "STOP LOSS"
    paid = trade["exit_fee"] / (trade["quantity"] * trade["exit"])
    assert paid == pytest.approx(MAKER_RATE)
    assert paid < TAKER_RATE


def test_default_legacy_prices_sl_as_taker(monkeypatch):
    monkeypatch.setattr(engine_module, "SL_EXIT_LEG", "taker")
    trade = _run(monkeypatch, "sl")
    assert trade["exit_reason"] == "STOP LOSS"
    paid = trade["exit_fee"] / (trade["quantity"] * trade["exit"])
    assert paid == pytest.approx(TAKER_RATE)


def test_tp_branch_unaffected_by_sl_setting(monkeypatch):
    # TP leg rules TAKE PROFIT exits even when the SL leg is taker,
    # and the SL leg rules STOP LOSS exits even when the TP leg is
    # maker: the two branches are independent.
    monkeypatch.setattr(engine_module, "TP_EXIT_LEG", "maker")
    monkeypatch.setattr(engine_module, "SL_EXIT_LEG", "taker")
    trade = _run(monkeypatch, "tp")
    assert trade["exit_reason"] == "TAKE PROFIT"
    paid = trade["exit_fee"] / (trade["quantity"] * trade["exit"])
    assert paid == pytest.approx(MAKER_RATE)
