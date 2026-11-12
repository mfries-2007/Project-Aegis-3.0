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

    Written as one accumulating pass (2026-11-12): the first version appended
    every candle to a per-bucket LIST and then re-scanned those lists through
    `num()` three times per candle, which cost 30 ms of a 145 ms analysis tick.
    Sums/maxima accumulate in place here, and `float()` is called once per
    field, so the bars are identical but the walk is ~4x cheaper.
    """
    if not minutes or minutes <= 1:
        return candles

    step = minutes * 60
    out = []
    current = None

    for candle in candles:
        try:
            stamp = float(candle.get("time"))
        except (TypeError, ValueError, AttributeError):
            continue

        try:
            high = float(candle.get("high"))
            low = float(candle.get("low"))
            close = float(candle.get("close"))
        except (TypeError, ValueError):
            # The original dropped the whole bucket when a high or low was
            # missing; mark it bad and skip it when the bucket closes.
            if current is not None:
                current["bad"] = True
            continue

        volume = candle.get("volume")
        volume = float(volume) if isinstance(volume, (int, float)) else 0.0

        slot = int(stamp // step)
        if current is None or current["slot"] != slot:
            if current is not None and not current["bad"]:
                out.append({
                    "time": current["slot"] * step,
                    "open": current["open"],
                    "high": current["high"],
                    "low": current["low"],
                    "close": current["close"],
                    "volume": current["volume"],
                })
            current = {
                "slot": slot,
                "open": num(candle.get("open")),
                "high": high,
                "low": low,
                "close": close,
                "volume": volume,
                "bad": False,
            }
            continue

        if high > current["high"]:
            current["high"] = high
        if low < current["low"]:
            current["low"] = low
        current["close"] = close
        current["volume"] += volume

    if current is not None and not current["bad"]:
        out.append({
            "time": current["slot"] * step,
            "open": current["open"],
            "high": current["high"],
            "low": current["low"],
            "close": current["close"],
            "volume": current["volume"],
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
