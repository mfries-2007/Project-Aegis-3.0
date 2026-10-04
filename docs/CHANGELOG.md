# Changelog

All notable changes to AEGIS are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- Phase 8 paper-trading safety baseline: engine/model hardening with dedicated test coverage.
- `set_paper_page_enabled()` method on `Sidebar` class for programmatic page gating.
- Architectural Decision Records (ADRs) in `Decisions.md` covering storage, execution modes, routing, validation, source distinction, fee-aware PnL, strategy validation, GUI freeze policy, desktop-only architecture, and Delta Exchange exclusivity.
- Repo memory at `/memories/repo/paper-trading-notes.md` documenting trade-path facts.
- Maker-aware fee wall: `decision/risk/fee_wall.py` prices an entry leg (taker / maker / post-only rest at a stated fill probability `p`). Floor moves 0.4720% -> 0.3304% for a maker entry. Off by default via `AEGIS_MAKER_FILL_PROBABILITY`; unset means byte-identical stops and backtests.
- `required_fill_probability()` - the exact inverse of the fee floor. Answers how often a rest must fill for a given geometry to pay for itself.
- Leg-aware stop clamps in `scalp_geometry.py` / `swing_geometry.py` (`stop_fraction_floor()`, `min_stop_fraction=` override). `MIN_VIABLE_STOP_FRACTION` is now DERIVED from `fee_wall.min_stop_fraction()` (rounded UP to 0.01%) instead of a literal 0.0048, so the clamp scales with the configured fee tier; the value at Delta's list tier is still 0.0048.
- `decision/maker_trial.py` - maker demo trial with the pre-registered 30-FILLED-rests-per-strategy gate. Verdict is `SUPPRESSED` until a cell earns one; then fill rate >= 50% AND mean adverse selection <= 0.25 ATR. Dampen-only, never a veto.
- `adverse_selection()` and `realized_fee_drag()` added to `decision/maker_evidence.py`.
- `tools/maker_candidate_replay.py` - drives the real strategy roster over the real candle archive and returns the geometry strategies actually emit.
- `tools/demo_autopilot.py` - headless demo autopilot: one command, full roster, unattended. Drives the SAME `AnalysisService` as the GUI (no parallel decision path). Modes: `shadow` (default, no orders), `demo` (testnet orders behind ARM + explicit acknowledgement), `collection` (gates stood down for data volume). Preflight refuses to arm demo mode unless the AUTHENTICATED endpoint answers, because public reads stay green while signed calls are IP-rejected.
- Autopilot caps enforced in code: `--max-trades`, `--max-consecutive-losses` (default 3, sticky once tripped), `--daily-drawdown-limit` (default 10%), and `--require-positive` which trades only the four cells with measured positive expectancy (SOLUSD_SCALP, DOGEUSD_SWING, BTCUSD_SWING, ETHUSD_SWING).
- `tests/test_demo_autopilot.py` (23 tests) - including one that reproduces the public-green/signed-dead failure mode and asserts the runner refuses to arm.
- Fixed: `PaperTradingEngine.__init__` never assigned `_fee_capture_open` / `_fee_capture_close`, which `open_position()` and `close_position()` both read - so EVERY paper position open raised AttributeError (46 tests red). The callbacks are now injectable and default to None: the engine may not import `execution/` (Phase 12), so a directly-constructed engine must not append to the live fee journal.
- Fixed: realised-fee notional was computed as `price x size x lot_size` against a size already denominated in BASE units, dividing BTC notional by 1000 and inflating the measured fee rate exactly 1000x. The conversion to contracts now happens in `execution_safety_service.realised_fee_capture()`. Verified: a 1 BTC fill measures notional 64000.00, realised 0.000590, modelled 0.000590, ratio 1.000.
- Fixed: the fee-journal adapter fed a flat single fill where the reader wants a per-leg summary, which the reader would have silently ignored. Entry and exit legs are now named explicitly so the two rates cannot be averaged together.
- `learning/journal_hygiene.py` - identifies fixture rows structurally (marker words, boolean flags, and implausible notional in BOTH directions). On the fee journal it excludes 136 of 177 rows. Wired into `learning/realised_fee_tier.collect_records()`, which now reports `sufficient: False` instead of promoting a fixture-derived 22.89x ratio.
- Fixed: collection mode did not actually stand down two of its documented gates. The TP-distance floor was a hardcoded 0.0045, and the fee wall sat in that floor's `else` branch - so relaxing one gate merely exposed the next. Measured on a frozen candle snapshot across 6 symbols x 2 modes, `candidate_valid` goes 0 -> 2.
- `decision/collection_mode.collection_confidence_floor()` - one place that resolves the per-strategy confidence floor, routed through both `strategy_engine.py` and `decision_engine.py`. Tunable via `AEGIS_COLLECTION_MIN_CONFIDENCE` (default 40); can never RAISE a floor, a malformed value falls back to the default rather than disabling the gate, and backtests are excluded.
- `tools/collection_uplift.py` - measures collection mode's effect on candidate admission, and asserts its own baseline is deterministic before reporting a delta.
- `tests/test_engine_repair_and_hygiene.py` (39 tests) covering the engine wiring, the 1000x unit conversion, the hygiene filter, the collection floor, and the Phase 12 boundary in both directions.
### Fixed
- XRPUSD and PAXGUSD were registered in `config/instruments.py` but absent from `config.constants.DEFAULT_SYMBOLS`, which is what `symbol_service.available()` returns and therefore what feeds the autopilot rotation. The scanner would never have visited either symbol, so both would have silently never traded. Both are now in the default roster.
- `tools/backfill_candles.py` restated the symbol list as its own literal; it now imports `DEFAULT_SYMBOLS` so the roster and the backfiller cannot drift apart.
- `tools/maker_floor_ab.py` - measures which trades each fee floor admits, and the fill rate each admitted trade demands.
- `tools/maker_dashboard.py` - live per-strategy dashboard of maker fill rate, adverse selection and realized fee drag (`--watch --interval 5`).
- Tests: `test_maker_aware_fee_wall.py` (43), `test_maker_trial.py` (43), `test_maker_dashboard.py` (17), `test_maker_floor_ab.py` (22).
- `decision/collection_mode.py` - data-collection mode (`AEGIS_COLLECTION_MODE=1`). Stands down the fee wall, the TP-distance floor and the geometry stop clamp so the engine takes more trades for training data; keeps roster, confidence, regime and every dampener. Measured 3.8x uplift in admitted candidates.
- `collection_mode.record_trade()` - stamps a trade `collection_mode: data_collection` and appends it to `data/collection/collection_trades.jsonl`.
- `execution/realised_fees.py` - reads the `commission` Delta reports on every fill and reports the REALISED per-side fee rate, which is the fee tier measured rather than assumed. Written into the journal as `fees_realised` (entry and exit legs, per fill plus a notional-weighted rate and its ratio to the modelled rate); `fees` stays the modelled figure so the learning corpus is unchanged. Delta India settles in INR while prices quote in USD, so the conversion is explicit: currency read from the fill (assumed INR and labelled when absent), FX from `AEGIS_INR_PER_USD` with no default, and `None` + a reason when it cannot be derived - never 0.0 for "unknown".

### Changed
- Paper trading signals now route exclusively through `PaperTradingEngine` with real `position_size` and `leverage`.
- Legacy auto-trade path (`SignalLogger` → `TradeManager` / `TradeLogger`) removed. Trade writes gated to PAPER mode only.
- `storage/data_manager.py`: `trade_file` repointed from archived legacy path to `data/paper_trading/trades.jsonl`.
- Terminal toolbar paper buttons start hidden; visibility controlled by execution mode state.
- `backtesting/independent_strategy_research.py`: constructor parameter changed from `fee_rate` to `fee_per_lot`.
- `README.md`: updated Phase 8 section documenting legacy auto-trade removal and A+B routing behavior.
- `decision/decision_engine.py` - maker floor resolved early (:475) and threaded into both geometry clamps and all three `clears_fee_wall` call sites.
- `decision/decision_engine.py` - collection mode relaxes `structural_viable` and passes `min_stop_fraction=0.0` to both geometry clamps. No-op when the env var is unset.
- `learning/evidence.py:build_evidence` and `learning/decay_monitor.py:check_records` - exclude collection-mode trades. Filtered at the consumer, not the loader, so no new caller can bypass it.

### Fixed
- `analysis_service.py`: repaired syntax corruption where edit fragments were spliced into wrong locations (5 targeted repairs).
- Paper trading controls visible in ANALYSIS mode — now correctly hidden when not in PAPER mode.
- Pre-existing test bug in `test_independent_strategy_research.py`: `fee_rate=0` kwarg did not match `fee_per_lot` parameter.
- Pre-existing bug in `independent_strategy_research.py`: `direction` variable used before assignment in `_walk_forward()`.
- Legacy `completed_trades.jsonl` archived as `completed_trades.invalid.jsonl` due to missing size/leverage/fees data.
- `_window_atr` in `decision/maker_evidence.py` averaged the window's TOTAL range by bar count, understating ATR worst on flat tape and inflating every adverse reading ~5x. Now the mean per-bar range.
- `tools/maker_floor_ab.py --json` interleaved the human report with the JSON on stdout, so the output was unparseable and `> file` wrote garbage. stdout is now JSON only; the summary goes to stderr.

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