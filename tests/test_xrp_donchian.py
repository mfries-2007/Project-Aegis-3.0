"""XRP Donchian Breakout — the tuned channel, the wall, and the wiring.

The tuning is not a preference: it is the table in
`strategy/xrp/donchian.py`, produced by

    python -X utf8 -m tools.donchian_range_scan --symbol XRPUSD \
        --channels 20,34,55,89 --fee-wall 0.00472

on 51,455 1m XRP candles. These tests pin the three things a future edit
could silently undo:

1. the constants are the ones that table measured (34 / 1.5 / 2.0),
2. the strategy's gate is the RISK layer's wall (0.472%), not the shared
   strategy default (0.25%) — so the strategy and the risk layer agree
   about which breakouts are worth firing, and
3. the class is actually reachable: registry + config, keyed by the
   shared base name the gate lookups use.
"""

from __future__ import annotations

from strategy.donchian_breakout import DonchianBreakoutStrategy
from strategy.registry import base_strategy_name, classes_for_symbol
from strategy.xrp.donchian import XRPDonchianBreakout

SHARED_WALL = DonchianBreakoutStrategy.MIN_STOP_FRACTION  # 0.0025
RISK_WALL = 0.00472                                       # fee_wall, list tier


def _tape(n=60, high=100.2, low=100.0, close=100.1, breakout=None):
    """A flat tape with the last candle optionally breaking out."""
    candles = []
    for i in range(n):
        candles.append(
            {
                "time": 1_700_000_000 + i * 60,
                "open": close,
                "high": high,
                "low": low,
                "close": close,
                "volume": 1.0,
            }
        )
    if breakout is not None:
        candles.append(
            {
                "time": candles[-1]["time"] + 60,
                "open": close,
                "high": breakout,
                "low": low,
                "close": breakout,
                "volume": 1.0,
            }
        )
    return candles


def _analysis(candles, atr, close, regime="TRENDING_BULL", adx=25.0):
    return {
        "candles": candles,
        "price": close,
        "close": close,
        "indicators": {"atr14": atr, "adx14": adx},
        "regime": regime,
    }


# ---------------------------------------------------------------------------
# 1. The measured tuning
# ---------------------------------------------------------------------------


def test_the_channel_period_is_the_measured_one():
    assert XRPDonchianBreakout.CHANNEL_PERIOD == 34


def test_the_measured_geometry_is_untouched():
    """The sweep measured AT this geometry; changing it here would make
    the table in the module docstring describe code nobody runs."""
    assert XRPDonchianBreakout.STOP_ATR_MULT == 1.5
    assert XRPDonchianBreakout.TP_R == 2.0


def test_the_gate_is_the_risk_layer_wall_not_the_shared_default():
    assert XRPDonchianBreakout.MIN_STOP_FRACTION == RISK_WALL
    assert XRPDonchianBreakout.MIN_STOP_FRACTION > SHARED_WALL


def test_the_class_name_is_the_shared_one_under_the_xrp_prefix():
    """The gate lookups strip the symbol prefix; a name mismatch is how
    the research ports were silently dropped (round-8 autopsy)."""
    assert XRPDonchianBreakout.name == "XRP Donchian Breakout"
    assert base_strategy_name(XRPDonchianBreakout.name) == "Donchian Breakout"


# ---------------------------------------------------------------------------
# 2. The gate bites where the shared gate does not
# ---------------------------------------------------------------------------


def test_a_breakout_the_shared_gate_accepts_is_refused_at_the_xrp_wall():
    """ATR 0.2 on a 100 tape = a 0.30% stop: past the shared 0.25% gate,
    well inside the 0.472% wall. The two classes must disagree, and the
    XRP refusal must quote the wall it applied."""
    candles = _tape(breakout=100.28)
    analysis = _analysis(candles, atr=0.2, close=100.28)

    shared = DonchianBreakoutStrategy().evaluate(analysis)
    xrp = XRPDonchianBreakout().evaluate(analysis)

    assert shared["valid"] is True, "the shared gate accepts this breakout"
    assert xrp["valid"] is False
    assert "below the fee-wall floor" in xrp["reason"]
    # The reason must quote the APPLIED wall (0.472% of 100.28), not the
    # shared constant's 0.25% (0.2507).
    applied = f"{RISK_WALL * 100.28:.4f}"
    shared_text = f"{SHARED_WALL * 100.28:.4f}"
    assert applied in xrp["reason"]
    assert shared_text not in xrp["reason"]


def test_a_volatile_breakout_still_fires_with_turtle_geometry():
    """ATR 1.0 on a 101 tape = a 1.5% stop, comfortably clear of the
    wall. Levels must be 1.5xATR and 2R."""
    candles = _tape(n=60, high=101.0, low=100.0, close=100.5, breakout=101.2)
    analysis = _analysis(candles, atr=1.0, close=101.2)

    result = XRPDonchianBreakout().evaluate(analysis)

    assert result["valid"] is True
    assert result["side"] == "BUY"
    assert result["structural_sl"] == 101.2 - 1.5
    assert result["structural_tp"] == 101.2 + 3.0


def test_inside_the_channel_is_still_no_signal():
    candles = _tape(n=60)
    analysis = _analysis(candles, atr=1.0, close=100.1)

    result = XRPDonchianBreakout().evaluate(analysis)

    assert result["valid"] is False
    assert "Inside the Donchian channel" in result["reason"]


# ---------------------------------------------------------------------------
# 3. Reachability: registry + config
# ---------------------------------------------------------------------------


def test_the_class_is_in_the_xrp_roster():
    # classes_for_symbol returns fresh INSTANCES, not classes.
    roster = classes_for_symbol("XRPUSD")
    names = [type(instance).__name__ for instance in roster]
    assert "XRPDonchianBreakout" in names
    assert names.count("XRPDonchianBreakout") == 1
    assert any(isinstance(instance, XRPDonchianBreakout) for instance in roster)


def test_the_config_enables_it_by_the_shared_base_name():
    from config.strategy_config import get_min_confidence, is_strategy_enabled

    assert is_strategy_enabled("XRPUSD", "Donchian Breakout", "SWING") is True
    # 2026-10-12 (funding-push iteration 3): a SCALP retirement was tried
    # here and REVERTED -- the re-run measured it and the surviving
    # strategy got worse (cell -1.26 -> -8.33). So SCALP is enabled again,
    # and the assertion stays `is True`. The base-name keying this test
    # exists for is still pinned in BOTH directions by the ENABLEMENT on
    # SWING and by the per-symbol-name assertion below.
    assert is_strategy_enabled("XRPUSD", "Donchian Breakout", "SCALP") is True
    # The per-symbol name would never match a gate lookup.
    assert get_min_confidence("XRPUSD", "Donchian Breakout") == 75
    assert is_strategy_enabled(
        "XRPUSD", "XRP Donchian Breakout", "SWING"
    ) is False
