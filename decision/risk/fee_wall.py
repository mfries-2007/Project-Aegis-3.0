"""
Fee-to-risk wall — the 2026-09-20 round's dominant loss mechanism.

At Delta India taker-taker fees (0.05% + 18% GST = 0.059% per side,
0.118% round trip), every trade pays 2 x taker x price in fees while
risking |entry - stop| on the chart. The fee share of risk is
quantity-independent — sizing cancels — so it is a pure property of the
entry geometry:

    fee_share = 2 x TAKER_FEE_WITH_GST x entry / stop_distance

The 2026-09-20 round paid 46.80 in fees for -3.26 of gross pnl on BTC
swing (fee share ~42% of risk per trade) and 27.20 in fees for +19.08 of
gross on BTC scalp. When the fee share exceeds FEE_TO_RISK_MAX of the
risk distance, the trade structurally cannot clear its own costs and the
decision layer refuses it instead of feeding the churn.

Note: both listed instruments share the 0.05% taker rate, so the shared
constant is exact for BTCUSD and ETHUSD. If a future instrument lists a
different taker tier, move this check somewhere symbol-aware.
"""

from config.instruments import TAKER_FEE_WITH_GST

# Reject entries whose round-trip fees exceed 25% of the stop distance.
# The 2026-09-20 round: swing averaged ~42% (wall active), the 5m scalp
# redesign sits at ~20-22% (passes), the 1m warm-up fallback sits at
# ~42% (correctly refused).
FEE_TO_RISK_MAX = 0.25


def fee_share_of_risk(entry_price, stop_distance):
    """
    Round-trip taker fees as a fraction of the risk (stop) distance.

    Both arguments in price units. Pure arithmetic; quantity and symbol
    cancel (see module docstring).
    """
    entry_price = float(entry_price)
    stop_distance = float(stop_distance)
    if stop_distance <= 0:
        return None
    return 2.0 * TAKER_FEE_WITH_GST * entry_price / stop_distance


def clears_fee_wall(entry_price, stop_distance):
    """True when the entry geometry can clear its own round-trip fees."""
    share = fee_share_of_risk(entry_price, stop_distance)
    if share is None:
        return False
    return share <= FEE_TO_RISK_MAX
