# AEGIS Architecture

## Technology stack

`requirements.txt` defines **minimum versions**. The "current" column below
reflects the development machine's global Python environment (verified
2026-09-17); exact pinning happens at packaging time.

| Component | Minimum (`requirements.txt`) | Current env |
| --- | --- | --- |
| Python | 3.14+ | 3.14.6 |
| PySide6 (Qt desktop UI) | >=6.9.0 | 6.11.1 |
| pyqtgraph (charts) | >=0.14.0 | 0.14.0 |
| pandas / NumPy (data analysis) | >=2.3.0 / >=2.3.0 | 3.0.5 / 2.5.3 |
| requests / websocket-client (exchange connectivity) | >=2.32.0 / >=1.8.0 | 2.34.2 / 1.9.2 |
| python-dotenv (environment loading) | >=1.1.0 | 1.2.3 |
| openpyxl / reportlab (exports/reports) | >=3.1.5 / >=4.2.0 | 3.1.5 / 5.0.1 |
| pytest (tests) | >=8.0.0 | 9.1.1 |

- JSONL files and SQLite (`data/aegis.db`) for local persistence — see
  `Schema.md`.
- Logging: `config/logging_config.py` rotates `data/logs/aegis.log`
  (5 MB per file, 5 backups) plus console output.
- Desktop entry point: `main.py`; Qt Widgets, not a web frontend.

## Repository structure

```text
main.py
app/
  application.py
  core/, layout/, managers/   # asset, market, module, navigation, worker managers
  models/                     # UI state contracts
  services/                   # market, analysis, paper, terminal services
  pages/                      # dashboard, market, portfolio, journal, settings
  widgets/                    # Qt widgets and terminal UI
  themes/dark.qss
account/                      # account engine (wallet/account state)
backtesting/                  # historical engine, reports, validation, replay
backtesting/backtest_launcher/ # per-symbol/mode backtest launchers
core/                         # launcher, paths, exceptions, utils, version
config/                       # settings, constants, logging configuration
decision/                     # decision, risk, execution, lifecycle, setup logic
diagnostics/                  # ad-hoc exchange connectivity test scripts
docs/                         # placeholder package (no content yet)
exchange/                     # Delta REST/WebSocket client and account adapters
indicators/                   # technical indicators
journal/                      # journal engine
learning/                     # file-based learning database, features, research training
market/                       # cache, candles, indicators, intelligence
market_data/                  # candle feeds and caches
market_intelligence/          # regime, momentum, scoring, recommendations
paper_trading/                # virtual account, storage, metrics, research
performance/                  # performance engine
reports/                      # Excel/CSV trade exports (excel_export.py)
risk/                         # risk calculations
storage/                      # signal/trade/decision loggers, data manager
strategy/                     # strategy detectors and StrategyEngine
tools/                        # maintenance scripts (e.g., candle migration)
ui/                           # legacy UI helpers
tests/
```

## Entry points and launchers

- `main.py` — starts the desktop application.
- `python -m backtesting.backtest_launcher.launch_btc_scalp` (and the
  eth/swing equivalents) — run historical backtests via the shared report
  formatter.
- `python -m pytest` — test suite (see `Testing.md`).

## High-level data flow

1. `exchange/` obtains authenticated account data and public market data from
   Delta; `market_data/` normalizes, caches, and serves candles.
2. `market_data/` converts raw candle records once into the canonical typed
   columnar representation for backtesting and numerical research. Raw
   JSON/JSONL remains the recovery and audit source.
3. `AnalysisService` computes indicators, regime, structure, strategy results,
   confluence, risk, and the explicit decision contract.
4. `TerminalStateService` validates that contract and maps it into UI state.
5. PySide6 pages/widgets render prices, charts, recommendations, positions,
   paper state, and history.
6. An explicit paper action sends an execution-ready candidate to
   `PaperTradingEngine`, which updates lifecycle state and JSONL context/events.
7. `backtesting/` replays canonical vectorized candle arrays through analysis,
   records trades,
   and generates reports and strategy research without changing live state.
8. Closed trades persist to SQLite (`trades`) and JSONL
   (`paper_trading/`, `trades/completed_trades.jsonl`). At startup and via
   `python -m learning`, closed trades sync into per-trade JSON records under
   `data/learning/`; `reports/excel_export.py` renders them into an Excel
   workbook with a summed PnL total. Trade PnL is monetary (quantity x price
   difference net of fees) — see `Schema.md`.

## Third-party services/APIs

- **Delta Exchange API** — live ticker, candles, wallet, products, positions,
  order book, and authenticated account data.
- No external AI, analytics, database, hosting, or payment service is currently
  specified or required.

## Hosting/deployment

AEGIS is a local Windows desktop application. The current target is a locally
installed Python/Qt runtime with local data files and optional Delta API access;
no hosted web deployment target is defined.
