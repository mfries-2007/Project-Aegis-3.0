"""Bar resampling shared by the books measured on coarser bars.

WHY THIS EXISTS (2026-11-12)
----------------------------
The app feeds ONE-minute candles to every strategy (config/analysis_timeframe
defaults to 1m), but several books were measured on coarser bars and are
different strategies on 1m:

    DOGE RSI Reversion    5m  PF 1.17 / +65.410 on $30   <- measured book
                          1m  PF 0.91 / -58.512          <- what the app traded
    ETH Squeeze Breakout  15m PF 1.34
                          5m  PF 0.59

So a class that carries RESAMPLE_MINUTES trades the bars it was measured on
rather than the bars it happens to be handed. Without it the live book is a
1m book wearing a 5m book's name -- which is exactly how DOGE spent its paper
window losing.

Both helpers are pure: no I/O, no ambient state.
"""

from __future__ import annotations

from strategy.helpers import num


def resample_candles(candles, minutes):
    """Aggregate candles into `minutes` bars (open/high/low/close/volume).

    Bars are bucketed on the epoch clock, so a 1m feed and a native 5m feed
    produce the same bars. Anything at or below 1 minute is a no-op.
    """
    if not minutes or minutes <= 1:
        return candles
    bucket = []
    for candle in candles:
        stamp = num(candle.get("time"))
        if stamp is None:
            continue
        slot = int(stamp // (minutes * 60))
        if bucket and bucket[-1][0] == slot:
            bucket[-1][1].append(candle)
        else:
            bucket.append((slot, [candle]))
    out = []
    for slot, group in bucket:
        highs = [num(c.get("high")) for c in group]
        lows = [num(c.get("low")) for c in group]
        vols = [num(c.get("volume")) or 0.0 for c in group]
        closes = [num(c.get("close")) for c in group]
        if any(h is None for h in highs) or any(l is None for l in lows):
            continue
        closes = [c for c in closes if c is not None]
        if not closes:
            continue
        out.append({
            "time": slot * minutes * 60,
            "open": num(group[0].get("open")),
            "high": max(highs),
            "low": min(lows),
            "close": closes[-1],
            "volume": sum(vols),
        })
    return out


def atr_of(candles, period=14):
    """Simple ATR over the given bars.

    A resampled book must measure its OWN volatility: the analysis bundle's
    atr14 is computed on the 1m feed, and a 1m ATR is a fifth of a 5m ATR.
    Using it would silently multiply every stretch threshold.
    """
    if len(candles) <= period:
        return None
    ranges = []
    for i in range(1, len(candles)):
        high = num(candles[i].get("high"))
        low = num(candles[i].get("low"))
        prev = num(candles[i - 1].get("close"))
        if high is None or low is None or prev is None:
            return None
        ranges.append(max(high - low, abs(high - prev), abs(low - prev)))
    return sum(ranges[-period:]) / period
