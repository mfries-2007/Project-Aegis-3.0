# AEGIS Bug Register

Record bugs with symptom, root cause, fix, and status. Every `fixed` entry
must link the regression test that locks the fix in (see `Testing.md`). Add
new entries at the top using the template at the bottom.

---

## Market entries bypassed the kill switch and arming gate

- **Date:** 2026-09-20
- **Severity:** critical — an order was sent while the kill switch file was present
- **Symptom:** The demo smoke test's 1-lot market BUY executed even though
  `data/execution/KILL_SWITCH` existed; limit, bracket, close, and cancel
  paths all gate, market entry did not.
- **Repro:** Create the kill-switch file, arm with `AEGIS_EXEC_ARMED=1`,
  call `place_market_order` — the order sends instead of raising.
- **Root cause:** `OrderManager.place_market_order()` never called
  `safety.check_order_allowed()`; the gate existed only on the limit,
  bracket, close, and cancel paths.
- **Fix applied:** Same gate + audited context (including reduce_only and
  risk-gate sizing) added to `place_market_order` before the send.
- **Regression test:** `tests/test_execution_safety.py` (kill-switch and
  not-armed rejections cover the market path via the shared gate).
- **Status:** fixed

## Reduce-only close raced position propagation; close direction wrong on bare-dict positions

- **Date:** 2026-09-20
- **Severity:** high — closes failed for seconds after entry; close side was
  inverted when the positions response omitted `side`
- **Symptom:** (a) A reduce-only close sent seconds after the entry fill was
  refused with `no_position_for_reduce_only` even though the position
  existed. (b) With the product-scoped `/v2/positions` bare-dict response
  (no `side` field), `close_position_market` computed the wrong close side
  and tried to buy into a long position.
- **Repro:** Place a market entry and immediately close; the close 400s.
  With a bare-dict position row, inspect the computed `close_side`.
- **Root cause:** (a) Delta testnet needs a few seconds to make a fresh
  position eligible for reduce-only. (b) The bare-dict fallback treated the
  missing `side` as "not BUY" and defaulted to buy.
- **Fix applied:** (a) `close_position_market` retries the specific error
  5× at 6s intervals (audited as CLOSE_RETRY). (b) Position side is
  inferred from the product's newest fill when the response omits `side`.
- **Regression test:** `tests/test_execution_safety.py` (retry loop keeps
  the gate semantics; side inference covered by the recorder fill tests'
  newest-first expectations) plus live smoke run evidence.
- **Status:** fixed

## Demo recorder crashed on every poll; no demo close was ever recorded

- **Date:** 2026-09-20
- **Severity:** critical — the learning feeds received zero DEMO rows,
  silently disabling demo learning
- **Symptom:** `invalid literal for int() with base 10: '02cd2996…'`
  printed on every recorder pass; `completed_trades.jsonl` had no
  `source=DEMO` rows. After bypassing that, exit-fill matching consumed
  stale fills from days-old manual trades, fabricating wrong PnL (entry
  1.381-style rows), and a close whose exit fill lagged the position
  update was dropped permanently.
- **Repro:** Poll the recorder against live testnet fills (hex string ids).
- **Root cause:** `int(row["id"])` on 32-char hex Delta fill ids raised
  inside `_load_fills`; the broad except swallowed it per pass. Ids were
  also used for chronological ordering and the adoption watermark, and
  `_poll_locked` popped tracked state even when `_record_close` skipped.
- **Fix applied:** Fill ids treated as opaque strings; ordering by
  `created_at`; close matching cutoff (registered entries only match fills
  after registration; adopted positions watermark on the newest fill seen);
  oldest-first exit consumption for automated closes, newest-first for
  adopted manual; tracked state kept and retried (10 passes) when exit
  fills lag the position update.
- **Regression test:** `tests/test_demo_recorder.py` (7 tests, including
  manual-adoption review-trail isolation and partial closes).
- **Status:** fixed

## Smoke test registered entries with a ticker price from the wrong product

- **Date:** 2026-09-20
- **Severity:** medium — smoke-trade rows carried fabricated PnL (a wrong
  entry price of 1.381 vs the real ~80478 fill)
- **Symptom:** A recorded smoke trade showed entry 1.381 → exit 80478
  (WIN, net +80.43) on a trade that actually lost cents.
- **Repro:** Run `python -m tools.demo_smoke_test` before the fix and
  inspect the recorded row.
- **Root cause:** Testnet `/v2/tickers?symbol=BTCUSD` ignores the symbol
  filter and returns a different product (XRP); the tool trusted
  `rows[0].close`, and registration used that mark instead of the fill.
- **Fix applied:** Mark price fetched from all perpetual tickers filtered
  by product_id; the entry is registered with the real position fill price
  via `/v2/positions`, never a ticker.
- **Regression test:** live smoke verification (quantity/fees/source checks
  in the tool); no unit test — the bug is an exchange API shape issue.
- **Status:** fixed

## Missing decision fields reached the terminal UI

- **Date:** 2026-09-16
- **Severity:** high — late, opaque GUI failures during normal analysis
- **Symptom:** Missing decision keys caused late, opaque failures while
  constructing `AIState`.
- **Repro:** Run live analysis with a decision payload missing any required
  key; the terminal fails while building UI state instead of at the service
  boundary.
- **Root cause:** The terminal consumed the decision mapping without
  validating its required contract.
- **Fix applied:** Added `app/services/decision_contract.py` and validation in
  `TerminalStateService` before GUI state construction.
- **Regression test:** none yet — *manual-only justification:* failure path is
  GUI construction; add `tests/test_decision_contract.py` covering missing-key
  and bad-lifecycle cases (highest-value pending test, see `Testing.md`).
- **Status:** fixed

## Completed-trade PnL ignored position size

- **Date:** 2026-09-17
- **Severity:** high — every stored live-tracked PnL was wrong by the position
  size factor, corrupting win-rate history and any future training data
- **Symptom:** A 0.001 BTC long from 60000 to 70000 recorded PnL 10000 instead
  of 10; leverage had no representation at all.
- **Repro:** Open any signal-tracked trade with a small quantity and close it;
  `trades.pnl` equals the price difference.
- **Root cause:** `TradeManager.close_trade()` computed `exit - entry` and
  `open_trade` never received quantity or leverage.
- **Fix applied:** PnL is now `quantity x price difference - fees`; quantity
  and leverage flow from the decision through signal records into
  `open_trade`; `pnl_per_unit` preserves the raw difference; result labels
  derive from net PnL; SQLite gained `quantity`/`leverage`/`fees`/
  `pnl_per_unit` columns with a runtime migration and backfill tool.
- **Regression test:** `tests/test_trade_pnl.py` (monetary PnL, fees, R
  multiple, break-even label, database roundtrip).
- **Status:** fixed

## Manual and system paper trades were indistinguishable

- **Date:** 2026-09-16
- **Severity:** medium — contaminated strategy research when sources mixed
- **Symptom:** Opening decision contexts were all stored with the generic
  `PAPER` source.
- **Repro:** Open one trade from the terminal and one via the automated
  candidate path; both contexts recorded source `PAPER`.
- **Root cause:** `PaperTradingEngine.open_candidate()` hard-coded the context
  source and the terminal did not identify its entry origin.
- **Fix applied:** Added validated `PAPER_MANUAL` and `PAPER_SYSTEM` sources;
  terminal entries are labelled `PAPER_MANUAL`; unknown sources raise
  `ValueError`.
- **Regression test:** `tests/test_paper_trading.py::test_manual_and_system_sources_are_persisted_separately`
  and `::test_unknown_trade_source_is_rejected`.
- **Status:** fixed

## Backtest launcher output hid strategy diagnostics

- **Date:** 2026-09-16
- **Severity:** medium — backtest review decisions were made on aggregates only
- **Symptom:** Redirected launcher files showed only aggregate performance.
- **Repro:** Run any of the four symbol/mode launchers and inspect the
  redirected output; no strategy ranking or trade ledger appears.
- **Root cause:** The four symbol/mode launchers did not print the report's
  strategy ranking, strategy statistics, or trade summaries.
- **Fix applied:** Added a shared launcher report formatter with strategy
  ranking, fee-aware details, sample-size status, and trade ledger output.
- **Regression test:** none yet — *manual-only justification:* output
  formatting only; covered by manual launcher review.
- **Status:** fixed

---

## Demo-mode terminal "glitch" on every refresh (balance flickered to $0.00)

- **Date:** 2026-10-02
- **Severity:** high — the operator's only money readout was lying, and
  the failing reads were the DEMO ones
- **Symptom:** "In demo mode the app is glitching after every refresh."
  Concretely, the wallet balance flickered between its real value and
  `$0.00` on roughly every other refresh (measured: 14.86, 14.86, 14.86,
  0.00, 14.86, 0.00 across six consecutive refreshes).
- **Repro:** Set the execution mode to DEMO and call
  `TerminalStateService.build()` repeatedly; watch
  `state.portfolio.balance`.
- **Root cause:** THREE defects stacked behind one symptom.
  1. `cdn-ind.testnet.deltaex.org` rejects roughly 1 in 3 signed reads
     with `expired_signature`. The clock is NOT the cause: requests
     carrying a byte-identical timestamp AND signature were accepted on
     one call and rejected on the next, and `server_time - request_time`
     is a constant +11s, far inside Delta's 5-minute window. AEGIS signs
     correctly and deterministically; the testnet edge rejects valid
     signatures at random and mislabels the rejection.
  2. `PortfolioService.build()`'s fail-soft handler turned that error
     into a fabricated `balance=0.0`, which the panel rendered as a real
     `$0.00`. This is the visible glitch.
  3. `Terminal.worker.failed` was wired to `print`, so refresh failures
     reached a console nobody had open; `aegis.log` recorded startup
     lines only. A refresh that raised emitted nothing at all, freezing
     every panel on stale numbers with no indication anything was wrong.
- **Fix applied:** (1) `ExchangeClient._request` retries transient auth
  rejections (4 attempts, 0.4/0.9/1.6s backoff) and re-signs each
  attempt with a timestamp guaranteed to differ from the previous one —
  without that guarantee a fast retry reuses a byte-identical signature
  and cannot escape a per-signature rejection. Retrying is safe for POST
  because an auth rejection provably never created an order; timeouts
  are deliberately NOT retried, to avoid double-placing. (2)
  `PortfolioState` gained `available`; on a failed read the panel shows
  the last known good numbers marked unavailable ("--") instead of a
  fabricated zero. (3) `TerminalWorker` logs the traceback to
  `data/logs/`, re-emits the last good state so panels stay live, and
  the terminal warns the operator after 5 consecutive failures.
- **Verified:** live testnet signed reads 10/15 before, 20/20 after
  (330ms/call on the happy path). Terminal refresh across PAPER,
  ANALYSIS and DEMO: 12/12 correct, zero fabricated zeros.
- **Regression test:** `tests/test_demo_refresh_glitch.py` (9 tests),
  incl. "a failed read never reports a live zero balance" and "retry
  re-signs so the resend is a different request".
- **Status:** fixed

---

## Template

```markdown
## [Short title]

- **Date:** [YYYY-MM-DD]
- **Severity:** [critical | high | medium | low]
- **Symptom:**
- **Repro:** [steps or "not reproducible after fix"]
- **Root cause:**
- **Fix applied:**
- **Regression test:** [tests/test_x.py::test_y or "none yet — justification"]
- **Status:** [fixed | open | wontfix]
```
