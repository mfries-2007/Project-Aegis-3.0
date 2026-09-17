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
| 13 | Live execution module | ❌ Not Started |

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

**Status:** Needs implementation.

Every paper trade executed through `PaperTradingEngine` must be recorded via
`JournalEngine.append()` with full decision context. Currently, paper trades
are stored in `data/paper_trading/trades.jsonl` but not routed through the
journal engine's hash-chained, schema-validated storage.

**What needs to be built:**
- Integration hook in `PaperTradingEngine.close_position()` that calls
  `JournalEngine.append()` with the complete trade lifecycle
- Map `PaperPosition` fields to `JournalRecord` fields
- Include market snapshot, signal votes, confidence scores at entry time

**Files to modify:**
- `paper_trading/engine.py` — add journal recording on open/close
- New: `paper_trading/journal_bridge.py` — adapter between paper models and
  journal record format

**Success criteria:**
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

**Status:** Not started. File `risk/risk_engine.py` exists but is empty.

**What needs to be built:**

```
risk/risk_engine.py must contain:
- calculate_position_size(account_balance, risk_per_trade_pct, entry, stop_loss)
- check_daily_drawdown_limit(current_equity, peak_equity, max_drawdown_pct)
- check_consecutive_loss_limit(consecutive_losses, max_consecutive)
- check_correlation_exposure(open_positions, new_symbol, correlation_matrix)
- RiskLimits dataclass (max_risk_per_trade, max_daily_drawdown, etc.)
- enforce_risk_limits(candidate, account_state, risk_limits) -> bool
```

**Constraints:**
- Max risk per trade: 1-2% of account balance
- Max daily drawdown: 5% of starting daily equity
- Max consecutive losses before halt: 5 (matches ValidationThresholds)
- No simultaneous correlated positions beyond configured limit

**Tests required:** `tests/test_risk_engine.py` with full coverage.

### Step 6: Build Live Execution Module

**Status:** Not started. Directory `execution/` does not exist.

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