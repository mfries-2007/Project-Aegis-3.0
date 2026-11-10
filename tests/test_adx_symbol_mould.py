"""ADX Pullback must honour the per-symbol mould its own files declare.

Before 2026-10-22 `evaluate()` read the MODULE constants, so
`strategy/eth/adx_pullback.py`'s 1.6x ATR / 2.5R overrides were inert
and ETH traded the shared 1.25x / 2.0R geometry. The export proved it:
every ADX winner was exactly +2.000000R, never 2.5.

These tests fail if that regresses — they assert on the RESULT (the
emitted stop/target distances), not on the class attributes, because
attributes alone were never the broken half.
"""

import pytest

from strategy.btc.adx_pullback import BTCADXPullback
from strategy.eth.adx_pullback import ETHADXPullback

STEP = 1.0


def _uptrend(n=80, step=STEP, start=100.0):
    """Monotonic rise: ADX saturates, DI+ > DI-, close above the EMA."""
    candles = []
    price = start
    for i in range(n):
        close = price + step
        candles.append(
            {
                "time": 1_700_000_000 + 60 * i,
                "open": price,
                "high": close + step * 0.2,
                "low": price - step * 0.2,
                "close": close,
                "volume": 1000.0,
            }
        )
        price = close
    return candles


def _analysis(symbol):
    candles = _uptrend()
    last = candles[-1]["close"]
    return {
        "price": last,
        "close": last,
        "candles": candles,
        "regime": "TRENDING_BULL",
        "trend": "BULLISH",
        "momentum": "BULLISH",
        "symbol": symbol,
    }, last


def _geometry(strategy, symbol):
    analysis, last = _analysis(symbol)
    result = strategy.evaluate(analysis)
    assert result.get("valid") is True, (
        f"{strategy.name} refused a clean uptrend: {result.get('reason')}"
    )
    stop = abs(last - result["structural_sl"])
    target = abs(result["structural_tp"] - last)
    return stop, target


def test_eth_target_matches_declared_mould():
    """ETH declares TP_R 2.5; inert moulding emitted 2.0."""
    stop, target = _geometry(ETHADXPullback(), "ETHUSD")
    assert target / stop == pytest.approx(2.5)


def test_btc_target_stays_at_two_r():
    """BTC declares 1.25x / 2.0 — the defaults must not have moved."""
    stop, target = _geometry(BTCADXPullback(), "BTCUSD")
    assert target / stop == pytest.approx(2.0)


def test_eth_stop_is_wider_than_btc_on_the_same_tape():
    """1.6x ATR vs 1.25x ATR — the widest, clearest difference."""
    eth_stop, _ = _geometry(ETHADXPullback(), "ETHUSD")
    btc_stop, _ = _geometry(BTCADXPullback(), "BTCUSD")
    assert eth_stop > btc_stop
    assert eth_stop / btc_stop == pytest.approx(1.6 / 1.25, rel=1e-9)


def test_moulding_through_config_reaches_the_strategy():
    """The config path (StrategyEngine.apply_params) must reach it too."""
    from strategy.strategy_engine import StrategyEngine

    engine = StrategyEngine("ETHUSD")
    adx = [s for s in engine.strategies if s.name == "ETH ADX Pullback"]
    assert adx, "ETH roster no longer contains ADX Pullback"
    assert adx[0].STOP_ATR_MULT == pytest.approx(1.6)
    assert adx[0].TP_R == pytest.approx(2.5)
