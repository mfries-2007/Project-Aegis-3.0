"""Per-symbol strategy moulding (get_symbol_params + StrategyEngine).

2026-09-26 evidence pass: Donchian/MACD flagships on BTC bleed on ETH;
config gives ETH its own params and the engine applies them at
construction without forking strategy code.
"""
from config.strategy_config import get_symbol_params
from strategy.strategy_engine import StrategyEngine


def _engine_strategy(symbol, name):
    engine = StrategyEngine(symbol)
    return next(s for s in engine.strategies if s.name == name)


def test_eth_gets_moulded_params():
    macd = _engine_strategy("ETHUSD", "MACD Momentum")
    assert macd.STOP_ATR_MULT == 1.6
    assert macd.TP_R == 2.5

    donchian = _engine_strategy("ETHUSD", "Donchian Breakout")
    assert donchian.CHANNEL_PERIOD == 34
    assert donchian.STOP_ATR_MULT == 2.0
    assert donchian.TP_R == 2.5


def test_btc_keeps_defaults():
    donchian = _engine_strategy("BTCUSD", "Donchian Breakout")
    assert donchian.CHANNEL_PERIOD == 20
    assert donchian.STOP_ATR_MULT == 1.5

    macd = _engine_strategy("BTCUSD", "MACD Momentum")
    assert macd.STOP_ATR_MULT == 1.25


def test_unknown_symbol_gets_defaults():
    donchian = _engine_strategy("XRPUSD", "Donchian Breakout")
    assert donchian.CHANNEL_PERIOD == 20


def test_get_symbol_params_shape():
    # Returns dict for every symbol; only moulded symbols carry entries.
    assert get_symbol_params("ETHUSD")["Donchian Breakout"]["CHANNEL_PERIOD"] == 34
    assert get_symbol_params("BTCUSD") == {}
    assert get_symbol_params("SOLUSD") == {}


def test_shared_engine_rotation_does_not_leak():
    # The live pipeline builds ONE engine and the rotation scanner feeds
    # it alternating symbols: ETH tuning must restore to BTC defaults
    # and back, never leak across evaluations.
    engine = StrategyEngine()
    donchian = next(s for s in engine.strategies if s.name == "Donchian Breakout")

    engine.evaluate({"symbol": "ETHUSD", "regime": "TRENDING_BULL"})
    assert donchian.CHANNEL_PERIOD == 34

    engine.evaluate({"symbol": "BTCUSD", "regime": "TRENDING_BULL"})
    assert donchian.CHANNEL_PERIOD == 20

    engine.evaluate({"symbol": "ETHUSD", "regime": "TRENDING_BULL"})
    assert donchian.CHANNEL_PERIOD == 34


def test_unknown_param_key_is_ignored():
    engine = StrategyEngine("ETHUSD")
    macd = next(s for s in engine.strategies if s.name == "MACD Momentum")
    # A typo in config must not create a stray attribute.
    assert not hasattr(macd, "STOP_ATR_MULT_TYPO")
    assert hasattr(macd, "STOP_ATR_MULT")
