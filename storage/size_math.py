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
