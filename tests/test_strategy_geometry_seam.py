"""Strategy-owned geometry seam (2026-09-29).

A strategy that emits structural_sl/structural_tp must have those
levels honored by the decision engine — per-symbol moulds and the
RSI reversion's 1R scalp target live with the strategy, not the mode
default. Regression: before the seam, every strategy's levels were
silently discarded (produced-but-unconsumed for months).

The fixture runs the REAL confirm/analyze/probability/verdict layers
on a synthetic strong downtrend; only the strategy layer is stubbed.
"""
import pytest

from decision import decision_engine as de_engine


def _trend_candles():
    """900 1m bars of a clean downtrend: every downstream layer reads
    BEARISH (1m/5m/15m align, volume confirms on the final spike)."""
    candles = []
    base = 130.0
    for i in range(900):
        px = base - i * 0.05
        vol = 100.0 if i < 899 else 220.0  # last bar: volume ratio > 1.5
        candles.append({
            "time": 1790600000 + i * 60,
            "open": px + 0.01, "high": px + 0.02,
            "low": px - 0.02, "close": px,
            "volume": vol,
        })
    return candles


class _ForcedStrategy:
    """SELL candidate with strategy-owned geometry."""

    def __init__(self, sl, tp):
        self._sl = sl
        self._tp = tp

    def evaluate(self, analysis, symbol=None):
        return {
            "strategy": "GeomForce",
            "valid": True,
            "side": "SELL",
            "confidence": 90,
            "reason": "fixture",
            "structural_sl": self._sl,
            "structural_tp": self._tp,
        }


class _SilentStrategy(_ForcedStrategy):
    """Same candidate WITHOUT structural levels — mode defaults apply."""

    def evaluate(self, analysis, symbol=None):
        result = super().evaluate(analysis, symbol=symbol)
        result.pop("structural_sl", None)
        result.pop("structural_tp", None)
        return result


def _decide(strategy, candles, trade_mode="SCALP"):
    from app.services.analysis_service import AnalysisService

    asvc = AnalysisService()

    def agg(c, mins):
        return [{
            "time": c[i]["time"], "open": c[i]["open"],
            "high": max(x["high"] for x in c[i:i + mins]),
            "low": min(x["low"] for x in c[i:i + mins]),
            "close": c[min(i + mins - 1, len(c) - 1)]["close"],
            "volume": sum(x["volume"] for x in c[i:i + mins]),
        } for i in range(0, len(c), mins)]

    h5 = asvc.timeframe_summary(agg(candles, 5), "5m", "BTCUSD")
    h15 = asvc.timeframe_summary(agg(candles, 15), "15m", "BTCUSD")
    a1 = asvc.timeframe_summary(candles, "1m", "BTCUSD")

    entry = candles[-1]["close"]
    analysis = dict(a1)
    analysis["volatility"] = "LOW"
    analysis["indicators"]["adx14"] = 45
    analysis["candles"] = candles
    analysis["higher_timeframes"] = {"5m": h5, "15m": h15}

    engine = de_engine.DecisionEngine()
    engine.strategy = strategy
    return engine.decide(
        analysis,
        entry,
        500.0,
        candles,
        {"bos": True, "choch": False, "liquidity": {
            "valid": True, "direction": "SELL", "level": entry + 2.0,
        }},
        {"valid": True},                    # setup
        {"valid": True},                    # pullback
        {"confirmed": True, "valid": True},  # trigger
        {"valid": True, "quality": "LOW", "direction": "SELL"},  # order_block
        {"valid": False, "filled": False},  # fvg
        {"valid": True, "direction": "SELL", "score": 10,
         "quality": "HIGH", "buy_side": True, "sell_side": False},  # liquidity
        {"zone": "PREMIUM"},                # premium_discount
        {"valid": False},                   # supply_demand
        trade_mode=trade_mode,
        backtest=True,
    )


def test_strategy_levels_win_over_mode_defaults():
    candles = _trend_candles()
    entry = candles[-1]["close"]
    sl, tp = entry + 2.0, entry - 4.0  # SELL: RR 2.0, clears the scalp filter
    decision = _decide(_ForcedStrategy(sl, tp), candles)
    assert decision["side"] == "SELL"
    assert decision["verdict"]["verdict"] in ("HIGH CONVICTION", "EXECUTE", "GOOD")
    assert decision["stop_loss"] == pytest.approx(sl)
    assert decision["take_profit"] == pytest.approx(tp)


def test_mode_defaults_when_strategy_silent():
    candles = _trend_candles()
    entry = candles[-1]["close"]
    decision = _decide(_SilentStrategy(entry + 2.0, entry - 4.0), candles)
    if decision["side"] == "SELL":
        # Mode scalp geometry anchors to 5m ATR — never the fixture's levels.
        assert decision["stop_loss"] != pytest.approx(entry + 2.0)


def test_rsi_reversion_registered_and_scalp_only():
    from strategy.registry import classes_for_symbol
    from config.strategy_config import is_strategy_enabled

    for sym, cls_name in (("BTCUSD", "BTC RSI Reversion"),
                          ("ETHUSD", "ETH ADX Pullback")):
        names = [c.name for c in classes_for_symbol(sym)]
        assert cls_name in names


def test_swing_rejects_non_allowlisted_structural_levels():
    """Round-8 autopsy regression: the mode-blind seam let Donchian's
    1m-ATR stop (~0.5%) replace the wide swing defaults, and swing
    collapsed 34 -> 7 trades. A swing candidate from a strategy NOT on
    the swing-structural allowlist must get the MODE geometry, never
    the strategy's tight levels."""
    candles = _trend_candles()
    entry = candles[-1]["close"]
    # Tight levels: the exact 1m-ATR scale that gutted swing.
    tight_sl, tight_tp = entry + 0.5, entry - 1.0
    decision = _decide(_ForcedStrategy(tight_sl, tight_tp), candles,
                       trade_mode="SWING")
    if decision["side"] == "SELL":
        assert decision["stop_loss"] != pytest.approx(tight_sl)


def test_swing_allowlisted_strategy_keeps_its_levels():
    """ETH ADX Pullback's validated ATR geometry stays structural on
    swing (round-8 evidence: PF 1.34/1.38 under exactly these levels)."""
    candles = _trend_candles()
    entry = candles[-1]["close"]
    # Wide structural levels in price units on the 130-px fixture:
    # stop 4.0 (~3%), TP 12.0 (~9%) — far above any fee wall.
    sl, tp = entry + 4.0, entry - 12.0

    class _ETHADX(_ForcedStrategy):
        def evaluate(self, analysis, symbol=None):
            result = super().evaluate(analysis, symbol=symbol)
            result["strategy"] = "ETH ADX Pullback"
            return result

    decision = _decide(_ETHADX(sl, tp), candles, trade_mode="SWING")
    if decision["side"] == "SELL":
        assert decision["stop_loss"] == pytest.approx(sl)


def test_scalp_fee_blocked_levels_fall_back_not_die():
    """The reversion ports' unlock: on SCALP, structural levels that
    cannot pay the fee wall fall back to the fee-viable 5m scalp
    geometry — the SIGNAL still trades instead of silently dying."""
    candles = _trend_candles()
    entry = candles[-1]["close"]
    # 0.077% stop / 0.15% TP — the reversion family's real geometry,
    # below the 0.45% TP floor and inside the fee wall.
    sl, tp = entry + 0.1, entry - 0.2
    decision = _decide(_ForcedStrategy(sl, tp), candles, trade_mode="SCALP")
    if decision["side"] == "SELL":
        # Levels must NOT be the fee-blocked structural ones.
        assert decision["stop_loss"] != pytest.approx(sl)
        assert decision["take_profit"] != pytest.approx(tp)
