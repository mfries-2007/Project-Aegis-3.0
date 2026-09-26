# Changelog

All notable changes to AEGIS are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- Phase 8 paper-trading safety baseline: engine/model hardening with dedicated test coverage.
- `set_paper_page_enabled()` method on `Sidebar` class for programmatic page gating.
- Architectural Decision Records (ADRs) in `Decisions.md` covering storage, execution modes, routing, validation, source distinction, fee-aware PnL, strategy validation, GUI freeze policy, desktop-only architecture, and Delta Exchange exclusivity.
- Repo memory at `/memories/repo/paper-trading-notes.md` documenting trade-path facts.

### Changed
- Paper trading signals now route exclusively through `PaperTradingEngine` with real `position_size` and `leverage`.
- Legacy auto-trade path (`SignalLogger` → `TradeManager` / `TradeLogger`) removed. Trade writes gated to PAPER mode only.
- `storage/data_manager.py`: `trade_file` repointed from archived legacy path to `data/paper_trading/trades.jsonl`.
- Terminal toolbar paper buttons start hidden; visibility controlled by execution mode state.
- `backtesting/independent_strategy_research.py`: constructor parameter changed from `fee_rate` to `fee_per_lot`.
- `README.md`: updated Phase 8 section documenting legacy auto-trade removal and A+B routing behavior.

### Fixed
- `analysis_service.py`: repaired syntax corruption where edit fragments were spliced into wrong locations (5 targeted repairs).
- Paper trading controls visible in ANALYSIS mode — now correctly hidden when not in PAPER mode.
- Pre-existing test bug in `test_independent_strategy_research.py`: `fee_rate=0` kwarg did not match `fee_per_lot` parameter.
- Pre-existing bug in `independent_strategy_research.py`: `direction` variable used before assignment in `_walk_forward()`.
- Legacy `completed_trades.jsonl` archived as `completed_trades.invalid.jsonl` due to missing size/leverage/fees data.

### Removed
- Legacy auto-open/auto-log trade persistence path that produced records without quantity, leverage, or fees.

## [Phase 7] — Manual Decision Support Stabilization

### Added
- Explicit decision contract validation (`decision_contract.py`) to fail fast on missing fields.
- `PAPER_MANUAL` and `PAPER_SYSTEM` source distinction for paper trading context records.
- Strategy signal quality improvements with regime and confirmation gates.
- Detailed backtest launcher output: strategy ranking, per-strategy metrics, fee-aware diagnostics, individual trade ledger.
- Default strategy validation target set to 75% win rate with minimum-sample rules.

### Changed
- Strategy validation now requires sufficient completed trades, positive net expectancy, realistic costs, controlled drawdown, and out-of-sample confirmation before labeling profitable.
- Terminal presentation hardened: every recommendation is explainable, fresh, risk-checked, and auditable.

### Fixed
- Missing decision fields reaching terminal without validation — added upstream contract checks.
- Indistinguishable paper sources in decision-context records.
- Hidden backtest diagnostics that obscured strategy evaluation.

## [Phase 6] — Research and Strategy Validation

### Added
- Independent strategy research module (`backtesting/independent_strategy_research.py`).
- Walk-forward analysis support with configurable parameters.
- Backtest comparison utilities.
- Historical candle dataset loading for BTCUSD and ETHUSD.

### Changed
- Fee-aware PnL reporting: all backtest output includes realistic transaction costs.
- Per-strategy sample minimums enforced before validation labels applied.

## [Phase 5] — Paper Trading

### Added
- `PaperTradingEngine` for virtual trade lifecycle management.
- JSONL-based event and context persistence (`paper_trades`, `paper_events`, `decision_context`).
- Terminal paper trading controls with mode-dependent visibility.
- Execution mode service supporting ANALYSIS and PAPER states.

### Changed
- All paper trade routing centralized through `PaperTradingEngine` with position sizing and leverage.

## [Phase 4] — Desktop Terminal

### Added
- PySide6-based desktop application with 7-page sidebar navigation.
- Market data display, portfolio view, analytics, journal, and settings pages.
- Terminal state service bridging analysis pipeline to UI.
- Dark theme using defined color palette (#1E1F22 background, #2D7DF4 primary).

## [Phase 3] — Decision and Risk Engine

### Added
- Confluence engine combining multiple indicator signals.
- Risk management module with position sizing and stop-loss calculation.
- Decision pipeline producing structured, explainable trade candidates.

## [Phase 2] — Market and Indicator Engine

### Added
- Normalized candle ingestion for BTCUSD and ETHUSD.
- Technical indicator computation layer.
- Market data caching infrastructure.

## [Phase 1] — Exchange Integration

### Added
- Delta Exchange REST and WebSocket client.
- API authentication via environment variables (`DELTA_API_KEY`, `DELTA_API_SECRET`).
- Product, position, and wallet data retrieval.

## [Phase 0] — Foundation

### Added
- Project scaffolding with `main.py`, `app/`, `core/`, `config/` directories.
- Environment configuration via `.env` and `python-dotenv`.
- Baseline test suite using pytest.
- Root documentation files: PRD, Architecture, Schema, Design, Rules, Environment, API Contracts, Testing, Phases, Decisions, Progress, Bugs, Memory.

</content>