"""PM-1..PM-5 evaluation harness.

Loads the fee-free corpus, runs each component on it, and prints the
numbers. Read-only: writes nothing to the trade or learning stores.

This exists so the precision-method claims in docs/ can be checked
against the same corpus rather than asserted. Every figure it prints is
reproducible with:

    python -m tools.precision_methods_report
"""
from __future__ import annotations

import glob
import json

CORPUS_GLOB = "data/research/candidates_*.jsonl"


def load_corpus(pattern=CORPUS_GLOB):
    rows = []
    for path in sorted(glob.glob(pattern)):
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if row.get("outcome"):
                    rows.append(row)
    return rows


def section(title):
    print()
    print("=" * 72)
    print(title)
    print("=" * 72)


def report_meta_labeling(rows):
    from learning.meta_labeling import build_meta_dataset, evaluate_meta_labeler

    section("PM-2  META-LABELING (purged walk-forward, fee-adjusted label)")
    X, y, times, bars, _ = build_meta_dataset(rows)
    print(f"meta rows          {len(X):,}")
    print(f"positive rate      {y.mean():.3f}  (net_R > 0, after fees)")
    result = evaluate_meta_labeler(X, y, times, bars, n_splits=5)
    for key in ("folds_scored", "oos_auc", "null_auc", "beats_null",
                "take_rate", "net_r_all", "net_r_taken", "improvement",
                "positive_rate_all", "positive_rate_taken"):
        print(f"{key:18} {result.get(key)}")
    print(f"{'leakage_audit':18} {result.get('leakage_audit')}")
    if result.get("note"):
        print(f"note: {result['note']}")
    return result


def report_purged_kfold(rows):
    import numpy as np

    from learning.purged_kfold import leakage_audit, purged_kfold

    section("PM-5  PURGED K-FOLD (per-fold overlap purge + embargo)")
    times = np.asarray([r["time"] for r in rows], dtype="float64")
    bars = np.asarray([r.get("bars") or 0 for r in rows], dtype="float64")
    plan, _ = purged_kfold(times, bars, n_splits=5, embargo=0.01)
    print(f"{'fold':>5} {'train':>8} {'test':>7} {'purged':>8} {'embargo':>8}")
    for entry in plan:
        print(f"{entry['fold']:>5} {len(entry['train_index']):>8} "
              f"{len(entry['test_index']):>7} {entry['purged_rows']:>8} "
              f"{entry['embargoed_rows']:>8}")
    total_purged = sum(e["purged_rows"] for e in plan)
    print(f"\ntotal rows purged for label overlap: {total_purged:,}")
    print(f"audit: {leakage_audit(plan, times, bars)}")


def report_hold_time(rows):
    section("PM-3  QUANTILE REGRESSION OF HOLD TIME")
    from learning.hold_time_quantiles import evaluate_hold_time

    result = evaluate_hold_time(rows)
    if not result.get("sufficient"):
        print(f"refused: {result.get('note')}")
        return result
    scored = result.get("rows_scored") or 0
    print(f"rows                    {result.get('rows'):,}")
    print(f"folds scored            {result.get('folds_scored')}")
    print(f"rows scored (held out)  {scored:,}")
    print(f"median hold (minutes)   "
          f"{(result.get('median_hold_minutes') or 0.0):.1f}")
    print(f"leakage audit           {result.get('leakage_audit')}")
    coverage = result.get("quantile_coverage") or {}
    losses = result.get("quantile_pinball") or {}
    print("\nquantile   pinball    realised coverage   target")
    for q in sorted(coverage, key=float):
        target = float(q)
        print(f"  {target:.2f}     {losses.get(q, float('nan')):8.3f}   "
              f"{coverage[q]:.3f}               {target:.2f}")
    print(f"\ntime-risk threshold    {result.get('time_risk_minutes')} min")
    print(f"predicted over risk    "
          f"{(result.get('predicted_over_risk') or 0.0):.4f}")
    print(f"actual over risk       "
          f"{(result.get('actual_over_risk') or 0.0):.4f}")
    if result.get("note"):
        print(f"note: {result['note']}")
    return result


def report_hmm(rows):
    section("PM-4  HMM REGIME REFINEMENT")
    from learning.hmm_regime import evaluate_regime_hmm

    result = evaluate_regime_hmm(rows)
    if result.get("note"):
        print(f"note: {result['note']}")
    for symbol, info in (result.get("symbols") or {}).items():
        print(f"\n{symbol}")
        print(f"  observations        {info['observations']:,} "
              f"(fitted on {info['fitted_on']:,}, stride {info['stride']})")
        print(f"  best k (BIC)        {info['best_k']}")
        print(f"  BIC by k            {info['bic']}")
        print(f"  state weights       {info['state_weight']}")
        print(f"  mean confidence     {info['mean_confidence']:.4f}")
        print(f"  ambiguous (<0.80)   {info['ambiguous_share']:.4f}")
        print(f"  state volatility    {info['state_volatility']}")
        print(f"  self-transition     {info['self_transition']}")
        if info.get("note"):
            print(f"  note: {info['note']}")
    return result


def report_conformal(rows):
    section("PM-1  CONFORMAL PREDICTION INTERVALS")
    from learning.conformal import (
        conformalized_quantile_residuals,
        empirical_coverage,
    )

    import numpy as np

    from learning.purged_kfold import purged_kfold

    times = np.asarray([r["time"] for r in rows], dtype="float64")
    bars = np.asarray([r.get("bars") or 0 for r in rows], dtype="float64")
    stops = np.asarray([r.get("stop_fraction") or 0 for r in rows],
                       dtype="float64")
    usable = np.isfinite(stops) & (stops > 0)
    stops = stops[usable]
    # Predict net R from stop width alone — a deliberately weak base model,
    # so the interval has to do the work.
    toll = 0.00118 / stops
    plan, _ = purged_kfold(times[usable], bars[usable], n_splits=5)
    if not plan:
        print("no usable folds")
        return
    entry = plan[-1]
    cal, test = entry["train_index"], entry["test_index"]
    if len(cal) < 30 or len(test) < 30:
        print("insufficient calibration/test rows")
        return
    half = np.percentile(toll[cal], 50)
    lo_cal, hi_cal = -half - toll[cal], -half + toll[cal]
    result = conformalized_quantile_residuals(lo_cal, hi_cal, -toll[cal],
                                              coverage=0.90)
    if not result.get("ok"):
        print("refused:", result.get("reason"))
        return
    lo, hi = result["interval"](-half - toll[test], -half + toll[test])
    measured = empirical_coverage(lo, hi, -toll[test])
    print(f"base model coverage (before conformal): "
          f"{empirical_coverage(-half - toll[test], -half + toll[test], -toll[test])['coverage']:.3f}")
    print(f"conformal q = {result['q']:.4f}")
    print(f"empirical coverage (after):  {measured['coverage']:.3f} "
          f"+/- {measured['stderr']:.3f} on n={measured['n']}")
    print(f"target: 0.900")


def diagnose_threshold(rows):
    """Why the meta-label gate takes nothing at threshold 0.5.

    A calibrated classifier's probabilities are bounded by what the base
    rate allows: with a 28.9% positive rate, a well-calibrated model never
    reaches 0.5 unless it is genuinely confident about half the book. So
    an absolute 0.5 cut is usually the WRONG operating point for a rare
    positive class - the model can have real, useful ranking (AUC 0.68)
    while never crossing an absolute threshold.

    This prints the score distribution so the threshold is chosen from
    evidence rather than from habit.
    """
    import numpy as np

    from sklearn.ensemble import GradientBoostingClassifier

    from learning.meta_labeling import build_meta_dataset
    from learning.purged_kfold import purged_kfold

    X, y, times, bars, _ = build_meta_dataset(rows)
    plan, _ = purged_kfold(times, bars, n_splits=5)
    entry = plan[-1]
    model = GradientBoostingClassifier(
        max_depth=2, n_estimators=60, learning_rate=0.05,
        subsample=0.8, random_state=7,
    )
    model.fit(X[entry["train_index"]], y[entry["train_index"]])
    proba = model.predict_proba(X[entry["test_index"]])[:, 1]
    print(f"held-out rows   {len(proba):,}")
    print(f"score min       {proba.min():.4f}")
    print(f"score max       {proba.max():.4f}")
    for q in (50, 75, 90, 95, 99):
        print(f"  p{q:<3}         {np.percentile(proba, q):.4f}")
    print(f"base rate       {y[entry['test_index']].mean():.4f}")
    print()
    print("take-rate and mean net_R by score cut (held-out block):")
    stop = X[entry["test_index"]][:, 1]
    tp = X[entry["test_index"]][:, 2]
    y_test = y[entry["test_index"]]
    net = np.where(y_test == 1, tp / np.maximum(stop, 1e-12), -1.0) \
        - 0.00118 / np.maximum(stop, 1e-12)
    print(f"  {'cut':>6} {'take%':>7} {'meanNetR':>10} {'posRate':>8}")
    for cut in (0.0, 0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50):
        mask = proba >= cut
        if not mask.any():
            print(f"  {cut:>6.2f} {'0.0':>7} {'(none)':>10}")
            continue
        print(f"  {cut:>6.2f} {100 * mask.mean():>6.1f}% "
              f"{net[mask].mean():>10.3f} {100 * (net[mask] > 0).mean():>7.1f}%")
    print(f"  {'ALL':>6} {100.0:>6.1f}% {net.mean():>10.3f} "
          f"{100 * (net > 0).mean():>7.1f}%")


def main():
    import sys

    rows = load_corpus()
    print(f"corpus: {len(rows):,} labelled candidates")
    if "--threshold" in sys.argv:
        diagnose_threshold(rows)
        return
    report_purged_kfold(rows)
    report_conformal(rows)
    report_meta_labeling(rows)
    report_hold_time(rows)
    report_hmm(rows)



if __name__ == "__main__":
    main()
