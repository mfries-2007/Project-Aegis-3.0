"""
Scalp fee-wall geometry — docs/SCALP_FEE_REDESIGN.md (2026-09-20).

At Delta India taker-taker fees (0.05% + 18% GST, both sides = 0.118%
round trip), a 1m scalp whose stop sits 0.03-0.07% from entry pays
1.5-4x the entire stop distance in fees before any edge can express
itself; with-fee expectancy is negative at every SL/TP combination in
the 0.25-4R sweep (tools/fee_geometry_model.py).

The redesign re-anchors SCALP geometry to the 5m chart while keeping
1m entry triggers:

- SL distance = SCALP_STOP_ATR_MULT x ATR14 computed on 5m-aggregated
  candles (~0.45-0.55% of notional on ETH at current volatility)
- TP = SCALP_TP_R x risk (3R; fee share of a win drops to ~8-11%)

SWING mode keeps the existing 1m adaptive path (adaptive_stop.py /
adaptive_target.py) unchanged — its wider geometry already clears the
wall. When the 1m window is too short to build 5m ATR14, the caller
falls back to the 1m path rather than refusing to trade.
"""

import math

from decision.risk.fee_wall import min_stop_fraction
from indicators.atr import atr as atr14

SCALP_STOP_ATR_MULT = 2.2
SCALP_TP_R = 3.0

# Granularity the derived floor is rounded UP to. See _round_up().
STOP_FLOOR_DECIMALS = 4


def _round_up(value, decimals=STOP_FLOOR_DECIMALS):
    """Round a stop fraction UP to a whole 0.01% of price.

    Never down. A stop placed at exactly the floor leaves
    ``clears_fee_wall`` comparing floats at equality, where a
    one-ulp overshoot reads as "over the wall" and refuses the very
    trade the clamp exists to save. Rounding up keeps the clamp
    strictly on the paying side of the boundary.
    """
    step = 10.0 ** decimals
    return math.ceil(float(value) * step) / step


# The stop floor that makes the fee wall unbreachable by construction:
# fee_share = 2 x TAKER(0.059%) x entry / stop <= 0.25  =>
# stop >= 0.00472 x entry.
#
# DERIVED, NOT HARDCODED (2026-10-03). This used to be the literal
# 0.0048 written here, which was a second, hand-copied copy of
# decision/risk/fee_wall.py's arithmetic. The two could disagree, and
# they did in the only direction that matters: 0.48% is wider than the
# 0.472% the wall actually requires, so every quiet-regime scalp paid a
# wider stop than its own fee schedule required — and a fee tier
# (AEGIS_FEE_DISCOUNT, or Delta changing the tier) would have moved
# the wall while this constant silently stayed put, admitting trades
# the wall no longer cleared or padding stops the tier had already
# paid for. It now resolves from the wall itself, so the floor scales
# with the fee tier by construction. At Delta's list tier the derived
# value is still 0.0048, so no stop on disk moves.
#
# MAKER-AWARE: this clamp is the ONE place the maker lever actually
# moves the stop distance. The wall itself (fee_wall.py) only REFUSES
# geometry; every scalp stop here is clamped UP to this floor before
# the wall ever sees it, so a maker-aware wall over a taker-clamped
# floor admits nothing at all — measured: 662 of 662 recorded trades
# already sit above the taker floor, min 0.4743%.
#
# Kept as a module constant because the swing twin, three strategy
# modules and tests/test_swing_geometry.py all read it by name. It is
# the import-time value only: scalp_stop_loss() re-derives per call,
# so a tier change takes effect without a restart. The leg-aware value
# is available per call via ``min_stop_fraction``; pass it in rather
# than editing this line.


def stop_fraction_floor(entry_leg="taker", maker_fill_probability=0.0,
                        symbol=None, exit_leg=None):
    """The stop floor for the entry leg this candidate will actually use.

    Resolves decision/risk/fee_wall.min_stop_fraction and rounds it UP
    (see _round_up). Defaults to the taker floor, so every existing
    caller that omits the argument produces the stop it produced before.
    A rest entry at fill probability p widens the tradable set:

        p=0.0 -> 0.0048   (taker/taker, unchanged)
        p=1.0 -> 0.0034   (maker entry, taker exit)

    The maker value is the EXPECTED round trip, not 2 x maker: the
    exit leg stays taker and a rest that gets crossed is taken at
    taker. See decision/risk/fee_wall.py for the full argument.
    """
    return _round_up(
        min_stop_fraction(
            symbol,
            entry_leg=entry_leg,
            maker_fill_probability=maker_fill_probability,
            exit_leg=exit_leg,
        )
    )


# The taker floor, resolved from the wall at import time for the
# readers that want a named constant. scalp_stop_loss() calls
# stop_fraction_floor() per decision instead.
MIN_VIABLE_STOP_FRACTION = stop_fraction_floor()

# ATR14 on the 5m aggregate needs 15 buckets = 75 one-minute candles.
SCALP_MIN_1M_CANDLES = 75

BUCKET_SECONDS = 5 * 60


def aggregate_5m_candles(candles):
    """
    Merge one-minute candles into aligned 5m OHLC buckets.

    Buckets align on epoch time (time - time % 300), so the aggregate
    matches the exchange's own 5m boundaries. Input order is preserved
    per bucket; the output is chronological. A partial trailing bucket
    (fewer than 5 one-minute candles) is still emitted — the ATR over
    many buckets tolerates one short bucket, and the live feed ends at
    "now" more often than not.

    (A numpy reduceat kernel was measured SLOWER than this loop —
    per-candle field extraction dominates, 0.6x on 2026-09-22 — so the
    loop stays. The real lever, noted for the next pass: the backtest
    engine already precomputes per-run 5m/15m agg tables
    (_aggregate_candles); threading those into scalp_levels instead of
    re-bucketing the 1m window per decision removes the call entirely.)
    """
    buckets = {}
    for candle in candles or []:
        if not isinstance(candle, dict):
            continue
        time = candle.get("time")
        if time is None:
            continue
        key = int(time) // BUCKET_SECONDS
        bucket = buckets.get(key)
        if bucket is None:
            buckets[key] = {
                "time": key * BUCKET_SECONDS,
                "open": candle.get("open"),
                "high": candle.get("high"),
                "low": candle.get("low"),
                "close": candle.get("close"),
                "volume": candle.get("volume") or 0,
            }
            continue
        bucket["high"] = max(bucket["high"], candle.get("high"))
        bucket["low"] = min(bucket["low"], candle.get("low"))
        bucket["close"] = candle.get("close")
        bucket["volume"] = bucket["volume"] + (candle.get("volume") or 0)
    return [buckets[key] for key in sorted(buckets)]


def atr_5m(candles, precomputed=None):
    """
    ATR14 of the 5m aggregate of a 1m candle window; None when the
    window is too short for a meaningful 5m ATR.

    `precomputed`: an already-aggregated 5m bucket list (the backtest
    engine builds one per candle for its HTF summaries). When given,
    the per-decision re-bucketing of the 1m window is skipped — it was
    5.5s of the 2026-09-23 profile (~13% of the run) rebuilding the
    exact same buckets. Callers who don't have one pass nothing and
    get the original behavior.
    """
    buckets = precomputed if precomputed is not None else aggregate_5m_candles(candles)
    if len(buckets) < 15:
        return None
    return atr14(buckets, 14)


def scalp_stop_loss(side, entry, atr_5m, min_stop_fraction=None):
    """SL = entry -/+ max(SCALP_STOP_ATR_MULT x 5m ATR, fee-wall floor).

    Round-8 autopsy (2026-10-02): at BTC's low-vol regimes the pure
    ATR stop (~0.26% of price) landed BELOW the 0.47% fee-wall floor —
    the engine produced geometry it then refused, and 801 of 1,207
    strategy fires died on the gate. Clamping here makes every scalp
    candidate viable BY CONSTRUCTION: quiet regimes get the fee-floor
    stop, volatile regimes keep the wider ATR stop.

    ``min_stop_fraction`` overrides the floor for a maker entry; None
    (the default) re-derives the taker floor from
    decision/risk/fee_wall on every call, so the clamp tracks the
    configured fee tier instead of a stale literal.
    """
    if atr_5m is None:
        return None
    floor = (
        stop_fraction_floor()
        if min_stop_fraction is None
        else float(min_stop_fraction)
    )
    distance = max(
        atr_5m * SCALP_STOP_ATR_MULT,
        entry * floor,
    )
    if side == "BUY":
        return entry - distance
    return entry + distance


def scalp_take_profit(side, entry, stop):
    """TP = SCALP_TP_R x risk, the 5m mini-swing target."""
    if stop is None:
        return None
    risk = abs(entry - stop)
    if side == "BUY":
        return entry + risk * SCALP_TP_R
    return entry - risk * SCALP_TP_R


def scalp_levels(side, entry, candles, precomputed_5m=None,
                 min_stop_fraction=None):
    """
    Full scalp SL/TP pair from a 1m candle window.

    Returns (stop_loss, take_profit, atr_5m). (None, None, None) when
    the window is too short for 5m ATR14 — the caller falls back to the
    1m adaptive path instead of refusing to trade.

    `precomputed_5m` skips re-aggregating the 1m window when the caller
    already holds the 5m buckets (backtest engine hot path).
    """
    value = atr_5m(candles, precomputed=precomputed_5m)
    if value is None:
        return None, None, None
    stop = scalp_stop_loss(
        side, entry, value, min_stop_fraction=min_stop_fraction
    )
    return stop, scalp_take_profit(side, entry, stop), value
