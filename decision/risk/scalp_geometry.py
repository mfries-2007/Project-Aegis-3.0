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

from indicators.atr import atr as atr14

SCALP_STOP_ATR_MULT = 2.2
SCALP_TP_R = 3.0

# The stop floor that makes the fee wall unbreachable by construction:
# fee_share = 2 x TAKER(0.059%) x entry / stop <= 0.25  =>
# stop >= 0.00472 x entry (round up to 0.48%). Mirrors
# decision/risk/fee_wall.py math; if FEE_TO_RISK_MAX or the taker tier
# changes, recompute here.
MIN_VIABLE_STOP_FRACTION = 0.0048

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


def scalp_stop_loss(side, entry, atr_5m):
    """SL = entry -/+ max(SCALP_STOP_ATR_MULT x 5m ATR, fee-wall floor).

    Round-8 autopsy (2026-10-02): at BTC's low-vol regimes the pure
    ATR stop (~0.26% of price) landed BELOW the 0.47% fee-wall floor —
    the engine produced geometry it then refused, and 801 of 1,207
    strategy fires died on the gate. Clamping here makes every scalp
    candidate viable BY CONSTRUCTION: quiet regimes get the fee-floor
    stop, volatile regimes keep the wider ATR stop.
    """
    if atr_5m is None:
        return None
    distance = max(
        atr_5m * SCALP_STOP_ATR_MULT,
        entry * MIN_VIABLE_STOP_FRACTION,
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


def scalp_levels(side, entry, candles, precomputed_5m=None):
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
    stop = scalp_stop_loss(side, entry, value)
    return stop, scalp_take_profit(side, entry, stop), value
