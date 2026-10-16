# Real-Money Readiness Guide

This document defines the exact process AEGIS must complete before generating
trades trusted with real capital on Delta Exchange (BTC/ETH). No step may be
skipped or reordered.

**Hard requirement: minimum 80% win rate across all approved setup types.**

---

## Current Status

| Phase | Description | Status |
|-------|-------------|--------|
| 0-8 | Foundation, exchange, indicators, GUI, paper trading | ✅ Complete |
| 9 | Decision-learning dataset (JournalEngine) | ✅ Complete |
| 10 | Statistical strategy validation (80% WR gate) | ✅ Complete |
| 11 | Live decision support integration | 🔄 In Progress |
| 12 | Risk management enforcement | ❌ Not Started |
| 13 | Live execution module | 🔄 In Progress — inert layer built, kill-switch file created 2026-10-16, drill pending |

## Evidence Snapshot — 2026-09-18

Fresh numbers from `python -m learning evidence` and `learning train`
(38 learning records; both trade feeds size-corrected):

- **Closest setup to the 30-trade bar:** Trend Following | TRENDING_BULL
  at **29/30** (55.17% WR, +$0.097/trade expectancy after fees).
  Breakout|BULL 4, TF|BEAR 3, Pullback|BULL 2 — far away.
- **Gap to the 80% WR gate:** the best group runs ~55% WR — 25 points
  below the approval bar. Either strategy development closes this
  (fee-geometry work points at wider targets, 2.5–4R) or the review
  question returns (see note at bottom).
- **Model (Gaussian NB) threshold table, in-sample** — shape worth
  watching, not proof: P≥0.85 bucket → 9 trades, **77.8% realized WR**,
  +$1.05 net; low buckets lose money. Out-of-sample walk-forward:
  **41.7%** (below the 55% chance floor) → **no bucket is predictive
  yet**; flips only when OOS folds clear the floor repeatedly.
- **Backtest evidence:** only BTCUSD scalp export exists and predates
  the regime/fee-geometry fixes; full 4-launcher round with current
  code is the top data priority.

### Step 1 note (2026-09-18)

Backtest launchers now also emit **structured JSON exports**
(`data/backtests/{SYMBOL}_{MODE}_latest.json`) with per-trade records
(entry factors, regime, fees, PnL). The Step 1 parser should consume
these directly; the legacy `backtest_output/*.txt` parsing becomes the
fallback, not the primary path.


---

## Step-by-Step Process to Real-Money Readiness

### Step 1: Feed Historical Backtests Through Validation Pipeline

**Status:** Needs implementation.

The existing backtest output files in `backtest_output/btc/` and
`backtest_output/eth/` are raw text reports (BSC1-3.txt, BSW1-2.txt). They
must be parsed into structured trade records and fed through
`backtesting/validation_pipeline.validate_from_journal()`.

**What needs to be built:**
- A parser script (`tools/parse_backtest_reports.py`) that reads the `.txt`
  files and extracts: symbol, side, entry_price, exit_price, quantity,
  stop_loss, take_profit, pnl, setup_type, timestamp
- Convert parsed records to the format expected by `normalize_journal_record()`
- Run through `validate_with_out_of_sample()` with `train_ratio=0.7`

**Success criteria:**
- At least one setup type achieves ≥80% win rate on out-of-sample data
- Scorecard generated via `generate_strategy_scorecard()`
- Approved setups extracted via `filter_approved_setups(min_win_rate=80.0)`

### Step 2: Connect Paper Trading to Journal Engine

**Status:** ✅ Complete (2026-09-18).

Every paper trade executed through `PaperTradingEngine` is now recorded via
`JournalEngine.append()` with full decision context.

**Built:**
- `paper_trading/journal_bridge.py` — maps `PaperPosition` + open-time
  context (from `decision_context.jsonl`: market snapshot, indicators,
  orderbook, regime, decision confidence/reasons/risk) to a schema-valid
  v1.0.0 `JournalRecord`; deterministic `record_id = paper-<position.id>`
  so re-closes are caught by duplicate detection
- Hook in `PaperTradingEngine.close_position()` — failure-hardened: a
  journal problem prints `[JOURNAL BRIDGE]` but can never break trading
- Context recovery never invents data: a trade with no stored context
  journals with empty context maps, never skipped

**Verified:** `tests/test_journal_bridge.py` — chaining, duplicate
detection, corrupt-context resilience, hook integration, planned-R math.

**Success criteria (met):**
- Every closed paper trade appears in `data/journal/trades.jsonl`
- Records pass schema validation v1.0.0
- Hash chain integrity maintained

### Step 3: Accumulate Minimum Sample Size

**Status:** Blocked on Step 2.

Run paper trading continuously until each setup type has ≥30 closed trades.
This is the minimum sample required by `filter_approved_setups()`.

**Process:**
1. Start AEGIS in PAPER mode against live Delta Exchange market data
2. Let it run across multiple sessions (London, New York, Asia)
3. Let it run across multiple market regimes (trending, ranging, volatile)
4. Periodically export: `python tools/run_validation.py --source paper`

**Expected duration:** 4-8 weeks of continuous paper trading.

### Step 4: Validate Paper Trade Data

**Status:** Blocked on Step 3.

Run the full validation pipeline on accumulated paper trades:

```python
from backtesting.validation_pipeline import (
    validate_with_out_of_sample,
    build_aegis_thresholds,
    generate_strategy_scorecard,
    filter_approved_setups,
)

thresholds = build_aegis_thresholds(target_win_rate=80.0)
report = validate_with_out_of_sample(
    records=paper_records,
    source="paper",
    thresholds=thresholds,
    group_by="setup_type",
    train_ratio=0.7,
)
scorecard = generate_strategy_scorecard(report)
approved = filter_approved_setups(scorecard, min_win_rate=80.0, min_trades=30)
```

**Success criteria:**
- ≥1 setup type passes both in-sample and out-of-sample at ≥80% WR
- R-multiple > 1.0 average across approved setups
- MFE/MAE ratio > 1.5
- Profit factor > 1.5

If no setup type passes: return to strategy development. Do NOT lower the
threshold.

### Step 5: Build Risk Management Module

**Status:** ✅ Complete (2026-09-18).

**Built (`risk/risk_engine.py`, pure math — owns no state, no I/O except
an audit line on enforcement):**
- `calculate_position_size(...)` — risk-based sizing in **whole lots**
  from `config/instruments.py` (same size-math rule as the trade feeds);
  rejects when the risk budget cannot fund one lot
- `check_daily_drawdown_limit(...)` — measured from the day's peak
  equity; new equity highs reset the reference
- `check_consecutive_loss_limit(...)`
- `check_correlation_exposure(...)` — conservative majors cluster:
  BTCUSD+ETHUSD are one cluster; any open cluster position (including
  same-symbol) blocks a new cluster position
- `RiskLimits` (2% per trade / 5% daily drawdown / 5-loss halt / 1
  position / 1x leverage / $250 notional — micro-live scale) +
  `AccountState` + `RiskViolation`
- `enforce_risk_limits(...)` — raises with the first failed gate named
  (`risk gate failed: <gate>`), audited to `data/execution/audit.jsonl`

**Tests:** `tests/test_risk_engine.py` — sizing, lot flooring, all
gates by name, boundary conditions.

**Remaining (Phase 12):** wiring `enforce_risk_limits` into the
execution layer's order path — deliberately deferred with the rest of
the connection work.

### Step 6: Build Live Execution Module

**Status:** In progress — inert layer built and tested (see `Phases.md`
Phase 11-13 rollout plan). `execution/config.py` (testnet/live env
resolution), `execution/safety.py` (arming gate, kill switch, audit
log), and `execution/order_manager.py` (`place_order`,
`place_bracket_order`, `cancel_order` with client-order-IDs and error
mapping) exist behind `AEGIS_ARM_EXECUTION=1`. **Deliberately
disconnected:** no strategy/decision/paper/app path imports the
package (regression-tested). **Since then:** the risk engine (Step 5)
and the journal bridge (Step 2) are built; `tools/rehearse_testnet.py`
walks place/lookup/cancel (optionally bracket and deadman heartbeat)
against the demo endpoint and reports PASS/FAIL per wrapper. The
**risk gate is now wired into the order path** (`execution/risk_gate.py`):
every `place_limit_order`/`place_bracket_order` requires entry/stop,
runs risk-based sizing, and is fail-closed — orders refuse to send
without an attached gate, and gate refusals become `OrderRejected`.
The terminal UI has a **KILL SWITCH button (Ctrl+Alt+K)**
(`app/services/execution_safety_service.py`): touches the kill-switch
file unconditionally, then cancels all resting orders when armed.
**Updated 2026-10-16:** `data/execution/KILL_SWITCH` file created (empty
file, created 2026-10-16). The kill-switch mechanism is now present: the
file exists and `execution/safety.py::kill_switch_present()` is consulted
by `check_order_allowed()` before anything else — all six order paths are
blocked while the file is present. The drill (GUI `Ctrl+Alt+K` **and** the
file path, with confirmation that open orders close and new entries stop)
is **still outstanding** and is an operator action. Remaining for Step 6
closure: journal logging is done (hash-chained
`data/execution/events.jsonl`). **Step A rehearsal run 2026-09-18**
with real demo keys — PASS: environment, arming, reference price,
place_limit_order (real resting order, state=open),
lookup_by_client_order_id, cancel_order (acknowledged). Bugs found and
fixed by the rehearsal: testnet product IDs differ from prod (BTCUSD
84, ETHUSD 1699 — now resolved from the testnet /v2/products),
client_order_id ≤ 32 chars, cancel requires product_id + id. Two
deliberately unconfirmed, exchange-side findings: bracket orders on
Delta attach to an **existing open position** (`no_open_position`)
rather than creating one, and `/v2/heartbeats` is 404 on testnet —
both stay gated off until Phase 12 rehearsal with an open position /
prod confirmation.

**What needs to be built:**
- `execution/order_manager.py` — places orders via `exchange/client.py`
- `execution/safety.py` — kill switch, pre-order validation, circuit breakers
- Only accepts signals from `filter_approved_setups()` output
- Enforces `risk/risk_engine.py` limits before every order
- Logs every attempt, fill, rejection to JournalEngine

**Critical safety requirements:**
- Kill switch accessible from terminal UI (button or hotkey)
- All orders require positive `position_size` from risk engine
- Slippage tolerance check before submission
- Maximum order value cap
- No market orders — limit orders only

**NOTE:** This phase requires explicit user approval before any code is written.
Do not begin without confirmation.

### Step 7: Graduated Capital Deployment

**Status:** Blocked on Steps 5-6.

When all above steps are complete, deploy capital in phases:

| Phase | Duration | Capital | Advance Condition |
|-------|----------|---------|-------------------|
| Paper | 4-8 weeks | $0 | ≥30 trades/setup, ≥80% WR OOS |
| Micro-live | 2-4 weeks | 5-10% of target | Matches paper WR ±5% |
| Half-scale | 2-4 weeks | 50% of target | No drawdown breaches |
| Full-scale | Ongoing | 100% | Sustained 30+ days |

Each phase transition requires manual review of journal records and
re-running the validation pipeline on live-phase data.

---

## Three Conditions for Trust

AEGIS trades can be trusted with real money ONLY when all three are true
simultaneously:

1. **Statistical proof:** Validation pipeline shows ≥80% win rate on
   out-of-sample data, ≥30 trades per setup, positive R-multiples,
   MFE/MAE > 1.5
2. **Risk controls implemented:** Position sizing, drawdown limits, and
   circuit breakers in `risk/risk_engine.py` are tested and enforced
3. **Live matches paper:** During micro-live phase, actual results stay
   within acceptable bounds of paper trading results

---

## What NOT To Do

- Do NOT lower the 80% win rate threshold to approve more setups
- Do NOT skip out-of-sample validation
- Do NOT deploy full capital without graduated phases
- Do NOT execute live orders without risk engine enforcement
- Do NOT modify the GUI to bypass safety checks
- Do NOT trust backtest-only results without paper trade confirmation

---

## Honest Answer: When Real Money, When Profitable? (2026-09-18)

- **Real money (micro-live, manual executions of approved
  recommendations):** earliest **~1.5–2 months**, and only if Steps
  2–4 clear — sample accumulation is the bottleneck (TF|BULL needs
  1 more trade for minimum sample, then must hold ≥80% OOS WR).
- **Profits:** see the graduated table in Step 7 — micro-live at
  0.001 BTC lots with the current +$0.097/trade expectancy is cents
  per trade; meaningful profit requires more lots (gated by the risk
  engine), higher expectancy (wider targets per the fee study), or
  both. Weeks of validation first; profitability is then an evidence
  question, not a date.
- **Realistic overall:** 4–8 weeks of disciplined collection + the
  Step 2/5/6 engineering gets the system *ready*; whether it is
  *profitable enough* is exactly what Steps 4 and 7 are designed to
  prove or disprove. Do not shortcut.