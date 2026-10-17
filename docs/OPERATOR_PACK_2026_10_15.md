# Operator pack — Go/No-Go input, 2026-10-15

**What this document is.** The written pack the Go/No-Go review reads
(`docs/GO_LIVE_2026_10_31.md` criteria; `docs/REAL_MONEY_READINESS_CHECKLIST.md`
P3.1; `docs/PRE_LIVE_REQUIREMENTS_2026_10_13.md` Gate 5). It states the values
that a live order would run under, marks which of them are **code facts** and
which are **operator decisions still open**, and records the evidence honestly.

**What this document is NOT.** It is not authorisation. `LIVE_ALLOWED` is
`False` and stays `False` until the operator signs §J. Nothing here places,
prepares or permits an order.

Status of every number below: **[CODE]** read from the tree this session;
**[OPERATOR]** a decision only the operator can make — shown as an open
choice, not a default; **[MEASURED]** produced by a command run this session.

---

## Verdict — measured 2026-10-17

**NO-GO for live real-money orders.** Not because the safety layer is weak
-- it is stronger than on 2026-10-15, and three defects on the position
path were found and fixed since -- but because there is no measured edge
to deploy: `execution_ready` is **0 on every sampled window**, and the
cause sits upstream of sizing.

### Approved — and what carries it

| # | Approved for | Evidence |
|---|---|---|
| 1 | **Demo/testnet order path** (armed, demo keys, human gate) | 108 tests, exit 0 (2026-10-17) across the risk gate, order path, demo service and execution safety — `tests/test_risk_gate.py`, `test_risk_gate_aggregate.py`, `test_close_side_from_venue_sign.py`, `test_order_path_roundtrips.py`, `test_live_state.py`, `test_fee_attribution.py`, `test_demo_trading_service.py`, `test_execution_safety.py`, `test_execution_safety_service.py`; `ca852fc`, `b402f16` |
| 2 | **Kill switch, both halves** | 14-check drill `docs/KILL_SWITCH_DRILL_2026_10_16.md`, venue-proven; cancels exempt from the file (`CANCEL_ACTIONS`); sweep ends with a per-id pass that re-reads the venue; `a67f8e5` |
| 3 | **Three-key activation** | `test_live_order_blocked_with_any_one_key_missing` passes: remove any one of `LIVE_ALLOWED` / `AEGIS_LIVE_CONFIRM` / `AEGIS_EXEC_ARMED`+`arm()` and the order is blocked at that layer, with a positive control |
| 4 | **Position and exposure truth** | margined reader (`/v2/positions/margined`), sign-based close direction, fills filtered by their own `product_id`, and a gate that refuses opening orders when the venue cannot be read (`verify_exposure`); `ca852fc`, `b402f16` |
| 5 | **Fee attribution per product** | `execution.realised_fees.fills_for_product`; `tests/test_fee_attribution.py` drives a client that answers the same rows for any `product_id`, the way the venue does |
| 6 | **Feed budget and archive truth** | one source (`execution.feed_health.DEFAULT_MAX_STALE_SECONDS`), a tree-wide check that nothing restates it, and `archived` per resolution so a fetch that never landed is not reported as `fetched`; `ef402a8` |
| 7 | **Production product-ID verification** | `tools/venue_probe.py`: 1,076 products on production, all six roster ids match `PRODUCT_IDS`; CI job `venue-drift` fails on drift and warns (not fails) when the venue is unreachable |
| 8 | **Bracket leg `product_id` — staged** | both TP/SL legs carry the entry id; `test_bracket_legs_carry_the_entry_product_id` (ETHUSD). The probe offers the flat-leg and leg-id shapes for the venue to decide |
| 9 | **Reproducible diagnostics** | a frozen candle slice produces identical counts; the tools now print window bounds and accept `--snapshot` |
| 10 | **P0.6 — book flat, as the venue reports it** | 2026-10-17T13:49Z: the whitelist was in place, `tools._p0_flatten` closed the one open leg (XRPUSD, `AEGIS-CLOSE-6ad37d01-246238`, order `2175601157`), the other five read "already flat", and the tool's own venue read found **0 legs** — exit 0. Caveat in row 6 below: this is a snapshot, not a standing property |

### Explicitly NOT approved

| # | Not approved | Why, measured |
|---|---|---|
| 1 | **Any live real-money order** | Gate 3: `execution_ready` **0 / 138 ticks** in all four cells; `Trigger` and `MTF` are **zero on 100% of directional ticks**; with the measured medians the best attainable confidence is **61** against a `GOOD` threshold of **75** (`docs/NO_VALID_CANDIDATE_DIAGNOSIS_2026_10_17.md` §5) |
| 2 | **Lowering the confidence floor as a workaround** | measured: floor 40 makes 3/25/8/30 ticks *valid* and **0 ready**, because every one is graded `NO TRADE` or `WATCH` |
| 3 | **Funding the account to fix throughput** | zero ticks were refused by leverage, margin or portfolio risk; balance is not on the critical path at this layer |
| 4 | **Placing a bracket on a live account** | venue acceptance of leg-level `product_id` is **unverified**; the 2026-09-18 confirmation succeeded with flat legs, so the change is additive and still needs the rehearsal |
| 5 | **Relying on the deadman as protection** | the switch exists and `arm()` fails closed if it cannot start, but no production path attaches one and the heartbeat schema was never confirmed against the venue |
| 6 | **Treating today's flat book as a lasting fact** | the 13:49Z flatten closed a real XRPUSD leg, which is the point: the desktop app (pid 9820, heartbeat 13:49:41Z) is running and a scheduler pass can open another. "Flat" must be re-asserted from the venue immediately before arming, never inherited from this document |
| 7 | **P2.7 full testnet rehearsal** | not run: place → bracket on an open position → manage → cancel, plus the negative risk-gate tests |
| 8 | **A full-suite pass for this verdict** | the last complete run (2026-10-16, §L) collected 3,282 tests with 1 failure, since resolved; this session ran the affected module sets only (108 tests, exit 0) and does not claim a full re-run |

### Operator actions this verdict needs

1. **The whitelist is done** — the 13:49Z flush reached the venue instead
   of the 401. If the loop keeps a leg open, rerun
   `python -X utf8 -m tools._p0_flatten` (it is safe to rerun: a flat
   symbol reads "already flat" and costs no order).
2. **Decide Gate 3.** Nothing in the code can manufacture setups; the
   choice is a strategy change, a different tape, or accepting no trades.
3. **Sign §J** — none of the above is authorisation, and `LIVE_ALLOWED`
   remains `False`.

## A. The activation gate (what must be true before a live order is possible)

Implemented in `execution/safety.py` + `execution/config.py`, asserted by
`tests/test_execution_safety.py`. **The three keys, as the code implements
them:**

| # | Key | Where | State today |
|---|---|---|---|
| 1 | `LIVE_ALLOWED = True` | `config/exec_policy.py` | **[CODE]** `False` — correct |
| 2 | `AEGIS_LIVE_CONFIRM=I_UNDERSTAND` | env, read by `resolve_environment` | **[CODE]** unset |
| 3 | `AEGIS_EXEC_ARMED=1` **and** an in-process `arm()` call | env + `ExecutionSafety` | **[CODE]** `AEGIS_EXEC_ARMED` unset |

**Verified this session:** the combinatorial negative test
`tests/test_execution_safety.py::test_live_order_blocked_with_any_one_key_missing`
**passes** — remove any one key from an otherwise-complete set and the live
order stays blocked at the layer that key owns, with a positive control
(all three present + armed ⇒ same order allowed). So the three-key property is
asserted on this build, not merely believed.

**⚠ Open discrepancy the operator must resolve.** Two governance documents
(`docs/GO_LIVE_2026_10_31.md` line 82; `docs/REAL_MONEY_READINESS_CHECKLIST.md`
item 0.8) describe the third key as **"an operator config file"**. No such file
exists anywhere in the code. The implementation's third key is an environment
string plus the in-process arm call. These are not equivalent in kind: an env
var is per-process and vanishes with it; a file is durable and inspectable.
**Decision required:** either (a) accept the implemented key set and correct
the two documents, or (b) build the durable operator config file as a genuine
fourth gate. Do not sign a Go/No-Go against a design that is described one way
and implemented another.

---

## B. Seed — **[OPERATOR]**

**Start equity:** $0.40 (`data/active_wallet.json`, label `APPROVED TO TRADE`).
That is the figure the engine clips every caller to
(`AnalysisService.analyze()` → `active_wallet_service.effective_balance`); the
`--balance` flag on the diagnosis tools changes nothing on the live path.

Rung 1 of the funding ladder is a **deposit, not a trade** —
`data/funding_goal.json` rung 1, "Trading capital floor **$20**", because at
$0.40 a max-size XRP stop-out costs ≈46% of the wallet and no sizing rule is
honest at that size.

**Arithmetic re-verified this session [MEASURED]:** all five rung
`monthly_pct_required` figures recompute correctly at 225 days / 7.39 months
(69.79 vs 69.8; 87.72 vs 87.7; 113.04 vs 113.0; 118.04 vs 118.0; 135.86 vs
135.8), and all `growth_from_prior_level` figures match the JSON exactly.

**Seed options for signature:**

| Option | Seed | Consequence |
|---|---|---|
| A | **$20** (rung 1) | the smallest size at which an honest stop exists; recommended first step |
| B | ~$129 | deposit-first shape: +8%/month reaches the same $227 by 27 May |
| C | ~$158 | +5%/month (see the caveat in §I) |
| D | $227 | the full ladder with 0% trading contribution |

**Caveat, measured:** the "+5%/month needs $158" row in
`docs/FUNDING_PLAN_2026_10_14.md` is **$0.41 short** — $158 at 5% for 7.39
months gives $226.59, not $227 (the exact requirement is $158.28). The other
two rows round *up*; this one rounds *down*. It also flips on the month-length
convention (at 225/30 = 7.5 months, $158 suffices). Use $159, not $158.

---

## C. Allowlist — **[CODE]**

`config/exec_policy.py`:

```
LIVE_SYMBOL_ALLOWLIST = ("XRPUSD", "DOGEUSD")
```

A whitelist, not a blacklist: anything not on it — including an empty or
unparseable symbol — is refused. Exact venue product ids only, upper-cased:
`"XRP"` is not `"XRPUSD"` and is refused (fails closed rather than being
guessed into an authorised symbol). Enforced in `execution/risk_gate.py`,
keyed off `LIVE_ALLOWED`, so it arms itself when live opens rather than
depending on a caller remembering to pass it.

**Not authorised, and why:** SCALP on either symbol stays out until it passes
the statistical *and* fee-share gates (XRP SCALP fee share 134.6%; DOGE SCALP
44.7% against a 25% ceiling). DOGE remains under a sign-instability
investigation (corpus +0.0721 over 140,976 candles vs engine −0.1459 over 30
days, 0/3 OOS folds positive).

---

## D. Caps and stop rules — **[CODE]**, with one naming hazard

**These are the machine values.** Two layers enforce them, and they are not the
same numbers.

| Control | `RiskGate` / `RiskLimits` (per-order admission) | `tools/demo_autopilot.py` (session halt) | `paper_trading/automation.py` |
|---|---|---|---|
| Risk per trade | **2%** (`max_risk_per_trade=0.02`) | — | — |
| Daily drawdown stop | **5%** (`max_daily_drawdown=0.05`) | **10%** (`daily_drawdown_limit=0.10`) | — |
| Consecutive-loss halt | **5** (`max_consecutive_losses=5`) | **3** (`--max-consecutive-losses`, default 3) | **5** (`MAX_CONSECUTIVE_SYSTEM_LOSSES`) |
| Max open positions | **1** (`max_open_positions=1`) | — | — |
| Max leverage | **1.0×** (`max_leverage=1.0`) | — | — |
| Max notional | **$250** (`max_notional=250.0`) | — | — |
| Correlated positions | **1** (`max_correlated_positions=1`, cluster `{BTCUSD, ETHUSD}`) | — | — |

**The stop-rule ordering is safe but undocumented.** Both orderings make the
*stricter* rule fire first — the autopilot halts at 3 losses before the gate's
5, and the gate's 5% drawdown fires before the autopilot's 10% — so there is no
contradiction in behaviour. But "the daily loss cap" and "the consecutive-loss
halt" are each **two different numbers** in two different layers, and the
operator pack must say which one is being approved. **Decision required:** name
the operative value pair in §J so the drill tests the number that will actually
fire.

**Reference wallet:** `data/active_wallet.json` = $0.40. At $250 notional the
notional cap is ~625× the wallet, so **the balance — not `max_notional` — is
the binding constraint today**.

---

## E. Order and exit policy — **[CODE]** / **[OPERATOR]**

- **Order type:** limit-only where the venue supports it; post-only rests must
  travel with `time_in_force=gtc` (Delta rejects post-only otherwise — verified
  on testnet). A maker rest is a different economic instrument from a taker
  entry (0.0236% vs 0.059% per side, both measured on realised fills).
- **Bracket legs:** tick-validated, and refused if a leg rounds to the wrong
  side of entry (inverted bracket) — `execution/order_manager.py`, covered by
  the 2.1 tests in `tests/test_execution_safety.py`.
- **Reduce-only closes** skip sizing entirely but keep every other limit
  (this exists because a $15 demo balance failed sizing for *any* 1-lot
  BTCUSD bracket, so a position could otherwise never be closed).
- **[OPERATOR]** manual-confirm per order (Step D) vs live autopilot under the
  same caps — pick one in §J.

---

## F. Fee and slippage assumptions — **[MEASURED]**

- Taker **0.00059** per side, modelled and confirmed on 505 of 814 realised
  fills to the digit.
- Maker **0.000236** per side, from 5 real maker fills.
- **Maker fill rate is 0.0%** with **0 fee saving banked**
  (`tools/maker_fill_report.py`: 2 rests, 1 resolved-by-disarm, 0 filled). A
  modelled maker re-cost is not maker-fill evidence.
- The fee wall is the reason the library loses: **6.556R average fee toll**
  against **−6.229R** average per trade.

---

## G. Uptime plan — **[OPERATOR]** / **[MEASURED]**

Row accrual is the #1 evidence lever and it only happens while the app runs and
is armed. **Measured this session:** the app **is** running — `pythonw.exe`
PID 13696, ~317 MB, heartbeat file `data/execution/app_heartbeat.json` 1 minute
old (last beat 11:16:31Z). No user-visible terminals open; the two `python.exe`
processes present are the agent gateway, not the app.

Historic instability to plan against: five `relaunched (heartbeat stale)` events
on 2026-10-12 and a 5-minute `round catch-up` retry loop on 2026-10-13.
**[OPERATOR]** state the required uptime and the restart window.

---

## H. Kill-switch procedure — **[CODE]**, drill **[OPERATOR]**

- **Mechanism:** a plain file, `data/execution/KILL_SWITCH`. Create it (even
  empty) to hard-stop all execution regardless of process or environment.
  `execution/safety.py::kill_switch_present()` is consulted by
  `check_order_allowed()` before anything else, and every decision is appended
  to `data/execution/audit.jsonl`.
- **State 2026-10-16 [CODE]:** file **absent** — it was present all day and was
  then deleted as the drill's last step (`touch data/execution/KILL_SWITCH`
  re-engages the hard stop; the file's presence *is* the refused state); audit
  trail live past **7017 lines**, including a clean `ARM_REJECTED` with reason
  `AEGIS_EXEC_ARMED != 1`.
- **Drill — BOTH halves run 2026-10-16 [CODE, venue-proven]:** the file path was
  drilled both ways (present ⇒ the real gate refuses on the kill-switch branch;
  deleted ⇒ the refusal moves to the arm branch), the GUI `Ctrl+Alt+K` `QShortcut`
  was fired on the real toolbar, and the sweep was then proven **against the
  venue**: a resting XRPUSD order was cancelled (`cancel-all sent for 6/6
  symbol(s). cancelled 1/1 still-open order(s) by id; venue now reports 0 open`),
  repeated through the shortcut itself. Two defects the first attempt exposed are
  fixed: the sweep was blocked by the file the engage path writes first (cancels
  are now exempt from the kill-switch check; arming is still required), and
  `cancel_all(symbol)` cancels nothing at the venue (`DELETE /v2/orders/all`
  answers success and leaves the order live — the sweep now finishes with a
  per-id pass and a venue re-read). Full record: `docs/KILL_SWITCH_DRILL_2026_10_16.md`.

---

## I. Evidence and known limitations — the honest section

**Throughput is zero, and it is not a money problem. [MEASURED this session]**

| Run (XRPUSD, 20,000 candles, stride 8, balance 0.40) | SWING | SCALP |
|---|---|---|
| ticks analysed | 2,488 | 2,488 |
| `execution_ready` | **0** | **0** |
| `no_valid_candidate` | 2,488 (100.0%) | 2,488 (100.0%) |
| verdict `WATCH` | 29 | 142 |
| valid **strategy** signals | 279 (3.7%) | 141 (2.8%) |
| `strategy_no_setup` | 6,212 (83.2%) | 4,019 (80.8%) |
| `regime_gate` | 949 (12.7%) | 815 (16.4%) |
| `confidence_floor` | 24 (0.3%) | 1 (0.0%) |
| surviving strategies | 3 | 2 (Momentum silent) |

**The 300-vs-0 discrepancy is resolved — the two tools were never in conflict.**
`valid_gate_diagnosis` counts **per strategy signal** at the *strategy* layer
(279 valid of 7,464 signals). `execution_ready_diagnosis` counts **per tick**
at the *decision* layer (0 of 2,488 ticks produced a candidate with
`valid=True`). Different layer, different unit; no arithmetic contradiction.

**Why the decision layer rejects, measured directly [MEASURED]** on 58 XRPUSD
SWING ticks: `candidate.valid` False on 58/58. The reasons named on each tick
are a *stack* (the engine lists every failed check, so a reason present is not
proof it is causal), and the dominant cluster is **strategy/filter/account**:

| reasons named / 58 ticks | reason |
|---|---|
| 50 | Strategy invalid |
| 50 | Strategy direction unavailable |
| 50 | Trade filter rejected candidate |
| 50 | Account projection invalid |
| 50 | Trade is not affordable for current account |
| 50 (86%) | Entry price unavailable / Stop loss unavailable / Take profit unavailable |
| **58 (100%)** | **`confidence below minimum (…) < 70`** — the composite score of *every* rejected candidate is under the floor |

The reason list is a **stack**: the engine names every failed check, so a
reason appearing is not proof that it is the *causal* one. Two things are
therefore both true and must not be conflated:

- the composite **confidence floor is named on 100%** of rejected ticks
  (composite scores sit entirely in the **20–59** buckets against a floor of
  70), and
- the **strategy/filter/account cluster is named on 86%** (50 of 58) of the
  same ticks.

The causal reading is the second one: a strategy that never became valid cannot
produce a high composite score, so the floor is a **consequence** of entry
supply, not a separate gate to relax. The root remains **entry supply**
(`strategy_no_setup`, 83%) together with the **small-account** refusals that are
co-named on the same ticks.

What is ruled out: the **strategy-layer** confidence floor (0.3%, §table above).
What is *not* established: that funding alone clears the cluster. The
`--balance` rail means the diagnosis tools never actually raised the balance
during these runs, so "funding fixes it" is unproven — while "funding does not
touch the strategy/filter reasons" is certain, because those are raised before
any sizing question is asked.

**The `--balance` trap, restated because it has already misled twice:** the
diagnosis tools accept `--balance` and pass it to `analyze()`, which clips to
`active_wallet.json`. $0.40, $99, $1000 and $50000 all evaluate at **0.4**.
Funding clears **one** named refusal ("not affordable") and **none** of the
strategy/filter cluster. Gate 3 throughput cannot be bought with money and must
not be bought by lowering the confidence floor.

**Evidence gates [as documented, not re-derived here]:** 0 of 40 cells at bar;
best measured WR ~55% against an 80% approval bar; trainer ship gate KEEP (OOS
AUC 0.426 < 0.55); learning rows 91/200 at the last audit.

**Go/No-Go criterion #1** (`≥1 positive cell produced execution_ready on ≥3
separate days`) is **not met**, and is not close on this evidence.

---

## J. Signature blocks — **[OPERATOR]**, all three required

1. **Go / No-Go.** Either go live before the 80% WR gate (a recorded deviation
   in `docs/Phases.md`), or record a No-Go and re-review ~2026-11-07.
2. **Automation vs manual-confirm.** Live autopilot under §D caps, or
   manual-confirm per order (Step D).
3. **Seed.** Amount from §B, and the operative cap pair from §D.
4. **The §A discrepancy.** Which third key is authoritative — the implemented
   env+arm pair, or the durable operator config file.

---

## K. What this pack does not claim

- It does not claim any cell is proven.
- It does not claim the throughput blocker is solved; it measures it at **0**.
- It does not keep the book flat: it was flattened 2026-10-16, re-flattened and venue-read at zero on 2026-10-17T13:49Z (one loop-opened XRPUSD leg closed, order `2175601157`), and the running app can open another.
- It does not perform the kill-switch drill (operator action). Both halves were run and recorded on 2026-10-16, the venue half against a real resting testnet order (`docs/KILL_SWITCH_DRILL_2026_10_16.md`); what remains is the operator's signature and one pass from the running desktop app.
- It does not resolve the untracked-file failure in the test suite (§L).

---

## L. Blocking test-suite finding (found while running the full suite)

Full suite this session: **3,282 tests collected, 1 failed, 0 errors**
(`EXITCODE=1`).

```
FAILED tests/test_untracked_reachability.py::TestTheLiveTreeIsNotAlreadyBroken::
       test_classify_finds_nothing_reachable_right_now
  untracked .py files are imported by tracked code, so a fresh checkout breaks:
    tools/accrual_dashboard.py, tools/target_geometry_sweep.py
  tracked_importers: ['tests/test_win_rate_policy.py']
```

Both files **exist on disk** (created 2026-10-14 22:36) and are **untracked**
(`git status` → `??`). They are imported by `tests/test_win_rate_policy.py`
(lines 122–123) and `tests/test_accrual_target_tools.py`.

**Precisely what is broken:** committing the **currently staged set** as-is
produces a broken checkout, because the importers are staged/tracked while the
two imported tools are not. At `HEAD` alone neither side exists, so the fix is
simply to **stage the two tool files** — not to unbreak `HEAD`. The guard is
doing its job correctly.

**RESOLVED 2026-10-16:** both files are now **tracked** (`git ls-files` lists
`tools/accrual_dashboard.py` and `tools/target_geometry_sweep.py`), and
`tests/test_untracked_reachability.py` passes **18/18**. The fresh-checkout
breakage described above therefore no longer exists on this tree, and the
accrual dashboard that was unreachable from a clone ran from this one
(see the funding-push section). The finding was not caused by the session that
recorded it (which added no imports); it was fixed by tracking the two files,
exactly as this section said it should be.

**Also fixed this session (verification, not assertion-weakening):**
`tests/test_win_rate_policy.py`'s literal-scan guard was skipping itself
permanently. `Path.rglob("*.py")` yields **directories** whose name ends in
`.py` — `decision/signal_scoring.py` is a directory — and opening one for read
raises `PermissionError` on Windows, which the `OSError` handler mislabelled as
"held by another process". The scan now skips non-files, so the guard
**completes**: 13 passed, 0 skipped (was 12 passed, 1 skipped). The tree was
then verified to hold **no** win-rate literal outside `config/win_rate_policy.py`.
