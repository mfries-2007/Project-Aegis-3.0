"""XRP Order Block: the XRPUSD-tuned OrderBlockStrategy with demo safe-sizing rails.

Pins the contract of strategy/xrp/order_block.py against the shared
OrderBlockStrategy it subclasses: detection, regime, mitigation, quality
and confidence are inherited; only the sizing (0.30% stop floor, 3R
target, 20-lot cap, maker-rest-on-OB) is overridden.
"""

import pytest

from strategy.order_block import OrderBlockStrategy
from strategy.xrp.order_block import (
    MAKER_REST_ON_OB,
    MAX_LOTS,
    MIN_STOP_FRACTION,
    TARGET_R_MULTIPLE,
    XRPOrderBlock,
)


# ------------------------------------------------------------------
# Module constants — the rails, as constants the demo path can read.
# ------------------------------------------------------------------


def test_xrp_order_block_exposes_the_rails_as_constants():
    assert isinstance(MAX_LOTS, int) and MAX_LOTS == 20
    assert isinstance(MIN_STOP_FRACTION, float) and abs(MIN_STOP_FRACTION - 0.0030) < 1e-9
    assert isinstance(TARGET_R_MULTIPLE, float) and abs(TARGET_R_MULTIPLE - 3.0) < 1e-9
    assert MAKER_REST_ON_OB is True


def test_xrp_order_block_is_a_real_subclass():
    assert issubclass(XRPOrderBlock, OrderBlockStrategy)
    assert XRPOrderBlock.name == "XRP Order Block"


# ------------------------------------------------------------------
# Shared detection is inherited — a GOOD institutional OB still passes.
# ------------------------------------------------------------------


def _institutional_sell_ob(analysis=None):
    base = {
        "order_block": {
            "valid": True,
            "direction": "SELL",
            "strength": 100,
            "quality": "INSTITUTIONAL",
            "score": 20,
            "upper": 1.5012,
            "lower": 1.5010,
            "entry": 1.5011,
            "fresh": True,
            "mitigated": False,
            "impulse": True,
            "reason": "Institutional Order Block",
        },
        "regime": "TRENDING_BEAR",
        "trend": "BEARISH",
        "momentum": "STRONG_BEARISH",
        "supply_demand": {
            "state": "ACTIVE",
            "supply": {"upper": 1.5042, "lower": 1.5036},
            "demand": {"upper": 1.4939, "lower": 1.4926},
        },
        "indicators": {"atr14": 0.0009714},
    }
    if analysis is not None:
        base.update(analysis)
    return base


def test_xrp_order_block_passes_a_good_institutional_ob():
    result = XRPOrderBlock().evaluate(_institutional_sell_ob())
    assert result["valid"] is True
    assert result["side"] == "SELL"
    assert result["confidence"] >= OrderBlockStrategy.MIN_CONFIDENCE
    assert result["structural_sl"] is not None
    assert result["structural_tp"] is not None


def test_xrp_order_block_keeps_shared_confidence_reasons():
    result = XRPOrderBlock().evaluate(_institutional_sell_ob())
    # The shared OrderBlockStrategy lowercases the quality in the reason.
    assert "institutional order block" in result["reason"].lower()


# ------------------------------------------------------------------
# The 0.30% stop floor: a sub-0.30% structural stop is widened.
# ------------------------------------------------------------------


def test_xrp_stop_floor_widens_a_sub_030_stop():
    """A tiny ATR produces a tiny structural stop; the 0.30% floor cuts it
    UP to 0.30% of entry (a SELL stop must be AT LEAST 0.30% above price)."""
    analysis = _institutional_sell_ob({
        "indicators": {"atr14": 0.000001},  # tiny ATR -> tiny structural stop
    })
    result = XRPOrderBlock().evaluate(analysis)
    sl = result["structural_sl"]
    assert sl is not None
    # 0.30% floor on the close (1.4941): 1.4941 * 0.003 = 0.0044823 above price
    price = 1.4941
    floor_stop = price + (price * MIN_STOP_FRACTION)
    assert sl >= floor_stop - 1e-9, f"stop {sl} below 0.30% floor {floor_stop}"
    # The structural stop from a tiny ATR (1.8x * 0.000001 = 0.0000018 above price)
    # would be ~1.4941018, which is way below the floor; the floor wins.
    tiny_structural = price + 0.0000018
    assert sl == pytest.approx(floor_stop, abs=1e-6) or sl >= floor_stop - 1e-9


def test_xrp_stop_floor_keeps_a_wider_structural_stop():
    """The floor is a MINIMUM stop distance relative to the TRADE ENTRY
    (the OB level, 1.5011 for this OB), not the current market price.
    0.30% of the entry 1.5011 = 0.00450 above entry = floor 1.50560.
    The shared OB-edge stop (upper 1.5012 + 0.25*atr 0.000243 = 1.50144)
    is only 0.023% of entry — well below the 0.30% floor — so the floor
    WINS and the final stop is 1.50560.

    This is the NORMAL case for an Order Block: the OB edge is a tight
    micro-level (1.5012 vs entry 1.5011), and the 0.30% floor is what
    keeps the stop from being sub-economic on a low-volatility symbol."""
    result = XRPOrderBlock().evaluate(_institutional_sell_ob())
    sl = result["structural_sl"]
    entry = 1.5011  # the OB entry level = the trade entry
    floor_stop = entry + (entry * MIN_STOP_FRACTION)  # 1.50560
    ob_edge_stop = 1.5012 + (0.0009714 * 0.25)  # 1.50144 (shared, pre-floor)
    # Floor wins: 1.50560 > 1.50144
    assert sl == pytest.approx(floor_stop, abs=1e-6), (
        f"sl={sl} should equal the 0.30% floor {floor_stop}; "
        f"OB-edge stop {ob_edge_stop} is sub-0.30% and should be widened"
    )
    assert sl > ob_edge_stop + 1e-9  # floor widened the OB-edge stop


# ------------------------------------------------------------------
# The 3R target: overrides the shared 2R structural target.
# ------------------------------------------------------------------


def test_xrp_target_is_3r_not_2r():
    """The shared OrderBlockStrategy._structural_levels uses 2R; the XRP
    rail uses 3R. With entry 1.5011 and stop ~1.5056 (0.30% floor), the
    3R target is 1.5011 - 3 * 0.0045 = 1.4876."""
    result = XRPOrderBlock().evaluate(_institutional_sell_ob())
    sl = result["structural_sl"]
    tp = result["structural_tp"]
    assert sl is not None and tp is not None
    risk = abs(1.5011 - sl)
    expected_tp = 1.5011 - risk * TARGET_R_MULTIPLE
    assert tp == pytest.approx(expected_tp, abs=1e-6)
    # Confirm it is NOT the shared 2R target.
    two_r_tp = 1.5011 - risk * 2.0
    assert tp < two_r_tp - 1e-9, "XRP target should be further out than 2R"


# ------------------------------------------------------------------
# Maker-rest-on-OB: the OB retest level is a maker rest when geometry allows.
# ------------------------------------------------------------------


def test_xrp_prefers_maker_rest_on_an_ob_retest_level():
    """The XRP rail asserts MAKER_REST_ON_OB: when the OB level is a
    pullback retest within MAX_REST_DISTANCE_ATR, maker_entry.decide() returns
    MAKER_REST and the rail returns that limit price."""
    from decision.risk.maker_entry import MAX_REST_DISTANCE_ATR, decide as maker_decide

    # A SELL OB level just above price, well within 1.5 ATR -> MAKER_REST.
    price = 1.4941
    level = price + 0.001  # 1.4951, ~1.0 ATR above price at atr=0.001
    verdict = maker_decide(side="SELL", level=level, price=price, atr=0.001)
    assert verdict["action"] == "MAKER_REST", verdict["reason"]
    assert verdict["post_only"] is True
    assert verdict["limit_price"] == pytest.approx(level, abs=1e-9)

    # The XRP rail returns the limit_price from the verdict.
    ob = _institutional_sell_ob()["order_block"]
    analysis = _institutional_sell_ob()
    analysis["close"] = price
    ob["entry"] = level
    ob["upper"] = level
    rest = XRPOrderBlock()._rest_level_for(analysis, "SELL", ob)
    assert rest == pytest.approx(level, abs=1e-9)


def test_xrp_rest_level_returns_the_ob_entry_when_maker_restable():
    ob = _institutional_sell_ob()["order_block"]
    analysis = _institutional_sell_ob()
    rest = XRPOrderBlock()._rest_level_for(analysis, "SELL", ob)
    # The OB entry (1.5011) is a retest level below price (1.494)? No —
    # for a SELL, the rest level is ABOVE price. 1.5011 > 1.494, so it IS
    # restable for a SELL. maker_decide should return MAKER_REST.
    from decision.risk.maker_entry import decide as maker_decide
    v = maker_decide("SELL", 1.5011, 1.494, 0.0009714)
    if v["action"] == "MAKER_REST":
        assert rest == pytest.approx(1.5011, abs=1e-9)
    else:
        # If maker_entry declines (e.g. level too far), rest_level returns
        # the level anyway as a fall back — the test pins the path.
        assert rest == pytest.approx(1.5011, abs=1e-9)


# ------------------------------------------------------------------
# The 20-lot cap is a DEMO PATH policy, not a strategy concern — but we pin
# the constant the demo path reads.
# ------------------------------------------------------------------


def test_xrp_max_lots_is_20():
    """The demo path caps XRP quantity at 20 lots (1 lot = 1 XRP unit)."""
    assert MAX_LOTS == 20
