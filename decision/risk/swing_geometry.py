"""
Swing fee-wall geometry — 2026-09-20 round evidence.

The 2026-09-20 4-launcher round showed SWING mode dying to its own stop
geometry: stops anchored to 1m ATR14 x 1.8-2.5 put ~0.28% of notional at
risk on a multi-hour thesis, so 361 of 561 BTC swing trades stopped out
within 15 minutes (15.5% win rate) and round-trip fees (~42% of the risk
distance per trade) dwarfed the 2.5R edge (27.5% win rate needs 28.6% to
break even BEFORE fees). Gross was -3.26 while fees were -46.80.

This module re-anchors SWING risk to the 15m chart, mirroring the SCALP
5m redesign in scalp_geometry.py:

- SL distance = SWING_STOP_ATR_MULT x ATR14 computed on 15m-aggregated
  candles (~4x the 1m stop distance, fee share drops to ~10-15%)
- TP = SWING_TP_R x risk (2.5R — the existing adaptive_take_profit
  multiple, so ONLY the stop anchor changes)

When the 1m window is too short to build 15m ATR14, the caller falls back
to the 1m adaptive path for backtest warm-up continuity; live refuses the
1m fallback (same policy as the scalp redesign).
"""

from indicators.atr import atr as atr14

SWING_STOP_ATR_MULT = 2.0
SWING_TP_R = 2.5

# Fee-wall floor, same math as scalp_geometry.MIN_VIABLE_STOP_FRACTION:
# 2 x 0.059% taker / stop_fraction <= 0.25 => stop >= 0.472% of price.
# Round-8 autopsy: 487 of 952 swing fires died on the fee wall in an
# 8k-candle probe because the 15m-ATR stop contracted below the wall in
# quiet regimes. Same viability-by-construction clamp as scalp.
MIN_VIABLE_STOP_FRACTION = 0.0048

# ATR14 on the 15m aggregate needs 15 buckets = 225 one-minute candles.
SWING_MIN_1M_CANDLES = 225

BUCKET_SECONDS = 15 * 60


def aggregate_15m_candles(candles):
    """
    Merge one-minute candles into aligned 15m OHLC buckets.

    Buckets align on epoch time (time - time % 900), so the aggregate
    matches the exchange's own 15m boundaries. Same merge semantics as
    scalp_geometry.aggregate_5m_candles (kept separate so the tested 5m
    module is untouched): a partial trailing bucket is still emitted.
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


def atr_15m(candles, precomputed=None):
    """
    ATR14 of the 15m aggregate of a 1m candle window; None when the
    window is too short for a meaningful 15m ATR.

    `precomputed`: engine-built 15m buckets (see scalp_geometry.atr_5m
    for the measured rationale — same double-build disease, 15m side).
    """
    buckets = precomputed if precomputed is not None else aggregate_15m_candles(candles)
    if len(buckets) < 15:
        return None
    return atr14(buckets, 14)


def swing_stop_loss(side, entry, atr_15m_value):
    """SL = entry -/+ max(SWING_STOP_ATR_MULT x 15m ATR, fee-wall floor).

    The same viability-by-construction clamp as the scalp geometry:
    quiet regimes get the fee-floor stop instead of producing geometry
    the decision layer then refuses (round-8 funnel: 487/952 fires).
    """
    if atr_15m_value is None:
        return None
    distance = max(
        atr_15m_value * SWING_STOP_ATR_MULT,
        entry * MIN_VIABLE_STOP_FRACTION,
    )
    if side == "BUY":
        return entry - distance
    return entry + distance


def swing_take_profit(side, entry, stop):
    """TP = SWING_TP_R x risk, matching the existing 2.5R swing target."""
    if stop is None:
        return None
    risk = abs(entry - stop)
    if side == "BUY":
        return entry + risk * SWING_TP_R
    return entry - risk * SWING_TP_R


def swing_levels(side, entry, candles, precomputed_15m=None):
    """
    Full swing SL/TP pair from a 1m candle window.

    Returns (stop_loss, take_profit, atr_15m). (None, None, None) when
    the window is too short for 15m ATR14 — the caller falls back to the
    1m adaptive path in backtests and refuses the trade live.

    `precomputed_15m` skips re-aggregating the 1m window when the
    caller already holds the 15m buckets (backtest engine hot path).
    """
    value = atr_15m(candles, precomputed=precomputed_15m)
    if value is None:
        return None, None, None
    stop = swing_stop_loss(side, entry, value)
    target = swing_take_profit(side, entry, stop)
    return stop, target, value
