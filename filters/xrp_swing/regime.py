"""XRP SWING — volatility-regime admission (2026-11-03).

ADX answers "is the tape directional". It does not answer the question a
mean-reversion book actually needs: **how big is the noise envelope this
trade has to be paid out of**. Two fades can share an ADX of 18 and be
completely different trades — one in a compressed 0.15% band, one in an
expanded 0.9% band where the stop is a coin flip and the target is one
tick of drift.

So entry is additionally conditioned on the Bollinger bandwidth
percentile: where the current 20-period band width sits inside its own
recent history (200 bars by default), expressed 0..1.

    compressed   rank < 0.33    quiet band, the fade's natural habitat
    normal       0.33 .. 0.67   mean trade
    expanded     rank > 0.67    wide band, fades get run over

`indicators/numpy_engine.py::_bollinger_last` computes the rank, because
a strategy only ever sees one bar and a percentile needs history.

The gate is OFF by default (`AEGIS_XRP_SWING_REGIMES` unset => all
regimes admitted), so nothing changes until a round deliberately turns
it on with a regimen it has measured.
"""

from __future__ import annotations

import os

REGIME_ENV = "AEGIS_XRP_SWING_REGIMES"

COMPRESSED = "compressed"
NORMAL = "normal"
EXPANDED = "expanded"

ALL_REGIMES = (COMPRESSED, NORMAL, EXPANDED)

# Bucket edges on the 0..1 bandwidth percentile.
COMPRESSED_MAX = 0.33
EXPANDED_MIN = 0.67

# Below this the percentile is not trustworthy (too little history).
MIN_HISTORY = 20


def classify(rank, compressed_max: float = COMPRESSED_MAX,
             expanded_min: float = EXPANDED_MIN) -> str:
    """Bucket a 0..1 bandwidth percentile into a named regime."""

    try:
        rank = float(rank)
    except (TypeError, ValueError):
        return NORMAL
    if rank < compressed_max:
        return COMPRESSED
    if rank > expanded_min:
        return EXPANDED
    return NORMAL


def parse_regimes(raw) -> tuple:
    """Parse ``AEGIS_XRP_SWING_REGIMES``.

    Unset, empty, ``all`` or ``*`` means every regime is admitted, which
    is the shipped behaviour. Unknown names are ignored rather than
    raising: a typo must not silently open the gate, so an all-unknown
    list admits nothing.
    """

    if raw is None:
        return ALL_REGIMES
    text = str(raw).strip().lower()
    if not text or text in ("all", "*", "any"):
        return ALL_REGIMES
    wanted = [p.strip() for p in text.replace(";", ",").split(",")]
    picked = tuple(r for r in ALL_REGIMES if r in wanted)
    return picked or ()


def allowed_regimes(raw=None) -> tuple:
    """Regimes admitted by the environment (or by ``raw``)."""

    if raw is None:
        raw = os.environ.get(REGIME_ENV)
    return parse_regimes(raw)


def regime_ok(rank, raw=None) -> tuple:
    """``(allowed, regime, reason)`` for one candidate.

    A missing rank is admitted: the indicator path may not compute it
    (e.g. the slower series engine), and refusing on missing data would
    silently delete the whole book on that path.
    """

    if rank is None:
        return True, None, "regime unavailable"
    regime = classify(rank)
    allowed = allowed_regimes(raw)
    if regime in allowed:
        return True, regime, regime
    return False, regime, f"regime {regime} not admitted"


def bandwidth(closes, period: int = 20):
    """Band width as a fraction of price, for a plain close list."""

    n = len(closes)
    if n < period:
        return None
    window = closes[-period:]
    mean = sum(window) / period
    if mean == 0:
        return None
    var = sum((c - mean) ** 2 for c in window) / (period - 1)
    return 4.0 * (var ** 0.5) / abs(mean)


def bandwidth_rank(closes, period: int = 20, lookback: int = 200):
    """Percentile of the current band width inside the last ``lookback``.

    Pure-Python twin of the indicator path, kept so a research tool can
    label an ENTRY BAR without re-running the whole indicator engine.
    Returns None when there is not enough history to be meaningful.
    """

    n = len(closes)
    if n < period + MIN_HISTORY:
        return None
    hist = min(lookback, n - period + 1)
    if hist < MIN_HISTORY:
        return None

    widths = []
    for end in range(n - hist + 1, n + 1):
        w = bandwidth(closes[:end], period)
        if w is None:
            continue
        widths.append(w)
    if len(widths) < MIN_HISTORY:
        return None

    current = widths[-1]
    prior = widths[:-1]
    return sum(1 for w in prior if w <= current) / float(len(prior))


__all__ = [
    "REGIME_ENV",
    "COMPRESSED",
    "NORMAL",
    "EXPANDED",
    "ALL_REGIMES",
    "COMPRESSED_MAX",
    "EXPANDED_MIN",
    "classify",
    "parse_regimes",
    "allowed_regimes",
    "regime_ok",
    "bandwidth",
    "bandwidth_rank",
]
