# AEGIS Data Schema

AEGIS currently uses local JSONL and SQLite-backed records rather than a single
relational application schema. Field names below are canonical for new code.

## `paper_trades` — `data/paper_trading/trades.jsonl`

Required: `id`, `symbol`, `side`, `quantity`, `entry_price`, `stop_loss`,
`take_profit`, `status`, `opened_at`, `remaining_quantity`. Nullable:
`signal_id`, `exit_price`, `closed_at`, `close_reason`. Other fields:
`leverage`, `strategy`, `timeframe`, `metadata`, `realized_pnl`, `fees`,
`exits`.

Enums: `side` = `BUY|SELL`; `status` = `OPEN|CLOSED`.

Example:

```json
{"id":"abc123","symbol":"BTCUSD","side":"BUY","quantity":0.001,"entry_price":80000,"stop_loss":79500,"take_profit":81000,"status":"CLOSED","opened_at":"2026-09-17T10:00:00Z","remaining_quantity":0,"exit_price":81000,"closed_at":"2026-09-17T10:20:00Z","close_reason":"TAKE_PROFIT","strategy":"Trend Following","timeframe":"1m","leverage":1,"realized_pnl":0.8,"fees":0.1,"metadata":{},"exits":[]}
```

## `paper_events` — `data/paper_trading/events.jsonl`

Required: `event`, `trade_id`, `symbol`, `timestamp`. Optional: event-specific
details such as `price` and `quantity`. `trade_id` references
`paper_trades.id`; there is no enforced database foreign key in JSONL.

Example:

```json
{"event":"CLOSED","trade_id":"abc123","symbol":"BTCUSD","timestamp":"2026-09-17T10:20:00Z","price":81000}
```

## `decision_context` — `data/paper_trading/decision_context.jsonl`

Required for an opening record: `trade_id`, `source`, `recorded_at`, `symbol`,
`timeframe`, `strategy`, `decision`. Optional/nullable: `market_snapshot`,
`candles`, `indicators`, `orderbook`, `risk`, `regime`, and later `outcome`.
`source` = `PAPER_MANUAL|PAPER_SYSTEM` for paper entries.

Example:

```json
{"trade_id":"abc123","source":"PAPER_MANUAL","recorded_at":"2026-09-17T10:00:00Z","symbol":"BTCUSD","timeframe":"1m","strategy":"Trend Following","decision":{"execution_ready":true},"market_snapshot":{},"candles":[],"indicators":{},"orderbook":{},"risk":{},"regime":{}}
```

## `candles` — `data/candles/<symbol>/<resolution>.json`

Required: `time`, `open`, `high`, `low`, `close`; optional: `volume`. `time` is
the epoch timestamp; OHLCV values are numeric. Example:

```json
{"time":1787412240,"open":80000,"high":80100,"low":79900,"close":80050,"volume":12.5}
```

## `signals` — `data/signals/signals.jsonl`

Owned by `storage/signal_logger.py`. Two record kinds share the file:

**Opening signal record** (written when a BUY/SELL decision is logged):

- `id` — string, format `{SYMBOL}-{SIDE}-{12-char hex}`, required
- `time` — ISO timestamp, required
- `symbol` — uppercase symbol, required
- `side` — `BUY|SELL`, required
- `entry`, `stop_loss`, `take_profit` — from the decision, may be null
- `confidence` — integer, default `0`
- `strategy` — string, default `UNKNOWN`
- `mode` — string, default `SWING`
- `status` — `OPEN` at creation
- `analysis` — analysis mapping or `{}`

**Lifecycle close event** (written by `SignalLogger.close()`):

- `event` — literal `LIFECYCLE`
- `signal_id` — the opening record's `id`
- `symbol`, `time` — as above
- `status` — literal `CLOSED`
- `outcome` — outcome mapping passed by the caller

A sidecar file `data/signals/active_signals.json` (symbol → active record)
caches open signals and is rewritten, not appended. Inspect this file's shape
before extending either record kind; do not rename existing fields.

## `completed_trades` — `data/trades/completed_trades.jsonl`

Owned by `storage/trade_logger.py`. One record per closed signal-backed trade,
deduplicated by `signal_id`.

Required: `signal_id`, `time`, `symbol`, `side`, `entry`, `exit`, `result`,
`pnl`. Optional: `quantity`, `leverage`, `fees`, `pnl_per_unit`, `duration`,
`reason`, `strategy`, `confidence`, `timeframe` (default `1m`), `mode`
(default `SWING`). `pnl` is monetary (quantity x price difference, net of
fees — see `trades` above). `result` is `WIN|LOSS|BREAK EVEN` derived from
the sign of `pnl` when available; without a PnL it falls back to the close
reason. `quantity`/`leverage` are copied from the opening signal record.
Execution-quality fields (demo automation only): `intended_entry` (the
decision's intended entry level, kept immutable at registration),
`entry_fill_price` (realized average entry fill), `entry_slippage_bps`
(intended vs realized, **positive = adverse**, sign flips with side; None
when no intended price exists — MANUAL adoptions and all legacy rows).

Example:

```json
{"signal_id":"BTCUSD-BUY-a1b2c3d4e5f6","time":"2026-09-17T10:20:00","symbol":"BTCUSD","side":"BUY","entry":80000,"exit":81000,"result":"WIN","pnl":0.8,"duration":"00:20:00","reason":"TAKE PROFIT","strategy":"Trend Following","confidence":82,"timeframe":"1m","mode":"SWING","intended_entry":80000,"entry_fill_price":80045,"entry_slippage_bps":5.63}
```

## SQLite tables — `data/aegis.db`

### `candles`

Fields: `symbol TEXT` required, `resolution TEXT` required, `time INTEGER`
required, `open REAL` required, `high REAL` required, `low REAL` required,
`close REAL` required, `volume REAL` required. Primary key:
(`symbol`, `resolution`, `time`). `resolution` is the stored candle interval
such as `1m`, `5m`, or `15m`; `symbol` is currently `BTCUSD` or `ETHUSD`.

Example row:

```text
{"symbol":"BTCUSD","resolution":"1m","time":1787412240,"open":80000.0,"high":80100.0,"low":79900.0,"close":80050.0,"volume":12.5}
```

### `trades`

Fields: `id INTEGER` required primary key/autoincrement, `symbol TEXT` required,
`strategy TEXT` required, `side TEXT` required, `entry REAL` required,
`stop_loss REAL` required, `take_profit REAL` required, `exit_price REAL`
nullable, `pnl REAL` nullable, `r_multiple REAL` nullable,
`confidence INTEGER` nullable, `result TEXT` nullable, `timestamp TEXT`
required, `quantity REAL` nullable, `leverage REAL` nullable,
`fees REAL` nullable, `pnl_per_unit REAL` nullable, `regime TEXT` nullable,
`trade_mode TEXT` nullable (`SCALP|SWING`, the session mode the trade was
taken in), `intended_entry REAL` nullable, `entry_fill_price REAL` nullable,
`entry_slippage_bps REAL` nullable (positive = adverse; demo automation
rows only). `side` is `BUY|SELL`;
`result` is `WIN|LOSS|BREAK EVEN`. The `regime`/`trade_mode` columns are
written by the live trade path (analysis service) and the backtest engine so
learning records never depend on legacy healing; the execution-quality
columns are added to pre-existing databases by the same runtime migration
and stay NULL for every row written before them.

**PnL semantics (mandatory):** `pnl` is the realized monetary result —
`quantity x price_difference - fees` — never the raw price difference. A
0.001 BTC trade from 60000 to 70000 realizes 10, not 10000. Leverage changes
required margin, not PnL for a fixed quantity. `pnl_per_unit` preserves the
raw price difference for research; `r_multiple` is `pnl / (quantity x
|entry - stop|)`. The `quantity`/`leverage`/`fees`/`pnl_per_unit` columns are
added to pre-existing databases by a runtime migration in
`storage/database/trade_database.py`; use
`python -m tools.backfill_trade_sizes` to backfill legacy rows (preview by
default, `--apply` to write).

**Backtest run exports:** `python -m backtesting.run_export` style saves via
`backtesting/run_export.py` write `data/backtests/{SYMBOL}_{MODE}_latest.json`
— compact (summary metrics, strategy ranking with long/short splits, capped
factor-rich per-trade ledger), with per-candle decisions excluded by default.
Backtest console runs suppress per-candle diagnostics (`AEGIS_BACKTEST_QUIET=0`
to restore).

Example row:

```text
{"id":1,"symbol":"BTCUSD","strategy":"Trend Following","side":"BUY","entry":60000.0,"stop_loss":59500.0,"take_profit":70000.0,"exit_price":70000.0,"pnl":10.0,"r_multiple":2.0,"confidence":82,"result":"WIN","timestamp":"2026-09-17T10:20:00Z","quantity":0.001,"leverage":10.0,"fees":65.0,"pnl_per_unit":10000.0}
```

The current SQLite tables do not define foreign keys. JSONL `trade_id` values
are application-level references to paper-trade identifiers. Any schema
migration must update this document in the same change.

## Which store is authoritative

| Data | Authoritative store | Owner module |
| --- | --- | --- |
| Paper trades, lifecycle events, decision context | JSONL under `data/paper_trading/` | `paper_trading/` (`PaperTradeStorage`) |
| Signals and their lifecycle | `data/signals/signals.jsonl` + `active_signals.json` | `storage/signal_logger.py` |
| Closed signal trades | `data/trades/completed_trades.jsonl` | `storage/trade_logger.py` |
| Candles | SQLite `data/aegis.db` (`candles` table) | `storage/database/candle_database.py` via `market_data/candle_service.py` |
| Backtest/decision trade records | SQLite `data/aegis.db` (`trades` table) | `storage/database/trade_database.py` via `decision/execution/trade_manager.py` |
| Candle JSON files | Import/export datasets only | `data/candles/<symbol>/<resolution>.json` |
| Learning records, index, models, evidence | JSON under `data/learning/` | `learning/` (`LearningDatabase`, `evidence.py`) |
| Phase 8 validation report | `data/paper_trading/validation_report.json` | `paper_trading/validation.py` |

Do not add a second writer for any of these. When reading paper-trade state,
trust the JSONL files (the engine recovers from them); when querying candles
or backtest trades, use the SQLite databases through their owner modules.

## `learning` — `data/learning/`

Owned by `learning/database.py`. One JSON file per closed trade, deduplicated
by trade id:

- `data/learning/trades/<source>/<trade_id>.json` — full per-trade record
  (`trade_id`, `source`, `symbol`, `strategy`, `side`, `timeframe`,
  `session`, `regime`, `context_confidence`, `opened_at`/`closed_at`,
  `quantity`, `leverage`, entry/stop/target/exit, `fees`, `pnl_per_unit`,
  `pnl`, `r_multiple`, `confidence`, `result`). `source` mirrors the export
  source (`SIGNAL`, `PAPER_MANUAL`, `PAPER_SYSTEM`); the opening decision
  context is authoritative for paper source/regime/session, with trade
  metadata as fallback. Regime comes from `decision_context.jsonl`. DEMO
  records additionally carry `intended_entry`, `entry_fill_price`, and
  `entry_slippage_bps` (positive = adverse; None when the intended price
  was not recorded).
- `data/learning/index.jsonl` — append-only index, one line per ingested
  trade.
- `data/learning/models/*.json` — trained research models (readable JSON).
- `data/learning/model/` — the shipped P(profitable) classifier
  (`model.pkl` pickle + `metadata.json`: `ship`, `eligible_rows`,
  `oos_auc`, `trained_through`). Consumed only by
  `decision/confidence_ai.py` (dampen-only) and only while
  `ship=true` with >= 30 eligible rows.
- `data/learning/drift_report.json` — nightly feature-drift verdict
  (`learning/drift_monitor.py`): per-feature PSI, `verdict`,
  `confidence_multiplier`, persisted `reference_stats` for the next
  run's reference profile. Its multiplier caps the ML dampen factor.
- `data/learning/decay_report.json` — nightly strategy-decay scan
  (`learning/decay_monitor.py`): rolling per-cell expectancy
  comparison with `verdict` per strategy|regime|symbol cell. Its FADING
  verdict damps new candidates in that cell via
  `decision/decay_gate.py` (dampen-only, floor-guarded).
- `data/learning/volume_profile.json` — nightly intraday volume
  periodicity profile (`learning/periodicity.py`): per-symbol map of
  UTC-hour → typical volume (mean over the trailing 30 calendar days),
  plus the day baseline. Consumed at decision time as the
  profile-relative ratio feature `volume_bucket_ratio` (this hour's
  typical volume ÷ day typical), which enters the trainer's numeric
  features and the drift monitor's watch list via the candidate
  context; missing hours or symbols leave the feature absent (trainer
  NaN) — it is never invented, so it never creates signal.
- `data/learning/evidence.json` — per strategy|regime|symbol evidence table
  (symbol added 2026-09-25 after the round proved it discriminating:
  Donchian +4.02 net on BTC swing vs −4.81 on ETH swing, identical rules)
  with reliability/validation gates and the model out-of-sample section
  (`learning/evidence.py`), for review only. The regime-evidence and decay
  decision layers look cells up with the symbol included; rows missing a
  symbol group under `unknown`.
- `data/learning/backtest_paper_comparison.json` — backtest-vs-paper
  agreement table (`backtesting/evidence_comparison.py`), for review only.

Records are written by ingestion (`python -m learning ingest`, also run at
application startup) and never modify the trade stores. Extending the record
shape: add the field in `LearningDatabase.build_record()`, keep old fields
intact, and update this file in the same change.

## Excel exports — `data/exports/`

Generated workbooks from `reports/excel_export.py` (`Trades` sheet with a
summed PnL `TOTAL` row, `Summary` sheet). Timestamped files, never committed.

## Learning record enrichment (Phase 9)

Paper-trade learning records join the FULL entry decision context
(`learning/context_join.py`): regime, session, trend/momentum/strength,
RSI, ATR, EMA20/50, MACD, confidence, risk score, and orderbook spread
plus bid/ask depth. The untouched context is preserved under `context`
for auditability. Model features derived from it: `ema_gap_pct`,
`atr_pct`, `spread` (see `learning/features.py`). Missing context fields
stay None; training skips None values and never imputes.

Walk-forward evaluation (`learning/walk_forward.py`,
`backtesting/fold_walk_forward.py`) splits closed trades chronologically:
every evaluation slice is strictly later than its training slice. With
fewer trades than twice the fold count the report says "insufficient"
explicitly instead of presenting in-sample fit as validation.

## Nightly model artefacts (Phase 9)

- `data/learning/model/gbm_latest.pkl` + `metadata.json` — the nightly
  GBM and its report. Metadata includes `permutation_importance` (per
  feature mean OOS AUC drop when shuffled), `null_model` (shuffle-label
  baseline: mean/std/threshold/passed), `selected_features` (the per-fold
  feature cap applied to the final fit), and `drift` (verdict +
  confidence multiplier from the drift monitor). Ship gates: OOS AUC >
  0.55, EV > 0 at P ≥ 0.6, n ≥ 30, and AUC > null mean + 2σ.
- `data/learning/drift_report.json` — `{latest, history}` PSI drift
  reports from `learning/drift_monitor.py` (90-run history): per-feature
  PSI with sample-size-calibrated verdicts, drifted feature names, and
  the confidence multiplier (1.0/0.9/0.75). Review artefact only — the
  multiplier is not wired into the live decision path.
- `data/learning/decay_report.json` — `{latest, history}` decay scans
  from `learning/decay_monitor.py` (90-run history): per-cell verdicts
  FADING (recent expectancy <= 0 vs positive reference), WATCH (recent
  halved), IMPROVED, STABLE, LOW SAMPLE (< 12 records). Consumed by
  `decision/decay_gate.py` (FADING 0.85 / WATCH 0.95, dampen-only; the
  engine's halving guardrail bounds the three-layer stack).

## Exchange economics — `config/instruments.py`

Single source of truth for lot size, tick size, and maker/taker fees per
symbol, verified against the Delta products API (BTCUSD 1 lot = 0.001
BTC / tick 0.5; ETHUSD 1 lot = 0.01 ETH / tick 0.05; maker 0.02%, taker
0.05%; verification date is recorded in the file). Paper engine,
`TradeManager`, backtests, position sizing, and automation all read
fees/lot conversions from here — never hard-code them at call sites.
Paper PnL uses round-trip fees (entry + exit legs), matching
`TradeManager` and the backtest engine.

## Growth and retention

- `decision_context.jsonl` embeds candles, indicators, and orderbook snapshots
  per trade, so it grows quickly and unboundedly. There is no pruning or
  archival today — a known limitation to address before Phase 10 aggregation.
- `data/learning/` grows by one small JSON file per closed trade; the
  append-only `index.jsonl` can be rebuilt with `LearningDatabase.reindex()`.
- Keep all files in this table out of version control; they are local data.
- SQLite candle history grows with every refresh; `tools/migrate_candles.py`
  exists for bulk imports. Size checks belong in maintenance scripts, not in
  application code paths.
