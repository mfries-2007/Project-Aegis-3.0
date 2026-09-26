"""
Barrier-touch probability — P(target before stop), the quant classic.

For a trade with entry E, take-profit T and stop S, model the price
as arithmetic Brownian motion with per-candle drift mu and volatility
sigma (estimated from the recent candle window's log returns):

    P(hit +a before -b) = (1 - exp(2*mu*b/sigma^2))
                          / (exp(-2*mu*a/sigma^2) - exp(2*mu*b/sigma^2))

where a = |T - E| and b = |E - S| are the barrier distances. This is
the scale-function result for first-passage of a drifted Brownian
motion (the same formula behind barrier-option touch probabilities).

Sanity anchors:
- mu = 0 (pure random walk): P = b / (a + b) — the martingale result
- drift away from the stop, a -> inf: P -> 1 - exp(-2*mu*b/sigma^2)
- sigma -> 0 with mu toward the target: P -> 1

USES (all informational — this never gates an order):
- a sanity check on the ML model's P(profitable): if the geometry
  says the target is nearly unreachable under current volatility and
  the ML model still says 0.8, one of them is wrong
- a feature for the ML trainer (touch probability at entry is
  entry-time data — leakage-safe)
- a filter on unwinnable geometries (the fee-wall cousin)
"""

from __future__ import annotations

import math


def touch_probability(side, entry, target, stop, mu=0.0, sigma=0.0):
    """
    P(target hit before stop) under drifted Brownian motion.

    side: "BUY" (target above) or "SELL" (target below).
    mu/sigma: per-candle drift and volatility of the price level
    (absolute units, e.g. from recent log returns scaled). mu is
    interpreted in the trade's favor when it points at the target.

    Returns a probability in [0, 1]; 0.5 when inputs are unusable
    (the driftless, distance-proportional default).
    """
    side = str(side or "").upper()
    if entry is None or target is None or stop is None:
        return 0.5
    try:
        entry = float(entry)
        target = float(target)
        stop = float(stop)
        mu = float(mu or 0.0)
        sigma = float(sigma or 0.0)
    except (TypeError, ValueError):
        return 0.5

    if side == "BUY":
        a = target - entry
        b = entry - stop
        drift = mu
    elif side == "SELL":
        a = entry - target
        b = stop - entry
        drift = -mu
    else:
        return 0.5

    if a <= 0 or b <= 0:
        return 0.5

    if sigma <= 0:
        # Deterministic drift: reaches the target iff drift points
        # that way; no vol, no crossing.
        if drift > 0:
            return 1.0
        if drift < 0:
            return 0.0
        return b / (a + b)

    # Orient the barriers: upper +a, lower -b in a frame where the
    # price walks with drift `drift`.
    exponent = 2.0 * drift / (sigma * sigma)
    # Guard overflow for extreme exponents.
    if abs(exponent * a) > 500 or abs(exponent * b) > 500:
        # Far in the tails: drift dominates decisively.
        return 1.0 if drift > 0 else 0.0

    s_upper = math.exp(-exponent * a)   # S(+a)
    s_lower = math.exp(exponent * b)    # S(-b)
    denominator = s_upper - s_lower
    if abs(denominator) < 1e-15:
        return b / (a + b)  # degenerate -> martingale limit
    probability = (1.0 - s_lower) / denominator
    return min(1.0, max(0.0, probability))


def estimate_drift_vol(candles):
    """
    Per-candle drift and volatility from a candle window (log returns).

    Returns (mu, sigma) as ABSOLUTE price units per candle:
    mu = mean(log return) * last close, sigma = std(log returns) *
    last close. Fewer than 12 candles -> (0.0, 0.0) (the neutral
    martingale default — distance-proportional probability).
    """
    if not candles or len(candles) < 12:
        return 0.0, 0.0
    closes = []
    for candle in candles:
        try:
            closes.append(float(candle["close"]))
        except (KeyError, TypeError, ValueError):
            return 0.0, 0.0
    if any(value <= 0 for value in closes):
        return 0.0, 0.0
    log_returns = [
        math.log(closes[i] / closes[i - 1])
        for i in range(1, len(closes))
    ]
    n = len(log_returns)
    mean = sum(log_returns) / n
    variance = sum((r - mean) ** 2 for r in log_returns) / max(n - 1, 1)
    last = closes[-1]
    return mean * last, math.sqrt(max(variance, 0.0)) * last


def touch_probability_from_window(side, entry, target, stop, candles):
    """Convenience: estimate (mu, sigma) from the candle window, then
    compute the touch probability."""
    mu, sigma = estimate_drift_vol(candles)
    return touch_probability(side, entry, target, stop, mu, sigma)