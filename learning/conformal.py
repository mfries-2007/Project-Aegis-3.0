"""
Conformal prediction intervals — Vovk; Angelopoulos & Bates (2023).

"THE MISSING HONESTY LAYER" (docs/OUTSTANDING_WORK_PLAN.md P1).

Every number AEGIS reports is a point estimate with a loose, invented
band. Conformal prediction replaces the invented band with one whose
coverage is guaranteed by construction, from exchangeability plus a
calibration split. No distributional assumption, no parametric form, and
it works at n=100.

The guarantee is finite-sample and MARGINAL, and the distinction matters:
"90% of the intervals we produce contain their outcome" is a statement
about the METHOD, not about any one interval. A given interval may still
miss. What conformal removes is the possibility that the stated width is
simply wrong — the actual failure mode here, since every existing band in
the system is a hand-chosen constant.

WHY IT MATTERS MORE HERE THAN MOST PLACES
-----------------------------------------
The measured fee toll is 2.287R per trade against a gross edge of
0.175R (docs/ROUND_CHANGES.md, 2026-10-03). Every strategy decision is
made on differences of that size. A point estimate with no error bar
cannot support a decision at that ratio.

TWO VARIANTS IMPLEMENTED
------------------------
* SPLIT CONFORMAL — one calibration split; calibrates any score function,
  so it works with whatever model the caller already has.
* CONFORMALIZED QUANTILE REGRESSION (CQR) — calibrate the RESIDUALS of
  an existing quantile model. Needs a base model; gives sharper intervals
  where the base model is good, and genuinely non-constant width. Wired
  to PM-3.

Both are validated by an EMPIRICAL coverage check, because a conformal
implementation claiming 90% and delivering 71% is worse than no interval
at all — it is the same class of error as the KRONOS bands this repo
already rejected.
"""

from __future__ import annotations

import numpy as np

# Coverage levels the system may claim. Fixed rather than arbitrary: a
# caller wanting 95% must edit this, so every interval in the repo states
# its coverage from one place.
ALLOWED_COVERAGES = (0.80, 0.90, 0.95)

# Below this, coverage estimates are not worth printing: the standard error
# of an empirical coverage rate at n is sqrt(p(1-p)/n), which at n=20 is
# wider than the interval it measures.
MIN_CALIBRATION_ROWS = 30


def _check_coverage(coverage):
    coverage = float(coverage)
    if not any(abs(coverage - a) < 1e-9 for a in ALLOWED_COVERAGES):
        raise ValueError(
            f"coverage {coverage} is not one of {ALLOWED_COVERAGES}. Add it "
            "there deliberately rather than passing an arbitrary number no "
            "document will have claimed."
        )
    return coverage


def quantile_of_nonconformity(scores, coverage):
    """The finite-sample conformal quantile.

    Uses the ceil((n+1)(1-alpha))/n order-statistic correction. Skipping it
    is the classic conformal bug: it makes the guarantee slightly optimistic
    and, at these sample sizes, measurably so.
    """
    scores = np.asarray(scores, dtype="float64")
    scores = scores[np.isfinite(scores)]
    n = scores.size
    if n == 0:
        return float("nan")
    level = min(1.0, np.ceil((n + 1) * coverage) / n)
    level = max(level, 1.0 / n)
    return float(np.quantile(scores, level, method="higher"))


def split_conformal_interval(calibration, coverage=0.90):
    """Split conformal from an already-computed score function.

    `calibration` is a sequence of (y_true, score) pairs — the
    nonconformity of each held-out point. This module deliberately owns no
    model: it calibrates whatever score it is handed, which keeps it usable
    by the trainer, by PM-3's quantile models, and by anything added later.

    Returns {ok, q, n, coverage, interval, half_width}, or a refusal dict
    with a reason when the sample is too small to claim anything.
    """
    coverage = _check_coverage(coverage)
    scores = np.asarray([s for _, s in calibration], dtype="float64")
    n = int(scores.size)
    if n < MIN_CALIBRATION_ROWS:
        return {
            "ok": False,
            "n": n,
            "coverage": coverage,
            "reason": (
                f"{n} calibration rows, need {MIN_CALIBRATION_ROWS}. At "
                "this n the empirical coverage is wider than the interval "
                "it would measure, so no guarantee is claimed."
            ),
        }
    q = quantile_of_nonconformity(scores, coverage)
    return {
        "ok": True,
        "q": q,
        "n": n,
        "coverage": coverage,
        "interval": lambda point: (point - q, point + q),
        "half_width": q,
    }


def conformalized_quantile_residuals(
    lower_quantiles, upper_quantiles, y_true, coverage=0.90
):
    """CQR (Romano, Patterson & Candes) calibration.

    The base model supplies a lower and an upper predictive quantile; the
    calibration set measures how far off it actually was, per point:

        score_i = max(q_lo(x_i) - y_i,  y_i - q_hi(x_i))

    and the interval becomes the model's own interval widened by the
    conformal quantile of that score. Because the base quantiles carry the
    heteroscedasticity, the width can vary per point — which matters when
    volatility, as here, dominates whether a trade pays for itself.

    The score is 0 wherever the outcome is inside the base band and equals
    the one-sided violation where it is not, so it is floored at 0 rather
    than allowed to go negative.
    """
    coverage = _check_coverage(coverage)
    lower = np.asarray(lower_quantiles, dtype="float64")
    upper = np.asarray(upper_quantiles, dtype="float64")
    y = np.asarray(y_true, dtype="float64")
    if not (lower.shape == upper.shape == y.shape):
        raise ValueError(
            f"shape mismatch: lower {lower.shape}, upper {upper.shape}, "
            f"y {y.shape}"
        )

    usable = np.isfinite(lower) & np.isfinite(upper) & np.isfinite(y)
    n = int(usable.sum())
    if n < MIN_CALIBRATION_ROWS:
        return {
            "ok": False,
            "n": n,
            "coverage": coverage,
            "reason": f"{n} finite calibration rows, need "
                      f"{MIN_CALIBRATION_ROWS}",
        }

    scores = np.maximum(lower[usable] - y[usable], y[usable] - upper[usable])
    scores = np.maximum(scores, 0.0)
    q = quantile_of_nonconformity(scores, coverage)
    return {
        "ok": True,
        "q": q,
        "n": n,
        "coverage": coverage,
        "interval": lambda lo, hi: (lo - q, hi + q),
        "half_width": q,
    }


def empirical_coverage(lower, upper, y_true):
    """Fraction of outcomes inside their interval.

    Not part of the guarantee — the guarantee is theoretical. This is the
    CHECK on it, and the number that must be printed beside any coverage
    claim.
    """
    lower = np.asarray(lower, dtype="float64")
    upper = np.asarray(upper, dtype="float64")
    y = np.asarray(y_true, dtype="float64")
    usable = np.isfinite(lower) & np.isfinite(upper) & np.isfinite(y)
    n = int(usable.sum())
    if n == 0:
        return {"n": 0, "coverage": None, "stderr": None}
    inside = (y[usable] >= lower[usable]) & (y[usable] <= upper[usable])
    p = float(inside.mean())
    return {
        "n": n,
        "coverage": p,
        "stderr": float(np.sqrt(p * (1.0 - p) / n)) if n > 1 else None,
    }

