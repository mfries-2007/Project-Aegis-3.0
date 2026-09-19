# Phase 9 — ML Training Pipeline (design)

How AEGIS turns accumulated trade records into a model that predicts, per
strategy|regime group, whether the next signal is likely profitable — and how
the nightly job keeps it current.

Everything below describes the already-built substrate plus the training layer
that rides on it. No new storage formats are introduced.

---

## 1. What a training row is

One row = one closed trade from `learning/records/` (JSONL, one file per
day). Fields come from three joined sources:

| Source | Fields | Notes |
|---|---|---|
| Trade record | symbol, trade_mode, strategy, direction, entry/exit price+time, pnl, pnl_pct, fees, quantity, r_multiple, holding_minutes | money math corrected per config/instruments.py |
| decision_context.jsonl join | indicators at entry (rsi, adx, atr, ema stack, bollinger width), regime tag, orderbook depth/imbalance | joined by signal_id; missing context → row marked `context_ok=false` and excluded from feature training (kept for outcome stats) |
| Live state | leverage, lot size at entry | guards against geometry drift |

**Label:** `pnl > 0` (binary profitable/not). Secondary regression target:
`r_multiple` (kept for later; not used by the first model).

**Excluded from training, always:** `source=MANUAL` demo trades (review-only
trail), any row failing money-math validation (quantity ≠ lots × lot_size).

## 2. Features

Categorical (one-hot): strategy, trade_mode (SCALP/SWING), symbol, regime,
direction, session bucket (Asia/EU/US from entry hour IST).

Numeric (raw, tree models need no scaling): rsi_14, adx_14, atr_pct
(ATR/close), ema_stack_slope, bb_width_pct, vwap_distance_pct, orderbook
imbalance, spread_bps, r_multiple_target_distance (|TP-entry|/ATR), stop
distance in ATRs, holding_minutes (log1p), hour-of-day.

**Leakage rules (hard):** every numeric feature is computed from data
available *at entry time only*. Exit-side fields never appear as features.
`holding_minutes` is only legal because it stands in for "target distance was
close" at entry, and is dropped if it ever correlates > 0.9 with the label.

## 3. Model choice

**Gradient-boosted trees** (`sklearn.ensemble.HistGradientBoostingClassifier`)
— chosen over Naive Bayes and logistic regression because:

- feature interactions dominate in this problem (a regime only matters *given*
  a strategy; RSI only matters *given* trend), and NB's independence
  assumption is exactly wrong here;
- mixed categorical/numeric, small N (hundreds–thousands of rows), heavy
  tail-robust defaults, no scaling needed;
- trains in seconds on this laptop (RAM budget: model < 5 MB).

Calibration matters more than accuracy here: the model's job is to output
**P(profitable)**, consumed as a confidence multiplier by the decision layer
(the existing `min_confidence` gate). Isotonic calibration
(`CalibratedClassifierCV(method="isotonic")`) on the training fold.

The P(profitable) buckets (0–0.2, …, 0.8–1.0) are already surfaced by the
model report; a bucket is "becoming predictive" when realized win rate rises
monotonically across buckets with ≥ 20 samples each — that check lives in the
report, not in training.

## 4. Walk-forward evaluation (out-of-sample by construction)

The evaluator (`learning/model.py` + `backtesting/walk_forward.py` pattern)
never trains and tests on the same period:

1. Sort records by close time. Split into K folds by **time** (default 5).
2. For fold i: train on folds 0..i-1 (expanding window), test on fold i.
   Isotonic calibration fitted inside the training portion only.
3. Report per fold and aggregate: accuracy, AUC, log loss, plus the
   decision-useful one — **expected value of taking only trades where
   P(profit) ≥ 0.6** versus taking everything.
4. A model ships to live confidence-gating only when OOS AUC > 0.55 **and**
   the P ≥ 0.6 filtered subset has positive EV and ≥ 30 OOS samples.
   Below that, the nightly job keeps the previous model (or none) —
   "not good enough yet" is a valid nightly outcome, same policy as the
   strategy pause gate.

In-sample metrics are printed for reference but marked INSAMPLE and are
never used for any gate.

## 5. Nightly retrain flow

`app/services/nightly_learning.py` already runs ingest + stats after app
close (Task Scheduler). The training step appends after stats:

```
ingest (all three sources: SIGNAL, PAPER, DEMO-automated)
  → stats
  → walk-forward train/evaluate          ← new
  → if gates pass: save model + metadata to data/learning/model/
       model.pkl, metadata.json (trained_through, folds, oos_auc, ev, n)
    else: keep previous model, log the reason
  → evidence.json regenerated (existing)
```

Idempotent: re-running on the same records produces the same model.
Notification (already built) gains one line: model updated / kept + OOS AUC.

Retrain cost: ingest ~seconds, training ~seconds, evaluation ~seconds —
the nightly job stays well under a minute on this laptop.

## 6. Where the model plugs in (Phase 10+, not wired yet)

The decision layer's confidence computation consults the model, if present:
`confidence_multiplier = f(P(profitable))` mapped through the same
`min_confidence` threshold that already exists in config/strategy_config.py.
Until the gates above pass, the file is absent and the multiplier is 1.0 —
no behavior change. The kill switch and risk engine sit *outside* this and
always run.

## 7. What this design deliberately does not do

- No neural nets: N is far too small; boosting wins until records hit ~100k+
- No per-symbol models: regime×strategy is the meaningful split; symbol is a feature
- No reinforcement learning: the action space is one trade decision, not a sequence
- No hyperparameter search nightly: fixed sane defaults; only data grows
