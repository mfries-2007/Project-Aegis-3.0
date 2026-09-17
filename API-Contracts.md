# AEGIS API and Service Contracts

AEGIS currently has no public HTTP backend or frontend API. The desktop UI
calls Python services directly. The contracts below describe the existing
service boundaries; HTTP method/path fields are therefore `N/A`.

## Market data

- **Method/path:** `N/A` — `MarketStateService.build()` and candle services.
- **Request:** selected `symbol`, resolution, and time range.
- **Success:** market state with symbol, price, candles, and freshness fields.
- **Error:** explicit exchange/data exception; UI shows unavailable state.
- **Status:** `N/A`; internal exceptions are logged and surfaced.

## Analysis/decision

- **Method/path:** `N/A` — `AnalysisService.analyze()`.
- **Request:** candles, balance, symbol, timeframe, position, higher-timeframe
  summaries, trade mode, and optional backtest flag.
- **Success:** `{analysis: object, decision: object}` satisfying the decision
  contract validated by `decision_contract.py`.
- **Error:** `ValueError`/typed service error for invalid or incomplete data.

### Decision contract (required decision keys)

`app/services/decision_contract.py` is the executable source of truth; the
key list below is documentation of it. `validate_decision_payload()` raises
`ValueError` if any key is missing, and `TypeError` if `lifecycle` is not a
mapping. Adding or removing a key requires updating the file and this list in
the same change.

Required top-level keys:

`lifecycle`, `prediction`, `narrative`, `score_breakdown`, `market_pulse`,
`confidence`, `strategy`, `side`, `entry`, `stop_loss`, `take_profit`,
`position_size`, `risk`, `reasons`, `analysis`, `risk_score`,
`recommended_leverage`, `bull_probability`, `bear_probability`,
`position_status`, `position_message`, `holding_confidence`, `position`,
`trade_quality`, `trade_grade`, `market_bias`, `market_state`, `verdict`,
`trade_management`, `targets`, `trailing_stop`, `break_even`,
`partial_exit`, `leverage`, `action`, `entry_quality`, `exit_signal`,
`signal_history`

The `lifecycle` mapping must additionally contain `stage` and `message`.
Defaults are never substituted for missing required keys — the payload fails
validation and the terminal shows an explicit error.

## Paper trading

- **Method/path:** `N/A` — `PaperTradingService`/`PaperTradingEngine`.
- **Request:** execution-ready candidate with symbol, side, entry, stop loss,
  take profit, quantity, and source.
- **Success:** position/account snapshot plus persisted trade/event/context
  records.
- **Error:** `ValueError` for invalid candidate, margin, side, levels, or mode.

## Backtesting

- **Method/path:** `N/A` — `BacktestRunner.run()`.
- **Request:** candles, starting balance, symbol, and trade mode.
- **Success:** result, report, validation, strategy performance, and research
  objects; report includes strategy stats and trade summaries.
- **Error:** invalid candle data or analysis errors are not silently converted
  into a valid report.

If a public API is introduced, this file becomes the single source of truth:
frontend and backend changes must update it in the same change.
