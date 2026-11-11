"""Shared mathematics for the research strategies.

Every statistic here is computed from the candle window the engine hands a
strategy (`analysis["candles"]`), not from an indicator dict, so a strategy
is testable in isolation and its numbers are reproducible from the archive
alone.

Cost discipline: `evaluate()` runs once per candle, and a 90-day 1m leg is
~130k candles. Every function therefore takes an explicit short window
(default WINDOW = 200 bars). Computing a Kalman pass over the full 1500-bar
lookback would turn one leg into 200M inner steps and hours of wall clock.
"""

from __future__ import annotations

import math

WINDOW = 200

# Taker fee both legs including 18% GST (config.instruments: 0.05% x 1.18
# per leg). Restated as a plain number because this module must not import
# the exchange layer, and because every strategy has to answer "is my
# target big enough to pay for itself?" before it emits a signal.
ROUND_TRIP_FEE = 0.00118


def fee_floor(price, mult=8.0, round_trip=None):
    """Smallest target distance whose move clears the round trip by `mult`.

    THE measured lesson of the 2026-11-09 round: six strategies lost money
    because their targets were 1.5-3 ATR while the round trip costs 0.118%
    of notional. On BTC 1m (ATR 0.039%) a 2 ATR target is 0.078% -- less
    than the fee -- so the trade could not win even when the target hit.
    Measured fee/gross across the books: 47% to 4,387%.

    Requiring target >= mult x fee turns that into a build-time constant:
    at mult=8 the target must be 0.94% of price, which on BTC 1m is ~24
    ATR and therefore only occurs in genuine expansion. Frequency falls
    and target size rises -- the trade the round asked for.
    """

    if round_trip is None:
        # Read at call time, not bound as a default: a maker-leg run sets the
        # module constant to the maker round trip and expects every strategy
        # built on fee_floor to see the smaller wall.
        round_trip = ROUND_TRIP_FEE
    return float(price) * round_trip * float(mult)


def closes(candles, window=WINDOW):
    """Trailing closes as floats (oldest first)."""
    rows = list(candles or [])[-window:]
    out = []
    for row in rows:
        try:
            out.append(float(row["close"]))
        except (KeyError, TypeError, ValueError):
            return []
    return out


def highs_lows(candles, window=WINDOW):
    rows = list(candles or [])[-window:]
    highs, lows = [], []
    for row in rows:
        try:
            highs.append(float(row["high"]))
            lows.append(float(row["low"]))
        except (KeyError, TypeError, ValueError):
            return [], []
    return highs, lows


def resample(candles, group):
    """Aggregate `candles` into `group`-bar buckets (oldest first).

    A strategy whose model lives on a higher timeframe still receives 1m
    candles from the engine, so the aggregation belongs here. An incomplete
    trailing bucket is dropped rather than silently widening the last bar.
    """

    rows = list(candles or [])
    group = int(group)
    if group <= 1:
        return rows

    out = []
    for start in range(0, len(rows) - group + 1, group):
        chunk = rows[start:start + group]
        try:
            out.append(
                {
                    "time": chunk[0]["time"],
                    "open": float(chunk[0]["open"]),
                    "close": float(chunk[-1]["close"]),
                    "high": max(float(row["high"]) for row in chunk),
                    "low": min(float(row["low"]) for row in chunk),
                }
            )
        except (KeyError, TypeError, ValueError):
            return []
    return out


def atr(candles, window=14):
    """Wilder-style average true range over the last `window` bars."""
    rows = list(candles or [])
    if len(rows) < window + 1:
        return None
    rows = rows[-(window + 1):]
    total = 0.0
    for i in range(1, len(rows)):
        high = float(rows[i]["high"])
        low = float(rows[i]["low"])
        prev_close = float(rows[i - 1]["close"])
        total += max(high - low, abs(high - prev_close), abs(low - prev_close))
    return total / window


def kalman_local_level(values, process_var=1e-6, observation_var=1e-4):
    """1-D Kalman filter of a random-walk "fair value" plus noisy price.

    State: level. Transition: l_t = l_{t-1} + w, w ~ N(0, q).
    Observation: z_t = l_t + v, v ~ N(0, r).

    Returns (fair_value, posterior_variance). The posterior variance is what
    lets the caller normalise the deviation into a z-score instead of
    comparing raw price differences that mean different things at different
    volatility levels.
    """

    if not values:
        return None, None

    level = float(values[0])
    var = 1.0
    for value in values[1:]:
        # Predict
        var += process_var
        # Update
        gain = var / (var + observation_var)
        level += gain * (float(value) - level)
        var *= (1.0 - gain)
    return level, var


def kalman_zscore(values, observation_frac=0.0015, process_frac=0.01):
    """Deviation of the last price from a Kalman fair value, in sigma units.

    q and r MUST be in price^2 units. The first version of this used raw
    q=1e-6 / r=1e-4 on a 75,000 BTC price, where the observation variance
    is nine orders of magnitude too small: the posterior collapse made
    every bar look like a multi-sigma event (measured 2026-11-09: 4,390 of
    4,800 bars "valid", i.e. the filter was reporting noise as signal).
    Both are therefore derived from the price level.

    Returns (z, fair_value).
    """

    if not values:
        return None, None

    price = float(values[-1])
    observation_var = (observation_frac * price) ** 2
    process_var = observation_var * process_frac

    level, var = kalman_local_level(values, process_var, observation_var)
    if level is None or var is None:
        return None, None

    spread = var + observation_var
    if spread <= 0:
        return None, None

    return (price - level) / math.sqrt(spread), level


def reversion_half_life(values, span=50):
    """AR(1) half-life of deviations from a rolling mean (in bars).

    Fitting AR(1) on raw price levels is the wrong test for a near random
    walk: phi sits at ~0.999 and the implied half-life is hundreds of
    bars even in a market that is plainly ranging, which is why the XRP
    variant of this strategy never fired. The stationary series is the
    deviation close - SMA(span), so the fit runs there.
    """

    if len(values) < span * 2:
        return None

    deviations = []
    for i in range(span, len(values)):
        window = values[i - span + 1:i + 1]
        deviations.append(values[i] - sum(window) / span)

    return ou_half_life(deviations)


def ou_half_life(values):
    """Half-life (in bars) of an AR(1) fit: x_t = a + b * x_{t-1}.

    phi = b is the mean-reversion speed. phi >= 1 means no reversion (a
    random walk or a trend), so the caller must not treat the deviation as
    a reversion opportunity. Half-life = -ln(2) / ln(phi) for 0 < phi < 1.
    """

    if len(values) < 30:
        return None

    xs = [float(v) for v in values[:-1]]
    ys = [float(v) for v in values[1:]]
    n = len(xs)

    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    cov = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    var_x = sum((x - mean_x) ** 2 for x in xs)

    if var_x <= 0:
        return None

    phi = cov / var_x
    if not (0.0 < phi < 1.0):
        return None

    return -math.log(2.0) / math.log(phi)


def log_returns(values):
    out = []
    for i in range(1, len(values)):
        prev = float(values[i - 1])
        cur = float(values[i])
        if prev > 0 and cur > 0:
            out.append(math.log(cur / prev))
        else:
            out.append(0.0)
    return out


def garch11_sigma(returns, omega=1e-8, alpha=0.10, beta=0.85, init_var=None):
    """GARCH(1,1) conditional volatility: sigma^2_t = w + a*e^2 + b*sigma^2.

    alpha + beta < 1 keeps the process stationary; the persistence sum is
    what the caller reads as "volatility is clustering", which is the
    premise of a volatility-normalised breakout.
    """

    if not returns:
        return None, None

    var = init_var if init_var is not None else max(
        sum(r * r for r in returns) / len(returns), 1e-12
    )
    for r in returns:
        var = omega + alpha * (r * r) + beta * var
    persistence = alpha + beta
    return math.sqrt(max(var, 1e-12)), persistence


def hawkes_intensity_ratio(returns, impulse_sigma=1.5, decay=0.85):
    """Branching ratio of a Hawkes-style self-exciting process.

    Large moves (|r| > impulse_sigma * sigma) are events. Each event raises
    the intensity of the next, decaying geometrically. The ratio
    lambda_now / baseline is > 1 exactly when moves are clustering in time
    -- the only regime in which momentum continuation has a mechanism.
    """

    if len(returns) < 30:
        return None

    sigma = math.sqrt(sum(r * r for r in returns) / len(returns)) or 0.0
    if sigma <= 0:
        return None

    threshold = impulse_sigma * sigma
    events = [i for i, r in enumerate(returns) if abs(r) > threshold]
    if len(events) < 3:
        return None

    baseline = len(events) / len(returns)
    intensity = 0.0
    last = events[-1]
    for idx in events[:-1]:
        intensity += decay ** (last - idx)

    return (baseline + intensity / len(returns)) / max(baseline, 1e-9)


def variance_ratio(values, q=8):
    """Lo-MacKinlay variance ratio VR(q) with no overlap correction.

    VR > 1: q-bar returns variance exceeds q x 1-bar variance -> positive
    autocorrelation -> trending. VR < 1: mean reverting. VR ~ 1: random walk.
    """

    if len(values) < q * 4 + 2:
        return None

    rets = log_returns(values)
    if len(rets) < q * 3:
        return None

    mean1 = sum(rets) / len(rets)
    var1 = sum((r - mean1) ** 2 for r in rets) / max(len(rets) - 1, 1)
    if var1 <= 0:
        return None

    aggregated = [
        sum(rets[i:i + q]) for i in range(0, len(rets) - q + 1, q)
    ]
    if len(aggregated) < 2:
        return None

    mean_q = sum(aggregated) / len(aggregated)
    var_q = sum((r - mean_q) ** 2 for r in aggregated) / max(len(aggregated) - 1, 1)

    return var_q / (q * var1)


__all__ = [
    "WINDOW",
    "atr",
    "ROUND_TRIP_FEE",
    "closes",
    "fee_floor",
    "garch11_sigma",
    "hawkes_intensity_ratio",
    "highs_lows",
    "kalman_local_level",
    "kalman_zscore",
    "log_returns",
    "ou_half_life",
    "resample",
    "reversion_half_life",
    "variance_ratio",
]
