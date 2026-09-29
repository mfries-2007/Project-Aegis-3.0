# Kronos Review — what it is, and where it fits AEGIS

**Reviewed 2026-09-27.** Repo: github.com/shiyu-coder/Kronos (MIT,
AAAI 2026). This doc is the decision record; nothing is integrated yet.

## What Kronos actually is

The first open-source **foundation model for K-lines**: a decoder-only
Transformer pre-trained on **12 billion candles from 45 exchanges**.
Two-stage design:

1. A **tokenizer** quantizes continuous OHLCV windows into discrete
   hierarchical tokens (price dynamics + volume/amount in one
   vocabulary).
2. An **autoregressive Transformer** models candle sequences like an
   LLM models text: given the last N candles, sample the next M,
   probabilistically.

Output is a **full forecast path** — future OHLCV candles, not a
direction flag. `sample_count` paths can be averaged for distributional
forecasts (T / top_p control spread). Live BTC/USDT 24h demo exists.

**Model zoo (relevant to us):**

| Model | Params | Context | Open? |
|---|---|---|---|
| Kronos-mini | 4.1M | 2048 | ✅ |
| Kronos-small | 24.7M | 512 | ✅ |
| Kronos-base | 102.3M | 512 | ✅ |
| Kronos-large | 499.2M | 512 | ❌ |

**License MIT, code readable, fine-tuning scripts released** (tokenizer
then predictor, torchrun, Qlib-based example on daily A-share data).

## Where it is genuinely ahead of AEGIS

1. **Cross-market priors.** AEGIS's evidence tables learn from OUR
   trades only (n≈300 total). Kronos has seen 45 exchanges' micro
   structure — its prior on "what a squeeze breakout looks like" is
   trained on billions of candles. That is exactly the
   "ahead of normal traders" intelligence gap the operator asked for.
2. **Distributional, not point, forecasts.** Our probability engine
   emits bull/bear probabilities from hand-built features. Kronos
   natively answers "what do the next 120 1m closes look like, with
   spread?" — the raw material for stop/target placement and
   P(touch-SL-before-TP) computed from sampled paths instead of
   Gaussian assumptions.
3. **Volatility-regime awareness is learned, not hand-tuned.** Our
   ETH-vs-BTC geometry problem (round 4) is precisely the kind of
   per-symbol character difference a foundation model absorbs from
   pre-training.

## Where AEGIS is ahead of Kronos (and why we don't rip anything out)

1. **Kronos is a forecaster, not a trader.** No fees, no position
   lifecycle, no regime gates, no evidence ledger, no kill switch.
   The repo's own README warns the demo backtest is not a production
   system. Our fee-wall math, pre-registered gates and verdict tiers
   are the parts that keep us honest — keep them as the decision
   authority.
2. **Hardware.** This machine is an i5-4200U (2 cores, 1.6 GHz,
   12 GB RAM, no GPU). Kronos-small on CPU: a 400-candle context,
   120-step autoregressive sample takes ~10-60 s depending on
   sample_count — useless inside a 30-second decision loop, and torch
   (+CUDA-adjacent wheels) is a ~2-3 GB dependency our 12 GB-RAM
   laptop cannot spare alongside the live app. **Kronos does not run
   in the decision path on this hardware. Full stop.**
3. **Lookahead discipline.** The model is trained on data through its
   cutoff — our embargo/OOS conventions would need to apply to any
   fine-tuning set, or we import leakage into the evidence chain we
   just spent weeks making honest.

## Integration plan — staged, evidence-gated

**Stage 0 — offline oracle (no app changes, this is the right first
move):** a standalone `tools/kronos_oracle.py` that runs Kronos-mini
(4.1M params — CPU-feasible for OFFLINE batches) over our saved candle
archives (BTC/ETH 1m/5m), producing a forecast table: for each
historical bar, the sampled next-120-close distribution (P10/median/
P90, P(SL-before-TP) for the geometry that actually fired). Compare:
- Did the forecast P10/P90 envelope contain realized price more often
  than our ATR-band assumption? (calibration gate ≥ 60% containment)
- Would P(forecast)-weighted confidence have improved the round-4
  ETH cells' net? (the same pre-registered gate format we already use)

**Stage 1 — if Stage 0 calibrates: fine-tune on OUR candles** (their
released scripts, CPU, mini model): BTC/ETH 1m+5m archives only.
Then the oracle table becomes a nightly artifact like the expectancy
report — evidence the human reads, not a live dependency.

**Stage 2 — live assist, gated by hardware:** the only sanctioned live
use on this laptop is a **nightly batch**: after the 22:55 round,
forecast the next day's 4 legs once (minutes of CPU, fine overnight),
store the paths, and let the confidence layer read tomorrow's
pre-computed P10/P50/P90 as ONE more dampen-only feature
(same clamp/guardrail family as ML/evidence/decay layers). No
inference inside the 30-second tick.

**Stage 3 — only on new hardware (future):** a small dedicated box
even a used GPU laptop changes everything — then Kronos-small joins
the live path as a real-time probability feature. Not before.

## Decision

Adopt the **Stage 0 oracle** as the next research task after round 5
verifies the geometry experiment. Do not add torch to the app
environment; the oracle runs in an isolated venv (or a pip
--target folder) so the live app's footprint stays unchanged. The
verdict doc format is pre-registered in docs/ROUND_CHANGES.md style:
calibration containment + net-improvement gate, else the idea dies
cleanly.

---

## Stage 0 RESULT (2026-09-27/28 run) — DIES CLEANLY

Pre-registered verdict, no spin:

| | ETHUSD | BTCUSD |
|---|---|---|
| eval points (n) | 30 | 30 |
| horizon | 120m, 4 paths/point | 120m, 4 paths/point |
| calibration (mid-horizon containment) | **20.0%** | **6.7%** |
| gate | >= 60% | >= 60% |
| directional accuracy | 60.0% | **46.7%** (below coin flip) |
| median envelope width @ end | 0.297% of price | 0.052% of price |
| median cost/point (2 threads) | 64 s | 63 s |

**The gate is not close.** The zero-shot Kronos-mini envelope contains
realized price 3-9x LESS often than required — realized price escaped
the band routinely. On BTC the forecast paths are near-degenerate
(0.05% median width ≈ one 1m candle) AND still miss, and directional
accuracy is worse than random. The model, zero-shot on our data, has
no usable signal at the 1m/120m horizon.

- Net-improvement replay (Stage 0b) is NOT justified: there is nothing
  to weight confidence with — garbage in, garbage out.
- Stage 1 (fine-tune on our candles) remains the only resurrection
  path, and the evidence budget for it is one bounded attempt AFTER
  the fee/maker levers are exhausted — not before. The CPU cost
  measured here (~63 s/point, ~16h wall for 60 points under
  contention) also means any future run belongs on the nightly
  schedule, never interactive.
- Artifacts: data/kronos_oracle/oracle_{ETHUSD,BTCUSD}_*.json,
  aggregator `tools/kronos_evidence.py` (prints this table on demand).

## Stage-1 fine-tune result (2026-09-29) — FAIL, and the failure mode is now measured

Fine-tuned Kronos-mini on AEGIS's own BTC 1m archive (1080 train / 120 val windows,
context 256, pred 60, 4 epochs, teacher forcing on both token streams, tokenizer frozen,
4.1M trainable params; train CE collapsed to ~0.03). Then re-ran the IDENTICAL Stage-0
protocol (n=30, lookback 400, horizon 120, sample_count 4, same eval points):

| Metric | Zero-shot | Fine-tuned | Gate |
|---|---|---|---|
| Raw containment (end) | 6.7% | **6.7%** | >= 60% |
| Directional accuracy | 46.7% | **46.7%** | > 50% |
| Median band width | 0.052% | 0.206% | — |

Fine-tuning changed nothing on the metrics that matter. Split-conformal calibration
(10 strictly-earlier windows, never eval points) needed a **4.9x** widening of the
model's own bands to reach 70% containment — i.e. the model's self-declared
uncertainty is ~5x too narrow, and even then the honest band is ~1.0% of price over
2h, which is roughly what a plain ATR envelope already gives AEGIS for free.

**Diagnosis:** teacher-forced fine-tuning collapses the model's output diversity
(train CE 0.03 = near-deterministic tokens), so sampled paths barely diverge and the
P10-P90 envelope loses all meaning. Direction was never learned (46.7% = coin flip).

**Standing verdict:** Kronos stays BENCHED. The fine-tune was the last sanctioned
resurrection path and it failed its gate. The durable asset from this work is the
evaluation harness itself (tools/kronos_oracle.py: walk-forward containment +
direction + conformal calibration + round-guard) — reusable on any future
forecasting candidate at near-zero marginal cost.
