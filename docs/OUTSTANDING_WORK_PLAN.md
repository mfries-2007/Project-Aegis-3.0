# AEGIS Outstanding Work Plan — everything promised in the docs, not yet applied

**Compiled 2026-09-23 (post-vectorization); corrected 2026-09-24.** Every
item below exists in a
guidance doc (UPGRADE_ROADMAP, RESEARCH_NOTES_2026-09-21, the Tier 1–4
research list, DATA_ACCRUAL_PLAN, REAL_MONEY_READINESS, Phases.md,
INDIA_MARKET_PLAN) but is **not yet in the code** — verified against the
tree today, not copied from stale claims. Items already shipped (drift
monitor, embargo folds, experiment registry, sensitivity maps, deflated
Sharpe, BH multiple-testing, baselines, Monte Carlo, correlation tax,
periodicity, fast sweep, HTF audit, decay monitor, strategy gates,
Polymarket capture) are NOT repeated here.

Each item: what it is → implementation plan → what it improves → source.

---

## TIER A — Highest leverage, build next

### A1. Maker-entry experiment (the ~30% fee lever) — lever SHIPPED, measurement open
- **Shipped 2026-09-23** (commit 760914f): `decision/risk/maker_entry.py`
  verdicts per candidate, paper-engine resting fills at the limit price
  with the maker fee (`rest_candidate`/`update_resting`, 12-bar timeout),
  `entry_order_type` stamped on positions, maker-vs-taker PnL pinned by
  test. **Still open:** the experiment itself — (3) the rest/replace loop
  in `demo_trading_service` so real post-only fills accrue, with
  intended-vs-fill price and fill-rate logged per strategy; (4) the
  `maker_probability` per strategy in the backtest cost model once the
  demo fill rate is known. No verdict is claimable from paper fills
  alone — the whole question is adverse selection on REAL books.
  **The experiment itself is now pre-registered** in
  `docs/MAKER_ENTRY_EXPERIMENT.md`: metrics, stages, stop rules and the
  promote/revert/ drop decision table.
- **Improves:** expectancy directly (~0.04%/side); converts the fee
  wall from a wall into a discount for patient entries.
- **Source:** RESEARCH_NOTES #7 (Hummingbot), Tier 1 list, Part 3 meta-lesson (b).

### A2. Demo-loop throughput: SQLite backlog migration + uptime
- **What:** DATA_ACCRUAL_PLAN names row production as THE bottleneck
  (~9.1/week average, recent true rate ~6× lower). Two concrete
  levers: (a) the SQLite `trades` table backlog — **resolved 2026-09-24
  (ecaa50b), and the premise was wrong:** the 94 rows were 41 real
  trades already ingested plus 53 phantom twins created by an
  INSERT-only `save()` on every stop-move/close, plus 2 smoke tests.
  The writer is now lifecycle-correct (`save_open`/`update_trade`, ids
  stamped, `reason` column persisted) and the twins are archived with
  provenance; (b) demo automation uptime maps ~linearly to rows — still
  the true bottleneck.
- **Plan:** (1) ~~migrate legacy rows~~ done — the learning index
  ingests the 41 rows idempotently; (2) schedule demo automation hours
  (it only accrues while the app runs and is armed); (3) re-run the
  accrual histogram after.
- **Improves:** every learning-layer ETA halves or better; the trainer
  ship gate (needs hundreds of rows) becomes reachable this quarter
  instead of next year.
- **Source:** DATA_ACCRUAL_PLAN.md (re-audit section).

### A3. Funding-rate awareness (Tier 2, now unblocked)
- **What:** perpetuals pay funding every 8h; a 1–8h swing crossing a
  funding timestamp loses more to funding than it saved on fees.
  Zero funding features/filters exist today (verified: only
  periodicity mentions funding timestamps, no rate itself).
- **Plan:** (1) fetch funding rate + next-funding-time from Delta
  public endpoints alongside candles; (2) store in the candle/decision
  context join; (3) features: `funding_sign`, `hours_to_funding`,
  `funding_rate_vs_atr`; (4) dampen-only filter: don't hold THROUGH a
  funding spike against the rate unless expected move ≫ funding.
- **Improves:** the first genuinely market-structure (non-price)
  feature family; removes a silent cost from swing holds.
- **Source:** Tier 2 list, RESEARCH_NOTES (exogenous features).

### A4. Order-book imbalance + depth features (Tier 2)
- **What:** the recorder already captures bid/ask depth; imbalance,
  spread, and depth are absent from ML features. Thin books = wider
  effective fees; deep books = entries you can size into.
- **Plan:** (1) extend the context-join to flatten orderbook payload
  (top-5 imbalance ratio, spread bps, depth-notional within 0.1%);
  (2) add to the drift watch list; (3) gate context: surface
  "book quality" as a confidence input (dampen-only).
- **Improves:** second exogenous family; slippage expectations become
  per-entry instead of a fixed constant.
- **Source:** Tier 2 list, decision_context.jsonl design.

### A5. Slippage measurement (intended vs fill) — recorder HALF SHIPPED
- **Update 2026-09-24:** the recorder DOES persist `intended_entry_price`
  at registration and computes `entry_slippage_bps` on close (the
  A2-session claim "no intended_price" was stale). Maker Stage 1 fills
  also register with the intended price. **Still open:** steps (3)–(4) —
  aggregating measured slippage per strategy×session into the evidence
  tables and feeding distributions (not flat estimates) into the cost
  model.
- **Plan:** (1) recorder already knows mark at registration — persist
  `intended_price` on entry; (2) compute slippage bps on close;
  (3) aggregate per strategy×session into the evidence tables;
  (4) feed the cost model: replace the flat slippage estimate with
  measured distributions.
- **Improves:** real execution-quality metric (the Optiver yardstick);
  backtest cost models stop guessing.
- **Source:** Tier 2 list, REAL_MONEY_READINESS Step 6.

---

## TIER B — Intelligence layers (after Tier A data lands)

### B1. Multi-source evidence fusion (consistency score)
- **What:** SIGNAL + PAPER + DEMO feeds exist but are never compared.
  A strategy should only earn trust when backtest, paper, and demo
  agree within tolerance (WR ±10pts, same-sign expectancy).
- **Plan:** extend the evidence table builder with a per-strategy
  cross-source row: source, n, WR, expectancy, and a consistency
  verdict; disagreement = regime-specific edge or overfit flag.
- **Improves:** stops single-source false confidence; exactly how pros
  triangulate.
- **Source:** Tier 1 list, UPGRADE_ROADMAP P2.5.

### B2. Regime-conditioned ML target
- **What:** the trainer predicts P(profitable); upgrade to
  P(profitable | strategy × regime × session). The Phase 10 cuts prove
  the dimensions exist.
- **Plan:** add strategy/regime/session as categorical features
  (one-hot or target-encoded with the existing leakage discipline);
  keep the ship gates unchanged.
- **Improves:** the model learns "Trend Following in TRANSITION at
  Asia hours loses" instead of one global rate.
- **Source:** Tier 1 list, ML_PIPELINE design §2/§3.

### B3. Feature drift → confidence down-weighting (auto)
- **What:** drift_monitor detects drift and surfaces a verdict;
  confidence_ai reads `_drift_multiplier()` — verify the multiplier is
  actually wired to the drift verdict and degrades when stale (wired
  in confidence_ai.py today; confirm drift file absence fails to 1.0).
- **Plan:** audit the chain nightly-job → drift verdict → multiplier;
  add a test that a stale drift file (mtime > 48h) down-weights.
- **Improves:** the model's P can't silently rot.
- **Source:** Tier 1 list; UPGRADE_ROADMAP P1.6.

### B4. Pause-gate hysteresis
- **What:** strategies pause via nightly memory; no consecutive-loss
  hysteresis (verified: decay_gate has no unpause logic).
- **Plan:** pause after N consecutive regime-specific losses; unpause
  after M wins or K clean rounds; log pause/unpause as learning
  records.
- **Improves:** stops thrash on boundary strategies; makes pauses
  auditable.
- **Source:** Tier 1 list, memory.py design notes.

### B5. Bayesian expectancy tracking (Beta posterior) — SHIPPED 2026-09-24

Built as `learning/bayesian_expectancy.py` (ecaa50b), wired into the
nightly chain, 12 tests. First real report: the flagship cell
(Trend Following|TRENDING_BULL, n=30, raw WR 53%) has a 95% credible
interval of [0.387, 0.674] → UNCERTAIN, which is the honest answer at
41 rows and the reason the raw counts were misleading.

_Original entry follows._
- **What:** raw win-rate counts everywhere; no credible intervals per
  strategy×regime cell.
- **Plan:** Beta(α,β) posterior per cell updated nightly (prior from
  the global mean); report the 5–95% interval beside point estimates
  in the evidence table; small samples shrink toward the mean
  automatically.
- **Improves:** honest small-sample claims; kills fake 100% WR cells.
- **Source:** Tier 3 list.

### B6. Kill criteria pre-registered per strategy
- **What:** gates exist (KEEP/REPAIR/RETIRE), but no pre-registered
  "live WR < X% for N trades → retire" written per strategy before
  trading.
- **Plan:** add a `kill_criteria` block per strategy in
  config/strategy_config.py; the decay monitor checks them each round
  and flags violations as RETIRE.
- **Improves:** Citadel's real moat: knowing when to stop, in writing,
  before the losses.
- **Source:** Tier 3 list, STRATEGY_LIFECYCLE.md.

### B7. Volatility-regime classifier (EWMA forward vol)
- **What:** ATR is backward-looking. RiskMetrics EWMA (λ=0.94) is a
  ~10-line forward vol forecast; realized-vol percentile (1h vs 7d)
  and ATR-squeeze state are absent.
- **Plan:** (1) `indicators/vol_forecast.py` (EWMA + percentile);
  (2) feature + drift watch; (3) strategies self-select: breakouts in
  compression, mean-reversion in expansion (a per-strategy
  `vol_preference` in config, consumed as a dampen-only input).
- **Improves:** makes the vol-regime Tier-2 item forward-looking;
  pairs with the existing regime detector instead of replacing it.
- **Source:** Tier 2 list, RESEARCH_NOTES (GARCH-lite + B&S implied-vol
  note; DVOL implied vol can be a later feature on the same seam).

### B8. Cross-asset filter (ETH/BTC)
- **What:** BTC leads ETH in risk-on moves; no relative-value check
  exists ("don't short ETH when BTC just broke out").
- **Plan:** a decision-gate context module computing short-window
  ETH/BTC ratio momentum + BTC breakout state; dampen-only confidence
  input like the correlation tax.
- **Improves:** institutional-grade signal at zero data cost.
- **Source:** Tier 4 list.

---

## TIER C — Structural (plan first, months)

### C1. Portfolio-level risk engine (gross exposure caps)
- **What:** each trade is sized independently; BTC+ETH ~0.8 correlated.
  The correlation tax dampens per-entry, but there is no max gross
  delta/notional cap across positions.
- **Plan:** extend risk_engine with portfolio view: sum open notional
  across symbols (correlation-bucketed), hard cap + operator alert.
- **Improves:** prevents the classic two-long-one-big-long blowup.
- **Source:** Tier 4 list, UPGRADE_ROADMAP "Professional execution
  controls", Markowitz corollary (real diversification needs corr<0.5
  — SOL phase helps here).

### C2. Session/time-of-day alpha as first-class dimension
- **What:** periodicity ships volume ratios; the RETURN profile
  (Asia range, EU breakout, US trend) is not yet a gate dimension.
- **Plan:** extend learning/periodicity.py to emit
  `bucket_return_profile`; add hour-bucket as a second dimension in
  the evidence tables (session is already a field).
- **Improves:** session-aware gates without new data.
- **Source:** RESEARCH_NOTES P6, Tier 4 list.

### C3. Adversarial replay (luck-vs-signal)
- **What:** replay candles with randomized entry timing / shuffled
  sequences to measure how much of a win is timing luck.
- **Plan:** Monte Carlo trade-order reshuffling exists
  (backtesting/monte_carlo.py); add entry-timing jitter mode (±k
  candles) reusing the same harness.
- **Improves:** separates signal edge from timing luck in every report.
- **Source:** Tier 4 list, backtrader replay idea.

### C4. Adversarial replay / event-driven kernel + venue adapter
- **What:** UPGRADE_ROADMAP Release C: typed events, same strategy
  interface across live/paper/backtest, deterministic simulated
  exchange (latency, partial fills, rejects), Delta as one venue
  adapter instead of a dependency spread through decision/UI.
- **Plan:** interface extraction first (venue adapter), then the event
  contracts, then the simulated exchange; each step keeps the parity
  tests green.
- **Improves:** live/paper/backtest can never drift; every order
  lifecycle reproducible.
- **Source:** UPGRADE_ROADMAP Release C + NautilusTrader section.

### C5. Persistence hardening (crash-safe JSONL, reconciliation)
- **What:** P1.3/P1.4: single-writer locking, fsync policy, atomic
  rotation, malformed-line quarantine, startup reconciliation against
  the exchange with operator-approved repairs.
- **Plan:** one persistence module owning JSONL append semantics
  (journal chain already half-does this); reconciliation command
  comparing JSONL/SQLite/paper state; startup classification of
  unknown orders.
- **Improves:** survives crashes without silent data loss; unknown
  exchange state becomes explicit instead of overwritten.
- **Source:** UPGRADE_ROADMAP P1.

### C6. Static quality gates + CI
- **What:** P1.7: Ruff, type checker, dependency audit, secret
  scanning, coverage thresholds, CI matrix. THREAT_MODEL checklist is
  unticked.
- **Plan:** minimal first: Ruff + secrets scan + the two live-credential
  tests marked opt-in (they currently error at collection).
- **Improves:** catches whole bug classes before they reach a round.
- **Source:** UPGRADE_ROADMAP P1.7, THREAT_MODEL checklist.

### C7. Test-environment repair (P0.1 — still open)
- **What:** full pytest collection ends in a Windows access violation
  importing pandas on Python 3.14; live-credential tests fail at
  import. Targeted suites run green, full suite doesn't.
- **Plan:** pin a supported Python/dependency matrix in a clean venv;
  mark live tests opt-in via env guard; get `pytest` (whole suite)
  green in CI-conditions.
- **Improves:** the P0 audit item that gates everything else's trust.
- **Source:** UPGRADE_ROADMAP P0.1.

### C8. SOL/DOGE expansion (Phase E1–E4) + India analyser
- **What:** written today in INDIA_MARKET_PLAN.md — spec + capture,
  analyser-only round, paper season, gated demo; India profit-triggered.
- **Plan:** in the doc; sequenced behind the profit trigger.
- **Improves:** real diversification (SOL ~0.3 corr to BTC beats every
  per-strategy tweak combined by Markowitz math).
- **Source:** docs/INDIA_MARKET_PLAN.md.

---

## Explicitly NOT to build (docs' standing verdicts)
- FinRL / RL anything — data volume off by 3 orders of magnitude.
- Framework migration to backtrader/vectorbt — rewrite of working code.
- Trading on Polymarket — no synergy with our fee-wall economics.
- Options selling, neural nets, per-symbol models, hyperparameter
  search nightly — all documented as out of scope (ML_PIPELINE §7,
  research notes).

## Sequencing logic (one sentence each)
- **Tier A first** because A1 pays cash (fees) and A2 pays data (rows) —
  both unblock everything downstream.
- **Tier B** consumes the data Tier A produces; B1/B2 are the
  trust-multipliers that make the ML layer shippable.
- **Tier C** items C4/C5/C6/C7 are the "trustworthy release" floor the
  roadmap demands before any capital-bearing path; C8 runs on its own
  calendar.

## Precision-methods survey (2026-09-25) — what would sharpen prediction next

Scope note: touch-probability (first-passage), Beta-Binomial/Kelly
tracking, and triple-barrier labeling are already built by the parallel
session (touch_probability.py, bayesian_tracker.py, triple_barrier.py).
This survey lists the complementary methods NOT yet in the tree, ranked
by expected precision gain per unit of implementation effort on an
8 GB laptop with ~50-500 labeled rows.

### P1. Conformal prediction intervals (Tier B, days) — the missing honesty layer
Every AEGIS number is a point estimate with a loose band. Conformal
prediction (Vovk; Angelopoulos & Bates 2023 tutorial) turns any
trained model's scores into distribution-free prediction intervals
with guaranteed coverage (e.g. "90% of intervals contain the true
outcome") using ONLY exchangeability + a calibration split — no
distributional assumptions, works at n=100. Apply to: the ML trainer's
P(profitable) -> P | interval; touch_probability's barrier estimate ->
distance band; slippage distribution -> next-trade cost band. This is
the cheapest route to "ahead of normal traders": not better point
guesses, but estimates that KNOW their own width.

### P2. Meta-labeling (Tier B, days, López de Prado AFML Ch. 3)
The primary signal (strategy candidate) says LONG/SHORT; a secondary
model predicts only WHETHER THAT SIGNAL WILL PROFIT, gating size or
fire. This is precisely AEGIS's confidence stack done right: rather
than one model learning strategy+regime+session jointly (n-starved),
train the meta-model on the triple_barrier labels the parallel session
is already producing, with features the tree already logs (regime,
session, spread, periodicity ratio, evidence verdicts). Expected: the
fee-wall-passing candidates get sized by their own learned
reliability instead of a global confidence scale.

### P3. Quantile regression of hold time (Tier B, ~2 days)
Profitability at fixed TP/SL ignores TIME risk: a scalp held 6 hours
crosses funding and eats fee-carry. Quantile regression (LightGBM
objective='quantile') on duration given entry features gives P(hold
> q) per candidate; gate or de-size candidates whose predicted
duration distribution reaches funding timestamps. Cheap: same frame,
same folds as the trainer, one new objective.

### P4. HMM regime refinement (Tier C, week)
The regime labels are threshold rules on ADX/strength/volatility. A
2-3 state Gaussian HMM fit on 1h returns (hmmlearn, pure numpy
fallback possible) yields PROBABILISTIC regime membership — the
evidence tables and confidence layers get p(state) instead of a hard
label, dissolving the boundary-candle misclassification that the
TRANSITION ban was built around. At current data volumes this trains
in seconds; it is the principled version of the vol-regime layer the
research notes' Tier 2 asks for.

### P5. Purged K-fold with embargo upgrade (Tier B, 1 day)
The trainer's expanding folds + embargo are right for contiguous
folds; López de Prado's purged K-fold adds PER-FOLD purge+embargo with
label-overlap accounting (uses the triple-barrier vertical barrier to
compute exact overlap). Combines with P2: meta-label training sets are
where leakage bites hardest.
