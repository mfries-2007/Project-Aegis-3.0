# AEGIS

Professional desktop crypto trading assistant for market analysis, trade
recommendations, risk management, trade lifecycle monitoring, and portfolio
monitoring.

AEGIS does not place orders automatically. Any live trade is placed manually by
the user after reviewing the recommendation and risk information.

## Project Status

Completed:

- Phase 0: Project foundation
- Phase 1: Exchange integration (REST, WebSocket, authentication, wallet,
  products, and positions)
- Phase 2: Market data engine
- Phase 3: Indicator engine (RSI, EMA, SMA, MACD, ATR, ADX, VWAP, momentum,
  and Bollinger Bands)
- Phase 4: GUI foundation
- Phase 5: Desktop terminal (portfolio, history, positions, panels, and
  toolbar)

## Phase 7: Terminal Stabilization and ETH Integration

Phase 7 is active. Phase 8 must not begin until every completion criterion
below is met.

1. BTCUSD and ETHUSD are fully symbol aware across market data, positions,
   charting, orderbook, analysis, decisions, and GUI panels.
2. The DecisionEngine, TerminalStateService, AIState, and GUI use one explicit
   and complete data contract.
3. No KeyError, NoneType error, missing decision key, or incorrect fallback is
   hidden during normal analysis.
4. The GUI clearly distinguishes market bias from an executable trade signal.
   For example, a bullish market bias with a WAIT signal is valid when the trade
   filters reject an entry.
5. BTCUSD and ETHUSD run through repeated live-data refreshes with correct
   prices, recommendations, confidence, risk, lifecycle, and position data.

## Phase 8: Paper Trading Engine

Phase 8 is the controlled testing phase. No actual money is involved.

The paper-trading core now provides:

- Virtual trade entries and exits through `paper_trading.PaperTradingEngine`
- Position and lifecycle management
- Stop loss, take profit, partial exit, trailing stop, and break-even handling
- Simulated leverage, margin checks, and fees
- Win rate, profit factor, drawdown, expectancy, and equity metrics
- JSONL storage, CSV export, and deterministic price replay

The terminal now has a separate `ANALYSIS`/`PAPER` execution-mode selector.
`ANALYSIS` is the safe default; `PAPER` enables virtual-account updates while
live exchange data continues to drive prices. Paper entries must use the
DecisionEngine candidate contract with `execution_ready=True`.

The terminal exposes `PAPER ENTRY`, `CLOSE PAPER`, `PARTIAL 50%`, and
`BREAK EVEN` actions when paper mode is enabled. Open positions and account
balance recover from JSONL state after restart. Lifecycle events are stored
separately, and the portfolio displays closed-trade count and win rate. A 65%
win rate is a validation target, not a guaranteed return: AEGIS reports
`meets_target` only after at least 30 closed trades.

Phase 8 is complete: simulated trade management matches the intended
DecisionEngine candidate contract, lifecycle state and results are recorded
reliably, replay and CSV export are available, and the terminal exposes the
paper controls and core performance metrics.

## Roadmap

1. Phase 9: persist full market context, indicators, order book, decisions,
   lifecycle events, and trade-quality data for every paper trade.
2. Phase 10: validate setups by symbol, timeframe, regime, and session with
   minimum samples, fees, slippage, drawdown, and out-of-sample replay.
3. Phase 11: expose only statistically validated manual-trading
   recommendations with risk limits and an audit trail.
4. Live order automation remains out of scope unless separately approved.

## Phase 9: AI Learning Database

Phase 9 is now active. Paper entries record a durable decision context in
`data/paper_trading/decision_context.jsonl`, including the candidate,
market snapshot, candles, indicators, risk, regime, and final outcome.

AEGIS now provides read-only strategy research grouped by strategy and market
regime. A setup is not marked validated until it has the minimum sample,
reaches the target win rate, and has positive expectancy. This research does
not automatically alter thresholds or claim that the AI has learned; changes
must be reviewed and verified with manual backtests.

The strategy layer also rejects breakout and FVG candidates that directly
oppose a confirmed trending regime, and exposes regime alignment in each
strategy result. This is a conservative quality improvement intended to
reduce counter-trend traps; it may reduce trade frequency and must be measured
with the manual backtesting workflow.

Backtest results now also include an independent walk-forward research matrix.
Every valid strategy candidate is measured from the candle after its signal,
with conservative stop-loss-first handling, WIN/LOSS/TIMEOUT outcomes, fees,
R multiple, MFE, MAE, duration, and per-strategy expectancy. These observations
are research-only and do not replace the normal conflict-resolved decision path.

Backtests also apply a fee-efficiency gate at the actual minimum lot size. A
setup is skipped when its target cannot deliver at least 1R net of the
configured round-trip fees. This prevents tiny accounts from reporting trades
that are mathematically negative after exchange costs; it can reduce trade
count and should not be confused with a guaranteed improvement in win rate.
Positions remaining at the end of the data are recorded as `TIMEOUT` at the
last close instead of being silently omitted.

The terminal also has an optional funding-goal display. Configure a target
from the `FUNDING GOAL` toolbar control; the compact progress panel remains
hidden until configured and reports paper/live portfolio PnL against that
target. It does not affect risk, sizing, or trade decisions. The goal is saved
locally in `data/funding_goal.json`.

Paper-only controls and paper performance cards are hidden while the terminal
is in `ANALYSIS` mode. They become visible only after selecting `PAPER`, so
analysis mode remains a recommendation and live-wallet view.

Every paper entry now writes an immutable learning decision record to
`data/paper_trading/learning_records.jsonl`; every completed or manually
closed trade appends its outcome to the same ledger. The engine exposes paired
decision/outcome records for side-by-side research. This is an evidence
dataset, not automatic model training: thresholds are not changed from a
single trade or from in-sample results.

### Recommended next steps

1. Accumulate at least 30-50 paper outcomes per strategy, symbol, mode, and
   regime before drawing conclusions.
2. Export and review the learning ledger for fees, slippage, drawdown,
   expectancy, and timeout rates; do not optimize for win rate alone.
3. Run walk-forward and out-of-sample backtests after each single strategy
   change, keeping a baseline report for comparison.
4. Add a human review label to each outcome (`valid_setup`, `bad_fill`,
   `market_noise`, or `rule_violation`) before using it for supervised model
   experiments.
5. Only after stable evidence exists, build a shadow scoring model that
   produces recommendations beside the current engine; promote it only when
   it beats the baseline out of sample.

Each record must include, where available:

- Market snapshot, symbol, timeframe, and timestamp
- Candles, indicators, orderbook, volatility, market regime, and market
  structure
- Recommendation, trade signal, confidence, reasons, risk, leverage, entry,
  stop loss, and targets
- Lifecycle events, exit, PnL, duration, and final outcome
- Trade quality, session, drawdown context, and decision score breakdown

Paper-trade records become the first training and validation dataset. Future
manually placed live trades may be stored alongside them, with their source
clearly identified.

### Manual backtesting workflow

Run backtests manually after a meaningful paper sample has accumulated and
after any major strategy or risk-rule change. Use them to compare the paper
results against historical data before changing thresholds or considering live
decision support. Do not tune the strategy to force a 65% win rate; require
the minimum sample, realistic fees and slippage, and out-of-sample results.

## Phase 10: Strategy Validation

Before AEGIS recommendations are relied on for real-money decisions, recorded
paper-trade data must be evaluated by setup, symbol, timeframe, and market
regime.

Required evaluation measures:

- Minimum sample size for each setup
- Win rate and expectancy
- Profit factor and maximum drawdown
- Planned versus achieved risk/reward
- Fees and realistic slippage assumptions
- Separate BTCUSD and ETHUSD performance
- Out-of-sample and replay validation
- Consecutive-loss and daily-risk limits

Only setups that meet predefined statistical and risk thresholds progress to
live decision support.

## Phase 11: Live Decision Support

AEGIS will present only validated real-time recommendations, risk limits, and
an audit trail to support a manual user decision.

Live execution automation is outside the current project scope and requires a
separate, explicitly approved safety and risk-control phase.
