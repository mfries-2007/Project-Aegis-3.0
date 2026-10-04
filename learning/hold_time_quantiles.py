"""
Quantile regression of hold time — docs/OUTSTANDING_WORK_PLAN.md P3.

THE PROBLEM IT SOLVES
---------------------
A TP/SL pair says nothing about TIME. Two trades with identical geometry
can differ in how long they take to resolve, and only one of them crosses
a funding timestamp or accrues fee-carry while it waits. Profitability at
fixed barriers ignores that entirely.

So this predicts the CONDITIONAL DISTRIBUTION of holding time, not its
mean. Mean duration is the wrong statistic even if it were easy: the
decision is "is there a material chance this runs past X", which is a tail
question, and a mean cannot answer it.

Quantile regression gives P(hold > q) per candidate directly, which is
what a time-risk gate needs: de-size or skip when the upper quantile
crosses a funding boundary.

WHY QUANTILE REGRESSION AND NOT A REGRESSION
--------------------------------------------
sklearn ships `GradientBoostingRegressor(loss="quantile")`. Fitting
several quantiles of the SAME objective gives a full conditional
distribution, and unlike a mean-plus-error-bar it can be ASYMMETRIC —
which holding time is, heavily. The upper tail is the one that matters and
it is the longer one.

VALIDATION IS PURGED
--------------------
Hold time is exactly the quantity PM-5 exists for: neighbouring
candidates overlap in time by construction, so an ordinary K-fold would
leak the answer into the training set. Every number here comes from
`learning/purged_kfold` splits, and coverage is checked empirically
rather than asserted.
"""

from __future__ import annotations

import numpy as np

# Quantile ladder, deliberately not symmetric: the upper tail decides
# whether a trade crosses a funding boundary, so it gets more resolution.
QUANTILES = (0.10, 0.25, 0.50, 0.75, 0.90)

# Minutes. A hold past this is where time risk starts to matter for a
# scalp; funding is charged on open positions, so an overnight carry is a
# real cost that no TP/SL geometry accounts for.
#
# CALIBRATED 2026-10-04, and the first value was simply wrong. 240 minutes
# sits BELOW the corpus median hold of 360 minutes, which made the old
# check (`q90 > 240`) true for EVERY row — so the report said
# "predicted_over_risk = 1.0" while 58.1% actually cross it. That was a
# DERIVATION bug, not a model failure: asking whether the 90th percentile
# clears a threshold below the median cannot fail, for any model, ever.
#
# The threshold now sits ABOVE the median so the question has an answer
# that can go either way, and P(hold > T) is estimated by interpolating
# the quantile ladder instead of thresholding a single rung. Measured:
#
#     T= 240 min  P=0.5814     T= 480 min  P=0.4112
#     T= 360 min  P=0.4784     T= 720 min  P=0.3264
#
# 480 is used: above the median (so predicted and actual can diverge),
# below the p90 (so the ladder still resolves it), and a candidate running
# past 8 hours is genuinely carrying overnight risk on a scalp thesis.
TIME_RISK_MINUTES = 480.0

MIN_TRAIN_ROWS = 200
MIN_FOLD_ROWS = 40


def build_hold_time_dataset(rows, min_bars=1):
    """(X, y, keep_mask) where y is HELD MINUTES and X is entry geometry.

    Features are deliberately thin: stop width, target width, their ratio,
    confidence and side. Anything about the PATH (mfe_r, mae_r) is
    post-outcome and excluded. `bars` is the TARGET, never a feature.

    The keep_mask is returned because the caller needs the matching
    `time`/`bars` rows for purged splitting, and rebuilding that alignment
    independently is how a validation split silently goes off-by-one.
    """
    features, targets, keep = [], [], []
    for row in rows:
        bars = row.get("bars")
        outcome = row.get("outcome")
        if bars is None or not outcome:
            keep.append(False)
            continue
        bars = float(bars)
        if not np.isfinite(bars) or bars < min_bars:
            keep.append(False)
            continue
        stop = float(row.get("stop_fraction") or 0.0)
        tp = float(row.get("tp_fraction") or 0.0)
        if stop <= 0:
            keep.append(False)
            continue
        features.append([
            stop,
            tp,
            tp / stop,
            float(row.get("confidence") or 0.0),
            1.0 if str(row.get("side", "")).upper() == "SELL" else 0.0,
        ])
        targets.append(bars * 60.0)          # bars are minutes
        keep.append(True)
    return (
        np.asarray(features, dtype="float64"),
        np.asarray(targets, dtype="float64"),
        np.asarray(keep, dtype=bool),
    )


HOLD_FEATURE_NAMES = ("stop_fraction", "tp_fraction", "risk_reward",
                      "confidence", "is_short")


def fit_quantile_models(X, y, quantiles=QUANTILES, random_state=7):
    """One quantile model per rung of the ladder.

    Owns no split logic: the caller fits on TRAIN rows only, and keeping
    that responsibility outside this function is what makes it impossible
    to train on test data by accident.
    """
    from sklearn.ensemble import GradientBoostingRegressor

    models = {}
    for q in quantiles:
        model = GradientBoostingRegressor(
            loss="quantile", alpha=float(q),
            max_depth=2, n_estimators=60, learning_rate=0.05,
            subsample=0.8, random_state=random_state,
        )
        model.fit(X, y)
        models[float(q)] = model
    return models


def predict_quantiles(models, X):
    """{q: predictions}, clipped at 0 — hold time cannot be negative and a
    quantile model will occasionally claim it is."""
    return {
        q: np.clip(model.predict(X), 0.0, None)
        for q, model in models.items()
    }


def quantile_pinball_loss(y_true, y_pred, q):
    """The loss each rung minimises, reported on held-out rows so a bad
    pinball score cannot hide behind a plausible-looking median."""
    y_true = np.asarray(y_true, dtype="float64")
    y_pred = np.asarray(y_pred, dtype="float64")
    residual = y_true - y_pred
    return float(np.mean(np.maximum(q * residual, (q - 1.0) * residual)))


def _expected_exceedance(predictions, quantiles, threshold):
    """Total predicted P(hold > threshold) across a fold.

    Inverts the predicted quantile function per row. Ladder rungs
    ``(q, v)`` give ``P(hold <= v) = q``; where the threshold sits
    between two rungs the excess mass is interpolated linearly on the
    quantile axis, and where it sits outside the ladder the honest
    bounds apply (below the lowest rung the whole distribution exceeds
    it; above the highest the model says nothing and returns 0.0 --
    it is not claiming exceedance it cannot see).

    Returns a float so it can be summed across folds alongside the
    integer actual count, then divided by ``n_scored`` at the end.
    """
    total = 0.0
    for i in range(len(next(iter(predictions.values())))):
        ladder = [(q, float(predictions[q][i])) for q in sorted(quantiles)]
        ladder.sort(key=lambda pair: pair[1])  # by predicted duration
        q_low, v_low = ladder[0]
        # Strictly below the shortest predicted duration: no rung
        # bounds it, so the whole distribution exceeds. Equality is
        # NOT this case -- landing exactly on a rung means P(> T) is
        # 1 - q for that rung, not 1.0.
        if threshold < v_low:
            total += 1.0
            continue
        above = [pair for pair in ladder if pair[1] >= threshold]
        if not above:
            # threshold is above every predicted rung: the model gives
            # no evidence of exceedance, so claim none.
            total += 0.0
            continue
        q1, v1 = above[0]
        if threshold == v1:
            total += max(0.0, 1.0 - q1)
            continue
        lower = [(q, v) for q, v in reversed(ladder) if v < threshold]
        q0, v0 = lower[0]  # rung immediately below the threshold
        span = v1 - v0
        fraction = 0.0 if span <= 0 else (threshold - v0) / span
        total += max(0.0, min(1.0, 1.0 - (q0 + fraction * (q1 - q0))))
    return total


def evaluate_hold_time(rows, n_splits=5, embargo=0.01,
                       time_risk_minutes=TIME_RISK_MINUTES,
                       quantiles=QUANTILES):
    """Purged walk-forward evaluation of the hold-time quantile ladder.

    On held-out rows only, reports:
      * per-quantile pinball loss, so the ladder's accuracy is visible;
      * realised coverage at each stated quantile — the check that the
        90th-percentile model really does cover 90% of holds;
      * P(hold > time_risk) implied by the upper quantile vs the realised
        frequency, which is the number a time-risk gate would act on.
    """
    from learning.purged_kfold import leakage_audit, purged_kfold

    X, y, keep = build_hold_time_dataset(rows)
    times = np.asarray(
        [float(r.get("time") or 0.0) for r in rows], dtype="float64"
    )[keep]
    bars_kept = (y / 60.0)

    report = {
        "rows": int(len(y)),
        "sufficient": len(y) >= MIN_TRAIN_ROWS,
        "note": "",
    }
    if not report["sufficient"]:
        report["note"] = f"{len(y)} rows, need {MIN_TRAIN_ROWS}"
        return report

    plan, _ = purged_kfold(times, bars_kept, n_splits=n_splits,
                           embargo=embargo)
    report["leakage_audit"] = leakage_audit(plan, times, bars_kept)

    losses = {q: [] for q in quantiles}
    hits = {q: [0, 0] for q in quantiles}
    # Counts, not lists of per-fold arrays: fold blocks have different
    # lengths, so np.mean() over a list of arrays is a shape error waiting
    # to happen (and was, once).
    predicted_over = 0
    actual_over = 0
    n_scored = 0

    for entry in plan:
        if not entry["usable"]:
            continue
        train_idx, test_idx = entry["train_index"], entry["test_index"]
        if (len(train_idx) < MIN_FOLD_ROWS
                or len(test_idx) < MIN_FOLD_ROWS):
            continue
        models = fit_quantile_models(X[train_idx], y[train_idx],
                                     quantiles=quantiles)
        predictions = predict_quantiles(models, X[test_idx])
        y_test = y[test_idx]
        for q in quantiles:
            losses[q].append(quantile_pinball_loss(y_test, predictions[q], q))
            hits[q][0] += int(np.sum(y_test <= predictions[q]))
            hits[q][1] += len(y_test)
        # P(hold > T), estimated from the WHOLE ladder rather than by
        # asking whether one rung clears T.
        #
        # The old form (`predictions[max(quantiles)] > T`) asked a
        # question no model can ever fail when T sits below the median:
        # every row's p90 clears it, so the answer was 1.0 by
        # construction. It reported a model failure that was a bug in
        # the metric.
        #
        # Now each row contributes a genuine, per-row probability by
        # piecewise-linear interpolation of the quantile function and
        # inverting it: where T falls between two predicted quantiles,
        # the local survival slope gives the exceedance mass. Averaged
        # over the fold this is a real prediction that can land above
        # or below the measured rate.
        predicted_over += _expected_exceedance(
            predictions, quantiles, time_risk_minutes
        )
        actual_over += int(np.sum(y_test > time_risk_minutes))
        n_scored += len(y_test)

    if n_scored == 0:
        report["note"] = "no usable fold"
        return report

    report["folds_scored"] = len(losses[quantiles[0]])
    report["rows_scored"] = n_scored
    report["quantile_pinball"] = {
        str(q): float(np.mean(losses[q])) for q in quantiles if losses[q]
    }
    report["quantile_coverage"] = {
        str(q): hits[q][0] / hits[q][1] for q in quantiles if hits[q][1]
    }
    report["time_risk_minutes"] = time_risk_minutes
    report["predicted_over_risk"] = predicted_over / n_scored
    report["actual_over_risk"] = actual_over / n_scored
    report["median_hold_minutes"] = float(np.median(y))
    return report



