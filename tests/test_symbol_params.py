"""Per-symbol strategy rosters + moulding (strategy/btc, strategy/eth).

2026-09-26 evidence pass: Donchian/MACD flagships on BTC bleed on ETH;
config gives ETH its own params and the engine applies them at
construction without forking strategy code.
2026-09-27 verdict: the mould failed its pre-registered rule, so MACD
and Donchian are DISABLED on ETH (strategy/eth/roster.py) and the ETH
mould params were removed with them. These tests pin the new split.
"""
from config.strategy_config import (
    enabled_roster,
    get_symbol_params,
    is_strategy_enabled,
)
from strategy.strategy_engine import StrategyEngine


def _engine_strategy(symbol, name):
    engine = StrategyEngine(symbol)
    return next(s for s in engine.strategies if s.name == name)


def test_btc_roster_keeps_flagships():
    roster = enabled_roster("BTCUSD")
    assert "MACD Momentum" in roster
    assert "Donchian Breakout" in roster


def test_eth_roster_excludes_btc_flagships():
    roster = enabled_roster("ETHUSD")
    assert "MACD Momentum" not in roster
    assert "Donchian Breakout" not in roster
    # ETH's own edge keeps collecting evidence.
    assert "ADX Pullback" in roster
    assert "Squeeze Breakout" in roster


def test_eth_gate_blocks_disabled_strategies():
    assert is_strategy_enabled("ETHUSD", "Donchian Breakout") is False
    assert is_strategy_enabled("ETHUSD", "ADX Pullback") is True
    assert is_strategy_enabled("BTCUSD", "Donchian Breakout") is True


def test_engine_skips_non_roster_strategies():
    analysis = {"symbol": "ETHUSD", "regime": "TRENDING_BULL"}
    selected = StrategyEngine("ETHUSD").evaluate(analysis)
    names = {r["strategy"] for r in selected["strategies"]}
    assert "Donchian Breakout" not in names
    assert "MACD Momentum" not in names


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
    # The ETH mould was removed with the 09-27 disable; no symbol
    # carries mould entries until a new evidence pass adds them.
    assert get_symbol_params("ETHUSD") == {}
    assert get_symbol_params("BTCUSD") == {}
    assert get_symbol_params("SOLUSD") == {}


def test_shared_engine_rotation_does_not_leak():
    # The live pipeline builds ONE engine and the rotation scanner feeds
    # it alternating symbols: evaluate() must honour the CALLER's symbol
    # for the roster gate, never leak across calls.
    engine = StrategyEngine()
    selected_btc = engine.evaluate(
        {"symbol": "BTCUSD", "regime": "TRENDING_BULL"}
    )
    names_btc = {r["strategy"] for r in selected_btc["strategies"]}
    assert "Donchian Breakout" in names_btc

    selected_eth = engine.evaluate(
        {"symbol": "ETHUSD", "regime": "TRENDING_BULL"}
    )
    names_eth = {r["strategy"] for r in selected_eth["strategies"]}
    assert "Donchian Breakout" not in names_eth
