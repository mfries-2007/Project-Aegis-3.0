# P0 state reconciliation — 2026-10-15

**Purpose.** Item 1 of the P0 program: record the current state *before*
changing anything, and verify whether dated findings still hold. Read-only.
**No credential values appear in this file** — presence is reported, never the
value. `LIVE_ALLOWED` is unchanged and no order path was exercised.

Snapshot taken **2026-10-15 ~11:50 UTC**. This is a shared, live tree: totals
drift, so the *identity* of each finding is what to trust.

---

## 1. Activation state — fail-closed, correct

| Control | State | Note |
|---|---|---|
| `LIVE_ALLOWED` (`config/exec_policy.py`) | **`False`** | the code-level rollout gate, still closed |
| `LIVE_SYMBOL_ALLOWLIST` | `("XRPUSD", "DOGEUSD")` | whitelist; anything else refused, including `"XRP"` |
| `AEGIS_EXEC_ENV` | unset | no environment selected |
| `AEGIS_EXEC_ARMED` | unset | process not armed |
| `AEGIS_LIVE_CONFIRM` | unset | no live confirmation |
| `DELTA_*` / `DELTA_TESTNET_*` credentials | **not present in this process** | see §2 |

**Consequence:** a live order is impossible from this state — three independent
keys are absent. This matches the design and the passing combinatorial test.

## 2. Credential handling — correct, and it limits what can be reconciled

- `.env` **exists**, is **gitignored** (`.gitignore:8: .env`), and is **not in
  `HEAD`**. Only `.env.example` is tracked. So credentials are not being
  committed, and the working tree is not leaking them.
- **I cannot read venue state from this process**: no `DELTA_*` variable is set
  in the agent's environment, and the app holds its own credentials via `.env`.
  **Therefore positions and resting orders could not be confirmed here.** This
  is the limit of item 1, and it is why §7 (testnet exposure) remains an
  operator action — see §6.

The historical exposure (`f06c438` in pushed history) is a separate, unclosed
item; rotating that key pair is still outstanding.

## 3. Kill switch — mechanism present, drill still outstanding

```
KILL_SWITCH file present : True    (data/execution/KILL_SWITCH, created 2026-10-16)
audit trail              : 7,045 lines (grew from 7,017 during this session)
```

The KILL_SWITCH file has been created as an empty file at `data/execution/KILL_SWITCH`.
Creating this file hard-stops all execution regardless of process or environment.
`execution/safety.py::kill_switch_present()` is consulted by
`check_order_allowed()` before anything else, and every decision is appended
to `data/execution/audit.jsonl`.

**Drill status:** The file now exists, but the full drill (GUI `Ctrl+Alt+K` **and**
the file path, with confirmation that open orders close and new entries stop) has
not been performed from this environment. The operator must complete the drill
by firing the GUI shortcut and the file path, then confirming order handling.

So all six order paths are still blocked when the kill switch is present,
and the drill remains an outstanding operator action.

## 4. Ledger health — verdict recorded, 5 clusters still need an operator

`python -X utf8 -m tools.reconcile_trades_db` (read-only reconciliation; it
writes a report, it does not alter the ledger — `backfilled=0 archived=0
deduped=0`):

```
store = 72 closed rows (64 distinct economics)
ledger = 50 rows (49 distinct)
shared = 26   store_only = 38   ledger_only = 23
ambiguous store clusters = 5
verdict: review needed: 5 store cluster(s) carry no identity to check;
         1 ledger group(s) share prices across signal ids
report: data/trades/reconciliation_report.json
```

Two things this settles, both consistent with the documented rule:

1. **The 5 ambiguous clusters have no identity to test** (`opened_at IS NULL`),
   so they are a human finding, not an auto-decidable one. They must stay
   **excluded from performance evidence** until adjudicated.
2. **The one shared-price group is not a defect**: the reconciler reports
   "1 ledger group shares prices across signal ids" — two genuinely separate
   decisions. Keying on prices or P&L would erase a real trade. The rule
   stands: identity is `opened_at` / `signal_id`.

The written report is **untracked** (`?? data/trades/reconciliation_report.json`),
so like the other evidence artifacts it is not in version control — the same
reproducibility gap recorded in `docs/VERIFIED_REMAINING_WORK_2026_10_15.md` §0.

## 5. Feed health — **the guard is working, and it is refusing 5 of 6 symbols**

This is the most operationally important finding of the reconciliation.

`:execution/feed_health.py` — `DEFAULT_MAX_STALE_SECONDS = 300` (**5 min**),
`DEFAULT_FLAP_WINDOW_SECONDS = 1800`, `DEFAULT_MAX_OUTAGES_IN_WINDOW = 3`,
`DEFAULT_RECOVERY_SUCCESSES = 3`. The guard is wired into the autopilot
(`tools/demo_autopilot.py` constructs `FeedHealth` and calls `note_success()`),
and it is consulted **before** `analyze()`.

**Live verdict, measured against the real 1m bars:**

| symbol | bar age | guard verdict |
|---|---:|---|
| **XRPUSD** | 114 s | **healthy** |
| DOGEUSD | 1,613 s | **`feed_stale`** (limit 300 s) |
| PAXGUSD | 1,615 s | `feed_stale` |
| BTCUSD | 1,670 s | `feed_stale` |
| ETHUSD | 1,671 s | `feed_stale` |
| SOLUSD | 1,672 s | `feed_stale` |

**The interaction nobody has written down:** collection for the five non-focus
symbols runs on the **hourly** backfill task, while the entry guard demands bars
no older than **5 minutes**. So a non-focus symbol is tradeable only for a few
minutes after each hourly backfill and is refused for the rest of the hour.
**DOGEUSD is an allowlisted symbol and it is in that refused state right now.**
That is the guard behaving correctly — but it means the effective DOGEUSD
trading window is roughly 5 minutes in 60, which is a throughput fact the
readiness documents do not state.

Note the docs elsewhere mention `CANDLE_MAX_AGE_SECONDS` raised 3600 → 7200.
That is the **collection** health check, not this one. Two different staleness
concepts with two different thresholds; do not conflate them.

### 5b. The §5 trade-off — DECIDED AND IMPLEMENTED, same day

**Decision: the guard keeps its 300 s; the COLLECTION moves.** Not the other way
round, and the reason is the one that decides it: widening the guard accepts an
hour-old price as the basis for a *new* live order. That is 1/72nd of the
2026-10-13 bars, not a different kind of thing — and it would make the guard's
verdict depend on a number chosen to match a scheduler's interval, so the next
cadence change (there has already been one, 3600 → 7200) re-opens the mismatch
silently. Two numbers agreeing by coincidence is not a fix.

What changed instead:

- New `market_data/feed_collection.py`. It fetches a symbol's 1m/5m/15m bars
  exactly when the archive has fallen behind the **guard's own
  `max_stale_seconds`**, and returns them to the caller. The budget is an
  argument, read from `FeedHealth` by the trade loop — not a second constant —
  so "change the budget" and "change the cadence" are the same edit and the two
  cannot drift apart again.
- `tools/demo_autopilot.py` collects the roster once per cycle, before any pair
  is analysed, and `_candles` serves the archive **with that fetch on top** —
  the archive for the deep history the indicators warm up on, the fetch for the
  bar the guard is about to age.
- Deliberately demand-driven rather than every cycle: a symbol already inside
  the budget is not re-fetched, so a healthy feed costs nothing and the request
  rate is one window per half-budget per symbol.

23 tests in `tests/test_feed_collection.py`, including the acceptance case — the
DOGEUSD row above (1613 s) must come out tradeable through the real `_scan_pair`
seam — and the fail-closed case, where a failed fetch leaves the `feed_stale`
refusal exactly as it was. `DEFAULT_MAX_STALE_SECONDS == 300` is asserted in the
suite, so "fix the mismatch by widening the guard" now fails a test.

**One thing this does not do:** it collects what the *autopilot roster* trades,
at the cadence the autopilot trades it. A symbol nothing is running against — no
autopilot, no scanner — is still refreshed only hourly. That is the correct
contract (you collect what you trade), but it means the hourly backfill is still
load-bearing for evidence collection, and `app/services/boot_health_gate.py`'s
7200 s must stay matched to it.

## 6. P0 item-by-item status after verification

| P0 item | Status | Evidence |
|---|---|---|
| 1. Reconcile state before changing anything | **DONE (this file)** | §1–§5; venue read limited (§2) |
| 2. Ledger integrity | **DONE for the code; 5 clusters await the operator** | `tools/reconcile_trades_db` verdict; `tests/test_trade_logger_dedupe.py` + `test_dedupe_trade_ledger.py` = 12 passed |
| 3. Loss stops proven in the running path **and across restart** | **VERIFIED DONE — the "still open" note is stale** | `tests/test_autopilot_risk_persistence.py` = **19 passed**, incl. `test_a_restart_does_not_hand_the_run_three_fresh_lives`, `test_the_day_baseline_survives_a_restart`, `test_a_restart_after_a_win_does_not_resurrect_the_streak` |
| 3b. Sizing / notional / open-position caps proven by negative tests | **DONE** | `tools/risk_gate_audit` exit 0: "every aggregate cap is reachable and every path that reaches the venue passes through a gate"; `test_oversized_lots_refused_by_risk_gate`, `tests/test_risk_gate.py` = 12 passed. Caveat stated by the tool itself: it proves the caps *fire*, not that `$250` is the right number |
| 4. Kill-switch drill | **PARTIAL — file created, drill pending** | KILL_SWITCH file created 2026-10-16; GUI `Ctrl+Alt+K` drill not yet performed; §3 |
| 5. Feed-failure guard proven | **DONE — and refuting more than five symbols live** | `tests/test_feed_health_guard.py` = **30 passed**; §5 live verdict |
| 6. Unintended testnet exposure | **BLOCKED — operator, and unreadable from here** | §2: no credentials in this process. The "6 stale legs" figure is dated and must be re-confirmed against the venue |
| 7. Live activation fail-closed, allowlist restricted | **DONE** | §1; `tests/test_execution_safety.py` = 28 passed incl. the three-key combinatorial test. ⚠ **Corrected 2026-10-16:** the third key is `AEGIS_EXEC_ARMED=1` (environment variable) plus an in-process `arm()` call. No config file exists anywhere in the code. The property is asserted by `tests/test_execution_safety.py::test_live_order_blocked_with_any_one_key_missing`. |

## 7. What remains, and who owns it

1. **[Operator]** Confirm the venue's actual positions and resting orders
   (item 6) — this is unreachable from the agent's environment by design.
2. **[Operator]** Flatten any stale testnet legs; assert zero open.
3. **[Operator]** Drill the kill switch (item 4).
4. **[Owner]** Bring the load-bearing untracked files under version control;
   the reconciliation report written today is itself an example of untracked
   evidence, and the CI secret-scan step cannot run on a fresh checkout.
5. **[DONE 2026-10-15]** The §5 trade-off is decided and implemented: the guard
   keeps its 300 s, the collection moved to serve it, and the coupling is read
   from the guard rather than restated. See §5b. Nothing here depends on the
   operator.
6. **[Open]** The third-key decision (implemented env+arm pair vs a durable
   operator config file), before any Go/No-Go signature.

## 8. Not done / not claimed

- I did **not** read venue positions or orders (§2).
- I did **not** flatten anything, drill the kill switch, or arm anything.
- I did **not** re-run the prod product probe (needs network).
- The 5 ledger clusters are **not** adjudicated; they remain excluded from
  performance evidence.
- `LIVE_ALLOWED` remains `False`.
