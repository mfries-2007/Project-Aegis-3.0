"""Trial accounting: how many times did we look before calling this a winner?

THE PROBLEM
-----------
`learning/evidence.py` calls a strategy validated when its win rate
clears a flat `TARGET_WIN_RATE = 80.0`. That number is doing no work at
all, and it is not that 80% is the right bar -- it is that the bar is
the SAME for one strategy examined and for four hundred. Every extra
group looked at makes the best-looking group better-looking by chance
alone, and a constant threshold silently ignores that.

The same omission sits in `learning.model_trainer.gate_verdict`: it
gates on an absolute OOS AUC with no term for how much searching
produced it.

WHY THIS IS ITS OWN MODULE
--------------------------
There are two callers, and the failure mode of re-deriving this
arithmetic in each is a silent disagreement -- one file would report a
strategy as surviving trial adjustment while the other reports it as
not, with nothing to arbitrate. Same rule as
`config/funding_rates.price_hold`: ONE implementation, so the numbers
cannot drift.

WHAT THIS DOES NOT DO
---------------------
It does not compute a Deflated Sharpe Ratio, because a DSR needs the
Sharpe of *every configuration tried on the same data*, and nothing in
the learning pipeline records that set. `backtesting/sensitivity.py`
and `backtesting/fast_sweep.py` DO record theirs (one Sharpe per grid
cell) and call `backtesting/deflated_sharpe.deflated_sharpe`
correctly. The model ship gate has no equivalent, so this module
reports the trial count it can actually see and says plainly that no
deflation was performed, rather than attaching a DSR-shaped number to
a trial set that was never collected.

THE ONE PLACE IT IS WRONG IF MISREAD
------------------------------------
`expected_best_win_rate` is the bar luck alone tends to clear. A group
BELOW it is not evidence of nothing; it is evidence that the best of N
was not better than noise. A group ABOVE it still has to clear
`best_of_n_significance`. Neither number replaces the win rate, the
trade count, or the expectancy gate -- they are additional terms, and
the design keeps all of them visible.
"""

from __future__ import annotations

import math

# Significance a group must reach to be called validated, AFTER paying
# for having looked at `trials` of them. 0.05 is the conventional bar
# and is deliberately stricter than the previous pass/fail, because
# this term can only ever remove groups that were previously accepted.
SIGNIFICANCE_BAR = 0.05

# Win rate a coin produces. The null for "is this strategy better than
# guessing", and the baseline `expected_best_win_rate` scales from.
NULL_WIN_RATE = 0.5


def binomial_tail_at_least(successes, observations, null_rate):
    """P(X >= successes) for X ~ Binomial(observations, null_rate).

    Exact, not normal-approximated: `observations` here is a trade
    count in the low hundreds, where the normal approximation is
    visibly wrong in the tail, and the tail is the only part anyone
    reads.
    """
    if observations <= 0:
        return None
    successes = int(successes)
    if successes <= 0:
        return 1.0
    if successes > observations:
        return 0.0
    total = 0.0
    for count in range(successes, observations + 1):
        total += (
            math.comb(observations, count)
            * (null_rate ** count)
            * ((1.0 - null_rate) ** (observations - count))
        )
    return min(1.0, max(0.0, total))


def best_of_n_significance(
    wins, trials, observations, null_rate=NULL_WIN_RATE
):
    """P(the best of `trials` reaches `wins` with no skill at all).

    This is the multiple-comparisons correction: 1 - P(X < wins)^trials.
    A single group with a 70% win rate looks impressive; the best of
    forty does not, because a 70% group turns up by itself fairly often
    among forty coin-ish samples.

    Returns a dict rather than a float so `None` (not measurable) can
    travel beside the number instead of being read as certainty.
    """
    if not trials or trials < 1:
        return {
            "significant": False,
            "significance": None,
            "reason": "no trials counted; a single group cannot need a "
                      "multiple-comparison correction, but it also cannot "
                      "claim one was performed",
            "trials": 0,
        }
    per_draw = binomial_tail_at_least(wins, observations, null_rate)
    if per_draw is None:
        return {
            "significant": False,
            "significance": None,
            "reason": "no observations; nothing to compare",
            "trials": int(trials),
        }
    best = 1.0 - ((1.0 - per_draw) ** int(trials))
    best = min(1.0, max(0.0, best))
    return {
        "significant": best < SIGNIFICANCE_BAR,
        "significance": round(best, 6),
        "reason": (
            f"best of {int(trials)} group(s) at {null_rate:.0%} baseline "
            f"reaches {wins}/{observations} by chance alone with "
            f"probability {best:.4f}; bar is {SIGNIFICANCE_BAR}"
        ),
        "trials": int(trials),
    }


def expected_best_win_rate(
    trials, observations, null_rate=NULL_WIN_RATE
):
    """The win rate the best of `trials` clears by luck alone.

    Normal approximation on the binomial proportion:
    z = Phi^-1(1 - 1/N), so the bar rises with the number of groups
    examined. This is the human-readable companion to
    `best_of_n_significance` -- the same correction in units a reader
    can check by hand.
    """
    trials = int(trials or 0)
    observations = int(observations or 0)
    if trials < 2 or observations <= 0:
        return None
    try:
        z = _norm_inv_cdf(1.0 - 1.0 / trials)
    except ValueError:
        return None
    p = float(null_rate)
    variance = p * (1.0 - p) / observations
    return round(min(1.0, p + z * math.sqrt(variance)), 6)


def _norm_inv_cdf(q):
    """Standard-normal quantile. stdlib has no erfinv, so Acklam's
    rational approximation -- ~1e-9 accurate over the open unit
    interval, which is far tighter than a win rate is reported."""
    if not 0.0 < q < 1.0:
        raise ValueError(f"q out of range: {q}")
    a = (-3.969683028665376e+01, 2.209460984245205e+02,
         -2.759285104469687e+02, 1.383577518672690e+02,
         -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02,
         -1.556989798598866e+02, 6.680131188771972e+01,
         -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01,
         -2.400758277161838e+00, -2.549732539343734e+00,
         4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01,
         2.445134137142996e+00, 3.754408661907416e+00)
    p_low, p_high = 0.02425, 1 - 0.02425
    if q < p_low:
        t = math.sqrt(-2 * math.log(q))
        return (((((c[0] * t + c[1]) * t + c[2]) * t + c[3]) * t + c[4])
                * t + c[5]) / ((((d[0] * t + d[1]) * t + d[2]) * t + d[3])
                               * t + 1)
    if q > p_high:
        t = math.sqrt(-2 * math.log(1 - q))
        return -(((((c[0] * t + c[1]) * t + c[2]) * t + c[3]) * t + c[4])
                 * t + c[5]) / ((((d[0] * t + d[1]) * t + d[2]) * t + d[3])
                                * t + 1)
    t = q - 0.5
    r = t * t
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4])
            * r + a[5]) * t / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3])
                               * r + b[4]) * r + 1)


def describe(trials, wins=None, observations=None,
             null_rate=NULL_WIN_RATE):
    """The full accounting block both callers embed in their report.

    `deflated_sharpe` is deliberately None with a reason. DSR needs the
    per-configuration Sharpe of every trial, the model gate does not
    record them, and emitting a number shaped like a DSR without them
    would be the same failure this module exists to prevent.
    """
    trials = int(trials or 0)
    account = {
        "trials": trials,
        "null_win_rate": null_rate,
        "significance_bar": SIGNIFICANCE_BAR,
        "deflated_sharpe": None,
        "deflated_sharpe_reason": (
            "no trial Sharpe set is recorded for the learning pipeline, so "
            "no Deflated Sharpe is computable here. "
            "backtesting/sensitivity.py and backtesting/fast_sweep.py DO "
            "record one per grid cell and deflate correctly; this gate "
            "does not have the equivalent input, so it reports the trial "
            "count it can see and stops there."
        ),
    }
    if wins is not None and observations:
        account["best_of_n"] = best_of_n_significance(
            wins, trials, observations, null_rate
        )
        account["expected_best_win_rate"] = expected_best_win_rate(
            trials, observations, null_rate
        )
    else:
        account["best_of_n"] = best_of_n_significance(
            0, trials, 0, null_rate
        )
        account["expected_best_win_rate"] = None
    return account