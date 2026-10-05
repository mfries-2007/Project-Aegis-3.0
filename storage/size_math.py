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
    opened_at=None,
    closed_at=None,
):
    """
    Monetary correction fields for one closed trade.

    Quantity defaults to the symbol's minimum lot. Returns dict with
    symbol, quantity, leverage, fees, pnl (monetary, net of fees),
    pnl_per_unit (raw price difference), r_multiple (None without a
    stop), result, and -- when a hold span is supplied -- the funding
    cost for that span.

    FUNDING IS REPORTED, NOT FOLDED IN. `pnl` and `fees` are exactly
    what they have always been, byte for byte, whether or not a rate
    snapshot happens to be on disk. A journal row is history: rewriting
    its PnL the day funding gets wired would make every already-written
    number unreproducible from its inputs, and would make the same
    trade read differently depending on which run wrote it. So funding
    arrives as `funding_paid` and `pnl_after_funding` beside it, and a
    hold that cannot be priced arrives as None plus a reason -- never as
    a zero that reads as "funding was free".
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

    # ---- Funding for the holding window --------------------
    # Priced through the one shared path so the None/0 rule cannot be
    # re-derived slightly differently here than in the engine. Absent a
    # span the answer is None with a reason, which is why this block
    # starts AFTER pnl is already final.
    from config.funding_rates import _as_epoch, price_hold

    hold = price_hold(
        symbol,
        side,
        entry * quantity,
        opened_at,
        closed_at,
    )
    funding_paid = hold["paid"]
    if funding_paid is None:
        pnl_after_funding = None
    else:
        pnl_after_funding = round(pnl - funding_paid, 8)

    opened_epoch = _as_epoch(opened_at)
    closed_epoch = _as_epoch(closed_at)
    duration_seconds = (
        None
        if opened_epoch is None or closed_epoch is None
        else closed_epoch - opened_epoch
    )

    return {
        "symbol": symbol,
        "quantity": quantity,
        "leverage": leverage,
        "fees": fees,
        "pnl": pnl,
        "pnl_after_funding": pnl_after_funding,
        "pnl_per_unit": round(price_difference, 8),
        "r_multiple": r_multiple,
        "result": result_label(pnl),
        "opened_at": opened_at,
        "closed_at": closed_at,
        "duration_seconds": duration_seconds,
        "funding_paid": funding_paid,
        "funding_interval_hours": hold["interval_hours"],
        "funding_reason": hold["reason"],
    }
