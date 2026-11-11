"""One continuous chop + volatility score, shared by strategies and tooling.

WHY A SCORE INSTEAD OF TWO THRESHOLDS (measured 2026-11-11)
-----------------------------------------------------------
The regime filter that first turned the DOGE 5m OU book positive was
`MAX_ADX=20` AND `MIN_VOL_RATIO=1.5`: 18 trades, 50.0% win rate, PF 1.40.
But the same idea died one step away in every direction --

    MAX_ADX=20 + VOL>=1.5   18 trades  WR 50.0%  PF 1.40
    MAX_ADX=22 + VOL>=1.4   33 trades  WR 42.4%  PF 1.01
    MAX_ADX=25 + VOL>=1.3   75 trades  WR 32.0%  PF 0.65
    DOGE 1m, same cuts       9 trades  WR 22.2%  PF 0.39
    ETH 15m, same cuts       5 trades  WR 20.0%  PF 0.35

A result that halves when a cut moves by 2 ADX points is a knife-edge fit,
not an edge. Two hard cuts create four boxes and a cliff between them; a
score makes the same information continuous, so a small parameter change
moves the trade set smoothly rather than flipping it.

    score = volatility_ratio / (1 + adx / ADX_SCALE)

Both terms point the same way: reversion pays when price is stretched
(volatility above its own median) and the market is NOT trending (low ADX).
At adx 20 / vol 1.5 the score is 0.83; a strong trend (adx 40) with the same
volatility scores 0.58, and a quiet chop (vol 1.0) scores 0.56.

`regime_score()` returns (score, adx, volatility_ratio) or None when the
inputs are unavailable -- callers must treat None as a refusal, never as a
pass, because a missing ADX is not evidence of chop.
"""

from __future__ import annotations

from strategy.helpers import num, safe_dict

ADX_SCALE = 25.0
VOL_LOOKBACK = 200
VOL_FAST = 14


def volatility_ratio(candles, lookback=VOL_LOOKBACK, fast=VOL_FAST):
    """`fast`-bar true-range mean divided by the median of that series.

    1.0 means volatility is exactly typical for this symbol's recent history;
    1.5 means the current bar is running 50% hotter than usual. Uses median,
    not mean, so a single news spike in the lookback cannot set the baseline.
    """

    rows = list(candles or [])[-lookback:]
    ranges = []
    previous_close = None
    for row in rows:
        try:
            high = float(row["high"])
            low = float(row["low"])
            close = float(row["close"])
        except (KeyError, TypeError, ValueError):
            return None
        base = previous_close if previous_close is not None else low
        ranges.append(max(high - low, abs(high - base), abs(low - base)))
        previous_close = close

    if len(ranges) < fast * 3:
        return None

    recent = sum(ranges[-fast:]) / float(fast)
    history = sorted(ranges[:-fast])
    if not history:
        return None
    median = history[len(history) // 2]
    if median <= 0:
        return None
    return recent / median


def regime_score(analysis, adx_scale=ADX_SCALE):
    """(score, adx, volatility_ratio) for this bar, or None if unmeasurable."""

    info = safe_dict(analysis)
    adx = num(safe_dict(info.get("indicators")).get("adx14"))
    ratio = volatility_ratio(info.get("candles") or [])

    if adx is None or ratio is None:
        return None

    score = ratio / (1.0 + float(adx) / float(adx_scale))
    return score, float(adx), float(ratio)
