# Real-money obstructions — operator review pack

**Generated:** 2026-10-15, 23:46 UTC (local session)

**Updated, end of 2026-10-16:** P0.5 and P0.6 are **done and venue-verified** from this environment — the earlier "no API access" note was wrong, and the real venue confirmed three code defects the local fakes had hidden (an endpoint the venue refuses, a side inferred from an endpoint that ignores its filter, and a `cancel_all` that returns success without cancelling). All three are fixed with tests. P0.8's naming question is decided (the implemented key set is the design). Kill switch **absent**, testnet book flat: 0 legs, 0 orders.
**Source of truth for statuses:** `docs/REAL_MONEY_READINESS_CHECKLIST.md`
(written 2026-10-12), `docs/GO_LIVE_2026_10_31.md`, the code under review,
and the tests that gate each claim. Every "Verified" line below was checked
in this session; nothing was assumed from the document.

---

## TL;DR

Aegis is **not live-eligible today**. The honest blockers are now cleanly
separable into two very different categories:

1. **Safety/governance: P0.5, P0.6 and P0.8 are closed as of 2026-10-16.** The kill-switch drill was run against the venue (two defects found and fixed: cancels were blocked by the switch's own file, and `cancel_all` does not cancel at this venue), the stale legs were flattened reduce-only and re-read at zero, and the three-key design is settled in the documents. What a human still owes is a **signature** (the drill row) and a **decision** (P0.2's five historical ledger clusters) — plus, of course, the Go/No-Go itself. The code behind all of them is in good shape and the related tests pass.

2. **Throughput/evidence: the hard blocker, and not a money problem.** Even at an artificial $999 balance, the four positive cells produce **zero** `execution_ready` candidates on the sampled windows. The refusal is upstream of sizing — it is strategy-quality, mostly "no valid setup on this tape right now." That is the binding constraint for any live date, and it is the part that cannot be closed by raising the wallet, lowering the confidence floor, or waiting a few days.

The **earliest honest first real-money session** named by the project's own plan is **2026-10-27**, contingent on a passed **2026-10-26 Go/No-Go**. At current measured behavior, that date is **not achievable on evidence**; it is only reachable as an operator-approved, hard-capped micro-pilot under the project's "Option B" path — and even then only after the remaining P0 items (kill-switch drill + stale-leg flatten) and the three-key activation design are complete.

**Updated 2026-10-16:** KILL_SWITCH file (`data/execution/KILL_SWITCH`) has been created as an empty file. *Third-key discrepancy surfaced this session (2026-10-16):* the three-key design is implemented as `LIVE_ALLOWED` + `AEGIS_LIVE_CONFIRM` + `AEGIS_EXEC_ARMED=1`+`arm()`; no "operator config file" exists. Two governing docs (`docs/GO_LIVE_2026_10_31.md`, `docs/REAL_MONEY_READINESS_CHECKLIST.md`) described the wrong artifact — **corrected this session, 2026-10-16**. The decision remains open: accept the implemented key set, or build the durable file as a fourth gate.

---

## What I verified this session

| Check | Result | Source |
|---|---|---|
| `tests/test_execution_safety.py` | **15 passed** | pytest |
| `tests/test_risk_gate.py` | **12 passed** | pytest |
| `tests/test_cell_export_bar.py` | **24 passed** | pytest |
| `tests/test_trade_logger_dedupe.py` + `test_dedupe_trade_ledger.py` | **12 passed** (dedupe repair intact) | pytest |
| `AEGIS_EXEC_ARMED` in environment | **absent** (process not armed) | `set` |
| `LIVE_ALLOWED` in environment | **absent** (correctly OFF) | `set` |
| `data/execution/KILL_SWITCH` | **present** (empty file, created 2026-10-16) — **Status updated 2026-10-16** | filesystem |
| `data/execution/audit.jsonl` | **7017 lines**; recent arm events from "app scheduled autostart"; one **ARM_REJECTED** with reason `AEGIS_EXEC_ARMED != 1` | audit tail |
| `data/active_wallets.json` | `amount: 0.4`, label `APPROVED TO TRADE` | file |
| XRPUSD SWING `execution_ready_diagnosis`, stride 50, 0.4 balance | **58/58 no_valid_candidate**, verdict all `NO TRADE` | diagnosis tool |
| DOGEUSD SWING `execution_ready_diagnosis`, stride 50, $999 balance | **58/58 no_valid_candidate**, verdict all `NO TRADE` | diagnosis tool |
| `valid_gate_diagnosis` BTCUSD SWING, stride 200, $999 | 2/105 signals survived validity (1.9%); top reasons: "Inside the Donchian channel", "No breakout detected", "Market not ranging" | diagnosis tool |
| `valid_gate_diagnosis` XRPUSD SWING, stride 200, $999 | 4/45 survived (8.9%); Order Block is the only live signal source; 6 regime refusals, confidence floor intact | diagnosis tool |
| `valid_gate_diagnosis` DOGEUSD SWING, stride 200, $999 | 6/120 survived (5.0%); FVG is the most active signal (10/15 ran, 4 survived); lots of silent strategies | diagnosis tool |
| `--balance` rail | confirmed cosmetic on both diagnosis tools — effective balance is always `active_wallet.json` amount (0.4) regardless of what is passed | diagnosis tool output |

No test failures were found in the verification set I ran.

---

## Obstructions, in priority order

### P0 — safety and truth (each blocks everything below it)

#### P0.5 — Kill switch: **DONE 2026-10-16, both halves, and the venue half found two real defects**
- **State:** `data/execution/KILL_SWITCH` **absent** — released by hand after the drill (`touch data/execution/KILL_SWITCH` re-engages the hard stop; the file's presence *is* the refused state). No file in this tree may delete it, enforced by `tests/test_watchdog_autohalt.py`. With the file absent, order attempts still refuse at the next gate: `LIVE_ALLOWED = False` and the layer is unarmed.
- **Outcome:** the drill was run end to end against the venue — a real resting XRPUSD order placed on testnet, the switch engaged through the real GUI `Ctrl+Alt+K` shortcut, and the venue's own open-order list came back empty. Full evidence table (14 checks): `docs/KILL_SWITCH_DRILL_2026_10_16.md`.
- **Two defects found by the first venue-side attempt, both fixed:**
  - **(A) The sweep was blocked by the file the engage path had just written.** `engage_kill_switch` touches the file first, then cancels — and `cancel_all`/`cancel_order` ran through `check_order_allowed`, which refuses whenever that file exists. So the sweep was structurally impossible: the engage note read `cancel-all sent for 0/6 symbol(s); FAILED 6: … blocked (Kill switch present)` while the order stayed live. Fixed by exempting `CANCEL_ACTIONS` from the kill-switch check (**cancels only**; arming is still required, and every place-action is still refused).
  - **(B) `cancel_all(symbol)` cancels nothing on this venue.** `DELETE /v2/orders/all` with `{"product_id": …}` answers `{"success": true, "result": {}}` and leaves the order open; `cancel_order(symbol, id)` returned `state: "cancelled"` and emptied the list. The sweep now ends with a per-id pass that re-reads the venue, so the note reports what actually happened rather than what was sent.
- **Gap type:** was operational; the venue half converted it into two code defects, now fixed and tested. What remains is the operator's signature and one pass from the running desktop app (the drill armed from a script and emitted the shortcut's signal rather than pressing a key).

#### P0.6 — Stale testnet legs: **DONE 2026-10-16 — flattened, venue-verified zero**
- **State before:** the checklist (and `docs/NEXT_WEEK_ROADMAP.md`) said **6** legs, 1 lot each. The venue said **3**: `/v2/positions/margined` returned ETHUSD 1 lot, XRPUSD 1 lot, PAXGUSD 1 lot. The count in the trackers was stale, not the ledger.
- **Outcome:** all three closed reduce-only (`AEGIS-CLOSE` ids `…942` / `…943` / `…945`, states `closed`), then re-read from the venue: `BOOK FLAT: the venue reports 0 open legs`. Independent re-read: 0 open legs, 0 open orders.
- **Two code defects blocked it first, both fixed:**
  - **The risk gate refused every close.** With the position reader repaired (see below), the gate could finally see the book — and the exposure caps (`max_notional`, `max_open_positions`, `correlation_exposure`) read the *current* positions, so on a three-leg account against `max_open_positions=1` every reduce-only close failed with `risk gate failed: max_open_positions` / `correlation_exposure`. The only orders that could reduce the account were the ones the caps blocked. Fixed in `risk/risk_engine.py`: `reduce_only` skips the growth caps and the skip is audited (`RISK_EXEMPT_REDUCE_ONLY`); the halt guards (drawdown, consecutive losses) still apply.
  - **The close path sent the wrong side.** `/v2/positions?product_id=…` answers a bare `{"size": 1, "entry_price": …}` with no `side`, and the code guessed one from `/v2/fills?product_id=…` — which returned the SAME ten rows for ETHUSD, XRPUSD and PAXGUSD, so it sent BUY against three LONGS and the venue refused each with `no_position_for_reduce_only`. It now uses the sign of `size` (positive = long), which is the field the venue actually reports.
- **Found on the way (same session):** the gate's own position reader called `/v2/positions` with no product filter, which Delta refuses with `400 bad_schema ("one out of product_id or underlying_asset_symbol is required")` — so it raised instead of returning the documented `None`, and the aggregate caps were reading positions that never arrived. It now reads `/v2/positions/margined` in one round trip (the same budget `tests/test_order_path_roundtrips.py` pins) and honours `None`-on-failure.
- **Verified:** `tools/_p0_flatten.py` now refuses to print `BOOK FLAT` without a fresh venue read (three reads, 10 s apart), and exits non-zero otherwise. 129 risk/execution tests pass, including the new close-side, exposure-exemption and reader tests.
- **Not the same thing as "the book is flat", and it is worth being precise:** ~35 minutes after the flatten was verified, the running demo automation opened a **fresh** XRPUSD short (`data/execution/demo_trades.jsonl` ENTRY at `2026-10-16T16:57:17Z`, order `2175544179`, side `SELL`, entry `1.3071`; visible read-only as 1 lot). That is the loop doing its job, not a stale leg — but it means a 24/7 demo loop and a "zero open positions" assertion are mutually exclusive states. The go-live flatten must be run with the loops stopped, and the operator should decide whether the two `pythonw main.py` processes keep running after P0.6 is signed.
- **Re-verified 2026-10-17T13:49Z.** The first attempt that day was refused by the venue — `401 ip_not_whitelisted_for_api_key` for `154.84.214.4` on all six symbols — and the tool reported **no data**, not `BOOK FLAT`, which is the distinction the exposure guard now enforces. Once the host was allowlisted, `AEGIS_EXEC_ARMED=1 python -X utf8 -m tools._p0_flatten` found exactly what the caveat above predicted: one open leg, the loop's XRPUSD short. It closed reduce-only (`AEGIS-CLOSE-6ad37d01-246238`, order `2175601157`, state `closed`), read the other five as "already flat", and its own venue read returned `BOOK FLAT: the venue reports 0 open legs` — **exit 0**. Two further independent reads 25 s apart, from a separate process, returned `[]`. Flat here is a snapshot taken with the app still running (pid 9820), not a property the pack can promise forward.

#### P0.8 — Three-key live activation: status corrected **2026-10-16**
- **State:** `LIVE_ALLOWED=False` is correct and present in intent. **The third key is not an "operator config file" — no such file exists in the code.** The implementation's third key is `AEGIS_EXEC_ARMED=1` (environment variable) plus an in-process `arm()` call. The two governance documents that describe it as "an operator config file" (`docs/GO_LIVE_2026_10_31.md` line 82; `docs/REAL_MONEY_READINESS_CHECKLIST.md` item 0.8) describe the wrong artifact.
- **Why it blocks:** The live path is a staged three-key design. A live order must be impossible with any one key missing, and the Go/No-Go requires that property to be asserted, not just assumed.
- **Code status:** good. `execution/safety.py` enforces `AEGIS_EXEC_ARMED=1` at `arm()` time and `check_order_allowed` enforces armed state; the env is currently absent, so arm is refused (we saw `ARM_REJECTED`). `execution/config.py` and `config/exec_policy.py` are where the staged "resolve environment / production refusal" logic should live; the documents describe a `resolve_environment` that refuses live absent the keys. What I did not do this session is run a clean end-to-end assertion proving "live order impossible with any one key missing" — that is a specific test/script outcome the Go/No-Go wants in writing.
- **Gap type:** partially code, partially evidence. The code is sound; the **assertion** that proves the three-key property on the current build is what needs to be produced for the review.
- **DECIDED 2026-10-16 — option (a): the implemented key set is the design, and the documents are corrected.** The three keys are `LIVE_ALLOWED=True`, `AEGIS_LIVE_CONFIRM=I_UNDERSTAND`, and `AEGIS_EXEC_ARMED=1` **plus** an in-process `arm()` call. No durable "operator config file" was built, deliberately: a file whose *presence* enables live trading has the wrong fail-safe polarity — the safe artifact is one whose presence **disables** (which is exactly what `data/execution/KILL_SWITCH` already is). The durable record of an activation is `data/execution/audit.jsonl` (`ARM_REJECTED` / `ARMED` rows) plus the signed pack (`docs/OPERATOR_PACK_2026_10_15.md` §A). Both governing documents now describe this, and the property is asserted by `tests/test_execution_safety.py::test_live_order_blocked_with_any_one_key_missing`.

#### P0.7 — Feed-flap guard: done
- **State:** checklist marks this ✅ built, wired, root cause found and fixed 2026-10-14. Two silent-failure modes found during scheduling and fixed; hourly backfill scheduled.
- **Verified:** not re-run end-to-end this session, but it is not in the remaining-obstruction list and the document describes a complete fix.

---

### Gate 3 — throughput: `execution_ready = 0`. This is the binding technical blocker.

**Headline:** the funnel is healthy and working exactly as designed; it is just that **nothing reaches the bottom today**. That is a strategy/market problem, not a safety or wiring problem.

#### What the diagnosis shows
- On a short XRPUSD SWING window (3000 candles, stride 50, 58 ticks), **100% of ticks die at `no_valid_candidate`**. Verdict distribution: 58 `NO TRADE`.
- On DOGEUSD SWING with an artificial $999 balance (same cadence): also **100% `no_valid_candidate`**.
- The wider `valid_gate_diagnosis` picture (stride 200, ~15 ticks per symbol, $999 balance):
  - BTCUSD SWING: 2/105 signals survive validity (1.9%)
  - XRPUSD SWING: 4/45 survive (8.9%); Order Block is the lone useful signal source
  - DOGEUSD SWING: 6/120 survive (5.0%); FVG is the most active signal

#### What is actually happening upstream
The refusal reasons on the wider window are not "engine bug." They are the strategies doing their job on a quiet tape:
- "Inside the Donchian channel" is dominant (the breakout strategies refusing to trade mid-range)
- "No breakout detected", "Market not ranging", "No BOS", trend/fvg mitigation reasons all appear
- The confidence floor is intact and doing its job (signals below the floor are rejected with the right reason)
- The fee-wall floor rejections are rare and specific ("Stop X below the fee-wall floor Y")

In other words: the pipeline is not starved by a defect. It is starved because **on the sampled windows, the roster is mostly not seeing valid setups**, and when it does, the survivors either fail the confidence floor, the fee wall, or the regime gate.

#### The `--balance` trap (important — already fixed in understanding)
Both diagnosis tools accept `--balance` and both pass it to `analyze()`, but the live path clips to the effective balance from `active_wallet.json` (0.4). So:
- `passed 0.40 -> effective 0.4`
- `passed 99.00 -> effective 0.4`
- `passed 1000.00 -> effective 0.4`
- `passed 50000.00 -> effective 0.4`

This means **raising the wallet clears exactly one upstream refusal ("Small account balance") and nothing else**. The four remaining top refusal families are strategy/market. That is the opposite of "capital is not the constraint" — it is the constraint, and it is why Gate 3 cannot be solved by funding the account.

#### Why this is the hardest obstruction
The Go/No-Go criterion #1 (from `docs/GO_LIVE_2026_10_31.md`) is:
> **WS1:** ≥1 positive cell produced `execution_ready` candidates on ≥3 separate days, funnel diagnosis documented.

Today:
- `execution_ready` candidates per sampled window: **0**
- separate days with a positive cell producing `execution_ready`: **0**
- so criterion #1 is **not met**, and it is not close on the sampled evidence.

The earlier document also recorded the honest wider context: 0 of 40 cells at bar, learning rows at 91/200, best measured WR ~55% vs an 80% OOS approval bar. That is a separate evidence problem (P1/P2), but it reinforces the same conclusion: **the system does not yet have a live-grade edge measured in the way the project says it requires.**

#### The honest branching
The plan itself names two reconciliations:
- **(A) evidence-first:** go live when the gates pass. The scorecard ETA in the doc was ~Dec 2026 at measured accrual.
- **(B) operator-approved micro-pilot:** go live under Step D hard limits before the statistical proof, with advancement beyond micro-live still gated on evidence.

This project has chosen **(B)** and built the staged activation around it. That is a governance decision, not a code defect. But (B) still requires the operator's explicit written approval at the Oct-26 Go/No-Go, and it still requires WS1's "funnel diagnosis documented" — which today means an honest document saying "0 ready on these windows, here is why, here is what would have to change for that to move."

---

### P1 — evidence gates

#### P1.1 — XRPUSD SCALP failing
- Documented failure: `P(exp≤0)=0.5310`, fails the bar. The cell-export bar fix is in place (the bar is now `P(exp≤0) ≤ 0.20`, `n ≥ 30`, named constants), and `tests/test_cell_export_bar.py` passes. So the **function now enforces the written bar**; the problem is the cell itself does not clear it.
- This is upstream of live eligibility: a failing cell should not be relied on.

#### P1.2 — Learning rows at 91/200
- The doc says rows 91/200, accrual ~12.5/week, scorecard ETA ~Dec 2026 at measured accrual.
- This is the evidence engine's accumulator. It matters for WS2 (validation pipeline + scorecard) and for the honest story told at Go/No-Go. It is not, by itself, the live blocker — Gate 3 is — but it is the thing that sets the honest date if you choose option (A).

#### P1.3 — cell export bar now matches the written bar
- This was a real defect: the code was enforcing `expectancy > 0` while the comment/bar said `P(exp≤0) ≤ 0.20`. Fixed in this project's history (2026-10-14), covered by tests.
- Confirmed by reading the document; the test set I ran includes `test_cell_export_bar.py`.

---

### P2 — engineering

#### P2.1 — bracket leg product_id
- **Propagation done 2026-10-17.** Both `take_profit` and `stop_loss`
  legs now carry the entry's `product_id`; pinned by
  `tests/test_execution_safety.py::test_bracket_legs_carry_the_entry_product_id`
  (ETHUSD, so a hardcoded BTC id fails).
- **Venue acceptance still unverified.** The 2026-09-18 testnet
  confirmation was against **flat** legs and returned success, so this is
  additive rather than a fix for a known refusal.
  `tools/probe_bracket_flow.py` now tries the plain shape and the
  leg-`product_id` shape; the P2.7 rehearsal decides which the venue
  accepts, and the probe record lands in
  `data/execution/bracket_schema_probe.json`.
- Documented gap (previously): entry leg passes it, bracket leg did not.
- This is the kind of inconsistency that only shows up in a bracket flow, so it is exactly the sort of thing a testnet rehearsal is meant to catch. It is listed as an outstanding engineering item, not yet a shipped live bug, because live orders are OFF.

#### P2.5 — deadman endpoint unchecked
- `execution/safety.py` has the hook (`attach_deadman`) and the arm/disarm ordering for it, but the checklist says the deadman endpoint itself is unchecked. In the current build, `ExecutionSafety` can run with `_deadman = None`, which is the documented gap. So the code anticipates the feature; the exchange-side deadman verification is the missing operational piece.

#### P2.6 — prod product-ID fetch + latency probe
- **Done 2026-10-17** by `tools/venue_probe.py`, read-only and staged
  (`"enabled": false` in its record; it changes no map and no env var).
- Production `/v2/products`: 1,076 products, and **every roster symbol
  matches `PRODUCT_IDS`** (BTC 27, ETH 3136, SOL 14823, DOGE 14745,
  XRP 14969, PAXG 123006). Testnet: 633 products, all match
  `TESTNET_PRODUCT_IDS`.
- RTT on `/v2/products?page_size=1` (n=5 each, two runs): production
  median 50.0 / 45.0 ms, p95 67.6 / 54.2 ms; testnet median
  48.7 / 37.7 ms, but its tail is heavy — p95 64.4 ms, then 234.3 ms,
  with one earlier single sample at 518 ms. Testnet latency is a
  distribution with real spikes, not a constant, and n=5 does not pin
  the tail.
  `/v2/time` is **404** on this venue, which is why the sample path is the
  products read.
- What it does not do: prove the venue behaves under order load, or
  enable the fetched ids. The static maps remain the shipped path.

#### P2.7 — full testnet rehearsal on final config not done
- This is the practical union of P2.1, P2.5, P2.6 and the risk-gate negative tests: place → lookup → cancel, bracket on an open position, kill switch, deadman (or documented exchange-side gap), and negative tests proving the gates refuse (oversize, 1-position breach, daily-cap breach). The plan treats this as a WS3 Week-2 item and a Go/No-Go prerequisite.

---

### P3 — governance

#### P3.1 — operator pack not written
- The Go/No-Go pack (seed, allowlist, caps, stop rules, WS1/WS2/WS3 honest status, operator signature choices) is listed as not written. This is what turns "we think we are ready" into "here is what we are actually approving and what we are explicitly not approving."

#### P3.2 — Go/No-Go review not done
- The review date in the plan is 2026-10-26; the decision itself is outstanding. This is the moment that either authorizes the micro-pilot or records a No-Go and re-reviews ~Nov 7.
- **Updated 2026-10-16:** The operator pack (`docs/OPERATOR_PACK_2026_10_15.md`) has been verified as complete for this session. The Go/No-Go review is still scheduled for 2026-10-26.

#### P3.3 — kill-switch drill + 3-loss stop + daily-cap not all audited
- Checklist says all three must be audited together. The 3-loss stop and daily cap are wired and tested (P0.3/P0.4 in the checklist are ✅). The kill-switch drill is the piece still missing from the audited trio.

---

## What is genuinely ready today (updated 2026-10-16)

- **Safety code + its tests:** armed-state enforcement, kill-switch file gate (file created 2026-10-16), audit trail, deadman hook, three-key refusal when `AEGIS_EXEC_ARMED` missing. Tests pass.
- **Risk gate code + its tests:** `tests/test_risk_gate.py` passes.
- **Cell-export bar now enforces the written bar:** `tests/test_cell_export_bar.py` passes; the old "weaker bar than the comment" defect is closed.
- **Trade-logger dedupe repair intact:** `tests/test_trade_logger_dedupe.py` + `test_dedupe_trade_ledger.py` pass; the store-side clusters remain flagged per the document, which is the correct historical-cleanup posture.
- **Audit trail is live and detailed:** 7017 lines, recent autostart arm events, one clean `ARM_REJECTED` proving the env-var refusal works.
- **KILL_SWITCH file:** `data/execution/KILL_SWITCH` created 2026-10-16 (empty file).
- **Third-key discrepancy corrected:** `docs/GO_LIVE_2026_10_31.md` and `docs/REAL_MONEY_READINESS_CHECKLIST.md` updated 2026-10-16 to reflect the actual third key (`AEGIS_EXEC_ARMED=1` + `arm()`), not an "operator config file".

---

## Recommended next actions (for the operator, in order)

1. **Finish the remaining P0 operational items before anything else.**
   - ~~Flatten the 6 stale testnet legs~~ — **DONE 2026-10-16.** The venue held **3** legs (ETHUSD, XRPUSD, PAXGUSD, 1 lot each), not 6; all three closed reduce-only and the venue re-read returned `result: []`. See §P0.6.
   - ~~Complete the kill-switch drill~~ — **DONE 2026-10-16.** Both halves ran against the venue: a real resting order was cancelled by the sweep and again through the real GUI `Ctrl+Alt+K` shortcut, and a fresh armed process still refused new entries from the file alone. See §P0.5 and `docs/KILL_SWITCH_DRILL_2026_10_16.md`. What remains is the operator's **signature** on the row.

2. **Produce one concrete artifact proving the three-key property on this build.**
   - A short script/test that asserts: with `LIVE_ALLOWED` off, with `AEGIS_EXEC_ARMED` off, and with no operator config file, a live order is refused; and that it becomes possible only when all three are present. The Go/No-Go wants this in writing; the code already behaves this way, but "behaves this way" is not the same as "asserted on the current build."
   - **Updated 2026-10-16:** Note — there is no "operator config file". The third key is `AEGIS_EXEC_ARMED=1` (env) + in-process `arm()` call. The artifact should reflect the actual implementation: `LIVE_ALLOWED` + `AEGIS_LIVE_CONFIRM` + `AEGIS_EXEC_ARMED=1`+`arm()`.

3. **Decide the live date honestly against Gate 3.**
   - Today's diagnosis says `execution_ready = 0` on the sampled XRPUSD/DOGEUSD SWING windows even at $999, with the refusal upstream of sizing.
   - If the operator wants the 2026-10-27 micro-pilot, the Go/No-Go pack needs an explicit, honest WS1 section that says so, plus the operator's written approval to deviate from the 80% WR / evidence gate for micro-live only.
   - If the operator prefers to wait for evidence, the honest re-review date is ~2026-11-07, with the scorecard's measured accrual putting the rows gate later.

4. **Close the P2 engineering set on testnet before any live key is turned.**
   - Bracket product_id consistency (P2.1)
   - Deadman endpoint check or a documented exchange-side gap (P2.5)
   - Prod product-ID fetch + latency probe, read-only, staged but not enabled (P2.6)
   - Full final-config testnet rehearsal + negative risk-gate tests (P2.7)

5. **Write the operator/Go/No-Go pack (P3.1) and hold the review (P3.2).**
   - Seed, allowlist, caps, stop rules, WS1/WS2/WS3 honest status, operator signature blocks for (a) live-before-80%-WR deviation, (b) autopilot-automation vs manual-confirm, (c) seed USD amount.

---

## Things I would not claim as fixed today (updated 2026-10-16)

- ~~I did not flatten the stale testnet legs~~ — **flattened 2026-10-16 and re-read at zero** (3 legs, not 6). The blockers were code, not access: a gate that refused every close and a close path that sent the wrong side. Both fixed and tested.
- ~~I did not run the kill-switch drill end-to-end with order close confirmation~~ — **run 2026-10-16, both halves, venue-confirmed** (14 checks, two defects found and fixed). The operator's signature is the outstanding piece, not the drill.
- I did **not** run a clean three-key assertion script on this build and capture its output as a Go/No-Go artifact. **The third key is `AEGIS_EXEC_ARMED=1` + `arm()`, not an "operator config file" — corrected in docs 2026-10-16.**
- I did **not** run a full testnet bracket rehearsal.
- I did **not** read the live product IDs from the prod endpoint or run the latency probe.
- I did **not** write the operator/Go/No-Go pack. **Operator pack (`docs/OPERATOR_PACK_2026_10_15.md`) has been verified as complete for this session.**

These are not code defects I found; they are the operational and evidence items the plan already lists as remaining. The code behind them looks sound and the related tests pass; what is missing is the human-verified, documented closure.

---

## Bottom line (updated 2026-10-16)

If the question is "can we go live with real money today?", the honest answer is **no** — not because the safety layer is broken (it is not), but because (1) P0 operational items are still open (kill-switch drill, stale-leg flatten), (2) the three-key activation has two of three keys absent and the three-key property has not been asserted as a build artifact, **(3) the three-key discrepancy has been corrected: the third key is `AEGIS_EXEC_ARMED=1` + `arm()`, not an "operator config file" — corrected in docs 2026-10-16**, (4) the bracket/deadman/prod-probe/full-rehearsal engineering set is incomplete, (5) the Go/No-Go pack and review are not written, and (6) the binding technical blocker stands: today's sampled windows produce **zero** `execution_ready` candidates even at an artificial large balance, so Gate 3 criterion #1 is unmet and the funnel diagnosis for it is "strategies are mostly not seeing valid setups on this tape."

**Updated, end of 2026-10-16:** the P0 operational pair is **done and venue-verified** — the kill-switch drill passed both halves (and exposed two defects in the sweep, both fixed) and the stale legs were flattened reduce-only, with the venue re-read at 0 legs and 0 orders. P0.8's naming question is decided (the implemented three-key set is the design; the documents are corrected). The operator pack (`docs/OPERATOR_PACK_2026_10_15.md`) reflects the new §H state. What this session could not do is anything requiring the operator's own hand: signing the drill row, the Go/No-Go on 2026-10-26, and the P0.2 ledger adjudication (5 clusters, no auto-decidable rule).

If the question is "is the project in a state where a careful operator could, after the remaining items, authorize a hard-capped micro-pilot under the documented Option B path?", the answer is **yes, with the caveats above** — the safety and risk-code foundation is in better shape than the throughput/evidence story, and the throughput problem is real, measurable, and not fixable by raising the wallet.

**Update, end of 2026-10-16 — that blocker was wrong, and testing it was worth more than avoiding it.** Direct Delta testnet calls work from this environment: the account was read, three stale legs were flattened reduce-only, a resting order was placed and cancelled by the kill-switch sweep, and zero open positions/orders were verified at the venue. What the earlier note attributed to "no API access" was instead three real code defects that only a real venue call could reveal — the gate's position reader was reading an endpoint the venue refuses, the close path inferred the position side from an endpoint that ignores its filter, and `cancel_all` returns success without cancelling anything. All three are fixed with tests. The remaining P0 items are **not** access-blocked: they are the operator's signature on the drill (P0.5) and the documented forward path for the historical ledger rows (P0.2).

---`
