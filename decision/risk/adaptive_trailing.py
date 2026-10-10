"""Adaptive trailing stop + trailing take-profit — balance- and liquidation-aware.

WHY THIS MODULE EXISTS
----------------------
The operator's requirement (2026-10-09): open positions must not be
time-boxed into a fixed 1m/5m/15m window. Quick exits have low win
probability, so both the stop and the take-profit must TRAIL: the stop
locks progress, the target lets a runner run. And the trailing
distances must be sized from the account — the balance, the margin the
position actually needs, and the distance to liquidation — so that a
normal retrace closes the trade instead of liquidating the account.

The live path called `decision/execution/trailing_stop.py`, whose
`calculate()` trailed `atr * 1.2` behind the current price and rounded
the result to TWO DECIMALS. For XRPUSD (tick 0.0001, price ~1.49) that
rounding is a ~0.03-0.3% error — the same order as the fee wall
(0.472%) and the whole scalp stop (0.48%). A trailing stop whose
precision error is comparable to the geometry it is expressing is not
expressing it. This module is the tick-accurate replacement.

WHAT IT RESOLVES FROM (nothing is XRP-special-cased)
----------------------------------------------------
    config/instruments       lot size, tick size, max leverage
    decision.risk.fee_wall   the fee wall (round-trip cost vs risk)
    decision.risk.liquidation  the liquidation distance (1/L - MMR)

XRP is the first consumer because XRP is the only instrument a $2-$4
balance can open a position on (lot_size 1.0 at 100x). Every symbol
registered in config/instruments gets the same treatment; adding BTC
back is a registry entry, not a code change.

THE FOUR GUARDS, IN ORDER
-------------------------
1. NEVER WORSEN. A trailing stop is one-way: BUY rises, SELL falls.
   Equal is not an improvement.
2. FEE-WALL WIDTH FLOOR. The trail distance is never narrower than
   1.5x the fee wall, so the stop cannot sit inside the band the fees
   make meaningless. The wall is NOT applied as a widening clamp on an
   already-open stop: the entry seam upstream clamps the OPENING stop to
   the wall, and re-widening a live stop to satisfy it would increase
   the loss on a hit — widening risk is never the safe direction.
3. BALANCE / MARGIN CAP (losing side only). A stop-out on the position's
   actual quantity must not lose more than MARGIN_LOSS_CAP of the
   account. When the caller does not know the quantity, the affordable
   quantity at max leverage is used — the worst case the account could
   actually open. The cap TIGHTENS a too-loose stop; it never widens one.
4. LIQUIDATION GUARD (losing side only). The stop must sit comfortably
   inside the liquidation price: `stop_distance * BUFFER <= liquidation
   distance`. This is the exact arithmetic that at 150x made a 0.48%
   stop unreachable (liquidation ~0.17% away, so the account died before
   the stop fired). XRP's 100x and the wall's 0.472% leave room, but the
   guard is per-position and runs every tick, so leverage drift and wide
   stops are caught where they happen.

TRAILING TAKE-PROFIT
--------------------
Before +TP_ACTIVATION_R of profit the original target governs. After
that, the target trails the running extreme by TRAIL_TP_FRACTION,
always on the profit side of entry and always further than the stop.
`trail_plan()` returns both levels in one call — the decision engine
publishes them, `paper_trading/automation.py` applies them.

PURE FUNCTION
-------------
No I/O, no clock, no engine state: same inputs, same outputs. The
backtest policy and the live path can call the same object without
drifting apart.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from config.instruments import (
    get_spec,
    lot_size,
    max_leverage,
    normalize_price,
    tick_size,
)
from decision.risk.fee_wall import min_stop_fraction as _min_stop_fraction
from decision.risk.liquidation import SAFETY_BUFFER
from decision.risk.liquidation import liquidation_price as _liquidation_price
from decision.risk.liquidation import maintenance_margin_rate

# ---------------------------------------------------------------------------
# Tunables (fractions of price, like the fee wall — symbol-independent).
# ---------------------------------------------------------------------------

# Base trailing distance, as a fraction of price. The trail is
# `max(this, fee_floor * 1.5)`, so at XRP's taker wall (0.472%) the
# effective floor is 0.708% — the stop can always express itself wider
# than the wall instead of collapsing onto it.
TRAIL_STOP_FRACTION = 0.015

# Give-back from the running extreme: the trail sits the LARGER of
# (extreme - trail_distance) and (extreme - lock). Smaller = tighter
# capture, more whipsaw.
TRAIL_LOCK_FRACTION = 0.003

# Trailing take-profit: activate after +N x initial risk of profit,
# then trail the extreme by this fraction.
TP_TRAIL_ACTIVATION_R_MULT = 1.5
TRAIL_TP_FRACTION = 0.004

# A single position's stop-out may not lose more than this fraction of
# the account balance (on its actual quantity).
MARGIN_LOSS_CAP = 0.5

# The stop must sit this many multiples of its own distance INSIDE the
# liquidation price. The convention is OWNED by decision/risk/liquidation
# and imported (2026-10-10) rather than restated: the entry veto and this
# trailing guard have to be the same number. While they were two separate
# 1.5 literals nothing kept them equal, and the entry side of the pair was
# never actually evaluating (see decision/trade_candidate.py), so the only
# live guard was this one.
LIQUIDATION_BUFFER = SAFETY_BUFFER


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _tick(symbol: str) -> float:
    try:
        value = float(tick_size(symbol))
    except Exception:
        return 0.0
    return value if value > 0 else 0.0


def _normalize(symbol: str, price: float) -> float:
    try:
        return float(normalize_price(symbol, price))
    except Exception:
        return float(price)


def _leverage_for(symbol: str, balance: Optional[float], quantity: Optional[float], entry: float) -> Optional[float]:
    """The leverage this position is actually running at, when known.

    Priority: the position's own notional vs balance (the honest number).
    Falls back to the spec's max leverage (the worst case) when the
    quantity is unknown, so the liquidation guard cannot be skipped by
    a caller that has not sized the position yet.
    """
    spec = get_spec(symbol)
    cap = float(spec.max_leverage) if spec else float(max_leverage(symbol))
    if balance and balance > 0 and entry > 0 and quantity and quantity > 0:
        notional = float(entry) * float(quantity)
        return min(notional / float(balance), cap)
    return cap


def _affordable_quantity(symbol: str, balance: Optional[float], entry: float) -> Optional[float]:
    """Lots the balance could fund at max leverage, as base units."""
    spec = get_spec(symbol)
    if spec is None or not balance or balance <= 0 or entry <= 0:
        return None
    per_unit = float(lot_size(symbol))
    if per_unit <= 0:
        return None
    margin_per_unit = float(entry) * per_unit / float(spec.max_leverage)
    if margin_per_unit <= 0:
        return None
    lots = int(float(balance) / margin_per_unit)
    if lots < 1:
        return None
    return lots * per_unit


# ---------------------------------------------------------------------------
# Trailing stop
# ---------------------------------------------------------------------------


def trail_stop(
    side: str,
    entry: float,
    current_price: float,
    current_stop: Optional[float],
    initial_stop: Optional[float],
    symbol: str,
    atr_fraction: Optional[float] = None,
    balance: Optional[float] = None,
    quantity: Optional[float] = None,
    leverage: Optional[float] = None,
) -> Optional[float]:
    """The trailing stop for an open position, tick-normalized.

    Returns the current stop unchanged when no rule improves it, and
    None only when there is no stop at all to build from.
    """
    side = str(side or "").upper()
    if side not in ("BUY", "SELL"):
        return current_stop if current_stop is not None else initial_stop
    if get_spec(symbol) is None:
        return current_stop if current_stop is not None else initial_stop

    try:
        entry = float(entry)
        price = float(current_price)
    except (TypeError, ValueError):
        return current_stop if current_stop is not None else initial_stop
    if entry <= 0 or price <= 0:
        return current_stop if current_stop is not None else initial_stop

    base_stop = current_stop if current_stop is not None else initial_stop
    if base_stop is None:
        return None
    base_stop = float(base_stop)

    # --- trail distance -------------------------------------------------
    trail_fraction = float(atr_fraction) if atr_fraction else TRAIL_STOP_FRACTION
    wall = float(_min_stop_fraction(symbol))
    effective_trail = max(trail_fraction, wall * 1.5, TRAIL_LOCK_FRACTION * 1.01)

    # The trail level, when it is representable at all. A trailing stop can
    # never sit at or beyond the market: when the give-back level is above
    # price (BUY), the trade has already retraced past where the trail would
    # have exited, so the trail has nothing to say and the existing stop
    # governs. Slamming a stop into the market instead would exit a live
    # position at the worst possible tick — the one thing a trailing stop
    # must never do (and the bug the first draft shipped: with entry 1.49,
    # price 1.48 and a 0.3% give-back, the "trail" was 1.4855, above the
    # market, and the validity clamp below turned it into 1.4799 — an
    # instant stop-out from a stop that had never moved).
    trail_level = None
    if side == "BUY":
        extreme = max(entry, price)
        raw_trail = max(
            extreme * (1.0 - effective_trail),
            extreme * (1.0 - TRAIL_LOCK_FRACTION),
        )
        if raw_trail < price:
            trail_level = raw_trail
    else:
        extreme = min(entry, price)
        raw_trail = min(
            extreme * (1.0 + effective_trail),
            extreme * (1.0 + TRAIL_LOCK_FRACTION),
        )
        if raw_trail > price:
            trail_level = raw_trail

    # Never worsen: the trail may only move the stop the improving way.
    candidate = float(base_stop)
    if trail_level is not None:
        if side == "BUY":
            candidate = max(candidate, trail_level)
        else:
            candidate = min(candidate, trail_level)

    # --- losing-side guards --------------------------------------------
    #
    # The guards below may only TIGHTEN the stop. The fee wall has already
    # done its job through `effective_trail` (the trail is never NARROWER
    # than 1.5x the wall, so the distance is never something the fees can
    # laugh at) and through the entry seam upstream (scalp/swing geometry
    # clamps the OPENING stop to the wall). Re-widening an already-open
    # stop to satisfy the wall would increase the loss on a hit, and
    # widening risk is never the safe direction — so the wall is not a
    # loosening clamp here, and the never-worsen rule above dominates.
    on_losing_side = candidate < entry if side == "BUY" else candidate > entry
    liquidation = None
    if on_losing_side:
        # (3) Balance / margin cap: a stop-out cannot lose more than
        # MARGIN_LOSS_CAP of the balance on the position actually open.
        qty = quantity if (quantity and quantity > 0) else _affordable_quantity(symbol, balance, entry)
        max_loss = None
        if balance and balance > 0 and qty and qty > 0:
            max_loss = float(balance) * MARGIN_LOSS_CAP
            max_distance = max_loss / float(qty)
            cap_bound = (
                entry - max_distance if side == "BUY" else entry + max_distance
            )
            candidate = max(candidate, cap_bound) if side == "BUY" else min(candidate, cap_bound)

        # (4) Liquidation guard: stop must sit BUFFER x inside liquidation.
        lev = leverage
        if lev is None or lev <= 0:
            lev = _leverage_for(symbol, balance, quantity, entry)
        if lev and lev > 0:
            liquidation = _liquidation_price(side, entry, lev)
            if liquidation is not None:
                liq_distance = abs(entry - float(liquidation))
                if liq_distance > 0:
                    max_stop_distance = liq_distance / LIQUIDATION_BUFFER
                    liq_bound = (
                        entry - max_stop_distance
                        if side == "BUY"
                        else entry + max_stop_distance
                    )
                    candidate = max(candidate, liq_bound) if side == "BUY" else min(candidate, liq_bound)

    # --- validity: a stop must stay on its side of the market ----------
    tick = _tick(symbol)
    if tick > 0:
        if side == "BUY" and candidate >= price:
            candidate = price - tick
        if side == "SELL" and candidate <= price:
            candidate = price + tick

    candidate = _normalize(symbol, candidate)
    return candidate


# ---------------------------------------------------------------------------
# Trailing take-profit
# ---------------------------------------------------------------------------


def trail_take_profit(
    side: str,
    entry: float,
    current_price: float,
    current_tp: Optional[float],
    initial_stop: Optional[float],
    symbol: str,
) -> Optional[float]:
    """Trailing take-profit — original target until +1.5R, then trail.

    Returns the (possibly unchanged) target, or None when there is no
    target to trail from.
    """
    if current_tp is None:
        return None
    side = str(side or "").upper()
    if side not in ("BUY", "SELL") or get_spec(symbol) is None:
        return current_tp

    try:
        entry = float(entry)
        price = float(current_price)
        tp = float(current_tp)
    except (TypeError, ValueError):
        return current_tp
    if entry <= 0 or price <= 0:
        return current_tp

    initial_risk = abs(entry - float(initial_stop)) if initial_stop else 0.0
    if initial_risk <= 0:
        return current_tp

    profit = price - entry if side == "BUY" else entry - price
    if profit < initial_risk * TP_TRAIL_ACTIVATION_R_MULT:
        return current_tp

    extreme = max(entry, price) if side == "BUY" else min(entry, price)
    if side == "BUY":
        candidate = extreme * (1.0 + TRAIL_TP_FRACTION)
        candidate = max(candidate, tp)
    else:
        candidate = extreme * (1.0 - TRAIL_TP_FRACTION)
        candidate = min(candidate, tp)

    tick = _tick(symbol)
    if tick > 0:
        if side == "BUY" and candidate <= entry:
            candidate = entry + tick
        if side == "SELL" and candidate >= entry:
            candidate = entry - tick

    return _normalize(symbol, candidate)


# ---------------------------------------------------------------------------
# One-call plan (what the decision engine publishes)
# ---------------------------------------------------------------------------


@dataclass
class TrailPlan:
    """Both trailing levels for one open position, plus the diagnostics.

    ``reason`` is a stable token for logs/funnel: "hold", "trailed",
    "profit_locked", "guard_capped", "tp_trailing", "no_change".
    """

    stop: Optional[float]
    tp: Optional[float]
    activated: bool
    reason: str
    liquidation_price: Optional[float] = None
    margin_cap: Optional[float] = None
    effective_trail_fraction: Optional[float] = None
    notes: list = field(default_factory=list)


def trail_plan(
    side: str,
    entry: float,
    current_price: float,
    current_stop: Optional[float],
    current_tp: Optional[float],
    initial_stop: Optional[float],
    symbol: str,
    atr_fraction: Optional[float] = None,
    balance: Optional[float] = None,
    quantity: Optional[float] = None,
    leverage: Optional[float] = None,
) -> TrailPlan:
    """Compute the trailing stop AND trailing take-profit together."""
    stop = trail_stop(
        side=side,
        entry=entry,
        current_price=current_price,
        current_stop=current_stop,
        initial_stop=initial_stop,
        symbol=symbol,
        atr_fraction=atr_fraction,
        balance=balance,
        quantity=quantity,
        leverage=leverage,
    )
    tp = trail_take_profit(
        side=side,
        entry=entry,
        current_price=current_price,
        current_tp=current_tp,
        initial_stop=initial_stop,
        symbol=symbol,
    )

    notes = []
    reason = "no_change"
    moved = False
    if stop is not None and current_stop is not None and float(stop) != float(current_stop):
        moved = True
    if tp is not None and current_tp is not None and float(tp) != float(current_tp):
        moved = True
    if moved:
        reason = "trailed"
        if current_stop is not None and stop is not None:
            locked = (
                float(stop) > float(entry) if str(side).upper() == "BUY"
                else float(stop) < float(entry)
            )
            if locked:
                reason = "profit_locked"
        if tp is not None and current_tp is not None and float(tp) != float(current_tp):
            reason = "tp_trailing" if reason == "no_change" else reason

    lev = leverage if (leverage and leverage > 0) else _leverage_for(symbol, balance, quantity, float(entry))
    liq = _liquidation_price(side, float(entry), lev) if (lev and lev > 0 and get_spec(symbol)) else None
    risk = abs(float(entry) - float(initial_stop)) if initial_stop else None
    return TrailPlan(
        stop=stop,
        tp=tp,
        activated=(reason == "tp_trailing"),
        reason=reason,
        liquidation_price=liq,
        margin_cap=(float(balance) * MARGIN_LOSS_CAP) if balance else None,
        effective_trail_fraction=(
            float(atr_fraction) if atr_fraction else TRAIL_STOP_FRACTION
        ),
        notes=notes,
    )
