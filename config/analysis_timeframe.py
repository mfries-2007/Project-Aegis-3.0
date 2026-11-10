"""Analysis resolution, per symbol and trade mode (2026-11-04).

Every live decision path used to hardcode ``timeframe="1m"``: the
always-on scanner, the demo autopilot and the terminal state service each
fetched 1m bars and passed the label ``"1m"``. That is a strategy choice
made by accident.

It is not a neutral one. Measured on this book (see
``docs/XRP_SWING_REGIME_TIMEFRAME_2026_11_04.md``):

    1m   20 days, 44 trades   61.36% winrate, net -$0.958
    15m  ~61 days, 35 trades  74.29% winrate, net -$0.339 (ungated)
    15m  ~61 days, 15 trades  86.67% winrate, net +$0.295 (compressed)
    1h   90 days, 15 trades   93.33% winrate, net +$0.454

A 0.40% reversion target against a 1m ATR of ~0.05% asks for an 8-ATR
move; the same target on 15m is a 1.1-ATR move. The thesis is a mean
reversion over hours, so it has to be evaluated on the bar that carries
that horizon.

Resolution therefore resolves per symbol and mode, most specific first::

    AEGIS_ANALYSIS_TIMEFRAME_XRPUSD_SWING   symbol + mode
    AEGIS_ANALYSIS_TIMEFRAME_XRPUSD         symbol
    AEGIS_ANALYSIS_TIMEFRAME                every symbol
    "1m"                                    the historical default

The window helpers exist because a resolution change is not only a label
change: the fetch window and the staleness budget are expressed in bars,
not minutes. A 1000-minute window is 16 fifteen-minute bars — not enough
for a 20-period band plus its 200-bar percentile, and the regime gate
would silently admit everything again (NaN rank => admitted).
"""

from __future__ import annotations

import os

DEFAULT_TIMEFRAME = "1m"

# Minutes per bar for every resolution the candle store can serve.
RESOLUTION_MINUTES = {
    "1m": 1,
    "3m": 3,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    "2h": 120,
    "4h": 240,
    "1d": 1440,
}

# Enough bars for the slowest warm-up any XRP SWING rule reads:
# Bollinger 20 + a 200-bar width percentile + EMA200/ADX seeding.
MIN_ANALYSIS_BARS = 300

# The historical window. Kept as a FLOOR so 1m behaviour is unchanged.
DEFAULT_WINDOW_MINUTES = 1000

# How many completed bars of age the feed guard tolerates. Three bars at
# 1m is the 180s the scanner has always used (_DATA_MAX_AGE).
STALE_BARS = 3

# Higher timeframes used as confirmation context, by analysis resolution.
_HIGHER = {
    "1m": ("5m", "15m"),
    "3m": ("15m", "1h"),
    "5m": ("15m", "1h"),
    "15m": ("1h", "4h"),
    "30m": ("1h", "4h"),
    "1h": ("4h", "1d"),
    "2h": ("4h", "1d"),
    "4h": ("1d",),
    "1d": (),
}


def _key(text) -> str:
    """Env-safe fragment: XRPUSD / SWING, uppercase, non-alnum -> _."""
    return "".join(
        ch if (ch.isalnum()) else "_" for ch in str(text or "").strip().upper()
    ).strip("_")


def resolve(symbol=None, mode=None, default: str = DEFAULT_TIMEFRAME) -> str:
    """The analysis resolution for one symbol/mode pair.

    An unset or blank variable falls through to the next candidate, so a
    partially-configured deployment still resolves. An unrecognised
    resolution falls back to ``default`` rather than raising: a typo must
    not stop the scanner from analysing, and 1m is the historical
    behaviour.
    """

    candidates = []
    fragments = [f for f in (_key(symbol), _key(mode)) if f]
    if len(fragments) == 2:
        candidates.append(f"AEGIS_ANALYSIS_TIMEFRAME_{fragments[0]}_{fragments[1]}")
    if fragments:
        candidates.append(f"AEGIS_ANALYSIS_TIMEFRAME_{fragments[0]}")
    candidates.append("AEGIS_ANALYSIS_TIMEFRAME")

    for name in candidates:
        value = os.environ.get(name)
        if value is None:
            continue
        value = str(value).strip().lower()
        if not value:
            continue
        if value in RESOLUTION_MINUTES:
            return value
        return default
    return default


def minutes(resolution: str) -> int:
    """Minutes per bar for ``resolution`` (1 for anything unknown)."""
    return RESOLUTION_MINUTES.get(str(resolution or "").strip().lower(), 1)


def window_minutes(resolution: str, bars: int = MIN_ANALYSIS_BARS) -> int:
    """Fetch window in minutes: the 1m default, widened for coarser bars.

    ``bars`` is how many bars of THIS resolution the analysis needs; the
    result is never smaller than ``DEFAULT_WINDOW_MINUTES``, so every
    existing 1m call keeps its exact window.
    """

    return max(DEFAULT_WINDOW_MINUTES, int(bars) * minutes(resolution))


def max_age_seconds(resolution: str, bars: int = STALE_BARS) -> float:
    """Feed-staleness budget for one resolution, in seconds.

    A completed bar of a coarser series is legitimately older: three 15m
    bars is 45 minutes, while three 1m bars is the historical 180s.
    """

    return float(int(bars) * minutes(resolution) * 60)


def higher_timeframes_for(resolution: str) -> tuple:
    """Confirmation resolutions above ``resolution`` (empty when none)."""
    return _HIGHER.get(str(resolution or "").strip().lower(), ())


__all__ = [
    "DEFAULT_TIMEFRAME",
    "RESOLUTION_MINUTES",
    "MIN_ANALYSIS_BARS",
    "DEFAULT_WINDOW_MINUTES",
    "STALE_BARS",
    "resolve",
    "minutes",
    "window_minutes",
    "max_age_seconds",
    "higher_timeframes_for",
]
