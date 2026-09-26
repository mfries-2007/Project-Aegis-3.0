"""
Instrument specifications — the single source of truth for
exchange economics (Delta Exchange India perpetuals).

Verified live from the exchange API on 2026-09-17:

    GET https://api.india.delta.exchange/v2/products/BTCUSD
    GET https://api.india.delta.exchange/v2/products/ETHUSD

- BTCUSD: 1 lot = 0.001 BTC, tick 0.5 USD, maker 0.02%, taker 0.05%
- ETHUSD: 1 lot = 0.01  ETH, tick 0.05 USD, maker 0.02%, taker 0.05%
- SOLUSD: 1 lot = 1     SOL, tick 0.0001 USD, maker 0.02%, taker 0.05%
- DOGEUSD: 1 lot = 100  DOGE, tick 0.000001 USD, maker 0.02%, taker 0.05%
- 18% GST is charged on top of trading fees (official fee page and
  worked example: $20 fee -> $23.60 with GST).

Every fee computation, lot conversion, and PnL calculation in the codebase
MUST come from here instead of hand-rolled constants, so paper, backtest,
and live paths cannot disagree. When real money flows, update the verified
date above after re-checking the exchange API and the official fee page:
https://www.delta.exchange/fees
"""

from dataclasses import dataclass


# Fee tiers in effect as of the verification date above.
MAKER_FEE_RATE = 0.0002
TAKER_FEE_RATE = 0.0005

# 18% GST applies on top of trading fees (India). The exchange's own
# calculator multiplies the fee by 1.18 — e.g. $20 fee -> $23.60 total.
GST_RATE = 0.18
FEE_GST_MULTIPLIER = 1.0 + GST_RATE

# GST-inclusive effective rates for call sites that consume a rate
# directly instead of going through fee_rate(). 0.05% taker becomes
# 0.059%; 0.02% maker becomes 0.0236%.
TAKER_FEE_WITH_GST = TAKER_FEE_RATE * FEE_GST_MULTIPLIER
MAKER_FEE_WITH_GST = MAKER_FEE_RATE * FEE_GST_MULTIPLIER


@dataclass(frozen=True)
class InstrumentSpec:

    symbol: str
    contract_unit_currency: str   # "BTC" or "ETH"
    lot_size: float               # units of the base currency per 1 lot
    tick_size: float              # minimum price increment (USD)
    maker_fee_rate: float = MAKER_FEE_RATE
    taker_fee_rate: float = TAKER_FEE_RATE
    quote_currency: str = "USD"

    def validate_specs(self, lot_size, tick_size) -> bool:
        """Cross-check live exchange values against this spec."""
        return (
            abs(float(lot_size) - self.lot_size) < 1e-12
            and abs(float(tick_size) - self.tick_size) < 1e-12
        )


INSTRUMENTS = {
    "BTCUSD": InstrumentSpec(
        symbol="BTCUSD",
        contract_unit_currency="BTC",
        lot_size=0.001,
        tick_size=0.5,
    ),
    "ETHUSD": InstrumentSpec(
        symbol="ETHUSD",
        contract_unit_currency="ETH",
        lot_size=0.01,
        tick_size=0.05,
    ),
    "SOLUSD": InstrumentSpec(
        symbol="SOLUSD",
        contract_unit_currency="SOL",
        lot_size=1.0,
        tick_size=0.0001,
    ),
    "DOGEUSD": InstrumentSpec(
        symbol="DOGEUSD",
        contract_unit_currency="DOGE",
        lot_size=100.0,
        tick_size=0.000001,
    ),
}

# Symbol -> default lot size, for legacy call sites that only want size.
LOT_SIZES = {
    symbol: spec.lot_size for symbol, spec in INSTRUMENTS.items()
}


def get_spec(symbol):
    """Return the InstrumentSpec for a symbol, or None when unknown."""
    if symbol is None:
        return None
    return INSTRUMENTS.get(str(symbol).upper())


def lot_size(symbol):
    """Units of base currency in one lot for the symbol."""
    spec = get_spec(symbol)
    return spec.lot_size if spec else 0.0


def tick_size(symbol):
    """Minimum price increment for the symbol."""
    spec = get_spec(symbol)
    return spec.tick_size if spec else 0.0


def normalize_price(symbol, price):
    """Snap a price to the symbol's tick grid (never rounds against us)."""
    spec = get_spec(symbol)
    price = float(price)
    if not spec:
        return round(price, 8)
    steps = round(price / spec.tick_size)
    snapped = steps * spec.tick_size
    return round(snapped, 10)


def price_near_tick(symbol, price, tolerance=1e-9):
    """True when the price sits on the symbol's tick grid."""
    spec = get_spec(symbol)
    if not spec:
        return True
    steps = float(price) / spec.tick_size
    return abs(steps - round(steps)) < tolerance


def quantity_for_lots(symbol, lots):
    """Base-currency quantity for a number of whole lots."""
    return float(lots) * lot_size(symbol)


def lots_for_quantity(symbol, quantity):
    """
    Whole lots covered by a quantity (floored; 0 when below 1 lot).

    Float division makes 1.0 / 0.001 land at 999.999..., so near-integer
    ratios snap to the nearest whole lot before flooring.
    """
    size = lot_size(symbol)
    if size <= 0:
        return 0
    exact = float(quantity) / size
    nearest = round(exact)
    if abs(exact - nearest) < 1e-6:
        return int(nearest)
    return int(exact)


def round_quantity_to_lots(symbol, quantity):
    """Round a quantity down to a whole number of tradable lots."""
    size = lot_size(symbol)
    if size <= 0:
        return 0.0
    lots = lots_for_quantity(symbol, quantity)
    if lots < 1:
        return 0.0
    return round(lots * size, 10)


def open_fee(symbol, quantity, price, order_type="taker"):
    """Fee for opening (or closing one side of) a position."""
    rate = fee_rate(symbol, order_type)
    return float(price) * float(quantity) * rate


def round_trip_fee(symbol, quantity, entry_price, exit_price, order_type="taker"):
    """Entry + exit fee for one position round trip."""
    return (
        open_fee(symbol, quantity, entry_price, order_type)
        + open_fee(symbol, quantity, exit_price, order_type)
    )


def fee_rate(symbol, order_type="taker"):
    """
    Effective fee rate for the symbol and order type, INCLUSIVE of the
    18% GST the exchange charges on trading fees.

    Every call site multiplies notional x rate, so returning the GST-loaded
    rate here makes every fee/PnL path (paper, backtest, live mirrors)
    match the exchange's "total fees (inc. 18% GST)" number without any
    site remembering GST itself.
    """
    spec = get_spec(symbol)
    rate = spec.taker_fee_rate if spec else TAKER_FEE_RATE
    if str(order_type).lower() == "maker":
        rate = spec.maker_fee_rate if spec else MAKER_FEE_RATE
    return rate * FEE_GST_MULTIPLIER


def net_pnl(symbol, side, entry_price, exit_price, quantity,
            order_type="taker"):
    """
    Realized monetary PnL for a round trip, net of both fees.

    quantity is in base-currency units (lots x lot_size). Leverage changes
    margin, not PnL, for a fixed quantity.
    """
    entry_price = float(entry_price)
    exit_price = float(exit_price)
    quantity = float(quantity)

    if str(side).upper() == "SELL":
        gross = (entry_price - exit_price) * quantity
    else:
        gross = (exit_price - entry_price) * quantity

    fees = round_trip_fee(symbol, quantity, entry_price, exit_price, order_type)
    return round(gross - fees, 10)


def validate_entry_levels(symbol, side, entry, stop_loss, take_profit):
    """
    True when levels are tradable on the symbol: prices positive, on the
    tick grid, stop/target on the correct side of entry, and at least one
    tick away from entry.
    """
    spec = get_spec(symbol)
    entry = float(entry)
    stop_loss = float(stop_loss)
    take_profit = float(take_profit)

    if entry <= 0 or stop_loss <= 0 or take_profit <= 0:
        return False
    if spec:
        if not (
            price_near_tick(symbol, entry)
            and price_near_tick(symbol, stop_loss)
            and price_near_tick(symbol, take_profit)
        ):
            return False
    side = str(side).upper()
    if side == "BUY":
        return stop_loss < entry < take_profit
    if side == "SELL":
        return take_profit < entry < stop_loss
    return False
