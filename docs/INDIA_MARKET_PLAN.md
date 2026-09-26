# AEGIS Market Expansion Plan — SOL, DOGE, and the Indian Market

**Created 2026-09-23.** Status: PLAN — nothing here is implemented yet.
Trigger, per the operator: the India phase starts **when AEGIS is earning
actual profits** — we don't know exactly when, and this doc is the roadmap
that makes the answer to "when" concrete instead of hopeful.

The operator's insight behind this plan is correct and worth writing down:
strategies do not generate trades by themselves. Market analysis — knowing
what is currently happening — is what creates tradeable moments, and every
expansion below starts with that layer, not with execution.

---

## Part 1 — Why SOL and DOGE are cheap to add

AEGIS's engine is already symbol-generic: `config/instruments.py` holds an
`InstrumentSpec` registry (lot size, tick size, fees), and every sizing,
fee, and PnL function resolves from it. Adding a symbol is a **data +
config** task, not an engine rewrite:

1. `INSTRUMENTS["SOLUSD"] = InstrumentSpec(...)` with lot/tick verified
   against Delta's live contract specs (`validate_specs` exists for exactly
   this cross-check).
2. Candle capture + backtest round coverage (the launchers iterate a symbol
   list already — BTC/ETH each have scalp+swing launchers).
3. The symbol service, product mapper, and risk engine all read the
   registry, so they inherit the new symbol automatically.

The real cost is **validation**, not wiring: each new symbol needs its own
backtest round, its own fee-wall verdict, and its own paper season before
execution is even armed. A strategy that works on BTC does not
automatically work on SOL (different volatility, liquidity, funding
behavior).

**Order:** SOLUSD first (deep liquidity, ~0.3 correlation to BTC — genuine
diversification), then DOGEUSD (thinner book, wider effective fees — the
fee wall is worse there, so it must clear a higher bar).

## Part 2 — Phase gates (shared with the existing lifecycle)

Each phase inherits the pre-registered gates already in place
(`decision/strategy_gates.py`, paper validation, kill criteria). Expansion
never bypasses a gate; it just adds columns to the same evidence table.

### Phase E1 — SOLUSD analyser-only (target: ~12 weeks of data)
- Add spec + candle capture; run the analysis loop; **no orders**.
- Deliverable: does any of the 12-strategy roster produce expectancy > 0
  on SOL data after fees? (Backtest round + sensitivity cells.)

### Phase E2 — SOLUSD paper season
- Paper automation on SOL; the new strategy-efficiency tracker panel
  becomes the per-symbol evidence table.
- Gate to E3: same paper-validation thresholds as BTC/ETH
  (min trades, WR/expectancy CI).

### Phase E3 — SOLUSD demo, then (much later) execution
- The demo automation already caps trades/session and manages only its
  own positions; SOL just joins the roster.

### Phase E4 — DOGEUSD (repeat E1–E3)
- Enter only after SOL's paper season is producing rows; DOGE's fee wall
  and spread are worse, so its verdict bar is explicitly higher.

## Part 3 — The Indian market phase (Nifty50 + equities)

**Trigger (honest):** when cumulative realized PnL across paper → demo →
live turns sustainably positive — the funding-goal tracker in the terminal
is the visible proxy; the kill criteria decide the rest. Not a date.

What changes structurally (why this is a new phase, not another symbol):

| Dimension | Crypto (today) | Indian market |
|---|---|---|
| Market hours | 24/7 | 09:15–15:30 IST + closing auction |
| Data source | Delta candles | NSE feed via broker (Zerodha Kite / Dhan / Angel One) |
| Instrument | USD perpetuals | Cash equities + index futures/options |
| Cost model | Taker fee + funding | STT, brokerage, exchange fees, stamp duty |
| Shorting | Native | Futures/options only (no naked shorting of cash equities) |
| Regulator | — | SEBI + exchange margins (peak margin rules) |

Role: **pure analyser job first**, same as Phase E1 — AEGIS would run its
regime detection, multi-timeframe analysis, and strategy screening on
Nifty50 constituents and produce reports; execution there is a much later,
separately-gated decision.

Build order when the trigger fires:
1. Broker data adapter (read-only market data) behind the existing
   service-layer pattern — one new `app/services` provider, no engine
   changes.
2. Cost model extension: the fee-wall math gains Indian cost columns
   (STT/brokerage/stamp duty) — config, not code.
3. Session handling: the existing Asia/EU/US session buckets gain an
   `NSE` bucket with IST timezone handling.
4. Symbol registry: Nifty50 constituents as a separate `INSTRUMENTS`
   namespace with lot=1, per-stock tick sizes.
5. Analyser reports only (terminal read-only view) until its own paper
   season proves expectancy.

Risks unique to India, written down now: intraday margin rules change
position math; options selling is explicitly out (the "no options" rule
already in the research notes); corporate actions (splits/bonuses) need
handling in candle history before any backtest is honest.

## Part 4 — What this phase does NOT include
- No live-money change in this plan. Everything routes through the
  existing gate ladder: backtest → paper → demo → (gated) live.
- No new strategy code for SOL/DOGE — the existing roster is evaluated
  per symbol; new strategies only via the ported/validated pipeline.
- India work is documentation + analysis prep until the profit trigger.
