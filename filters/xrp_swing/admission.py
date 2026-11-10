"""XRP SWING admission policy (2026-11-03).

One symbol, one mode, two strategies — so the rules that decide whether a
signal may be opened live can live in ONE place instead of being spread
across the decision engine, the fee wall and three greps.

What this module owns, and why each rule exists:

1. **Fee share.** Maker/maker on XRPUSD is 0.02% + 0.02% = 0.04% of
   notional. The operator's bar is a fee share below 20%, ideally below
   10%, so the target must clear ``0.04% / 0.10 = 0.40%`` of price before
   a setup is even considered. This is arithmetic, not preference: at a
   0.30% target the fee alone eats 13% of the win, and the measured
   history of this cell is a book that is only green before fees.

2. **Liquidation distance.** At 100x, 1% of adverse price is the whole
   margin. The stop must sit well inside that, or the stop is not the
   exit — the liquidation is. ``max_stop_pct`` halves the exchange's
   margin distance so a wick cannot take the account before the stop.

3. **Admission.** A stretched-but-trending tape is the one setup a
   mean-reversion book must refuse: the fade gets run over.

Everything here is pure (no I/O, no env reads) except the defaults, so a
round can import it and reason about a candidate without running the
engine.
"""

from __future__ import annotations

# Venue rates for this contract (config/instruments.py: maker 0.02%,
# taker 0.05%). Maker-only is the operator's standing order.
MAKER_FEE_RATE = 0.0002
TAKER_FEE_RATE = 0.0005

# Round-trip cost of a maker entry AND a maker exit, as a fraction of
# notional. Used for every fee-share decision below.
MAKER_ROUND_TRIP = 2 * MAKER_FEE_RATE

# Operator thresholds.
MAX_FEE_SHARE = 0.20          # hard bar: never open a trade above this
TARGET_FEE_SHARE = 0.10       # the number we actually design for

# ---------------------------------------------------------------------
# TARGET-DISTANCE FLOOR (measured 2026-11-03)
# ---------------------------------------------------------------------
# decision_engine._target_distance_floor derives its minimum target from
# the fee wall assuming a TAKER exit and maker-fill probability 0, which
# is 0.118% / 0.25 = 0.472% of price. That assumption is wrong for this
# book and measurably so: a round with TP 0.50-0.60% traded normally
# while TP 0.40-0.45% produced ZERO trades -- every candidate died on
# `gate_tp_distance_floor`, not on the market.
#
# This book is maker on BOTH legs with a rest fill (AEGIS_BACKTEST_ENTRY
# _LEG=rest, MAKER_FILL_PROBABILITY=1.0), so its real round trip is
# 0.04%, and the same 25%-of-target budget gives
#
#     0.04% / 0.25 = 0.16% of price
#
# Setting this as AEGIS_TP_FLOOR_XRPUSD keeps the economic rule (a target
# must be able to pay for itself) while pricing the fee schedule this
# book actually pays. It is a floor, not a target: every configuration
# tested still used TP 0.50% or wider.
HONEST_TP_FLOOR = MAKER_ROUND_TRIP / 0.25   # 0.16%

# XRP contract geometry (config/instruments.py).
LOT_SIZE = 1.0                # 1 lot = 1 XRP
TICK_SIZE = 0.0001
MAX_LEVERAGE = 100.0

# Fraction of the margin distance a stop may use. At 100x the margin is
# 1% of notional; 0.5 leaves half of it as headroom for fees, funding and
# a wick that runs past the stop on the way to the liquidation.
LIQUIDATION_STOP_SHARE = 0.5


def min_target_pct(max_fee_share: float = TARGET_FEE_SHARE) -> float:
    """Smallest target (as a fraction of price) that meets a fee bar."""

    if max_fee_share <= 0:
        raise ValueError("max_fee_share must be positive")
    return MAKER_ROUND_TRIP / max_fee_share


def honest_tp_floor() -> float:
    """Target-distance floor for a maker/maker book (see HONEST_TP_FLOOR)."""

    return HONEST_TP_FLOOR


def fee_share(target_pct: float) -> float:
    """Round-trip fee as a share of the target move."""

    if target_pct <= 0:
        return float("inf")
    return MAKER_ROUND_TRIP / target_pct


def max_stop_pct(
    leverage: float = MAX_LEVERAGE,
    share: float = LIQUIDATION_STOP_SHARE,
) -> float:
    """Widest stop that still leaves the liquidation far away."""

    if leverage <= 0:
        raise ValueError("leverage must be positive")
    return share / leverage


def liquidation_pct(leverage: float = MAX_LEVERAGE) -> float:
    """Adverse move that consumes the margin (fees excluded)."""

    return 1.0 / leverage


def round_to_tick(price: float, tick: float = TICK_SIZE) -> float:
    """Snap a price to the contract's tick, toward zero risk."""

    if tick <= 0:
        return float(price)
    return round(round(float(price) / tick) * tick, 8)


def admit(
    side,
    entry,
    take_profit,
    stop_loss,
    leverage: float = MAX_LEVERAGE,
    adx=None,
    max_adx: float = 26.0,
    stretch_atr=None,
    min_stretch_atr: float = 1.4,
    max_fee_share: float = MAX_FEE_SHARE,
    min_target_fee_share: float = TARGET_FEE_SHARE,
):
    """Decide whether a signal may be opened.

    Returns ``(allowed, reasons)`` where ``reasons`` names every rule the
    setup failed, so a rejected candidate is explainable in the funnel
    instead of silently missing.
    """

    reasons = []

    side = str(side or "").upper()
    if side not in ("BUY", "SELL"):
        return False, ["side unavailable"]

    try:
        entry = float(entry)
        take_profit = float(take_profit)
        stop_loss = float(stop_loss)
    except (TypeError, ValueError):
        return False, ["geometry unavailable"]

    if entry <= 0:
        return False, ["entry unavailable"]

    tp_pct = abs(take_profit - entry) / entry
    sl_pct = abs(entry - stop_loss) / entry

    if tp_pct <= 0:
        reasons.append("target on the wrong side of entry")
    if sl_pct <= 0:
        reasons.append("stop on the wrong side of entry")

    # 1. Fee share — the bar that actually kills small targets.
    share = fee_share(tp_pct)
    if share > max_fee_share:
        reasons.append(
            f"fee share {share:.1%} above {max_fee_share:.0%}"
        )
    elif share > min_target_fee_share:
        # Allowed, but this is the band the campaign is trying to leave.
        pass

    # 2. Liquidation distance.
    widest = max_stop_pct(leverage)
    if sl_pct > widest:
        reasons.append(
            f"stop {sl_pct:.2%} beyond {widest:.2%} at {leverage:.0f}x"
        )

    # 3. Tape: never fade a directional move.
    if adx is not None and max_adx is not None:
        try:
            if float(adx) >= float(max_adx):
                reasons.append(
                    f"tape trending (ADX {float(adx):.0f} >= {max_adx:.0f})"
                )
        except (TypeError, ValueError):
            pass

    # 4. Location: a shallow stretch is noise, not an edge.
    if stretch_atr is not None and min_stretch_atr:
        try:
            if abs(float(stretch_atr)) < float(min_stretch_atr):
                reasons.append(
                    f"stretch {abs(float(stretch_atr)):.2f} ATR "
                    f"below {min_stretch_atr:.1f}"
                )
        except (TypeError, ValueError):
            pass

    return (not reasons), reasons


def lots_for_balance(balance, small_lots: int = 10, large_lots: int = 40,
                     threshold: float = 5.0) -> int:
    """The operator's size ladder: 10 lots until the balance reaches the
    threshold, 40 lots after it.

    Returned as whole exchange lots (1 lot = 1 XRP on this contract).
    """

    try:
        balance = float(balance)
    except (TypeError, ValueError):
        return small_lots
    return large_lots if balance >= threshold else small_lots


def max_affordable_lots(
    balance,
    price,
    leverage: float = MAX_LEVERAGE,
    margin_cap: float = 1.0,
):
    """Lots whose margin fits the balance at the given leverage.

    ``margin_cap`` is the share of the balance that may be posted as
    margin (1.0 = the whole account). Returns 0 when even one lot does
    not fit.
    """

    try:
        balance = float(balance)
        price = float(price)
    except (TypeError, ValueError):
        return 0

    if price <= 0 or leverage <= 0 or balance <= 0:
        return 0

    notional = balance * leverage * margin_cap
    return int(notional // (price * LOT_SIZE))


__all__ = [
    "MAKER_FEE_RATE",
    "TAKER_FEE_RATE",
    "MAKER_ROUND_TRIP",
    "MAX_FEE_SHARE",
    "TARGET_FEE_SHARE",
    "LOT_SIZE",
    "TICK_SIZE",
    "MAX_LEVERAGE",
    "admit",
    "fee_share",
    "liquidation_pct",
    "lots_for_balance",
    "max_affordable_lots",
    "max_stop_pct",
    "min_target_pct",
    "round_to_tick",
    "honest_tp_floor",
    "HONEST_TP_FLOOR",
]
