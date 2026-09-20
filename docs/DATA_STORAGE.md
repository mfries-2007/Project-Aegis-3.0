# AEGIS Data Storage Map

Where every persisted file lives, what writes it, and what triggers
the writes. Everything is under the **shared data directory**
(`data/` in the project root; the .exe uses the same folder when it
sits in the project root). The environment override `AEGIS_BASE_DIR`
moves the whole tree.

## Market data

| File / table | Written by | Starts when | Notes |
|---|---|---|---|
| `data/candles/*.parquet` (1m/5m/15m) | candle collector (exchange WebSocket/REST) | app runs in any mode; backfill tools (`tools/backfill_candles.py`) | dedup + gap reporting |
| `data/candles/<SYMBOL>/<resolution>.json` | `CandleService.save()` | candle fetch/backfill | canonical human-readable/import archive; audit source |
| `data/candles/<SYMBOL>_<resolution>.jsonl` | `CandleDatabase` | candle fetch/backfill | append-oriented local cache used by current loaders |
| `data/backtests/{SYMBOL}_{MODE}_latest.json` | `save_run_export()` in each launcher | a backtest launcher completes | compact run export; per-strategy stats + trade summaries |
| `data/backtests/experiments/<experiment_id>.json` | `experiment_registry.register_experiment()` | a backtest export completes | immutable manifest, code revision, parameters, cost model, and summary |
| `data/backtests/progress/<pid>.json` | `ProgressTracker` (engine heartbeat) | while a backtest runs, every 200 candles | live percent/ETA/candles; read by `tools.backtest_status`, `backtest_status.bat`, and the panel; safe to delete when no run is active |

### Vectorization policy

AEGIS keeps raw candle archives row-oriented so they remain inspectable,
portable, and suitable for recovery. Raw JSON/JSONL is **not** the
computational representation.

All numeric backtest and research work must use one canonical columnar
representation (NumPy arrays or an equivalent typed array structure):

```text
time, open, high, low, close, volume -> contiguous typed arrays
```

Conversion from raw records happens once at the service boundary, before
indicators, structure detectors, strategy evaluation, metrics, or parameter
sweeps. Downstream code must not repeatedly rebuild pandas Series or NumPy
arrays inside the per-candle loop. Any new vectorized kernel must retain a
parity test against the row-oriented reference path before it becomes the
default.

The manifest records the raw candle hash and must also record the vectorized
schema/version and normalized-array hash once the canonical adapter is wired
into the loader. Raw archives remain the audit source; vectorized arrays are
the performance source.
| `data/learning/model/gbm_latest.pkl` + `metadata.json` | `learning.model_trainer.train_nightly()` (in the nightly job) | nightly after app close | calibrated gradient-boosted P(profitable) model + coding maps + gate verdict; kept-vs-updated is the honest outcome |


## Trading records

| File / table | Written by | Starts when | Notes |
|---|---|---|---|
| `data/aegis.db` — `trades` table | TradeLogger (money math at write time) | every closed paper/signal trade | SQLite source of truth |
| `data/trades/completed_trades.jsonl` | TradeLogger | every closed trade | JSONL mirror, correction-math-identical to SQLite |
| `data/paper_trading/trades.jsonl` | `PaperTradeStorage` | paper position open/close | engine state + recovery |
| `data/paper_trading/decision_context.jsonl` | `PaperTradingEngine.save_context` | paper entry (+ outcome rows on close) | feeds the journal bridge + learning enrichment |

## Decision learning (Phases 9–10, 13)

| File / table | Written by | Starts when | Notes |
|---|---|---|---|
| `data/learning/trades/**` + `index.jsonl` | `LearningDatabase.ingest_all()` | nightly learning (app close), `python -m learning ingest`, phase-9/10 panel refresh | one JSON record per closed trade; dedup by id |
| `data/learning/models/**` | `learning train` | nightly, `python -m learning train` | Gaussian NB + walk-forward metrics |
| `data/learning/evidence.json` | evidence builder | nightly, phase-9 panel refresh | strategy×regime evidence table |
| `data/learning/memory.json` | `learning.memory` | nightly chain **only** (one snapshot per night) | verdicts KEEP/PAUSE/ACCUMULATE + trends |

## Demo-account recording (testnet)

| File / table | Written by | Starts when | Notes |
|---|---|---|---|
| `data/trades/completed_trades.jsonl` (rows with `source=DEMO`) | `execution/demo_recorder.py` | a tracked **AUTOMATED** demo position closes (real testnet fills) | joins paper/signal trades as a learning source |
| `data/aegis.db` — `trades` table (`source=DEMO`) | same recorder | same close event | SQLite mirror so learning/Excel see demo trades |
| `data/execution/demo_manual_trades.jsonl` | same recorder | a **MANUAL** (hand-placed) demo position closes | review-only trail — **never ingested for learning**; manual additions to a tracked automated position demote it to MANUAL |

## Journal (hash-chained)

| File / table | Written by | Starts when | Notes |
|---|---|---|---|
| `data/journal/trades.jsonl` | `journal_bridge.record_closed_position()` via `PaperTradingEngine.close_position` hook | every closed paper trade | schema v1.0.0, `prev_hash`/`integrity_hash` chain, duplicate detection |
| `data/execution/events.jsonl` | `execution.event_journal.append_event()` | every order ATTEMPT/SEND/REJECT, gate refusal, state refresh | separate chain; execution-layer audit |

## Execution layer (Phases 11–12)

| File / table | Written by | Starts when | Notes |
|---|---|---|---|
| `data/execution/audit.jsonl` | `ExecutionSafety` | every arm/disarm/allow/block verdict | gate-level audit |
| `data/execution/KILL_SWITCH` | UI kill switch (button/Ctrl+Alt+K) or you | hard stop engaged | **present = all orders refused**; delete to re-enable |
| `data/execution/events.jsonl` | see journal section | — | order-flow events with hash chain |

## Reports / exports / logs

| File / table | Written by | Starts when | Notes |
|---|---|---|---|
| `data/exports/trades_*.xlsx` | EXPORT XLSX button | toolbar click | trades + summed PnL |
| `data/reports/**` | validation/report tools | tool runs | phase reports, scorecards |
| `data/logs/aegis.log` | logging config | app start | runtime log |
| `data/notifications.log` | notification service | app + app events | also tray toasts |
| `data/funding_goal.json` | funding goal service | goal set in UI | — |
| `data/ui_theme.json` | `ui/theme.py` | theme picked in the ⋮ menu | persisted color-theme choice |
| `data/performance/**` | analytics services | periodic app cycles | snapshots |
| `data/cache/**` | HTTP/cache helpers | app sessions | ephemeral |

## What starts collection

- **App open** (terminal or .exe): candles, paper trades, decision
  context, signals, logs → feeds learning after close (nightly chain)
- **Backtest launcher run**: `data/backtests/*_latest.json` + per-run
  text report in `backtest_output/`
- **Nightly chain on app close**: learning ingest → stats → train →
  evidence → memory snapshot (one per night)
- **Scheduled task `AEGIS_BacktestRound`**: the four-launcher round,
  log at `backtest_output/round_log.txt`, summary at 01:45 into
  `backtest_output/round_summary.txt`
- **Armed execution layer**: order-flow events + audit lines only
  while `AEGIS_EXEC_ARMED=1` and an arm() call happened; kill switch
  and live trading stay user-controlled
