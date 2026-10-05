"""Deflated Sharpe Ratio: did the trials find an edge, or did they find luck?

THE PROBLEM THIS EXISTS TO SOLVE
--------------------------------
A Sharpe ratio is a MAXIMUM over the variants you tried. Try 40
parameterisations, keep the best, and report its Sharpe as if it were
the Sharpe of the strategy: the number is the right-hand tail of 40
draws, not an estimate of anything you can trade. The 80% win-rate
target in learning/evidence.py is a target like any other, and a target
with no trial-count correction is close to unfalsifiable -- you will
hit it eventually, and hitting it will not mean what it appears to mean.

Bailey & Lopez de Prado's answer is to compare the observed Sharpe
against the Sharpe you would EXPECT FROM THE BEST OF N RANDOM TRIALS,
not against zero. That expected maximum is positive and grows with N:
at N=1 it is 0; by N=40 it is comfortably above a "good" Sharpe. A
strategy only clears the bar if it beats the tail, which is a much
harder thing to do by accident.

Two corrections are folded together here, and both matter:

  1. NON-NORMALITY. Returns are skewed and fat-tailed, so the variance
     of an estimated Sharpe is not the naive one. The PSR denominator
     carries skew (gamma3) and kurtosis (gamma4) explicitly. On
     crypto per-trade returns these are not small.

  2. TRIAL COUNT (the deflation). The benchmark is E[max of N iid
     trials] rather than 0.

WHAT THIS DOES NOT DO
---------------------
It does not make a bad strategy good, and it does not replace
out-of-sample testing. A deflated Sharpe computed on in-sample returns
is still in-sample. Its job is narrower and sharper: to stop a
selection-biased number from being quoted as an edge.

Every function here distinguishes "not measurable" (None, with a
reason) from "measured zero". A DSR of 0.0 is a real and damning
answer. None means the inputs were too thin to ask the question, and
collapsing the two is how a 4-trade sample ends up looking like
evidence.
"""

from __future__ import annotations

import math
import statistics
from typing import Optional, Sequence

__all__ = [
    "EULER_GAMMA",
    "MIN_RETURNS",
    "expected_max_sharpe",
    "probabilistic_sharpe",
    "deflated_sharpe",
    "sharpe_ratio",
    "from_returns",
]

# Euler-Mascheroni, from the expected-maximum-of-N-normal formula.
EULER_GAMMA = 0.5772156649015329

# Below this a skew/kurtosis estimate is noise, so PSR is reported as
# not-measurable rather than computed from a meaningless denominator.
MIN_RETURNS = 8

# A DSR is a probability, and 0.95 is the conventional bar for "this is
# not the tail of my search". Deliberately demanding: the entire point
# is that the bar sits above zero, and a 0.90 bar would let through
# roughly one lucky winner per ten searches.
DSR_GATE = 0.95

# PSR's denominator square-roots to something <= 0 when the return
# series is degenerate. Rather than emit a NaN that reads as a verdict,
# treat it as not-measurable.
_MIN_VARIANCE_FLOOR = 1e-12


def _norm() -> statistics.NormalDist:
    return statistics.NormalDist()


def expected_max_sharpe(n_trials: int) -> Optional[float]:
    """Expected maximum Sharpe across ``n_trials`` independent trials.

    The asymptotic expected maximum of N draws from a standard normal
    (Bailey & Lopez de Prado 2014, eq. 8):

        E[max] ~= (1-g) * Phi^-1(1 - 1/N) + g * Phi^-1(1 - 1/(N*e))

    with g the Euler-Mascheroni constant. This is the number a strategy
    must EXCEED to be distinguishable from the best of N coin flips of
    the same quality.

    Returns None for n_trials < 1, which is unmeasurable rather than
    zero: Phi^-1(1 - 1/0) has no meaning, and Phi^-1(0) is -inf.
    """
    n = int(n_trials)
    if n < 1:
        return None
    if n == 1:
        return 0.0
    norm = _norm()
    e = math.e
    first = norm.inv_cdf(1.0 - 1.0 / n)
    second = norm.inv_cdf(1.0 - 1.0 / (n * e))
    return (1.0 - EULER_GAMMA) * first + EULER_GAMMA * second


def probabilistic_sharpe(
    sharpe: float,
    n: int,
    skew: float = 0.0,
    kurtosis: float = 0.0,
    benchmark: float = 0.0,
) -> Optional[float]:
    """PSR: probability the true Sharpe exceeds ``benchmark``.

    Non-annualised, per-observation Sharpe. The formula:

        PSR = Phi( (SR - SR*) * sqrt(n-1)
                   / sqrt(1 - g3*SR + ((g4-1)/4)*SR^2) )

    ``skew`` is g3 and ``kurtosis`` is g4 (Pearson, so normal = 3).
    The denominator is the variance of the Sharpe estimate under
    non-normality; skipping it is what makes a naive
    "is Sharpe positive" test over-confident on fat-tailed crypto
    returns.

    Returns None when n < 2 or the variance term is non-positive, both
    of which mean the question cannot be asked.
    """
    if n is None or int(n) < 2:
        return None
    sr = float(sharpe)
    n = int(n)
    variance_term = (
        1.0
        - float(skew) * sr
        + ((float(kurtosis) - 1.0) / 4.0) * sr * sr
    )
    if variance_term <= _MIN_VARIANCE_FLOOR:
        return None
    z = (sr - float(benchmark)) * math.sqrt(n - 1) / math.sqrt(variance_term)
    return _norm().cdf(z)


def deflated_sharpe(
    sharpe: float,
    n: int,
    n_trials: int,
    skew: float = 0.0,
    kurtosis: float = 0.0,
) -> dict:
    """The trial-corrected, non-normality-corrected significance test.

    Returns a dict rather than a bare float, because the two numbers a
    reader needs are different: the observed Sharpe (what you measured)
    and the DSR (whether it beats the tail of N trials). Reporting only
    the DSR loses the ability to see how far off the mark a strategy
    is, and reporting only the Sharpe is the mistake this module exists
    to prevent.

    ``verdict`` is "deflated-ok" when the DSR clears
    ``DSR_GATE``, "deflated" when the Sharpe failed to beat the expected
    maximum of N trials, and None (with ``dsr`` also None) when the
    question was unmeasurable.
    """
    observed_max = expected_max_sharpe(n_trials)
    dsr = None
    reason = None
    if observed_max is None:
        reason = f"n_trials={n_trials!r} is not a usable trial count"
    elif int(n) < MIN_RETURNS:
        reason = (
            f"n={n} returns is below the {MIN_RETURNS} needed to estimate "
            f"skew and kurtosis; PSR is not measurable, not zero"
        )
    else:
        dsr = probabilistic_sharpe(
            sharpe, n, skew=skew, kurtosis=kurtosis, benchmark=observed_max
        )
        if dsr is None:
            reason = (
                "the Sharpe estimate has non-positive variance under these "
                "moments; the series is degenerate"
            )
    return {
        "sharpe": float(sharpe),
        "n": int(n),
        "n_trials": int(n_trials),
        "expected_max_sharpe": observed_max,
        "dsr": dsr,
        "verdict": (
            None if dsr is None
            else ("deflated-ok" if dsr >= DSR_GATE else "deflated")
        ),
        "reason": reason,
        "gate": DSR_GATE,
    }


def sharpe_ratio(returns: Sequence[float]) -> Optional[float]:
    """Per-observation Sharpe (mean/stdev, no annualisation).

    None when fewer than 2 returns or when every return is identical
    (stdev 0 -> not a bad strategy, an unmeasurable one).
    """
    values = [float(r) for r in returns]
    if len(values) < 2:
        return None
    sd = statistics.stdev(values)
    if sd <= _MIN_VARIANCE_FLOOR:
        return None
    return statistics.fmean(values) / sd


def _moments(values: Sequence[float]) -> tuple[float, float]:
    """Sample skew and Pearson kurtosis.

    Fisher's definition (biased estimator, g2-style), which is the one
    the PSR formula is conventionally fed in practice. For n in the
    tens-to-hundreds this differs negligibly from the unbiased form.
    """
    n = len(values)
    mean = statistics.fmean(values)
    m2 = sum((v - mean) ** 2 for v in values) / n
    m3 = sum((v - mean) ** 3 for v in values) / n
    m4 = sum((v - mean) ** 4 for v in values) / n
    if m2 <= _MIN_VARIANCE_FLOOR:
        return 0.0, 3.0
    sd = math.sqrt(m2)
    skew = (m3 / (sd ** 3)) if sd > 0 else 0.0
    kurtosis = (m4 / (m2 * m2)) if m2 > 0 else 3.0
    return skew, kurtosis


def from_returns(returns: Sequence[float], n_trials: int) -> dict:
    """Deflated Sharpe straight from a return series.

    The convenience entry point, and the one callers should use: it
    keeps the four inputs consistent, which is exactly where hand-rolled
    versions go wrong (passing an ANNUALISED Sharpe with a per-observation
    n, or skew/kurtosis from a different series).
    """
    values = [float(r) for r in returns]
    n = len(values)
    sr = sharpe_ratio(values)
    skew, kurtosis = _moments(values) if n >= 2 else (0.0, 3.0)
    if sr is None:
        return {
            "sharpe": None,
            "n": n,
            "n_trials": int(n_trials),
            "expected_max_sharpe": expected_max_sharpe(n_trials),
            "dsr": None,
            "verdict": None,
            "reason": (
                "sharpe is unmeasurable: fewer than 2 returns, or every "
                "return is identical"
            ),
            "gate": DSR_GATE,
        }
    out = deflated_sharpe(sr, n, n_trials, skew=skew, kurtosis=kurtosis)
    out["skew"] = skew
    out["kurtosis"] = kurtosis
    return out