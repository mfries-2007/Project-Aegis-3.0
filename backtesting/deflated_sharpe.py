"""Research-only Sharpe-ratio honesty checks (Phase C).

Implements the Bailey & Lopez de Prado probabilistic Sharpe ratio (PSR)
and deflated Sharpe ratio (DSR) on PER-TRADE returns.

Deliberate design choice: returns are never annualized. Trade frequency
is a strategy property, so an annualized Sharpe built from trade PnLs
bakes the frequency assumption into the number. PSR/DSR work identically
per period; the period here is "one trade".

- PSR(SR*) = P(true SR > SR*) given the observed mean, variance, skew,
  and kurtosis of per-trade returns and the number of observations.
- DSR = PSR against SR0, where SR0 is the expected MAXIMUM Sharpe ratio
  across N independent trials estimated from the trials' own SR
  dispersion. This is the haircut for "we tried many configurations".

Advisory only: never changes execution, thresholds, or the model path.
"""

from __future__ import annotations

import math
import statistics

# Below this many observations the moment estimates are noise.
MIN_OBSERVATIONS = 20


def _moments(values):
    n = len(values)
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / n
    if var <= 0.0:
        return mean, 0.0, 0.0, 0.0
    sd = math.sqrt(var)
    skew = sum((v - mean) ** 3 for v in values) / n / sd**3
    kurt = sum((v - mean) ** 4 for v in values) / n / sd**4
    return mean, sd, skew, kurt


def _psr(sr, benchmark, n, skew, kurt):
    """P(true SR > benchmark) for an observed per-period SR."""
    inside = 1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr * sr
    denom = math.sqrt(max(inside, 1e-12))
    z = (sr - benchmark) * math.sqrt(n - 1) / denom
    # NormalDist.cdf returns the probability; clamp numerical spill.
    return min(1.0, max(0.0, statistics.NormalDist().cdf(z)))


def probabilistic_sharpe(returns, benchmark=0.0):
    """PSR of the per-trade Sharpe against `benchmark`.

    Returns a dict; sufficient=False under MIN_OBSERVATIONS or zero
    variance (all trades identical — no information).
    """
    values = [float(r) for r in returns or []]
    n = len(values)
    if n < MIN_OBSERVATIONS:
        return {
            "sufficient": False,
            "observations": n,
            "note": f"only {n} trades (< {MIN_OBSERVATIONS}); PSR unreliable",
        }
    mean, sd, skew, kurt = _moments(values)
    if sd <= 0.0:
        return {
            "sufficient": False,
            "observations": n,
            "note": "zero variance in returns; PSR undefined",
        }
    sr = mean / sd
    psr = _psr(sr, float(benchmark), n, skew, kurt)
    return {
        "sufficient": True,
        "observations": n,
        "sharpe_per_trade": round(sr, 6),
        "benchmark": float(benchmark),
        "prob_true_sharpe_above_benchmark": round(psr, 4),
        "skew": round(skew, 4),
        "kurtosis": round(kurt, 4),
    }


def expected_max_sharpe(trial_sharpes, n_trials=None):
    """Expected maximum SR across N trials from the trials' own dispersion.

    Bailey & Lopez de Prado: SR0 = sqrt(V[SR]) * ((1-skew)*Z + skew*Z'),
    Z = Phi^-1(1 - 1/N), Z' = Phi^-1(1 - 1/(N*e)). Falls back to plain Z
    when the trial SRs carry no usable skewness.

    ``n_trials`` (2026-10-20, §4.2 line 11): the dispersion is
    estimated from the OBSERVED trial Sharpes (a grid's cells), but
    the deflation must be priced at the number of configurations
    actually tried — the experiment registry's count, which is larger
    than one grid. A value below the observed count is clamped UP to
    it: deflating against fewer trials than were observed would
    shrink SR0 and flatter the result.
    """
    trials = [float(s) for s in trial_sharpes or []]
    observed = len(trials)
    if observed < 2:
        return None
    n = observed if n_trials is None else max(int(n_trials), observed)
    mean, sd, skew, _ = _moments(trials)
    del mean
    if sd <= 0.0:
        return None
    nd = statistics.NormalDist()
    z = nd.inv_cdf(1.0 - 1.0 / n)
    z2 = nd.inv_cdf(1.0 - 1.0 / (n * math.e))
    return math.sqrt(sd * sd) * ((1.0 - skew) * z + skew * z2)


def deflated_sharpe(returns, trial_sharpes):
    """DSR: PSR against the trial-set's expected-maximum Sharpe.

    `trial_sharpes` must contain the per-trade Sharpe of every
    configuration tried on the same data (e.g. every sensitivity-grid
    cell). With fewer than 2 trials deflation is impossible; the caller
    gets sufficient=False and should use probabilistic_sharpe instead.
    """
    base = probabilistic_sharpe(returns)
    if not base.get("sufficient"):
        return {
            "sufficient": False,
            "observations": base.get("observations", 0),
            "note": base.get("note", "returns insufficient"),
        }
    sr0 = expected_max_sharpe(trial_sharpes)
    if sr0 is None:
        return {
            "sufficient": False,
            "observations": base["observations"],
            "note": "need >= 2 trial Sharpes (sensitivity grid) to deflate",
        }
    values = [float(r) for r in returns]
    mean, sd, skew, kurt = _moments(values)
    sr = mean / sd
    psr = _psr(sr, sr0, len(values), skew, kurt)
    return {
        "sufficient": True,
        "observations": len(values),
        "sharpe_per_trade": round(sr, 6),
        "trials": len(trial_sharpes),
        "sr0_expected_max": round(sr0, 6),
        "prob_true_sharpe_above_sr0": round(psr, 4),
        "verdict": (
            "EDGE SURVIVES DEFLATION" if psr >= 0.95 else "EDGE NOT ESTABLISHED"
        ),
    }
