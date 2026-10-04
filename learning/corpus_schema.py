"""
Corpus schema — what a research-candidate row may contain, and why.

WHY THIS EXISTS
---------------
The corpus rows written by `backtesting/research_recorder.py` originally
carried only the strategy's own proposal: entry, stop, target, confidence,
side, and the gate verdicts. That is enough to ask "was this candidate
profitable" and nothing else.

It is NOT enough to ask anything about the MARKET. Specifically:

* PM-2 (meta-labeling) had FIVE features, all of them functions of the
  strategy's own geometry. A model cannot learn anything the strategy did
  not already encode, so it could only re-read the confidence score.
* PM-4 (HMM regime) had nothing usable. It was fed `entry`/`stop`, which
  is STRATEGY-PROPOSED geometry, not a return series — so the "market
  series" it clustered was a near-stationary function of stop width. It
  collapsed to one state, and no parameter change could have fixed that.

So the schema gains MARKET CONTEXT at entry, captured at the same seam
and from the same candle, with no look-ahead.

THE FIELDS
-----------
market_*       candle-derived, computed from the window UP TO the entry bar
regime/session the engine's own classifications, so a model sees what the
               gates saw, not a re-derivation that could drift from them

ENTRY-TIME ONLY, ALL OF THEM
----------------------------
Every field here is a function of information available at the entry bar.
Nothing may be derived from what happened after entry — `mfe_r`, `mae_r`
and `bars` are recorded on the same rows and are DELIBERATELY NOT
CONTEXT FIELDS. Adding them would make every model look superb and mean
nothing; `tests/test_precision_methods.py` fails if they leak into a
feature set.

BACKWARD COMPATIBILITY IS THE POINT
-----------------------------------
Old corpus rows have none of these fields. Every reader must therefore
treat them as OPTIONAL and fall back, which is why `context_features()`
returns a dict with a documented default per key rather than raising.
`learning.meta_labeling` and `learning.hold_time_quantiles` both accept
the old shape and simply produce fewer features — the corpus does not
have to be rebuilt before the new code is useful, and a rebuild is a
40-minute-per-symbol scan.
"""

from __future__ import annotations

import math

# Fields that are market context rather than strategy geometry. Listed
# explicitly so `context_features` can prove it never returns a
# post-outcome field.
MARKET_FIELDS = (
    "market_return_1",
    "market_return_5",
    "market_range_1",
    "atr_pct",
    "rsi_14",
    "adx_14",
    "bb_width_pct",
    "volume_ratio",
    "regime",
    "session",
    "hour_utc",
    "day_of_week",
)

# Never context. Asserted against in tests: these are post-outcome and
# their presence in a feature set is the single most common way a
# backtest silently becomes an in-sample measurement.
POST_OUTCOME_FIELDS = ("mfe_r", "mae_r", "bars", "outcome")

# Fallbacks used when a row predates the schema extension.
CONTEXT_DEFAULTS = {
    "market_return_1": 0.0,
    "market_return_5": 0.0,
    "market_range_1": 0.0,
    "atr_pct": 0.0,
    "rsi_14": 50.0,
    "adx_14": 0.0,
    "bb_width_pct": 0.0,
    "volume_ratio": 1.0,
    "regime": "",
    "session": "",
    "hour_utc": -1,
    "day_of_week": -1,
}


def market_context(candles, price, indicators=None, regime=None,
                   session=None):
    """Market context for the candle window ENDING at the entry bar.

    `candles` is chronological 1m OHLCV and its LAST element is the entry
    bar. Everything below reads that bar or earlier — nothing later, which
    is what keeps a corpus row usable as a training feature.

    Returns only keys in MARKET_FIELDS, and never a post-outcome one.
    """
    out = dict(CONTEXT_DEFAULTS)
    if not candles:
        return out

    closes = [float(c.get("close") or 0.0) for c in candles]
    last_close = closes[-1] or price or 0.0

    # 1-bar and 5-bar LOG returns. Log rather than percent because these
    # feed a Gaussian HMM: a log-return series is closer to symmetric and
    # does not blow up on a near-zero denominator.
    if len(closes) >= 2 and closes[-2] > 0 and last_close > 0:
        out["market_return_1"] = float(math.log(last_close / closes[-2]))
    if len(closes) >= 6 and closes[-6] > 0 and last_close > 0:
        out["market_return_5"] = float(math.log(last_close / closes[-6]))

    # Bar range as a fraction of price: an intrabar volatility proxy that
    # is independent of the strategy's chosen stop width.
    bar = candles[-1]
    high = float(bar.get("high") or last_close)
    low = float(bar.get("low") or last_close)
    if last_close > 0:
        out["market_range_1"] = float((high - low) / last_close)

    # Volume relative to its own recent average. Ratio, not raw volume,
    # so it is comparable across symbols and across the archive's growth.
    volumes = [float(c.get("volume") or 0.0) for c in candles]
    if len(volumes) >= 31 and last_close > 0:
        recent = volumes[-31:-1]
        average = sum(recent) / len(recent)
        if average > 0:
            out["volume_ratio"] = float(volumes[-1] / average)

    indicators = indicators or {}
    atr = _number(indicators.get("atr14"))
    if atr and last_close > 0:
        out["atr_pct"] = float(atr / last_close)
    rsi = _number(indicators.get("rsi14"))
    if rsi is not None:
        out["rsi_14"] = float(rsi)
    adx = _number(indicators.get("adx14"))
    if adx is not None:
        out["adx_14"] = float(adx)
    bollinger = indicators.get("bollinger")
    if isinstance(bollinger, dict):
        upper = _number(bollinger.get("upper"))
        middle = _number(bollinger.get("middle") or bollinger.get("basis"))
        if upper and middle:
            # Relative band width: a slow-moving volatility measure that
            # is genuinely different from ATR and from the bar range.
            out["bb_width_pct"] = float((upper - middle) / middle) if middle else 0.0

    if regime is not None:
        out["regime"] = str(regime).upper()
    if session is not None:
        out["session"] = str(session).upper()

    stamp = bar.get("time")
    if stamp is not None:
        try:
            seconds = int(stamp)
            out["hour_utc"] = int((seconds % 86400) // 3600)
            out["day_of_week"] = int((seconds // 86400 + 4) % 7)   # 1970-01-01 = Thu
        except (TypeError, ValueError):
            pass
    return out


def context_features(row, fields=MARKET_FIELDS):
    """Context fields from a corpus ROW, with documented defaults.

    Old rows simply lack these keys, so the result is a same-width vector
    of fallbacks rather than a KeyError. That is deliberate: the corpus is
    expensive to rebuild (40 min per symbol/mode) and new code must be
    useful against the existing files.
    """
    out = {}
    for name in fields:
        value = row.get(name, None)
        out[name] = value if value is not None else CONTEXT_DEFAULTS.get(name, 0.0)
    return out


def numeric_context_vector(row, fields=MARKET_FIELDS):
    """Context as a float vector for a model, skipping the label-like ones.

    `regime` and `session` are CATEGORICAL and are deliberately excluded
    here — a numeric code for them would impose an arbitrary ordering on
    unordered states, which is one of the specific mistakes this schema
    exists to prevent. Callers that want them should one-hot encode them
    explicitly.
    """
    CATEGORICAL = ("regime", "session")
    return [
        float(row.get(name, CONTEXT_DEFAULTS.get(name, 0.0)) or 0.0)
        for name in fields
        if name not in CATEGORICAL
    ]


def numeric_context_names(fields=MARKET_FIELDS):
    """The names matching `numeric_context_vector`, in the same order."""
    return [n for n in fields if n not in ("regime", "session")]


def _number(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None