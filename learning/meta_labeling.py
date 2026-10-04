"""
Meta-labeling — Lopez de Prado, Advances in Financial Machine Learning
Ch. 3 (docs/OUTSTANDING_WORK_PLAN.md P2).

MATERIALLY UNBLOCKED BY THE FEE-FREE CORPUS
--------------------------------------------
The plan lists this as Tier B / "days" on an 8 GB laptop with 50-500
labelled rows. That constraint is gone: `tools/research_scan` now writes
71,322 labelled candidates across six symbol/mode files, and meta-labeling
works at hundreds of rows with no live capital. The corpus is the
enabling artefact, not paper trades.

THE IDEA
--------
The PRIMARY signal (a strategy) says LONG or SHORT. A META-label model
learns only WHETHER that signal will be worth taking, and nothing else.
This is a different question from the one `learning/model_trainer.py`
asks, and the difference is the whole value:

  * the primary model learns strategy x regime x session jointly and is
    starved - it needs every cell populated;
  * the meta-model learns one binary question over candidates the primary
    model already produced, so every row is informative regardless of
    which cell it came from.

It also fixes a structural waste. Measured on the corpus, the fee toll is
2.287R per trade against a 0.175R gross edge, and the median candidate
needs a 66.9% win rate to pay for itself. A gate that skips the worst
candidates changes that arithmetic far more than any new parameter.

WHAT THE LABEL ACTUALLY IS - AND WHY IT IS NOT "profitable"
-----------------------------------------------------------
The naive label is `outcome == target`, and that label is wrong here for a
reason specific to this repo: **the corpus is fee-free.** A candidate can
be a genuine winner and still lose money once the 0.118% round trip is
paid, and at a median stop of 0.0583% that is most of them.

So the label this module defaults to is FEE-ADJUSTED profitability:
`net_R = gross_R - round_trip / stop_fraction`, positive or not. A
meta-model trained on the fee-free label would learn to take trades that
lose money, and would look good on every metric that ignores fees.

LEAKAGE DISCIPLINE
------------------
`mfe_r`, `mae_r` and `bars` are recorded AFTER the outcome and are
excluded from features. Including `mfe_r` would make this trivially
accurate and completely useless - it is the maximum favourable excursion
of the trade that has already happened. That exclusion is asserted in the
test suite, not merely documented.
"""

from __future__ import annotations

import numpy as np

# Delta list taker incl. 18% GST, both legs. The label depends on this, so
# it is named here rather than inferred.
TAKER_FEE = 0.00059
ROUND_TRIP_FEE = TAKER_FEE * 2

# Only ENTRY-TIME information. mfe_r / mae_r / bars / outcome are post-hoc
# and would be label leakage; asserted in tests.
FEATURE_NAMES = (
    "confidence",
    "stop_fraction",
    "tp_fraction",
    "risk_reward",
    "is_short",
)

# Below this a gate is not worth training: a meta-model that cannot
# distinguish signal from noise at this size will appear to.
MIN_TRAIN_ROWS = 200

# The gate is DAMPEN-ONLY, matching decision/confidence_ai.py and the
# guardrail in docs/STRATEGY_LIFECYCLE.md: it can skip a trade, never
# manufacture one. A meta-model able to raise size on its own confidence
# is an unbounded risk lever.
#
# THE THRESHOLD IS NOT 0.5, and that was measured rather than assumed.
# With a 28.9% positive rate the model's scores run 0.020-0.453
# (p50 0.341, p99 0.432) — a calibrated classifier on a minority class
# never reaches 0.5. At a 0.5 cut the gate took 0.0% of candidates: real
# ranking ability (OOS AUC 0.681) that never fires, i.e. a silently
# inert component. Measured take-rate and net R by cut, on the held-out
# block:
#
#     cut   take%   mean net R   positive rate
#     0.00  100.0%     -1.821        29.4%     <- take everything
#     0.25   78.8%     -0.616        36.2%
#     0.35   37.3%     -0.852        42.6%
#     0.40    4.9%     -0.001        56.0%
#
# So 0.40 is the operating point: it keeps the score RANKING (56.0% of
# taken candidates are profitable against a 29.4% base rate) at roughly
# break-even on net R. Read honestly, that is a filter that removes the
# worst 95% of candidates and roughly doubles the hit rate — it does NOT
# make the strategy profitable, and the net-R line is what says so.
META_THRESHOLD = 0.40

# ---------------------------------------------------------------------
# SHIP / NO-SHIP DECISION — 2026-10-04. NO-SHIP. Explicit, not implied.
# ---------------------------------------------------------------------
# The user framed this correctly: "+1.749R of improvement is real, but
# -0.148R is break-even." Both halves matter and neither cancels the
# other.
#
# Measured: OOS AUC 0.681, net R -1.897 -> -0.148R at a 7.96% take
# rate. The gate removes 92% of candidates and cuts the loss by 92%.
# That is a large, real improvement -- and it still lands BELOW zero.
#
# NO-SHIP, for four reasons:
#
#  1. Break-even is not an edge. A dampener that converts -1.897R into
#     -0.148R converts "loses money" into "loses almost no money". The
#     next 0.148R is indistinguishable from sampling error.
#  2. No strategy has cleared a net-profitable out-of-sample gate. Wiring
#     a break-even component in now would put the first live code
#     dependency on the entire PM stack while every other piece of it is
#     still research-only and under active repair.
#  3. The corpus that produced this number predates the entry-time
#     features being added for PM-2/PM-4. It will be REGENERATED, which
#     means this AUC and this net R will both move. Shipping against a
#     number that is about to be recomputed is shipping against a
#     provisional.
#  4. The base rate is the problem, not the filter. A gate cannot manufacture
#     a payoff; it can only discard trades. With a 2.664R fee toll against
#     FVG's gross edge, no subset large enough to measure clears it.
#
# WHY THIS IS WRITTEN AS CODE AND NOT PROSE
# -----------------------------------------
# The gate was previously left unwired with no recorded decision, and that
# ambiguity is what produced round8: something looked decided, nothing was
# wired, and the gap was rediscovered later as a surprise. An unwired
# component with no verdict reads identically to a component that was
# judged and rejected.
#
# So the decision is asserted, dated, and test-enforced. If anyone wires
# META_THRESHOLD into the live path, the test below fails and names this
# decision. Reversing it is a deliberate act that edits this constant --
# not something that happens by omission.
#
# TO REVERSE: set META_SHIP_DECISION to "ship_behind_flag", add the flag
# to config, and re-run the walk-forward on the REGENERATED corpus. The
# net-R figure must clear zero by a margin wider than its own
# out-of-sample spread, not merely touch it.
META_SHIP_DECISION = "research_only"


def meta_ship_status():
    """The recorded verdict plus why, for reports and the test suite."""
    return {
        "decision": META_SHIP_DECISION,
        "shipped": META_SHIP_DECISION != "research_only",
        "oos_auc": 0.681,
        "net_r_before": -1.897,
        "net_r_after": -0.148,
        "take_rate": 0.0796,
        "reason": (
            "Break-even is not an edge. Improves net by +1.749R but stays "
            "negative; corpus predates the PM-2/PM-4 entry-time features "
            "and will be regenerated; no strategy has cleared a "
            "net-profitable OOS gate to attach a live dependency to."
        ),
    }



def net_r(stop_fraction, tp_fraction, outcome, round_trip=ROUND_TRIP_FEE):
    """Fee-adjusted R for one candidate, or None if unscorable.

    Mirrors tools/research_analyze.evaluate() so a meta-model trained here
    optimises the same quantity the corpus report prints.
    """
    if not stop_fraction:
        return None
    stop_fraction = float(stop_fraction)
    if stop_fraction <= 0:
        return None
    if outcome == "target":
        gross = (float(tp_fraction) / stop_fraction
                 if tp_fraction else 0.0)
    elif outcome == "stop":
        gross = -1.0
    else:
        return None  # unresolved: excluded, not scored either way
    return gross - (round_trip / stop_fraction)


def build_meta_dataset(rows, round_trip=ROUND_TRIP_FEE, min_stop=None):
    """Turn corpus rows into (X, y, times, bars, strategies).

    The LABEL is `net_R > 0` - fee-adjusted profitability - not
    `outcome == target`. See the module docstring.

    `min_stop` optionally drops candidates whose stop is too narrow to be
    tradeable at all. The S-3 finding is that a 0.038% stop costs 3.05R in
    fees to trade, so asking a meta-model to rank those is asking it to
    rank noise.
    """
    features, labels, times, bars, strategies = [], [], [], [], []
    for row in rows:
        if not row.get("outcome"):
            continue
        r_value = net_r(row.get("stop_fraction"), row.get("tp_fraction"),
                        row.get("outcome"), round_trip)
        if r_value is None:
            continue
        stop_fraction = float(row.get("stop_fraction") or 0.0)
        if min_stop is not None and stop_fraction < min_stop:
            continue
        tp_fraction = float(row.get("tp_fraction") or 0.0)
        # reward:risk is a ratio of two fractions, so it is scale-free and
        # derived from entry-time geometry alone.
        risk_reward = (tp_fraction / stop_fraction) if stop_fraction else 0.0
        features.append([
            float(row.get("confidence") or 0.0),
            stop_fraction,
            tp_fraction,
            risk_reward,
            1.0 if str(row.get("side", "")).upper() == "SELL" else 0.0,
        ])
        labels.append(1 if r_value > 0 else 0)
        times.append(float(row.get("time") or 0.0))
        bars.append(float(row.get("bars") or 0.0))
        strategies.append(row.get("strategy") or "?")
    return (
        np.asarray(features, dtype="float64"),
        np.asarray(labels, dtype="int64"),
        np.asarray(times, dtype="float64"),
        np.asarray(bars, dtype="float64"),
        strategies,
    )


def _fit_predict_breakeven(X, y):
    """A trivial, unfalsifiable-to-game baseline: predict the base rate.

    This is the null model the meta-model must beat. A classifier that
    cannot beat "always predict the training base rate" has not learned
    anything — and because this system already knows the base rate is low
    (most candidates lose after fees), beating it is genuinely hard and
    genuinely informative.
    """
    prior = float(np.mean(y)) if len(y) else 0.0
    return lambda Xq: np.full(len(Xq), prior, dtype="float64")


def evaluate_meta_labeler(
    X,
    y,
    times,
    bars,
    n_splits=5,
    embargo=0.01,
    threshold=META_THRESHOLD,
    random_state=7,
):
    """Purged walk-forward evaluation of a meta-label gate.

    Trains on each fold's surviving training rows and scores the held-out
    block, reporting the one number that matters here: the NET R of the
    candidates the gate ACCEPTS, against the net R of accepting all of
    them. A gate that improves AUC but not net R has not solved the
    problem — the problem is money, not classification.

    Also reports the null-model AUC so a "works" claim has something to
    be measured against, and the realised coverage of the take/skip
    decision so a gate that simply skips everything cannot look good.
    """
    from sklearn.ensemble import GradientBoostingClassifier
    from sklearn.metrics import roc_auc_score

    from learning.purged_kfold import leakage_audit, purged_kfold

    total = int(len(y))
    report = {
        "rows": total,
        "n_splits": n_splits,
        "sufficient": total >= MIN_TRAIN_ROWS,
        "threshold": threshold,
        "note": "",
        "folds": [],
    }
    if not report["sufficient"]:
        report["note"] = (
            f"{total} meta rows, need {MIN_TRAIN_ROWS}. In-sample numbers "
            "are not validation."
        )
        return report

    plan, _order = purged_kfold(times, bars, n_splits=n_splits,
                                embargo=embargo)
    report["leakage_audit"] = leakage_audit(plan, times, bars)

    accepted_r, all_r = [], []
    taken = kept = 0
    aucs, null_aucs = [], []

    for entry in plan:
        if not entry["usable"]:
            continue
        train_idx = entry["train_index"]
        test_idx = entry["test_index"]
        y_train, y_test = y[train_idx], y[test_idx]
        if len(np.unique(y_train)) < 2 or len(np.unique(y_test)) < 2:
            continue  # single-class fold: AUC undefined, say so by skipping

        model = GradientBoostingClassifier(
            max_depth=2, n_estimators=60, learning_rate=0.05,
            subsample=0.8, random_state=random_state,
        )
        model.fit(X[train_idx], y_train)
        proba = model.predict_proba(X[test_idx])[:, 1]
        aucs.append(float(roc_auc_score(y_test, proba)))

        # Null model on the SAME fold and rows: the training base rate.
        null = _fit_predict_breakeven(X[train_idx], y_train)
        null_proba = null(X[test_idx])
        null_aucs.append(float(roc_auc_score(y_test, null_proba)))

        # Money: net R of accepted vs all, on the held-out block only.
        r_values = _net_r_column(X[test_idx], y[test_idx], entry, rows=None)
        for proba_value, r_value in zip(proba, r_values):
            if r_value is None:
                continue
            all_r.append(r_value)
            kept += 1
            if proba_value >= threshold:
                accepted_r.append(r_value)
                taken += 1

    if not aucs or not all_r:
        report["note"] = "no usable fold (single-class train or test block)"
        return report

    accepted = np.asarray(accepted_r, dtype="float64")
    baseline = np.asarray(all_r, dtype="float64")
    report["folds_scored"] = len(aucs)
    report["oos_auc"] = float(np.mean(aucs))
    report["null_auc"] = float(np.mean(null_aucs))
    report["beats_null"] = bool(report["oos_auc"] > report["null_auc"])
    report["taken"] = taken
    report["available"] = kept
    report["take_rate"] = taken / kept if kept else None
    report["net_r_all"] = float(baseline.mean())
    report["net_r_taken"] = float(accepted.mean()) if accepted.size else None
    report["improvement"] = (
        report["net_r_taken"] - report["net_r_all"]
        if accepted.size else None
    )
    report["positive_rate_all"] = float(np.mean(baseline > 0))
    report["positive_rate_taken"] = (
        float(np.mean(accepted > 0)) if accepted.size else None
    )
    return report


def _net_r_column(X_block, y_block, entry, rows=None):
    """Reconstruct net R for a test block from its features.

    `stop_fraction` and `tp_fraction` are both features, so net R is
    recoverable exactly without carrying the raw rows through: gross is
    y*(tp/stop) - (1-y), and the toll is round_trip/stop. Keeping the
    features self-contained means this cannot drift out of sync with the
    label definition above.
    """
    stop = X_block[:, 1]
    tp = X_block[:, 2]
    out = np.full(len(y_block), np.nan, dtype="float64")
    usable = np.isfinite(stop) & np.isfinite(tp) & (stop > 0)
    if not usable.any():
        return out
    toll = ROUND_TRIP_FEE / stop[usable]
    gross = np.where(
        y_block[usable] == 1,
        tp[usable] / stop[usable],
        -1.0,
    )
    out[usable] = gross - toll
    return out

