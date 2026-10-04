"""
Trade size correction math — single source of truth.

Shared by tools/backfill_trade_sizes.py (legacy healing) and
storage/trade_logger.py (write-time stamping). Lives in storage/ so the
runtime layer never depends on the tools layer (which PyInstaller
excludes from the packaged exe).

Quantity defaults to the symbol's minimum lot from config/instruments.py
(BTCUSD 0.001 BTC, ETHUSD 0.01 ETH).
"""

from config.constants import DEFAULT_FEE_RATE
from config.instruments import lot_size

ASSUMED_LEVERAGE = 1.0


def _offer_waives_exit():
    """True when the account is enrolled in the Scalper Offer.

    Guarded by identity against DEFAULT_FEE_RATE at the call site, so a
    caller who passed an explicit rate keeps exactly what they asked
    for -- the offer describes the ACCOUNT's schedule, not a request
    to reprice a specific trade.
    """
    try:
        from decision.risk.fee_wall import EXIT_FREE, resolve_exit_leg

        return resolve_exit_leg() == EXIT_FREE
    except Exception:  # noqa: BLE001 - measurement must not break a write
        return False


def result_label(pnl):
    if pnl > 0:
        return "WIN"
    if pnl < 0:
        return "LOSS"
    return "BREAK EVEN"


def compute_correction(
    side,
    entry,
    exit_price,
    symbol="BTCUSD",
    stop=None,
    quantity=None,
    leverage=ASSUMED_LEVERAGE,
    fee_rate=DEFAULT_FEE_RATE,
):
    """
    Monetary correction fields for one closed trade.

    Quantity defaults to the symbol's minimum lot. Returns dict with
    symbol, quantity, leverage, fees, pnl (monetary, net of fees),
    pnl_per_unit (raw price difference), r_multiple (None without a
    stop), and result.
    """
    entry = float(entry)
    exit_price = float(exit_price)

    if quantity is None:
        quantity = lot_size(symbol)
    quantity = float(quantity)

    if str(side).upper() == "SELL":
        price_difference = entry - exit_price
    else:
        price_difference = exit_price - entry

    # One flat rate cannot price two legs separately, so the Scalper
    # Offer reaches this correction as a waiver on the EXIT term only.
    # Without it, every paper and journal R-multiple shown in the
    # terminal overstates its own costs. The entry leg is never waived.
    if fee_rate is DEFAULT_FEE_RATE and _offer_waives_exit():
        fees = entry * quantity * fee_rate
    else:
        fees = (entry + exit_price) * quantity * fee_rate
    pnl = round(price_difference * quantity - fees, 8)

    r_multiple = None
    if stop is not None and quantity:
        planned_risk = abs(entry - float(stop)) * quantity
        if planned_risk > 0:
            r_multiple = round(pnl / planned_risk, 4)

    return {
        "symbol": symbol,
        "quantity": quantity,
        "leverage": leverage,
        "fees": fees,
        "pnl": pnl,
        "pnl_per_unit": round(price_difference, 8),
        "r_multiple": r_multiple,
        "result": result_label(pnl),
    }
