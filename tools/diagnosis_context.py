"""The higher-timeframe context production passes, for diagnosis tools.

WHY THIS EXISTS (measured 2026-10-17)
-------------------------------------
`always_on_scanner` and `terminal_state_service` -- the only two callers
that run the real decision path -- both call

    analyze(..., higher_timeframes={"5m": <summary>, "15m": <summary>})

Every diagnosis tool called `analyze()` with the parameter omitted. The
decision engine's MTF branch then took its `else`:

    mtf = {"confirmed": False, "score": 0, "reasons": []}

on every tick of every run. Two consequences, both silently wrong:

1. one of the three confirmations was structurally impossible to
   satisfy, so `execution_ready` required trigger AND volume AND mtf
   with mtf pinned false -- the verdict ladder could never be cleared
   no matter what the tape did;
2. the composite lost the 5% MTF weight on every tick, which is why
   "the best attainable confidence is 61" looked like a ceiling.

The published diagnosis said "Trigger and MTF are zero on 100% of
directional ticks". The MTF half was a property of the HARNESS.

Measured after wiring this: XRPUSD SWING, production parity,
`execution_ready = 1` in 148 ticks. That number had never been non-zero
in any recorded run.

WHY A MODULE AND NOT THREE COPIES
---------------------------------
Three tools needed the same fix, and a fourth will be written. A copy
per tool is how the first one silently rotted; this one is imported, so
the guard in `tests/test_diagnosis_parity.py` has exactly one thing to
assert and the comparison cannot drift per-tool.

WHAT IT DOES NOT DO
-------------------
It does not smooth or resample. Production reads 5m/15m from the
archive; so does this, and it slices strictly at the tick's own instant,
so a diagnosis tick cannot see a bar that had not closed. The slice
LIMITS (300 x 5m = 25h, 100 x 15m = 25h) match the 1m window's 1500-bar
= 25h span, which is what makes the three summaries describe one moment
rather than three different depths of history.
"""

from __future__ import annotations

import bisect

FIVE_MIN_BARS = 300     # 25 h at 5m
FIFTEEN_MIN_BARS = 100  # 25 h at 15m


def load_archives(candle_service, symbol):
    """Load and sort the 5m/15m bars once per symbol."""
    archives = {}
    for resolution in ("5m", "15m"):
        bars = candle_service.load(symbol=symbol, resolution=resolution) or []
        archives[resolution] = sorted(
            bars, key=lambda bar: int(bar.get("time") or 0)
        )
    return archives


def summaries(analysis_service, symbol, archives, end_time):
    """The two summaries production would pass at `end_time`.

    Returns None when the archive cannot answer, which the caller must
    treat as "MTF unmeasurable" -- NOT as "MTF false", the conflation
    that produced the wrong conclusion in the first place.
    """
    five = archives.get("5m") or []
    fifteen = archives.get("15m") or []
    if not (five and fifteen):
        return None

    def tail(bars, limit):
        times = [int(bar.get("time") or 0) for bar in bars]
        stop = bisect.bisect_right(times, int(end_time))
        return bars[max(0, stop - limit):stop]

    bars_5 = tail(five, FIVE_MIN_BARS)
    bars_15 = tail(fifteen, FIFTEEN_MIN_BARS)
    if not (bars_5 and bars_15):
        return None
    return {
        "5m": analysis_service.timeframe_summary(bars_5, "5m", symbol),
        "15m": analysis_service.timeframe_summary(bars_15, "15m", symbol),
    }
