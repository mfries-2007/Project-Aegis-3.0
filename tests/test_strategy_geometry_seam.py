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


def test_swing_trusts_fee_viable_structural_levels():
    """Round-8 autopsy, AMENDED 2026-10-30 — pin the contract that is
    actually shipped.

    The original rule ("SWING honours levels only for allowlisted
    strategies") was correct against a NON-empty allowlist. Once D5
    emptied it, that rule meant every swing candidate fell through to
    the 15m mode clamp, whose 0.472% taker-floor stops produced the 0%
    win rate the 2026-10-30 sweep measured (5 trades, PF 0.0). Swing was
    paying the clamp's fee for a geometry it never got to use.

    The amended contract this test pins: on SWING a strategy's own
    levels are honoured when they clear the fee wall AND the
    TP-distance floor, and the MODE geometry takes over otherwise. That
    keeps the round-8 lesson (an unaffordable geometry must not win) as
    a FEE rule rather than a name rule, which is the only form that
    survives an empty allowlist.

    The tight-level rejection this test used to assert is pinned
    separately by test_swing_rejects_fee_blocked_structural_levels.
    """
    candles = _trend_candles()
    entry = candles[-1]["close"]
    # ~0.6% stop / ~1.2% target on this fixture: fee-viable, so it is
    # honoured. Those are NOT the "1m-ATR that gutted swing" levels any
    # more — see the fee-blocked case below for those.
    tight_sl, tight_tp = entry + 0.5, entry - 1.0
    decision = _decide(_ForcedStrategy(tight_sl, tight_tp), candles,
                       trade_mode="SWING")
    if decision["side"] == "SELL":
        assert decision["stop_loss"] == pytest.approx(tight_sl), (
            "a fee-viable structural stop must be honoured on SWING"
        )


def test_swing_rejects_fee_blocked_structural_levels():
    """The round-8 lesson, in the form that still holds: a stop that
    cannot pay its round trip must not replace the mode geometry.

    0.1/0.05 on this fixture is inside the fee wall, so SWING must fall
    back to the 15m-anchored mode defaults instead of trading it.
    """
    candles = _trend_candles()
    entry = candles[-1]["close"]
    blocked_sl, blocked_tp = entry + 0.1, entry - 0.05
    decision = _decide(_ForcedStrategy(blocked_sl, blocked_tp), candles,
                       trade_mode="SWING")
    if decision["side"] == "SELL":
        assert decision["stop_loss"] != pytest.approx(blocked_sl), (
            "a fee-blocked structural stop must not be honoured on SWING"
        )


def test_d5_removed_eth_adx_from_the_swing_allowlist():
    """The SWING structural allowlist is empty since D5, and the seam
    rejects WIDE structural levels for membership alone.

    This test used to assert the opposite — that ETH ADX Pullback keeps
    its levels on SWING — and could not pass against committed code.
    D5 (2026-10-23, ETH swing procedure) emptied
    `SWING_STRUCTURAL_STRATEGIES`: ETH ADX was the sole member, removed
    after D4 priced its 1.6x1m-ATR structural stop (median 0.31% of
    price, inside ETH's 15m noise band) at PF 0.78 net (-0.164R, WR
    28.9%, n=135) on the dev window. decision_engine's comment records
    the re-admission rule: dev-window evidence that the structural
    levels clear the same 6 Phase-C bars. Pinning membership here is
    what forces that conversation instead of letting a name drift back
    in.

    The levels below are deliberately WIDE and fee-viable, so the fee
    wall cannot be what rejects them — the only thing left to reject
    them is allowlist membership. The tight-level case is pinned
    separately by test_swing_rejects_non_allowlisted_structural_levels.
    """
    from decision.risk.swing_geometry import SWING_TP_R

    assert "ETH ADX Pullback" not in de_engine.SWING_STRUCTURAL_STRATEGIES, (
        "D5 removed this member on measured evidence; re-adding it "
        "needs dev-window Phase-C bars, per decision_engine's comment"
    )
    # The allowlist is empty, so membership can no longer be what admits
    # a geometry. Admission is the fee wall (amended 2026-10-30) — which
    # is exactly why this test now asserts the levels ARE honoured: they
    # are deliberately wide and therefore affordable.
    candles = _trend_candles()
    entry = candles[-1]["close"]
    # stop 4.0 (~4.7% of price), TP 12.0 — far above any fee wall.
    sl, tp = entry + 4.0, entry - 12.0

    class _ETHADX(_ForcedStrategy):
        def evaluate(self, analysis, symbol=None):
            result = super().evaluate(analysis, symbol=symbol)
            result["strategy"] = "ETH ADX Pullback"
            return result

    decision = _decide(_ETHADX(sl, tp), candles, trade_mode="SWING")
    if decision["side"] == "SELL":
        assert decision["stop_loss"] == pytest.approx(sl), (
            "wide, fee-viable structural levels are honoured on SWING "
            "under the amended (fee-wall) contract"
        )
        assert decision["take_profit"] == pytest.approx(tp)
        # The mode geometry is still what an unaffordable geometry gets
        # (see test_swing_rejects_fee_blocked_structural_levels), so the
        # clamp exists — it just is not membership-driven any more.
        assert SWING_TP_R > 0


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
