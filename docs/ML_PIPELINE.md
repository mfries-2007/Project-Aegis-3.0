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

## 6. Where the model plugs in — WIRED, and deliberately inert

**Corrected 2026-10-03.** This section previously said "Phase 10+, not
wired yet". That is no longer true and it was misleading anyone trying to
decide whether the model needed integrating. It is integrated and has been
consulting every candidate; it simply refuses to have an effect.

The hook is `strategy/strategy_engine.py:314`, which calls
`decision.confidence_ai.py:evaluate_confidence()` for every valid
candidate, before the confidence floor is applied. Verified live:

```python
>>> from decision.confidence_ai import evaluate_confidence
>>> evaluate_confidence({"strategy": "FVG", "side": "BUY", "confidence": 80})
1.0
```

That `1.0` is the whole answer. The model runs, the gate declines to ship,
and the multiplier stays neutral. The kill switch and risk engine sit
outside this and always run.

### Why it is not shipping yet

From `data/learning/model/metadata.json`, trained 2026-10-03T09:52:58Z:

| Field | Value |
|---|---|
| `eligible_rows` | **44** |
| `oos_auc` | 0.5714 |
| `null_model.mean` (shuffled labels, 20 shuffles) | 0.5572 |
| `null_model.threshold` (mean + 2.0 std) | **0.7635** |
| `samples_at_cutoff` | 1 (the gate needs 30) |
| `folds_evaluated` | 1 of 5 |
| `ship` | **false** |

Ship reasons, verbatim:

- `P>=0.6 subset n=1 < 30`
- `P>=0.6 subset EV is not positive`
- `OOS AUC does not beat the shuffled-label null baseline`

**The third reason is the one to understand.** The trainer does not merely
measure AUC — it shuffles the labels 20 times to measure what AUC *random
data* would produce, and requires the real model to beat that by 2 std. At
0.571 the model is inside the noise band. With 44 rows a boosted-tree model
is indistinguishable from a coin flip, and the system declines to bet real
trades on a coin flip.

That is the correct behaviour, not a malfunction. A model that shipped on
this evidence would look live and quietly lose money.

### What actually unblocks it

Not integration — **data volume**. The design assumed hundreds to thousands
of rows; there are 44. Everything downstream is already waiting:

1. Fix the fee calibration (`AUTOPILOT_DEMO_TASK.md` Blocker B). Labels are
   P&L *after fees*; at a 5x-wrong fee the model learns the wrong thing
   perfectly and the AUC gate measures the wrong signal.
2. Fix the balance/fixture contamination (Blocker A).
3. Run `AEGIS_COLLECTION_MODE=1` — measured 3.8x more admitted trades.
4. The nightly retrain already runs. When `oos_auc > 0.7635` and the
   P>=0.6 subset clears 30 samples, **`ship` flips to true on its own.**

No code change is required for the model to go live. The wiring, the
retrain loop and the gate all exist; the gate opens when the data earns it.

Caveat worth stating: the AUC gate may never pass if the signal genuinely is
not there in this market. That would be the gate working, not a bug.

## 7. What this design deliberately does not do

- No neural nets: N is far too small; boosting wins until records hit ~100k+
- No per-symbol models: regime×strategy is the meaningful split; symbol is a feature
- No reinforcement learning: the action space is one trade decision, not a sequence
- No hyperparameter search nightly: fixed sane defaults; only data grows
