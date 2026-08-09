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

It will provide:

- Virtual trade entries and exits
- Position and lifecycle management
- Stop loss, take profit, partial exit, trailing stop, and break-even handling
- Simulated leverage and position sizing
- Trade journal and daily/session reports
- Equity curve, win rate, profit factor, drawdown, and expectancy
- CSV export, JSON database storage, and trade replay

Phase 8 is complete only when simulated trade management matches the intended
DecisionEngine rules and all results are recorded reliably.

## Phase 9: AI Learning Database

Phase 9 stores the full context of every paper trade and market decision.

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
