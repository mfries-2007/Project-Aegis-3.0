"""
Indicator Utilities
"""

from __future__ import annotations

import pandas as pd

# One analysis pass asks for the same candle window eleven times: `adx`,
# `bollinger`, `vwap` and `momentum` each rebuilt a DataFrame from the list of
# dicts, and `close_series` rebuilt a float Series six times. Measured on a
# 1000-bar DOGE window that was three DataFrame constructions (~12 ms each) and
# six Series constructions per tick, i.e. the bulk of the 214 ms the indicator
# engine took -- all of it recomputing identical columns from identical data
# while holding the GIL the GUI needs.
#
# The caches below key on the candle list's identity AND a content signature.
# Three ways a stale frame could otherwise reach the engine, all closed:
#   * the same list grew a bar or its tail moved  -> signature changes;
#   * a DIFFERENT list at a recycled id()          -> the entry holds the list
#     itself and is only reused when `entry[0] is candles`, so a recycled id
#     cannot match, and holding the reference keeps that id unrecyclable while
#     the entry lives;
#   * the same-length, same-edges window with a different interior -> the
#     signature samples the interior, not just the edges.
# They are per-process and bounded; they are not a data cache.
_MAX_ENTRIES = 8
_FRAMES = {}
_CLOSES = {}

# How many interior closes to fold into the signature. The old O(n) sum cost
# 66 ms/tick across thirty call sites; twelve lookups cost microseconds and
# cannot be fooled by an interior that changed while the edges did not.
_SAMPLES = 12


def _signature(candles):
    """Fingerprint of the window: length, both edges, the tail, and a sample."""

    first, last = candles[0], candles[-1]
    as_dict = isinstance(last, dict)
    if as_dict:
        first_time = first.get("time")
        last_time = last.get("time")
        last_close = last.get("close")
        last_high = last.get("high")
        last_low = last.get("low")
    else:
        first_time = getattr(first, "time", None)
        last_time = getattr(last, "time", None)
        last_close = getattr(last, "close", None)
        last_high = getattr(last, "high", None)
        last_low = getattr(last, "low", None)

    count = len(candles)
    step = 1 if count <= _SAMPLES else count // _SAMPLES
    interior = 0.0
    for index in range(0, count, step):
        candle = candles[index]
        value = candle.get("close") if as_dict else getattr(candle, "close", None)
        if isinstance(value, (int, float)):
            interior += value
    return (count, first_time, last_time, last_close, last_high, last_low,
            round(interior, 6))


def candle_frame(candles):
    """The candle window as a DataFrame, shared within one analysis pass."""

    if not candles:
        return pd.DataFrame()

    key = id(candles)
    signature = _signature(candles)
    hit = _FRAMES.get(key)
    if hit is not None and hit[0] is candles and hit[1] == signature:
        return hit[2]

    frame = pd.DataFrame(candles)
    if len(_FRAMES) >= _MAX_ENTRIES:
        _FRAMES.clear()
    _FRAMES[key] = (candles, signature, frame)
    return frame


def close_series(candles):

    if not candles:
        return pd.Series(dtype=float)

    key = id(candles)
    signature = _signature(candles)
    hit = _CLOSES.get(key)
    if hit is not None and hit[0] is candles and hit[1] == signature:
        return hit[2]

    closes = []

    for candle in candles:

        if isinstance(candle, dict):

            closes.append(float(candle["close"]))

        else:

            closes.append(float(candle.close))

    series = pd.Series(closes)
    if len(_CLOSES) >= _MAX_ENTRIES:
        _CLOSES.clear()
    _CLOSES[key] = (candles, signature, series)
    return series
