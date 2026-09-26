# AEGIS Product Requirements

## Product summary

AEGIS is a professional desktop crypto-trading assistant for BTCUSD and ETHUSD
market analysis, indicator-based strategy research, trade recommendations, risk
management, paper-trade lifecycle monitoring, portfolio monitoring, and
auditable manual decision support. AEGIS does not place live orders in the
current product scope; users review recommendations and place any live trade
manually.

## Target users

- **Discretionary crypto trader** — wants structured, explainable signals and
  risk information; pain point: fragmented charts, indicators, and trade
  records.
- **Strategy researcher** — wants reproducible paper trades, historical
  replay, and strategy/regime statistics; pain point: cannot distinguish
  promising setups from small-sample or cost-ignored results.
- **Risk-conscious operator** — wants positions, lifecycle state, drawdown, and
  audit history in one terminal; pain point: hidden state and unsafe execution
  assumptions.

## Core features

- **[MUST]** Live BTCUSD and ETHUSD market data, indicators, charts, order book,
  positions, and portfolio panels.
- **[MUST]** Explainable recommendations for trend following, pullback,
  breakout, range, liquidity sweep, and FVG strategies.
- **[MUST]** Risk, entry, stop-loss, take-profit, confidence, regime, and
  execution-readiness information.
- **[MUST]** Analysis mode and isolated paper-trading mode.
- **[MUST]** Paper lifecycle management, persistence, replay, exports, and
  performance metrics.
- **[MUST]** Decision context and outcome collection for research.
- **[MUST]** Backtesting with fees, risk metrics, trade ledger, and
  strategy-level reporting.
- **[SHOULD]** Statistical validation by strategy, symbol, timeframe, regime,
  and session with out-of-sample evidence.
- **[SHOULD]** Validated manual-trading recommendations and audit trail.
- **[SHOULD]** Optional sandbox automation only after separate approval and
  safety gates.
- **[WON'T for v1]** Unrestricted automatic live order placement.

## Non-functional requirements (proposed targets)

These are proposed measurable targets, to be confirmed against real usage
before being treated as gates:

- **Market refresh latency** — a live refresh completes indicator and decision
  computation within 2 seconds per symbol on the target desktop hardware.
- **UI responsiveness** — the Qt main thread stays responsive (>30 fps chart
  interaction) while refreshes run; heavy computation stays in worker threads.
- **Startup time** — the terminal reaches an interactive state within 5
  seconds with cached data.
- **Restart recovery** — paper positions, lifecycle events, and account state
  recover exactly from JSONL after restart (already covered by tests).
- **Durability** — a killed process must never lose a closed-trade record or
  lifecycle event; append-only writes are the recovery source of truth.

## Success criteria

- Both supported symbols run through repeated refreshes without hidden contract,
  symbol, or state errors.
- Paper trades recover correctly after restart and preserve context/outcomes.
- Backtests report individual trades and per-strategy net performance after
  fees.
- A strategy is not labelled validated without minimum sample, positive
  expectancy, controlled drawdown, realistic costs, and out-of-sample evidence.
- Manual recommendations are explainable, risk-limited, and auditable.

## Explicitly out of scope

- Guaranteed profitability or a guaranteed 75% win rate.
- Automatic threshold changes based only on observed paper results.
- Unrestricted live automation or unattended real-money trading.
- Support for unspecified exchanges, symbols, or asset classes.
