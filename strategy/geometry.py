"""Target-anchored trade geometry: the one shape that clears all three walls.

THE THREE WALLS (all measured on this project, 2026-11-09..11)
-------------------------------------------------------------
A signal at $5 with 90-100x leverage has to pass three independent
constraints before it is a trade, and every strategy in the research roster
was failing at least one of them:

  1. FEE WALL. `math_kernel.fee_floor` demands the target be worth
     FEE_MULT (8x) the 0.118% round trip = 0.944% of price. A 2-ATR target
     on 1m candles is 0.08-0.3%, i.e. the trade cannot pay for itself.
  2. RR GATE. `decision.trade_filter` refuses below SWING's MIN_RR 2.0.
     Measured on the ETH 5m leg: candidate RR was p50 1.06 and the filter
     rejected 3822 of 3824 calls.
  3. LOT WALL. `decision.risk.position_size` rounds DOWN to whole lots, so
     a stop wider than (balance x risk) / (lot_size x price) sizes to zero.
     Measured: $5, 5% risk, one lot -> BTC 0.34%, ETH 1.24%, DOGE 3.70%,
     PAXG 6.19%, SOL 0.30% maximum tradeable stop.

Fix 1 alone with an ATR stop and the RR gate rejects you. Fix 2 alone by
tightening the ATR stop and the fee wall rejects you. That is why every
book either traded nothing or traded at an RR the filter would refuse.

THE SHAPE THAT WORKS
--------------------
Anchor on the target, derive the stop:

    target = max(tp_atr * ATR, fee_mult * round_trip * price)
    stop   = target / rr

The target always clears the fee wall, the RR is exactly `rr` (>= 2.0 by
default, so the filter accepts), and the stop is as wide as the target
requires -- which is also the widest stop the trade can tolerate, so a
symbol whose lot cannot hold that stop is refused here rather than opened
at a size the risk engine just refused (see backtesting.backtest_engine
`_extract_lots`, fixed 2026-11-11).

Because `stop >= fee_floor/2`, BTC (0.34% cap) can never trade and ETH/DOGE/
PAXG can: on those three the geometry is decided by the fee wall and the lot
size, not by ATR. That is a fact about the account, not a tuning choice.
"""

from __future__ import annotations

ROUND_TRIP_FEE = 0.00118

# The engine's own small-account risk at <$10 balance: 5% (LOW), 10% (HIGH).
DEFAULT_BALANCE = 5.0
DEFAULT_RISK_FRACTION = 0.05
DEFAULT_RR = 2.0


def sizeable_stop_fraction(
    symbol,
    price,
    balance=DEFAULT_BALANCE,
    risk_fraction=DEFAULT_RISK_FRACTION,
):
    """Widest stop fraction one whole lot can hold inside the risk budget.

    Mirrors `decision.risk.position_size`: quantity = (balance x risk) /
    stop_distance, rounded DOWN to whole lots. Below one lot nothing is
    executable, so this is the largest stop the account can actually take.
    Returns None when the instrument cannot be inspected.
    """

    from config.instruments import lot_size

    try:
        lot = float(lot_size(symbol))
        price = float(price)
    except (TypeError, ValueError):
        return None
    if lot <= 0 or price <= 0:
        return None
    risk = float(balance) * float(risk_fraction)
    if risk <= 0:
        return None
    return risk / (lot * price)


def anchored_geometry(
    price,
    atr_value,
    *,
    stop_atr,
    tp_atr,
    fee_mult,
    symbol=None,
    rr=DEFAULT_RR,
    balance=DEFAULT_BALANCE,
    risk_fraction=DEFAULT_RISK_FRACTION,
):
    """Return ``(stop_distance, target_distance)`` or None when unserialisable.

    Absolute distances in price units (caller applies the side sign). None
    means "this symbol cannot express this trade at this balance": either
    the required stop is wider than one lot can hold, or the inputs are
    unusable. Callers should drop the signal rather than shrink the target,
    because shrinking it puts the trade back under the fee wall.
    """

    try:
        price = float(price)
        atr_value = float(atr_value)
        rr = float(rr)
    except (TypeError, ValueError):
        return None
    if price <= 0 or atr_value <= 0 or rr < 1.0:
        return None

    floor_distance = price * ROUND_TRIP_FEE * float(fee_mult)
    target = max(float(tp_atr) * atr_value, floor_distance)
    stop = target / rr

    if symbol:
        cap = sizeable_stop_fraction(symbol, price, balance, risk_fraction)
        if cap is None or stop > cap * price:
            return None

    return stop, target


def fit_stop_to_target(
    price,
    target_distance,
    *,
    symbol=None,
    rr=DEFAULT_RR,
    balance=DEFAULT_BALANCE,
    risk_fraction=DEFAULT_RISK_FRACTION,
):
    """Stop distance that makes the RR exactly ``rr``, or None.

    None means the resulting stop is wider than one lot can hold at this
    balance, i.e. the symbol cannot express this trade at $5. Callers drop
    the signal; shrinking the target instead would put it back under the
    fee wall.
    """

    try:
        price = float(price)
        target_distance = float(target_distance)
        rr = float(rr)
    except (TypeError, ValueError):
        return None
    if price <= 0 or target_distance <= 0 or rr < 1.0:
        return None

    stop = target_distance / rr
    if symbol:
        cap = sizeable_stop_fraction(symbol, price, balance, risk_fraction)
        if cap is None or stop > cap * price:
            return None
    return stop
