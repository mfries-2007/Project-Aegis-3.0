"""Per-symbol strategy rosters + literal per-symbol strategy files.

2026-09-26 evidence pass: Donchian/MACD flagships on BTC bleed on ETH;
config gives ETH its own params and the engine applies them at
construction without forking strategy code.
2026-09-27 verdict: the mould failed its pre-registered rule, so MACD
and Donchian are DISABLED on ETH (strategy/eth/roster.py) and the ETH
mould params were removed with them. Same day, the operator's
literal-files spec moved each symbol's tuning into real files:
strategy/btc/*.py and strategy/eth/*.py subclasses carry the symbol's
constants + name, and StrategyEngine lists THEM for BTC/ETH. These
tests pin that wiring.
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


def test_btc_engine_trades_literal_btc_files():
    # The literal per-symbol classes (strategy/btc/*.py), not the shared
    # ones, carry BTC's tuning — visible names so the efficiency table
    # and journal are symbol-honest.
    engine = StrategyEngine("BTCUSD")
    names = {s.name for s in engine.strategies}
    assert "BTC MACD Momentum" in names
    assert "BTC Donchian Breakout" in names
    assert "BTC Squeeze Breakout" in names
    assert "BTC ADX Pullback" in names


def test_eth_engine_trades_literal_eth_files():
    engine = StrategyEngine("ETHUSD")
    names = {s.name for s in engine.strategies}
    assert "ETH Squeeze Breakout" in names
    assert "ETH ADX Pullback" in names
    assert "ETH Order Block" in names
    # The disabled flagships are absent as classes too.
    assert "MACD Momentum" not in names
    assert "Donchian Breakout" not in names


def test_btc_tuning_comes_from_btc_files():
    # BTC MACD widened stop (1.4 vs shared 1.25) per its file's evidence
    # note; Donchian keeps the validated turtle geometry.
    macd = _engine_strategy("BTCUSD", "BTC MACD Momentum")
    assert macd.STOP_ATR_MULT == 1.4
    donchian = _engine_strategy("BTCUSD", "BTC Donchian Breakout")
    assert donchian.CHANNEL_PERIOD == 20
    assert donchian.STOP_ATR_MULT == 1.5


def test_eth_tuning_comes_from_eth_files():
    # ETH ADX Pullback widens the trend bar + stop (round-4 anatomy);
    # Squeeze now LOOSENS the coil threshold (5.5 vs shared 4.0, measured
    # 2026-11-12: the tighter 3.6 premise was never applied and, when it was,
    # cost trades -- 5.5 at RR 1.5 returns +36.850 against +19.418).
    from strategy.squeeze_breakout import SqueezeBreakoutStrategy
    adx = _engine_strategy("ETHUSD", "ETH ADX Pullback")
    assert adx.ADX_TREND_BAR == 28.0
    assert adx.STOP_ATR_MULT == 1.6
    squeeze = _engine_strategy("ETHUSD", "ETH Squeeze Breakout")
    assert squeeze.COIL_ATR_MULT == 5.5
    # The contract this test exists for: the value comes from the ETH literal
    # file, so it must differ from the shared class default.
    assert squeeze.COIL_ATR_MULT != SqueezeBreakoutStrategy.COIL_ATR_MULT


def test_per_symbol_classes_pass_the_roster_gate():
    # THE critical wiring: config gates are keyed by SHARED names
    # ("Donchian Breakout"), per-symbol classes carry "BTC Donchian
    # Breakout" — the gate lookup must translate, or every per-symbol
    # strategy is silently skipped (evaluate returns zero results).
    btc = StrategyEngine("BTCUSD")
    sel = btc.evaluate(
        {"symbol": "BTCUSD", "regime": "TRENDING_BULL",
         "close": 84000, "candles": []}
    )
    names = {r["strategy"] for r in sel["strategies"]}
    assert "BTC Donchian Breakout" in names
    assert "BTC MACD Momentum" in names

    eth = StrategyEngine("ETHUSD")
    sel_eth = eth.evaluate(
        {"symbol": "ETHUSD", "regime": "RANGING",
         "close": 2400, "candles": []}
    )
    names_eth = {r["strategy"] for r in sel_eth["strategies"]}
    assert "ETH ADX Pullback" in names_eth
    assert "ETH Squeeze Breakout" in names_eth
    # The disabled flagships must STILL be absent post-translation.
    assert "MACD Momentum" not in names_eth
    assert "Donchian Breakout" not in names_eth


def test_confidence_floor_translates_to_shared_name():
    # ETH Donchian floor is 80 in config — but Donchian is disabled on
    # ETH, so use the enabled pair: ETH Squeeze is keyed by the shared name
    # and must apply to the ETH class instance. Verified via
    # get_min_confidence through the gate translation path.
    #
    # The value moved 75 -> 60 on 2026-11-12 with the ETH rebuild (the book
    # emits 64-84, so a 75 floor discarded most of its measured trades). The
    # assertion is what matters and it is unchanged in strength: 60 is still
    # distinct from the hardcoded 70 fallback, so it can only pass if the
    # per-symbol, shared-name lookup actually resolved.
    from config.strategy_config import get_min_confidence
    from strategy.registry import base_strategy_name
    assert base_strategy_name("ETH Squeeze Breakout") == "Squeeze Breakout"
    assert get_min_confidence("ETHUSD", "Squeeze Breakout") == 60


def test_per_symbol_files_do_not_leak_across_symbols():
    btc = StrategyEngine("BTCUSD")
    eth = StrategyEngine("ETHUSD")
    btc_names = {s.name for s in btc.strategies}
    eth_names = {s.name for s in eth.strategies}

    # What must never leak is a PER-SYMBOL class: "BTC Donchian Breakout"
    # carries BTC's tuning, so it cannot appear on the ETH engine.
    btc_own = {n for n in btc_names if n.startswith("BTC ")}
    eth_own = {n for n in eth_names if n.startswith("ETH ")}
    assert btc_own and eth_own, "both rosters must carry per-symbol classes"
    assert btc_own.isdisjoint(eth_names)
    assert eth_own.isdisjoint(btc_names)

    # Symbol-AGNOSTIC classes may sit on several symbols -- that is a
    # shared engine, not a leak. Momentum Breakout Scalper was added to
    # both rosters on 2026-11-03 on purpose (it is enabled on both), so
    # the test still allows it, but only under that condition: anything
    # shared must be unprefixed.
    for shared in btc_names & eth_names:
        assert not shared.startswith(("BTC ", "ETH ")), (
            f"per-symbol class {shared!r} appears on the other symbol"
        )


def test_symbol_without_package_gets_shared_defaults():
    # Shared-class fallback for symbols without their own package yet
    # (SOL/DOGE/PAXG today). This test used XRPUSD as its example until
    # XRP got its own curated roster (strategy/xrp/roster_files.py +
    # strategy/xrp/momentum.py): at that point XRPUSD stopped being an
    # unmapped symbol, the fallback was never reached, and the test
    # failed while the fallback it guards was still perfectly fine.
    # The fallback is the thing under test, so pin it with a symbol that
    # genuinely has no package.
    engine = StrategyEngine("SOLUSD")
    names = {s.name for s in engine.strategies}
    assert "Donchian Breakout" in names
    assert "MACD Momentum" in names


def test_xrp_trades_its_own_curated_roster():
    # XRPUSD is a packaged symbol: its roster is the curated per-symbol
    # set, and no shared fallback class leaks into it. Donchian/MACD are
    # absent because no XRP evidence has admitted them — not by accident.
    names = {s.name for s in StrategyEngine("XRPUSD").strategies}
    assert "XRP Order Block" in names
    assert "XRP Momentum" in names
    assert "Donchian Breakout" not in names
    assert "MACD Momentum" not in names


def test_get_symbol_params_shape():
    # The ETH mould was removed with the 09-27 disable; tuning lives in
    # the literal per-symbol files now, not the config mould.
    assert get_symbol_params("ETHUSD") == {}
    assert get_symbol_params("BTCUSD") == {}
    assert get_symbol_params("SOLUSD") == {}


def test_shared_engine_rotation_does_not_leak():
    # The live pipeline builds ONE engine and the rotation scanner feeds
    # it alternating symbols: evaluate() must honour the CALLER's symbol
    # for the roster gate, never leak across calls. Rosters carry the
    # per-symbol mould names since the literal strategy/ files landed
    # (strategy/btc/*, strategy/eth/*).
    engine = StrategyEngine()
    selected_btc = engine.evaluate(
        {"symbol": "BTCUSD", "regime": "TRENDING_BULL"}
    )
    names_btc = {r["strategy"] for r in selected_btc["strategies"]}
    assert "BTC Donchian Breakout" in names_btc
    assert "ETH Donchian Breakout" not in names_btc

    selected_eth = engine.evaluate(
        {"symbol": "ETHUSD", "regime": "TRENDING_BULL"}
    )
    names_eth = {r["strategy"] for r in selected_eth["strategies"]}
    assert "ETH ADX Pullback" in names_eth
    assert "BTC Donchian Breakout" not in names_eth
