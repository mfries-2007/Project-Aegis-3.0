# Pre-mortem: the real-money XRP autopilot launch (2026-10-08)

Written before the money is real, on the assumption that the launch **did**
lose money or fail silently, and asking what did it. Every entry names the
failure, the evidence that it is real (MEASURED = observed in this repo, or
LATENT = reachable but not yet observed), and the **cheapest check** that
would have caught it.

The point of "cheapest" is that none of these should need a new harness. A
grep, an assertion in an existing test, or one line in the boot log is
enough — the expensive version of each check is the thing that never gets
run.

---

## A. Sizing and exposure

| # | Failure | Status | Cheapest check |
|---|---|---|---|
| A1 | **One trade reserves the whole account.** A paper DOGEUSD short of 1,626,800 DOGE reserved ~$9,994 of a $10,000 account — ~100% of margin in a single position. Nothing caps per-trade margin. | MEASURED | `max(entry*qty/leverage) / balance` over closed rows; fail if > 0.25. One line over `trade_db.all()`. |
| A2 | **The approved-amount rail was invisible, so nobody knew it was on.** Unconfigured, it silently applied 25% of balance. A cap the operator cannot see is indistinguishable from a broken engine. | MEASURED (now fixed: GUI widget + absolute setting) | Assert `data/active_wallet.json` exists and the panel renders it; grep the boot log for `ACTIVE_WALLET`. |
| A3 | **Leverage above the venue cap** — 150x was hardcoded in three places while Delta lists XRPUSD at 100x. A live order would be refused. | MEASURED (fixed) | For every symbol in the roster: `max_leverage(sym)` must be ≤ the venue's published cap. Loop over `DEFAULT_SYMBOLS`. |
| A4 | **Contract-size error.** `size: 1` on DOGEUSD means 100 DOGE (~$9.2), not $0.09. A wrong `contract_value` misprices every order by 100x without raising. | LATENT | `notional = lots * contract_value(sym) * price`; assert one lot is both affordable and above the venue minimum. |
| A5 | **Stops too tight to clear the fee wall**, so the trade is a coin-flip that pays fees either way. | MEASURED (XRP SCALP churned at 85% fee/move) | After every backtest: fail if `fee_share_of_move >= 25`. The runner already prints it. |

## B. Fees

| # | Failure | Status | Cheapest check |
|---|---|---|---|
| B1 | **Fee legs silently ignored.** `_fee()` called `instrument_fee_rate()` without `leg=`, so `fee_rate()` skipped its leg branch and the free-close promo never reached reported PnL. Selection and PnL disagreed — the backtest was optimising a different problem than the one it reported. | MEASURED (fixed) | Assert the reported fee differs between promo-on and promo-off for the SAME trades. If it does not change, the leg is not being applied. |
| B2 | **A promotion treated as permanent.** `AEGIS_SCALPER_OFFER=1` is the runner's default; if the offer lapses, live economics revert to list price and the edge is gone. | LATENT | Compare realised fees in `data/execution/realised_fees.jsonl` against the modelled rate; alert on divergence. |
| B3 | **Fees exceed net profit.** XRP SCALP: $0.507 fees against $0.084 PnL — 6x. | MEASURED | Same check as A5; also report `fees / abs(pnl)`. |

## C. Exit and trade management

| # | Failure | Status | Cheapest check |
|---|---|---|---|
| C1 | **Break-even fired on the first tick.** `decision_engine` passed `entry=current_price` into the managers, degenerating the +1R gate: every position had its stop yanked to entry within a second of opening (SOLUSD opened 11:27:23, BREAK_EVEN 11:27:24). This alone converts winners to scratches and keeps losers. | MEASURED (fixed) | Count `BREAK_EVEN` events within 60s of their `OPENED` in `data/paper_trading/events.jsonl`; assert zero. |
| C2 | **Partials fired on the loss side.** The managing decision is a FRESH decision, so its target can sit on the wrong side of an older position: the 2026-10-06 XRPUSD short took a 30% partial at 1.5078 above its own 1.4941 entry, locking in a loss. | MEASURED (fixed) | Every `PARTIAL_EXIT` price must be on the profit side of its position's entry. Assert over the exits list. |
| C3 | **A trailed stop can cross its target**, making the bracket unrepresentable — `_recover()` quarantines it and the open trade is silently lost on restart (SOLUSD lost this way). | MEASURED (fixed at the source: `trail_stop` now clamps at the target) | Grep the boot log for `SKIPPED ... unrestorable`; assert zero. |
| C4 | **Positions are only managed when their symbol comes up in rotation.** A target crossed between scans is never closed, and the trail keeps walking — this is what produced C3. | LATENT | For every open position, assert it was evaluated within one rotation cycle. The rotation is daily, the tick is ~30s; a position untouched for hours is the bug. |
| C5 | **The 15-minute stop cooldown died with the process**, so a watchdog relaunch forgot it and the stopped signal could re-fire immediately — the exact leak that cost -11.36 in nine minutes. | MEASURED (fixed: rebuilt from close stamps) | After a restart, a same-symbol re-open inside the window must be refused. One test does exactly this. |
| C6 | **A stop is not the only exit that must not re-fire.** The cooldown arms on `STOP` only; a take-profit is free to re-enter immediately, which is intended — but an aborted/killed order that closes with an unrelated reason is also free. | LATENT | Assert every `close_reason` is in the set the cooldown logic recognises. A new reason string silently opts out of the guard. |

## D. Execution path

| # | Failure | Status | Cheapest check |
|---|---|---|---|
| D1 | **The latency that matters is never measured.** `decision_to_ack_ms`, `decision_to_fill_ms`, `decision_to_tick_ms` all have n=0 in `data/execution/demo_latency.jsonl` (230 rows). Only submit_roundtrip and pretrade_guards are recorded. | MEASURED | Assert n > 0 for `decision_to_ack_ms` before trusting any latency claim. |
| D2 | **A 10-second stall inside pretrade guards** (max 10068ms against a 250ms budget). One tick in ~230 blocked for ten seconds. | MEASURED | p99 of `pretrade_guards_ms`; alert above `OK_MS`. The outlier is invisible at the median (0.12ms). |
| D3 | **The venue rejects the key and the app looks healthy.** Observed live: `HTTP 401 ip_not_whitelisted_for_api_key`, retried 4x, then reported as an unresolved reconcile. Orders would fail while the UI shows a fresh heartbeat. | MEASURED | Assert the newest RECONCILE row is younger than 2x its interval AND carries a readable `venue_open_count`. A null count is a failure wearing a success's clothes. |
| D4 | **Reconcile is report-only** — it surfaces an orphan rest but never cancels or adopts it. An orphan can sit open indefinitely. | MEASURED (order 2174454830 sat for days) | `venue_open_count` must be 0 whenever the journal replays no rests. |
| D5 | **Live maker entry is OFF while the backtest prices maker fills.** `AEGIS_MAKER_ENTRY` is unset, but `run_xrp_backtest.py` models every entry as a maker fill at p=1.0 — so the backtest's cheaper entry leg does not exist live. | MEASURED | Assert the live entry mode matches the backtest's assumed leg before quoting a backtest PnL. |
| D6 | **Slippage is assumed, not measured.** `intended_entry`/`entry_fill_price` columns exist but were null on the sampled rows. | LATENT | Assert a non-null `entry_slippage_bps` on closed fills. |

## E. State and data integrity

| # | Failure | Status | Cheapest check |
|---|---|---|---|
| E1 | **Tests write to the production ledger.** A test run corrupted `data/paper_trading/rotation_log.jsonl`; three scanner tests then failed on the damaged line. | MEASURED | Hash the production ledgers before and after `pytest`; assert unchanged. |
| E2 | **The trade store quarantines records it cannot load**, so a schema drift silently deletes positions on restart. | MEASURED (C3 was one instance) | Count quarantine entries at boot; assert 0. A non-zero count is lost money, not a warning. |
| E3 | **`.env` is git-tracked and contains live and testnet Delta API keys.** | MEASURED | `git ls-files .env` must be empty. Then rotate the keys, because history keeps them. |
| E4 | **A stale OPEN row outlives its position.** The quarantined SOLUSD row still reads OPEN, so any report that counts open rows overcounts exposure. | MEASURED | Assert every OPEN row corresponds to a live position at boot. |

## F. Edge and sample

| # | Failure | Status | Cheapest check |
|---|---|---|---|
| F1 | **The `valid` flag starves the system.** It is False on ~99.8% of ticks (1071/1073 measured). BTC SCALP produced **1 trade over the entire archive**; ETH produced 4 in 110k candles. Nothing to compound. | MEASURED | Trades per symbol per 24h; alert on zero candidates. This is the binding constraint on the whole plan. |
| F2 | **A tiny sample read as an edge.** 11 closed paper trades, and the headline +$3,279 was ONE 1.6M-DOGE short. Strip it and the remainder is net negative. | MEASURED | Never quote a win rate below N=30, and always print the largest single trade's share of total PnL. |
| F3 | **One window mistaken for a regime.** XRP evidence is Sep 4–Oct 7 only, two strategies, both long-only in the code paths sampled. | MEASURED | At least 3 disjoint windows with the same sign of expectancy before believing a number. |
| F4 | **Long-only bias.** XRP Momentum hard-rejects SELL; XRP Order Block passes shorts through to the parent's regime gate. A falling market produces either nothing or unhedged longs. | MEASURED | Report long vs short trade counts and PnL separately every run — the runner already does. |
| F5 | **$1 -> $4 is not reachable from the measured edge.** Conservative both-mode XRP total +$0.59 on $1; +$2.25 with the promo. | MEASURED | Compare `ending_balance` against the goal directly; the runner prints PASS/FAIL. |

---

## The five checks worth wiring first

If only five get built, these catch the most money for the least work:

1. **Per-trade margin cap (A1).** The largest measured exposure risk, and a
   single assertion over the trade store.
2. **Boot-time quarantine count (E2/C3).** Any non-zero number is a position
   that no longer exists. It must fail the boot, not print.
3. **Trades-per-symbol-per-day (F1).** Zero candidates for a day is the
   difference between "no edge" and "no trades", and right now they look
   identical from the outside.
4. **`decision_to_ack_ms` present (D1).** Until it exists, every latency claim
   about real fills is unfounded — including all of mine.
5. **Ledger hash unchanged across pytest (E1).** The cheapest possible guard
   against a test run corrupting live state.

## Design answers carried forward (not implemented)

- **Expiry.** Recommend the amount does **not** expire on a timer. An
  unattended autopilot that stops trading because a clock passed is a silent
  failure, and the operator cannot tell it from a broken engine. Expire on
  **events** instead: a balance change (deposit/withdrawal), a mode change, or
  a realised loss beyond a threshold. Those are exactly the moments the old
  approval is stale, and they are visible in state the app already holds.
- **Profit accrual.** Recommend profit is **not** auto-added to the approved
  amount. Adding it converts a cap into a compounding ratchet: after a good
  week the autopilot is risking money the operator never approved, which is
  the precise failure the rail exists to prevent. Surface the profit and let
  the operator raise the amount deliberately — that is one click, and it keeps
  a human in the loop for the only decision that compounds.
- **How much to approve.** Size the approval from the **tick, not the
  balance**: one lot's notional at current price plus margin headroom, so the
  engine can always open exactly one position. For XRPUSD one lot is ~$1.42
  notional (100x => ~$0.014 margin), so at a $1 balance an approval of $0.60
  funds many lots and is capped by balance anyway. The constraint that bites
  is not the approval but `minimum_lots` and the venue's minimum notional —
  check those before choosing a number, because an approval below one lot's
  margin produces zero trades and looks identical to a dead engine.
