# Verified remaining work before real money — 2026-10-15

**Why this file exists.** The existing documents contradict each other and the
tree. `docs/REAL_MONEY_READINESS_CHECKLIST.md` marks items ❌ that are already
built and tested; `docs/REMAINING_FOR_REAL_MONEY_2026_10_14.md` marks those same
items DONE. A list that disagrees with itself cannot be a go/no-go input.

Everything below was checked **against the tree, not against another document**,
on 2026-10-15. Each line carries the evidence and the command that decides it.
Where a claim rests on a file that is **not in version control**, that is stated,
because it changes what the claim is worth.

Legend: **[DONE]** verified built and tested · **[OPEN]** work remains
· **[BLOCKED]** needs the operator or the venue · **[REPO]** a repository-state
finding, not a code defect.

Assumed baseline: `LIVE_ALLOWED = False`, no live order, no arming. Unchanged.

---

## 0. The finding that outranks the rest — **[REPO]**

**The repository is not reproducible, and several safety claims rest on files
that do not exist in a clean checkout.**

Snapshot taken **2026-10-15 17:15** — a shared tree, so these move; the
*identity* of the missing files is the durable fact, not the totals.

```
$ git status --porcelain | wc -l
391
$ git status --porcelain | awk '{print substr($0,1,2)}' | sort | uniq -c
    264  M/tracked-modified
    108  ??  untracked
     12  D   deleted (tracked files removed from the working tree)
      6  A   staged as new
      1  AM  staged-new and further modified
```

Two concrete consequences, both verified:

**(a) The CI credential-leak gate cannot run on a fresh checkout.** The tracked
workflow `.github/workflows/tests.yml` now contains two blocking steps —

```yaml
      - name: Run secret scan (tools/secret_scan.py)
        run: python -X utf8 tools/secret_scan.py
      - name: Dependencies are pinned to the environment
        run: python -X utf8 tools/requirements_pinned.py
```

— and **neither script is in version control**:

```
$ git cat-file -e HEAD:tools/secret_scan.py        -> NOT IN HEAD
$ git cat-file -e HEAD:tools/requirements_pinned.py -> NOT IN HEAD
```

So a fresh clone fails those steps with "can't open file". The step the repo
added *specifically because* "a check that cannot fail is not a gate" is itself
a check that cannot run. **For a real-money decision this matters more than it
looks: the secret-scan gate is the control that is supposed to stop a
credential reaching a commit.**

**(b) The export self-consistency requirement is not enforced anywhere
tracked.** `tools/verify_run_export.py` (454 lines, exists on disk) reports
**no reference from any tracked file** — its only callers are
`tools/run_xrp_doge_offer_round.py` and `tests/test_round_export_gate.py`, both
untracked. The docs' claim that "the daily round requires the check" is true of
this working tree and false of the repository.

**Also verified:** 12 *tracked* baseline exports are deleted from the working
tree, all under `data/backtests/output/13 10-10-26 2141 to 2141/`, including
`DOGEUSD_SWING_latest.json`, `XRPUSD_SWING_latest.json` and
`XRPUSD_SCALP_latest.json`. The docs repeatedly say "never overwrite the only
baseline". **Not restored here** — reverting a deletion I did not make is
exactly what `AGENTS.md` forbids.

**Why no fix was applied:** staging 108 untracked files (several mid-write by
other agents) is the documented hazard. The fix is an owner decision:
`git add` the load-bearing set — at minimum `tools/secret_scan.py`,
`tools/requirements_pinned.py`, `tools/verify_run_export.py`,
`tools/dedupe_trade_ledger.py`, `tools/accrual_dashboard.py`,
`tools/target_geometry_sweep.py` and the test files they serve.

---

## 1. P0 — safety and truth

| # | Item | Verified state | Evidence |
|---|---|---|---|
| 0.1 | Ledger duplicate rows | **[DONE]** cause fixed in `storage/trade_logger.py`; forward path sound | `tests/test_trade_logger_dedupe.py` + `tests/test_dedupe_trade_ledger.py` — **12 passed** this session |
| 0.2 | Phantom / unit-mismatched rows | **[BLOCKED]** historical, `opened_at IS NULL`, not auto-decidable | operator adjudicates the 5 store clusters; do **not** key on prices |
| 0.3 | 3-loss stop counts real trades | **[DONE]** wired + drilled | `tests/test_autopilot_outcome_feed.py`; `note_close()` in `tools/demo_autopilot.py` |
| 0.4 | Daily drawdown cap | **[DONE]** baseline persists restarts | `tests/test_autopilot_risk_persistence.py` |
| 0.5 | **Kill switch** | **[DONE]** — mechanism **and** both drill halves, venue-proven 2026-10-16; the venue half found and fixed two defects | `execution/safety.py` `kill_switch_present()`; file path drilled both ways (present ⇒ `ExecutionBlocked: Kill switch present`; deleted ⇒ refusal moves to the arm branch) and the GUI `Ctrl+Alt+K` `QShortcut` fired offscreen wrote the file + read `KILLED`; cancel-all sweep **6/6** mapped products against a recording fake, with a refused cancel reported; audit rows `BLOCKED_KILL_SWITCH` / `BLOCKED_NOT_ARMED`, component `drill_p05`. **Venue half run:** real resting order `2175540725` placed and cancelled by the sweep (`cancelled 1/1 still-open order(s) by id; venue now reports 0 open`); real `Ctrl+Alt+K` shortcut repeated it with order `2175540844`; a fresh armed process still refused a new entry from the file alone. **Defects found, both fixed:** (A) the sweep was blocked by the kill-switch file the engage path writes first — `CANCEL_ACTIONS` exempts cancels (arming still required); (B) `cancel_all(symbol)` cancels nothing at the venue — `DELETE /v2/orders/all` answers `success: true` and leaves the order live, so the sweep now ends with a per-id pass and a re-read. File **absent**; venue 0 orders / 0 positions. See `docs/KILL_SWITCH_DRILL_2026_10_16.md` |
| 0.6 | Stale testnet legs | **[DONE]** 2026-10-16 — **3** legs existed (not 6), all flattened reduce-only, venue re-read returns `result: []` | `tools/_p0_flatten.py` (now asserts on a fresh venue read, 3 reads 10 s apart): ETHUSD/XRPUSD/PAXGUSD closed, `BOOK FLAT: the venue reports 0 open legs`; independent re-read: 0 legs, 0 orders. Two blockers fixed on the way: the risk gate refused every close (exposure caps on an over-cap book) and `close_position_market` sent the wrong side |
| 0.7 | Feed-flap guard | **[DONE]** | `execution/feed_health.py` (16,993 bytes) consulted before `analyze()`; hourly backfill scheduled |
| 0.8 | **Three-key live activation** | **[DONE — asserted]** | `tests/test_execution_safety.py::test_live_order_blocked_with_any_one_key_missing` **passes**: remove any one of `LIVE_ALLOWED` / `AEGIS_LIVE_CONFIRM` / `AEGIS_EXEC_ARMED`+`arm()` and the live order is blocked at that key's layer, with a positive control. ⚠ **Naming discrepancy [OPEN]:** two governing docs call the third key "an operator config file"; **no such file exists in the code.** **RESOLVED 2026-10-16 — accept the implemented key set and correct the docs.** Decision recorded in `docs/OBSTRUCTIONS_REPORT_2026_10_15.md` §P0.8 and `docs/REAL_MONEY_READINESS_CHECKLIST.md` row 0.8: the third key is `AEGIS_EXEC_ARMED=1` **plus** an in-process `arm()` call; a durable *enable* file was deliberately not built because a file that enables trading has the wrong fail-safe polarity. The durable record is `data/execution/audit.jsonl` |

## 2. Gate 3 — throughput: the critical path

| Item | Verified state | Evidence |
|---|---|---|
| `execution_ready` > 0 on ≥3 separate days | **[OPEN] — measured 0, twice** | XRPUSD SWING **0 / 2,488** ticks; XRPUSD SCALP **0 / 2,488**. 100% `no_valid_candidate` in both |

**The "300-vs-0" discrepancy is resolved: there is no contradiction.**
`valid_gate_diagnosis` counts **per strategy signal** at the *strategy* layer
(279 valid of 7,464 signals, 3.7%). `execution_ready_diagnosis` counts **per
tick** at the *decision* layer (0 of 2,488). Different layer, different unit.

Measured at the decision layer over 58 XRPUSD SWING ticks: `candidate.valid` is
False on 58/58; the reason stack names `confidence below minimum (…) < 70` on
**100%** of ticks and the strategy/filter/account cluster on **86%**; composite
confidence sits entirely in **20–59** against a floor of 70. The causal root is
**entry supply** (`strategy_no_setup`, 83.2%) — the confidence floor is a
*consequence*, not a separate gate to relax. The strategy-layer floor is
**not** the blocker (0.3%).

**The `--balance` trap:** both diagnosis tools clip to
`data/active_wallet.json` (0.4). $0.40 / $99 / $1000 / $50000 all evaluate at
**0.4**. Funding clears **one** named refusal and **none** of the strategy
cluster.

| # | Item | Verified state |
|---|---|---|
| 1.2 | Cell validity | 3 of 4 in-scope cells at bar; **XRPUSD SCALP fails** (−0.0274) |
| 1.3 | `_cell_export_positive()` bar | **[DONE] — the code now enforces `P(exp<=0) <= 0.20`** | `tests/test_cell_export_bar.py` — **24 passed** this session |
| 1.4 | Learning rows 91/200 | **[OPEN]** accrual-bound |
| 1.5 | Trainer ship gate | **[OPEN]** KEEP (OOS AUC 0.426 < 0.55); do not ship |
| 1.6 | Evidence cells at bar | **[OPEN]** 0 / 40 |
| 1.7 | XRP SWING entry frequency | **[OPEN]** the real blocker behind §2 |

## 3. P2 — engineering (the checklist is stale here)

| # | Item | Checklist said | **Verified today** |
|---|---|---|---|
| 2.1 | Bracket leg `product_id` / tick / inverted | ⚠️ open | **[DONE]** `test_bracket_legs_are_tick_validated`, `test_bracket_stop_above_entry_is_refused`, `test_bracket_target_below_entry_is_refused`, `test_bracket_sell_legs_inverted_is_refused`, `test_valid_bracket_still_passes_the_guard` — all pass |
| 2.2 | One liquidation predicate | ⏳ in progress | **[DONE]** `decision/risk/liquidation.py:133 liquidation_slack()` is used by **both** `check_entry` (:204) and `safe_leverage_for_stop` (:261); `tests/test_liquidation.py:207` pins its sign |
| 2.5 | Deadman endpoint | ❌ unchecked | wiring **[DONE]** — `execution/safety.py::attach_deadman()`, started on `arm()`, stopped on `disarm()`, fail-closed if it cannot start. **Live endpoint still unverified** → confirm in rehearsal or document the gap |
| 2.6 | Prod product-ID fetch + latency probe | ❌ not done | tool **[DONE]** — `tools/prod_product_probe.py` (125 lines, **tracked**). Its last recorded run (`docs/REMAINING_FOR_REAL_MONEY_2026_10_14.md`) reports all 6 ids+specs matching in ~1.4 s. **Not re-run this session** (needs network) |
| 2.7 | Full testnet rehearsal on final config | ❌ | harness **[DONE]** — `tools/rehearse_testnet.py` (259 lines, tracked); **running it [BLOCKED]** (demo keys + arming = operator) |
| 2.8 | Round-results → ledger reconciliation | ❌ | tool exists (`tools/reconcile_trades_db.py`, 489 lines, tracked); not verified end-to-end against a live session |

## 4. P3 — governance

| # | Item | Verified state |
|---|---|---|
| 3.1 | Operator pack | **[DONE]** — `docs/OPERATOR_PACK_2026_10_15.md`: seed, allowlist, caps, stop rules, fees, uptime, kill-switch, evidence, signature blocks |
| 3.2 | Go/No-Go review + signature | **[BLOCKED]** scheduled 2026-10-26 |
| 3.3 | Kill-switch drill + 3-loss + daily-cap **all audited** | **[DONE]** — 3-loss and daily-cap are wired and tested; the kill-switch drill now passes both halves with venue-side evidence (`docs/KILL_SWITCH_DRILL_2026_10_16.md`, 14 checks). What remains is the operator's signature |
| 3.4 | Both demo loops 24/7 | **[DONE] as of this check** — `pythonw.exe` PID 13696 alive, ~317 MB, heartbeat 1 min old |
| 3.5 | Daily rhythm | **[OPEN]** informal |

## 5. External — **[BLOCKED]**, no code

- **Rotate the Delta key pair and purge `f06c438` from git history.** A secret is
  in pushed history. Runbook: `docs/CREDENTIAL_ROTATION_AND_HISTORY_PURGE.md`.
  **This interacts with §0(a):** the secret-scan gate that should have caught it
  cannot run in a fresh checkout.
- `api.india.delta.exchange` DNS failure + demo-key IP whitelist must be **OFF**.

---

## 6. One test failure, and it is §0 in a different costume

Full suite: **3,282 collected, 1 failed, 0 errors (exit 1)**.

```
FAILED tests/test_untracked_reachability.py::
       TestTheLiveTreeIsNotAlreadyBroken::test_classify_finds_nothing_reachable_right_now
  untracked .py files are imported by tracked code:
    tools/accrual_dashboard.py, tools/target_geometry_sweep.py
  tracked_importers: ['tests/test_win_rate_policy.py']
```

The guard is correct and its catch is real. **It also has a blind spot that let
§0(a) through:** it only follows **import** edges, so it cannot see a script that
a workflow *invokes* (`python -X utf8 tools/secret_scan.py`). That is the second
way a fresh checkout breaks CI, and nothing currently checks it.

**Fix not applied:** `tools/untracked_reachability.py` has **another agent's
in-flight uncommitted edits** (`git status` → ` M`). Editing it now would splice
this change into their work — the precise hazard `AGENTS.md` names. The same is
true of `tools/latency_record_audit.py` (` M`), which still reproduces its
documented trap:

```
$ python -X utf8 tools/latency_record_audit.py
ModuleNotFoundError: No module named 'core'     # must be run as -m
```

---

## 7. What actually blocks a first real-money order, in order

1. **[BLOCKED] Operator:** flatten the 6 stale legs; drill the kill switch.
2. **[REPO] Owner:** bring the load-bearing untracked files under version
   control, so the safety gates that are claimed to run actually exist in a
   checkout (§0). Until then the secret-scan and export-verify claims are
   working-tree claims only.
3. **[OPEN] Engineering:** extend the reachability guard to invocation edges,
   once its owner has landed their edits (§6).
4. **[OPEN] Research:** the critical path — move one cell to `execution_ready`
   without lowering a floor (§2). Nothing downstream can be met by tuning,
   because nothing reaches the order path.
5. **[BLOCKED] Operator:** the Go/No-Go and its three signatures
   (`docs/OPERATOR_PACK_2026_10_15.md` §J), plus the third-key decision (§1, 0.8).

**Not a blocker, and worth saying plainly:** the safety and risk code is in
better shape than the documents suggest. The three-key gate, the bracket guards,
the single liquidation predicate, the cell-export bar, the ledger dedupe and the
feed guard are all **built, tested and green** — verified this session. The gap
is not that the controls are missing; it is that the *evidence and the
repository* are not yet in a state that a go/no-go can be signed against.
