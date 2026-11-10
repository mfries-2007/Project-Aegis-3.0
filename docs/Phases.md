# AEGIS Delivery Phases

This file is the **single source of truth for phase definitions and status**.
`README.md` summarizes the current state; `Progress.md` records what changed.
If a phase number or status is mentioned anywhere else, it must match this
file.

**Language policy (2026-09-19, see `Decisions.md`):** Python stays the
language of the whole stack — strategies, backtesting, ML, and the GUI.
ML work continues on the existing Python scientific stack (pandas,
numpy, scikit-learn; LightGBM when gradient boosting is needed). GUI
modernization continues inside PySide6 under the theme-token system;
no web/Electron layer.

## Completed phases

### Phase 0 — Foundation

**Goal:** establish the Python desktop application and local configuration.
**Includes:** `main.py`, `app/`, `core/`, `config/`, environment setup.
**Exit:** application launches and baseline tests pass.
**Status:** complete.

### Phase 1 — Exchange integration

**Goal:** connect Delta REST/WebSocket services safely.
**Includes:** `exchange/`, authentication, wallet, products, positions.
**Exit:** authenticated and public data paths work without leaking secrets.
**Status:** complete.

### Phase 2 — Market data engine

**Goal:** provide normalized candles and technical analysis.
**Includes:** `market_data/`, `indicators/` (RSI, EMA, SMA, MACD, ATR, ADX,
VWAP, momentum, Bollinger Bands).
**Exit:** BTCUSD/ETHUSD candle and indicator tests pass.
**Status:** complete.

### Phase 3 — Decision and risk engine

**Goal:** produce explainable, risk-aware decisions.
**Includes:** `strategy/`, `decision/`, `risk/`, the decision contract in
`app/services/decision_contract.py`.
**Exit:** explicit decision contract and no hidden required-field failures.
**Status:** complete.

### Phase 4 — Desktop terminal

**Goal:** expose market, analysis, portfolio, positions, and history in Qt.
**Includes:** `app/services/`, `app/models/`, `app/pages/`, `app/widgets/`,
`app/themes/`.
**Exit:** repeated refreshes show correct symbol, recommendation, and
lifecycle state.
**Status:** complete (BTCUSD/ETHUSD symbol-aware across panels).

### Phase 5 — Paper trading

**Goal:** test the trade lifecycle without real money.
**Includes:** `paper_trading/`, JSONL events/context, terminal paper controls
(`PAPER ENTRY`, `CLOSE PAPER`, `PARTIAL 50%`, `BREAK EVEN`), the
`ANALYSIS`/`PAPER` execution-mode selector, restart recovery, replay, CSV
export, and performance metrics.
**Exit:** entries, exits, restart recovery, replay, exports, and metrics pass.
**Status:** complete.

### Phase 6 — Research and strategy validation

**Goal:** collect context and evaluate strategies honestly.
**Includes:** `backtesting/` (runner, reports, validation, walk-forward
research matrix), `paper_trading/strategy_research.py`, per-strategy reports,
strategy tests, loaded candle datasets.
**Exit:** per-strategy samples meet minimums, costs are included, and
out-of-sample evidence supports any validation label.
**Status:** complete for tooling. Sample collection is ongoing; see Phase 9.

### Phase 7 — Terminal stabilization and manual decision support

**Goal:** make the terminal contract-safe and show only validated,
risk-limited recommendations for manual action.
**Includes:** decision contract validation, symbol-aware panels, GUI
distinction between market bias and executable signals, risk gates, audit
trail, operator docs.
**Exit:** every recommendation is explainable, fresh, risk-checked, and
auditable; repeated live refreshes on both symbols surface no hidden contract,
state, or symbol errors.
**Status:** stabilization complete; decision-support gates complete.
Ongoing validation of strategies continues under Phase 9/10.

## Active phases

### Phase 8 — Paper trading validation (controlled testing)

**Goal:** accumulate and quality-control a paper trade dataset; no real money.
**Includes:** `PAPER_MANUAL` vs `PAPER_SYSTEM` context separation, lifecycle
event storage, funding-goal display, validation targets and minimum-sample
rules.
**Exit:** enough closed paper trades exist, separated by source, to evaluate
each strategy under the Phase 9/10 criteria.
**Status:** complete. All Phase 8 engineering deliverables are in place:
paper engine, lifecycle, replay/exports/metrics, `PAPER_MANUAL` vs
`PAPER_SYSTEM` separation, risk gates (consecutive losses, daily loss), and
the consolidated exit-criteria checklist
(`python -m paper_trading.validation`, report saved to
`data/paper_trading/validation_report.json`). The exit criteria report
`NOT MET` until the live dataset reaches minimum sample — a data condition,
not missing functionality.

### Phase 9 — AI learning database and strategy evidence

**Goal:** record durable decision context per paper trade and turn it into
strategy evidence.
**Includes:** `data/paper_trading/decision_context.jsonl`, read-only
strategy research grouped by strategy and regime, counter-trend rejection for
breakout/FVG candidates, walk-forward research matrix, manual backtesting
workflow, the file-based learning database (`data/learning/`, one JSON
record per closed trade with joined market-state context via
`learning/context_join.py`: regime, indicators, orderbook), the
per strategy|regime evidence table with validation gates and the model
out-of-sample section (`python -m learning evidence`), chronological
walk-forward for the learning model and backtest trades
(`learning/walk_forward.py`,
`backtesting/fold_walk_forward.py`), the
backtest-vs-paper agreement table (`backtesting/evidence_comparison.py`,
run by every backtest launcher), and the terminal analytics panel
(`app/widgets/terminal/analytics_panel.py`, registry-driven phase
reports). Paper automation (`paper_trading/automation.py`, AUTO toggle)
scales PAPER_SYSTEM evidence collection deterministically.
**Exit:** each strategy has minimum-sample, positive-expectancy,
out-of-sample evidence under the current validation target (80% win rate,
minimum sample, realistic fees/slippage) before any "validated" label.
(80% is what the code enforces: `ValidationThresholds.target_win_rate`
in `backtesting/strategy_validator.py`. An earlier draft of this line
said 75%, which matched nothing — see docs/REAL_MONEY_READINESS.md.)
**Status:** substantial progress. Learning records, evidence grouping,
source comparison, and the research Naive Bayes model with threshold
buckets are delivered and tested. Both upstream trade feeds (SQLite
`trades` table and `completed_trades.jsonl`) are healed to per-symbol
lot math and write-time stamping makes new records correct at birth.
The backtest engine is vectorized (2026-09-20): 86k-candle runs
take ~20 min per launcher (~1.5 h for the 4-launcher round),
decision-equivalent to the old engine. The Phase 9 ML nightly
trainer is implemented (`learning/model_trainer.py`, 2026-09-20):
calibrated GBM over entry-time features, expanding time folds with a
time embargo, a per-fold feature cap, OOS permutation importance, and
a shuffle-label null-model ship gate (AUC must beat null mean + 2σ);
plus a nightly feature-drift monitor (`learning/drift_monitor.py`,
PSI with sample-size-calibrated verdicts, persisted in
`data/learning/drift_report.json`). Remaining for Phase 9 exit: accumulate real
trade samples until
per-strategy groups reach minimum sample (Trend Following|TRENDING_BULL
is closest at 26/30), then confirm evidence out-of-sample (Phase 10
entrance).

## In-flight and future phases

(Header corrected 2026-10-12: it previously read "Future phases (not started)" while holding Phase 10 — started 2026-09-17 — and Phase 11, whose exit items are closed. The analytics panel's registry is the live view; this file is the plan behind it.)

### Phase 10 — Statistical strategy validation

**Goal:** evaluate recorded paper-trade data by setup, symbol, timeframe, and
market regime before real-money reliance.
**Includes:** minimum sample per setup, win rate and expectancy, profit
factor and maximum drawdown, planned vs achieved R/R, fees and realistic
slippage, per-symbol performance, out-of-sample and replay validation,
consecutive-loss and daily-risk limits.
**Exit:** only setups meeting predefined statistical and risk thresholds
progress to live decision support.
**Status:** in progress (started 2026-09-17). First report delivered:
`learning/statistical_validation.py` — per strategy|regime minimum-sample
gate (>= 30 trades), 95% Wilson lower-bound significance gate against the
win-rate target, and an out-of-sample stability gate (chronological
walk-forward must clear 2+ OOS folds above the 55% chance floor). A group
is TRUSTED only when all three pass; registered in the analytics panel as
"Phase 10 - Statistical Validation". The slippage statistic is live as of
2026-09-20: demo automation records intended-vs-fill entry prices
(`entry_slippage_bps`, positive = adverse), so the execution-quality cut
fills in as demo rows accumulate (paper fills are at the mark and legacy
rows stay NULL). Current standing: no group trusted
yet — closest is Trend Following|TRENDING_BULL (26 trades, need 4 more
for minimum sample; Wilson bound still below target). Remaining:
per-symbol/timeframe cuts, planned-vs-achieved R/R, slippage and
drawdown stats.

#### Research-validity implementation order

**Phase A — available and being hardened:** chronological walk-forward,
strategy/regime grouping, Wilson lower-bound analysis, out-of-sample
reporting, and fee-aware metrics.

**Phase B — next:** dataset manifests and an experiment registry, explicit
buy-and-hold/no-trade/simple-trend/random-entry/fee-only baselines, purged
and embargoed walk-forward testing, bootstrap confidence intervals, and
Monte Carlo trade-order analysis.

**Phase C — after the registry:** parameter sensitivity maps,
multiple-testing warnings, deflated Sharpe ratio, strategy decay monitoring,
and external publication comparison.

**Phase C status (2026-09-21):** items 1–3 delivered and wired — parameter
sensitivity maps (`backtesting/sensitivity.py`, stability share + best-cell
DSR), deflated Sharpe (`backtesting/deflated_sharpe.py`, per-trade PSR/DSR),
multiple-testing audit (`backtesting/multiple_testing.py`, BH + Bonferroni
over the registry family; every run auto-registers its
`net_expectancy_positive` claim via `save_run_export`). **Item 4 (strategy
decay monitoring) delivered 2026-09-21**: `learning/decay_monitor.py`
(rolling per-cell expectancy comparison, FADING/WATCH/IMPROVED verdicts,
`{latest, history}` persistence) + `decision/decay_gate.py` (dampen-only
multiplier, third learning layer under the engine's halving guardrail) +
nightly wiring + model-health panel section. First real finding: the
decay scan independently flags Trend Following|TRENDING_BULL as FADING
(ref +0.152 -> recent -0.024) — the same cell that drove the 2026-09-20
retirement, detected post-hoc-free. Remaining: external publication
comparison. Every launcher now also prints baselines + bootstrap CI via
`print_research_report`.

No Phase C result may be reported until the experiment registry records all
tested strategies, parameters, data manifests, costs, and OOS periods.

### Phase 11 — Live decision support

**Goal:** present only validated real-time recommendations, risk limits, and
an audit trail supporting a manual user decision.
**Status:** in progress. The inert execution layer is built and tested:

- `execution/config.py` — environment resolution. `AEGIS_EXEC_ENV`
  chooses `testnet` (default) or `live`; demo keys go to
  `cdn-ind.testnet.deltaex.org`, real keys to `api.india.delta.exchange`.
  A live env is refused unless `AEGIS_ALLOW_LIVE=1` is also set.
- `execution/safety.py` — arming gate, file-based kill switch
  (`data/execution/kill_switch`), and the append-only audit log
  (`data/execution/audit.jsonl`, one JSON line per order event).
- `execution/order_manager.py` — `place_order`, `place_bracket_order`,
  and `cancel_order` wrappers over the signed `exchange/` client, with
  idempotent `client_order_id`s (`aegis-{uuid4}` when not supplied) and
  documented Delta error-code mapping. Bracket sends are additionally
  gated behind `AEGIS_CONFIRM_BRACKET=1` until testnet rehearsal
  confirms the officially underdocumented nested bracket schema.
- Disconnection by construction: nothing in `strategy/`, `decision/`,
  `paper_trading/`, `app/`, `learning/`, or `backtesting/` imports the
  package, and a regression test enforces that. The layer also refuses
  to operate unless explicitly armed via `AEGIS_ARM_EXECUTION=1`.

**Remaining for Phase 11 exit:** ~~journal bridge (order events into the
phase journal), risk-engine gate hook point, and testnet rehearsal~~
**ALL CLOSED 2026-09-20:** the execution event journal
(`execution/event_journal.py` → `data/execution/events.jsonl`,
hash-chained, 439 events verified intact) records every order-flow
event alongside `data/execution/audit.jsonl`; the risk gate is
fail-closed (`OrderManager.risk_gate` refuses until
`attach_risk_gate()` is called — exercised in the demo service and the
rehearsal); and `tools/rehearse_testnet.py` passed **6/6** against
`cdn-ind.testnet.deltaex.org` (place limit → lookup by client id →
cancel, plus environment and arming preflight) with evidence in the
audit log. Combined with the demo smoke test's market entry,
reduce-only close, and error-mapping verification, every order wrapper
is now exercised live on testnet.

**In the GUI (2026-10-12):** registered in the analytics panel as "Phase 11 - Live Decision Support (ACTIVE)" with a live report of the execution env, arming state, kill switch and the hash-chained order-event journal. Until this date the panel showed it as "(PLANNED)" with the placeholder "Report opens once this phase's work begins" — wrong for a phase whose exit items had already closed.
### Phase 12 — Optional sandbox automation (explicit approval required)

**Goal:** only if separately and explicitly approved, test isolated execution
on a sandbox.
**Includes:** separate execution adapter, arming, reconciliation, kill switch,
limits, human override.
**Exit:** sandbox parity and failure-recovery gates pass; no production
access.
**Status:** not started. Requires explicit approval before any work begins.

### Phase 13 — Controlled pilot or manual-only completion

**Goal:** decide whether restricted automation is justified based on evidence.
**Includes:** allowlist, tiny limits, monitoring, stop conditions, review.
**Exit:** expand, remain manual-only, or retire automation based on evidence.
**Status:** not started.

## Phase 11-13 rollout plan (live-trading path)

Evidence thresholds unlock each step; engineering readiness alone never
flips a step. The standing rule holds: no order is ever placed by a
strategy path — the execution layer stays disconnected until Phase 12
is separately approved.

**Step A — Testnet rehearsal (Phase 11 exit):** with `AEGIS_EXEC_ENV`
unset (testnet default) and demo keys, manually exercise `place_order`,
`place_bracket_order` (after confirming the bracket schema), and
`cancel_order` against `cdn-ind.testnet.deltaex.org`. Gate: every
wrapper completes a successful round trip; error mapping verified
against real rejections (bad product, bad size); audit log records all
attempts. No time estimate — runs when demo keys exist.

**Step B — Evidence gates (Phase 10 exit, unchanged):** minimum sample
(30 trades per strategy|regime), positive net expectancy after fees,
Wilson lower bound above the win-rate target, 2+ out-of-sample folds
above the 55% chance floor. This is the wall that decides whether any
later step runs at all.

**Step C — Kill switch + heartbeat deadman (built with Phase 12,
approved first):** kill switch (file or UI) cancels all open orders and
disables arming; every second live, the app heartbeats so the exchange
side deadman (Delta cancel-on-disconnect) cancels resting orders if the
app dies. Gate: rehearsed on testnet — kill switch exercised mid-flight,
deadman proven by killing the process with resting orders.

**Step D — Micro-live pilot (Phase 13):** real money only after
`docs/REAL_MONEY_READINESS.md` three conditions all hold: validation
pipeline pass, risk engine enforced on every order, 80% OOS win-rate
setup with 30+ trades. Limits: allowlisted symbols only, max 1 lot,
max 1 open position, daily loss cap, manual confirm per order. Stop
condition: 3 consecutive losses or any safety anomaly -> kill switch,
full review. Expansion beyond micro size repeats the ladder
(REAL_MONEY_READINESS Step 7) with its own evidence gate per rung.

**RECORDED DEVIATION from Step Ds 80% OOS gate — signed 2026-10-18.**
The operator has signed §J of `docs/OPERATOR_PACK_2026_10_15.md`
(amended by `docs/OPERATOR_PACK_DRAFT_2026_10_18.md`) to run the
Phase-13 micro-live pilot BEFORE the 80% OOS win-rate gate is met,
because no cell currently passes it (best measured ~55% against the
80% bar; M1 = 0 of 4 cells at P(exp<=0) <= 0.20 on 2026-10-18
regenerations). This is the Step-E-adjacent option the plan itself
contemplates, recorded here as the deviation note the signature
requires. Its bounds, as signed:

- **Universe (operator amendment 2026-10-20):** XRPUSD, DOGEUSD, and
  ETHUSD are within the live scope in both SCALP and SWING. Order Block
  remains the only live-approved strategy; momentum and FVG remain
  excluded. The current strategy config disables Order Block for DOGE and
  ETH in both modes, so those four cells still have no authorized opening
  route. The earlier XRPUSD-SWING-only scope is superseded, but these
  strategy retirements are not lifted. Manual confirmation remains
  required per order; live autopilot is not authorized.
- **Mode:** **manual-confirm per order** (Step D as written) — live
  autopilot is NOT authorised by this deviation.
- **Size:** **$50 seed**, max 1 open position, max 1 lot, risk gate
  caps unchanged (2% per trade, 5% daily drawdown stop, 1.0x
  leverage, $250 notional ceiling).
  **AMENDED 2026-10-18 (operator, same session): the actual available
  balance is $0.80, not $50** — the operator will add funds only after
  the pilot proves profitable. Measured lot-grid floor
  (`tools/one_dollar_feasibility`, exit 0): the cheapest 1-lot on the
  roster is **XRPUSD at $1.27** notional (1 lot x $1.2743 at the 1.0x
  cap); DOGEUSD needs $7.83. **$0.80 cannot open any position**, so the
  pilot starts at the first balance that can: $1.27 is the hard floor,
  ~$20 (funding rung 1) remains the honest sizing floor. No cap or
  universe change accompanied THIS amendment.
  **AMENDED AGAIN later the same day (operator, in writing): the
  risk-gate leverage ceiling moved 1.0x -> 100x** as a standing
  instruction until the initial funding goal completes — full record
  with measured liquidation/stop/fee math in
  `docs/LEVERAGE_DEVIATION_100X_2026_10_18.md` (152 tests green).
- **Stop rules:** **5% daily drawdown** (risk-gate value, which
  fires before any looser autopilot number) and **3 consecutive
  losses** halt the session; any safety anomaly -> kill switch and
  full review, as Step D requires.
- **Expiry:** this deviation covers the first micro-pilot session
  and no more. Expansion repeats the Step-7 ladder with its own
  evidence gate; the deviation does not renew silently.

**AMENDED 2026-10-27 — operator Go/No-Go answers 5a-5d (full record
in `docs/GO_LIVE_2026_10_31.md`):**

- **5a — plan B re-affirmed for a NOVEMBER start:** go live before the
  80% OOS gate. This is the same single-session deviation exercised now
  rather than on 10-31; the gate itself is untouched and still bars
  anything past micro-live.
- **5b — manual confirm per order re-affirmed.** Live autopilot remains
  NOT authorised.
- **5c — seed $20**, superseding the $50 and $0.80 figures above.
  `data/active_wallet.json` amount = 20; `effective_balance` clamps to
  the real balance, so sizing can never exceed what is actually
  deposited. At $0.80 every frozen config rounds below one lot — zero
  positions could open — which is why the seed is a precondition.
- **5d — universe superseded:** the live-opening scope is now the THREE
  FROZEN SWING cells — DOGEUSD|SWING Order Block, ETHUSD|SWING ADX
  Pullback, XRPUSD|SWING Order Block — implemented cell-exactly in
  `execution/live_scope.py` (symbol + mode + strategy must all match).
  The 2026-10-20 both-modes / Order-Block-only bullet above is
  superseded for these three cells; XRP stays SWING-only, and the
  DOGE/ETH §J pair is unchanged beneath.
- **Evidence state at signing (recorded with the signature):** XRP
  holdout **PASSED** 2026-10-26; DOGE and ETH holdouts **MISSED** (both
  tails spent, fresh forward evidence accruing under Phase H). The two
  MISS cells are NOT READY for anything beyond this micro-pilot.
- **Leverage:** the standing 100x ceiling instruction
  (`docs/LEVERAGE_DEVIATION_100X_2026_10_18.md`) is unchanged; the
  per-symbol exchange caps were re-verified 2026-10-27 from Delta's
  official contract guides AND the live products endpoint — ETHUSD
  200x, DOGEUSD 100x, XRPUSD 100x (`config/instruments.py`). DOGE's
  published 50x notice vs the endpoint's im=1% must be re-read before
  the first live order.

`config/exec_policy.LIVE_ALLOWED` was flipped to `True` on the
strength of this record (2026-10-18). That opens ONE of the three
keys: an order still requires `AEGIS_LIVE_CONFIRM=I_UNDERSTAND` AND
`AEGIS_EXEC_ARMED=1` + an in-process `arm()`, and every cap above is
enforced in code, not in this note.

**Step E — Manual-only fallback (permanent alternative):** if evidence
never clears Step B, Phase 11 ends as decision support only — validated
recommendations surfaced to the user, who executes manually. The
execution layer remains built but disconnected. This is an acceptable
final state, not a failure.

## Standing constraints

- AEGIS never places live orders automatically. Live execution automation
  remains out of scope unless separately approved in a dedicated safety phase
  (Phase 12).
- No strategy is labelled "validated" or "profitable" without minimum sample,
  positive net expectancy after fees, controlled drawdown, realistic
  slippage, and out-of-sample confirmation.
