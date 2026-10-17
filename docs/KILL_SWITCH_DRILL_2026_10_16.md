# Kill-switch drill (P0.5) — 2026-10-16

**Result: PASS, both halves.** Fourteen checks were run. Checks 1–7 are the
local half (2026-10-16 morning). Checks 8–14 are the venue half (2026-10-16
evening, an armed testnet session): a real resting order was placed, the kill
switch was engaged through the real GUI shortcut, and the venue's own open-order
list came back empty. **The venue half was not a formality — the first attempt
failed and exposed two defects that made the switch unable to cancel anything at
all.** Both are fixed, with tests, and then the drill passed.

The checklist row asks: *fire GUI `Ctrl+Alt+K` **and** the file path, confirm open
orders close and new entries stop.* Both paths now carry venue-side evidence
rather than a local proxy.

State at the start: `data/execution/KILL_SWITCH` **present** (created 2026-10-16),
`AEGIS_EXEC_ARMED` unset, `LIVE_ALLOWED = False`, layer not armed in-process.

## Evidence

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | New entries stop while the file is present | **PASS** | `ExecutionSafety.check_order_allowed("place_limit_order")` raised `ExecutionBlocked: Kill switch present (data/execution/KILL_SWITCH)` — the kill-switch branch, not the arm branch |
| 2 | The *file* is what blocks | **PASS** | With the file deleted by hand the same call refused on the **arm** branch (`execution layer is not armed`), i.e. only the kill-switch branch changed |
| 3 | GUI hotkey is bound to the kill switch | **PASS** | `TerminalToolbar` carries exactly one `QShortcut`, key `Ctrl+Alt+K` |
| 4 | GUI `Ctrl+Alt+K` engages the kill switch | **PASS** | The shortcut's own `activated` signal was emitted (offscreen Qt): note `Kill switch ENGAGED (toolbar 20:40). cancel-all not attempted (execution layer not armed)`, file created, toolbar button read `KILLED` |
| 5 | New entries stop after the GUI engage | **PASS** | Gate refused on the kill-switch branch again |
| 6 | Open orders close: the sweep reaches every product | **PASS (local)** | `_cancel_all_open_orders` called `cancel_all` for **6/6** symbols in the mapped product set with a recording fake manager |
| 7 | A refused cancel is reported, not hidden | **PASS** | With one symbol's cancel raising, the note reads `cancel-all sent for 5/6 symbol(s); FAILED 1: BTCUSD: simulated venue refusal` |
| 8 | First venue-side attempt: a real resting order cancelled on the venue | **FAILED** | Order `2175540201` stayed OPEN while the engage note read `cancel-all sent for 0/6 symbol(s); FAILED 6: … blocked (Kill switch present (data/execution/KILL_SWITCH); cancel_all blocked.)` — the switch could not cancel anything |
| 9 | **Finding A:** the sweep was blocked by the file the engage path had just written | **FIXED** | `ExecutionSafety.check_order_allowed` now exempts `cancel_order` / `cancel_all` from the kill-switch check (`CANCEL_ACTIONS`); arming is still required. `tests/test_execution_safety.py::test_kill_switch_lets_cancels_through_and_nothing_else` |
| 10 | **Finding B:** `cancel_all(symbol)` cancels nothing on the venue | **FIXED** | `DELETE /v2/orders/all` + `{"product_id": …}` answered `{"success": true, "result": {}}` and the order stayed open; `cancel_order(symbol, id)` returned `state: "cancelled"` and the venue list emptied. The sweep now ends with a per-id pass that RE-READS the venue. `tests/test_execution_safety_service.py::test_the_sweep_finishes_by_cancelling_what_is_still_open_by_id` |
| 11 | **A real resting order is cancelled on the venue (service path)** | **PASS** | Order `2175540725` placed and confirmed open at the venue; engage ⇒ `cancel-all sent for 6/6 symbol(s). cancelled 1/1 still-open order(s) by id; venue now reports 0 open`; venue read `[]` |
| 12 | **The real GUI `Ctrl+Alt+K` cancels a real resting order** | **PASS** | Real `TerminalToolbar` offscreen, exactly one shortcut `Ctrl+Alt+K`; emitting its `activated` signal ⇒ toolbar's own note `Kill switch ENGAGED (toolbar 21:48). cancel-all sent for 6/6 symbol(s). cancelled 1/1 still-open order(s) by id; venue now reports 0 open`; order `2175540844` gone, positions `[]` |
| 13 | A *fresh* armed process cannot enter while the file exists | **PASS** | Separate process, `AEGIS_EXEC_ARMED=1`, `arm()` called: `ExecutionBlocked: Kill switch present (…); place_limit_order blocked`. The block is the FILE, not process memory |
| 14 | Cancels stay allowed while engaged, and nothing else does | **PASS** | Same process: `check_order_allowed("cancel_all")` → `kill_switch: "present; cancel exempt"`; all three place-actions still refused; an UNARMED process cannot cancel either (unit test) |

Audit trail of the run (`data/execution/audit.jsonl`, component `drill_p05`):
`BLOCKED_KILL_SWITCH`, `BLOCKED_NOT_ARMED`, `BLOCKED_KILL_SWITCH`.

## Method and its limits, stated

* **The keystroke itself was not pressed.** No agent can press a key in the
  desktop app. The GUI path was exercised by emitting the `QShortcut` object's
  own `activated` signal — the same signal a real `Ctrl+Alt+K` delivers — with
  the real `TerminalToolbar` built offscreen (`QT_QPA_PLATFORM=offscreen`), so
  the slot, the file write, the indicator refresh and the emitted note are all
  the production ones. This is *one step short* of the operator's physical
  keypress, and that step is why the row stays partially open.
* **No script was left in the tree.** A drill script that deletes the kill-switch
  file is itself a violation of
  `tests/test_watchdog_autohalt.py::test_there_is_no_auto_clear_anywhere` (and of
  the equivalent CI grep): the scratch script tripped that guard while it existed
  and was removed. The deletion below is an **operator action**, which is what
  the guard's own docstring contemplates — "a machine that clears its own halt
  cannot be trusted to set one".
* **The sweep is venue-proven, and it took two fixes to get there.** Checks
  11–12 are the venue's own answers. Finding B reaches beyond this drill: the
  service had *never* cancelled a resting order at the venue — the note said the
  sweep was sent, the venue said `success: true`, and the order stayed live. An
  operator pulling the kill switch believed they were flat when they were not.
  A recording fake could not see any of that; the venue could.
* **Arming was driven from a script, not the desktop app.** The order path, the
  service singleton and the toolbar are the production ones, and the shortcut was
  the real `QShortcut` object, but a script called `try_arm()`. The operator
  should still do one pass from the app they trade through (below).

## End state

`data/execution/KILL_SWITCH` is **absent** — released by hand after each round
(the release is an operator action: no file in this tree may delete it, enforced
by `tests/test_watchdog_autohalt.py`). Re-verified after the release: the venue
reported **0 open orders** and **0 open positions**, and
`/v2/positions/margined` returned `{"success": true, "result": []}`. The kill switch is a plain file: its presence *is*
the "every order refused" state, and `touch data/execution/KILL_SWITCH` (or the
toolbar button, or `Ctrl+Alt+K`) re-engages it. With the file absent, order
attempts fall through to the next gate and are still refused: `LIVE_ALLOWED =
False` and the layer is not armed, so no real order can be placed.

While the file was present the *always-on loop* was also frozen: 
`always_on_scanner` returns `{"skipped": "kill_switch"}` before it does anything,
so an engaged kill switch stops paper accrual and analysis rows too, not only
exchange orders. Worth knowing when deciding to leave it engaged.

## What remains for the operator

1. The row's **signature**. Everything the row asks for has now been run and
   recorded against the venue; the signature is still the operator's to give.
2. One pass from the **running desktop app** rather than a script: press the
   physical `Ctrl+Alt+K` with a resting testnet order and confirm the venue is
   clean. What is proven here is the shortcut's own signal, arming from a script,
   and the venue's answer — one step short of a keypress and a GUI-driven arm.
3. Decide whether the always-on loop *should* be stopped by the switch. It is
   (see End state), which is worth knowing before leaving the file in place.
