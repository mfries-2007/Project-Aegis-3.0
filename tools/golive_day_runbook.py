"""Go-live-day runbook — the ordered pre-arm checklist, verified live.

One script, four steps, in the order the operator pack requires them:

  1. Three-key activation state (LIVE_ALLOWED, AEGIS_EXEC_ENV,
     AEGIS_LIVE_CONFIRM, AEGIS_EXEC_ARMED + credentials present)
  2. Live-key allowlist check (a SIGNED read with the live keys proves the
     venue accepts this IP; the public products probe re-verifies ids,
     specs and latency)
  3. Book-flat re-check (the venue's own margined positions + live orders,
     read three times until settled — "no exception" is not "flat")
  4. Kill-switch readiness (file absent = resting state; engage commands
     printed; the engage/release actions are OPERATOR actions and are
     never performed by this tool)

READ-ONLY BY DESIGN. This tool places no order, cancels nothing, calls no
arm(), and never creates or deletes data/execution/KILL_SWITCH (a script
that clears its own halt is forbidden by
tests/test_watchdog_autohalt.py — the release is the operator's action,
by hand, every time). It writes exactly one artifact: a JSON receipt of
what it observed, data/execution/golive_runbook_receipt.json.

Run it from the same shell/profile the trading app will inherit, with the
live environment already exported (AEGIS_EXEC_ENV=live,
AEGIS_LIVE_CONFIRM=I_UNDERSTAND, AEGIS_EXEC_ARMED=1, DELTA_API_KEY,
DELTA_API_SECRET): a step that would fail here fails in the app too, which
is the point of running it first.

Exit codes: 0 = every step PASS (go-live ready); 1 = at least one FAIL
(the summary names each); 2 = venue unreachable — NOT a pass, and the
book-flat step cannot be answered at all in that state.
"""

import json
import os
import sys
import time
from datetime import datetime, timezone

from dotenv import load_dotenv

from core.paths import PROJECT_ROOT

load_dotenv(PROJECT_ROOT / ".env", override=False)

from config.constants import DEFAULT_SYMBOLS  # noqa: E402
from config.instruments import get_spec  # noqa: E402
from execution.safety import KILL_SWITCH_PATH  # noqa: E402

RECEIPT_PATH = PROJECT_ROOT / "data" / "execution" / "golive_runbook_receipt.json"
FLAT_READS = 3
FLAT_SETTLE_S = 10

PASS, FAIL, SKIP = "PASS", "FAIL", "SKIP"


class Step:
    def __init__(self, number, name):
        self.number = number
        self.name = name
        self.status = SKIP
        self.notes = []

    def say(self, line):
        self.notes.append(line)
        print(f"    {line}")


def _heading(step):
    print()
    print("=" * 74)
    print(f"STEP {step.number} — {step.name}")
    print("=" * 74)


def _check_env_file():
    """(value present?, never the value itself)"""
    return {name: bool(os.environ.get(name, "").strip())
            for name in ("DELTA_API_KEY", "DELTA_API_SECRET")}


def step_three_keys(step):
    """The three keys as the code implements them (pack §A, corrected)."""
    from config.exec_policy import LIVE_ALLOWED, LIVE_SYMBOL_ALLOWLIST

    step.say(f"LIVE_ALLOWED = {LIVE_ALLOWED} (config/exec_policy.py; "
             f"must be True — flipped only after the operator signs §J)")
    step.say(f"requested env = {os.environ.get('AEGIS_EXEC_ENV') or '<unset>'} "
             f"(must be 'live')")
    # UNSET vs SET-BUT-WRONG are different jobs: one is an export a shell
    # never ran, the other is a typo in a line that did run. Reporting both
    # as '<missing/wrong>' sends the operator hunting for an export that is
    # already there in the wrong spelling. Comparison is exact, matching
    # the gate in the `ok` expression below -- no strip(), no casefolding.
    confirm_raw = os.environ.get("AEGIS_LIVE_CONFIRM")
    if confirm_raw is None:
        confirm_note = "UNSET"
    elif confirm_raw == "I_UNDERSTAND":
        confirm_note = "set"
    else:
        confirm_note = ("SET BUT WRONG — must be exactly 'I_UNDERSTAND' "
                        "(check quoting/case in the export)")
    step.say(f"AEGIS_LIVE_CONFIRM = {confirm_note}")

    armed_raw = os.environ.get("AEGIS_EXEC_ARMED")
    if armed_raw is None:
        armed_note = "UNSET"
    elif armed_raw.strip() == "1":
        armed_note = "set"
    else:
        armed_note = (f"SET BUT WRONG — must be '1', not {armed_raw!r} "
                      f"(an empty export counts as unset)")
    step.say(f"AEGIS_EXEC_ARMED = {armed_note} (the app must ALSO call "
             f"arm() in-process — verified when the app starts)")
    creds = _check_env_file()
    step.say(f"DELTA_API_KEY {'present' if creds['DELTA_API_KEY'] else 'MISSING'}, "
             f"DELTA_API_SECRET {'present' if creds['DELTA_API_SECRET'] else 'MISSING'} "
             f"(values never printed)")
    step.say(f"live symbol allowlist = {LIVE_SYMBOL_ALLOWLIST}")

    ok = (LIVE_ALLOWED
          and os.environ.get("AEGIS_EXEC_ENV", "").strip().lower() == "live"
          and os.environ.get("AEGIS_LIVE_CONFIRM", "") == "I_UNDERSTAND"
          and os.environ.get("AEGIS_EXEC_ARMED", "").strip() == "1"
          and all(creds.values()))
    step.status = PASS if ok else FAIL
    if not ok:
        step.say("=> FAIL: fix every item marked must/MISSING above. The app "
                 "would refuse the same keys at exactly these layers.")


def step_allowlist(step):
    """A signed live read proves the venue accepts this IP (allowlist OFF or
    including this host). Also re-verifies product ids/specs + latency."""
    try:
        from execution.config import resolve_environment

        resolve_environment("live")  # raises with a precise reason if gated
    except Exception as error:  # noqa: BLE001 - report, don't crash the report
        step.status = FAIL
        step.say(f"live environment will not resolve: {error}")
        step.say("=> FAIL: step 1 must pass before the venue can be queried.")
        return None

    from exchange.client import ExchangeClient
    from execution.live_state import _wallet_available_balance

    client = ExchangeClient()
    try:
        started = time.perf_counter()
        wallets = client.get_balances()
        latency_ms = (time.perf_counter() - started) * 1000.0
    except Exception as error:  # noqa: BLE001
        step.status = FAIL
        step.say(f"SIGNED live read FAILED: {error}")
        step.say("=> FAIL: either the live key is wrong, its Trading "
                 "permission is off at the venue, or an IP allowlist on the "
                 "key excludes this host. An allowlist that excludes this IP "
                 "fails exactly here — this check cannot distinguish the "
                 "three; fix all three candidates at the venue.")
        return None

    # get_balances() answers the full payload DICT (meta/success/
    # result); the reader wants the result ROWS. Passing the dict made
    # iteration yield string keys and crashed step 2 with
    # AttributeError — caught on the first run where the gate was open
    # and the keys were set (2026-10-18, preflight dry-run #2).
    rows = wallets.get("result") if isinstance(wallets, dict) else wallets
    usd = _wallet_available_balance(rows)
    step.say(f"signed authenticated read OK ({latency_ms:.0f} ms round trip) "
             f"— the venue accepts this key from this IP")
    step.say(f"live wallet available balance (USD preference): {usd:.2f}")

    # Product ids / specs / latency against the public endpoint.
    from tools.prod_product_probe import PRODUCTS_URL, fetch_products

    try:
        rows, prod_latency = fetch_products()
    except Exception as error:  # noqa: BLE001
        step.status = FAIL
        step.say(f"public products endpoint UNREACHABLE ({PRODUCTS_URL}): "
                 f"{error} — NOT a pass; ids/specs unverified.")
        return {"wallet_usd": usd, "unreachable": True}

    from execution.order_manager import PRODUCT_IDS

    venue = {row.get("symbol"): row for row in rows
             if isinstance(row, dict)
             and row.get("symbol") in set(DEFAULT_SYMBOLS)
             and row.get("contract_type") == "perpetual_futures"}
    mismatches = []
    for symbol in sorted(set(DEFAULT_SYMBOLS)):
        row = venue.get(symbol)
        expected = PRODUCT_IDS.get(symbol)
        if row is None:
            mismatches.append(f"{symbol}: not on prod /v2/products")
            continue
        if row.get("id") != expected:
            mismatches.append(
                f"{symbol}: prod id {row.get('id')} != PRODUCT_IDS={expected}")
        spec = get_spec(symbol)
        if spec is not None and row.get("tick_size") is not None:
            if not spec.validate_specs(row.get("contract_value"),
                                       row.get("tick_size")):
                mismatches.append(
                    f"{symbol}: contract spec differs from config.instruments")
    step.say(f"products probe: {len(venue)} roster products, "
             f"{prod_latency:.1f} ms latency")
    if mismatches:
        step.status = FAIL
        for item in mismatches:
            step.say(f"  MISMATCH {item}")
        step.say("=> FAIL: the hardcoded id/spec map disagrees with the "
                 "venue. Do not trade until resolved.")
    else:
        step.status = PASS
        step.say("every roster id + spec matches production")
    return {"wallet_usd": usd, "unreachable": False}


def step_book_flat(step):
    """The venue's own answer, three reads — a settled flat book, not the
    absence of exceptions. This tool never closes anything."""
    from exchange.client import ExchangeClient
    from execution.live_state import open_positions_reader

    client = ExchangeClient()
    read_positions = open_positions_reader(client)

    legs = None
    for attempt in range(1, FLAT_READS + 1):
        legs = read_positions()
        if legs is None:
            step.say(f"positions read attempt {attempt}: NO DATA "
                     f"(not the same as flat)")
        elif not legs:
            step.say(f"positions: venue reports 0 open legs "
                     f"(read {attempt} of {FLAT_READS})")
            break
        else:
            step.say(f"positions attempt {attempt}: "
                     f"{[(leg['symbol'], leg['side'], leg['quantity']) for leg in legs]}")
        if attempt < FLAT_READS:
            time.sleep(FLAT_SETTLE_S)

    orders = None
    try:
        orders = client.get_live_orders()
    except Exception as error:  # noqa: BLE001
        step.say(f"live-orders read FAILED: {error} (not the same as empty)")
    open_orders = orders if isinstance(orders, list) else (
        (orders or {}).get("result") if isinstance(orders, dict) else None)
    if isinstance(open_orders, list):
        step.say(f"resting orders: {len(open_orders)} "
                 f"{[o.get('id') for o in open_orders[:6]]}")
    else:
        step.say("resting orders: NO DATA (not the same as none)")

    # THREE states, not two. `legs is None` means the read FAILED; it is
    # neither "flat" nor "not flat". The old single branch printed
    # "the book is NOT provably flat" for all of them and then advised
    # closing legs -- advice about positions nobody had seen. On a live
    # account that is the wrong thing to say loudly.
    positions_known = isinstance(legs, list)
    orders_known = isinstance(open_orders, list)

    if positions_known and legs:
        step.status = FAIL
        step.say("=> FAIL: book is NOT FLAT — the venue answered and reports "
                 "open legs (listed above).")
        step.say("   Remedy: on TESTNET run `python -X utf8 -m "
                 "tools._p0_flatten`; on LIVE close the legs yourself "
                 "(reduce-only) or through the app, then re-run this step.")
        return
    if orders_known and open_orders:
        step.status = FAIL
        step.say("=> FAIL: book is NOT FLAT — the venue reports resting "
                 "orders (ids listed above).")
        step.say("   Remedy: cancel the resting orders at the venue or "
                 "through the app, then re-run this step.")
        return
    if positions_known and orders_known:
        step.status = PASS
        step.say("=> PASS: the venue reports a settled flat book with zero "
                 "resting orders.")
        return

    unread = [name for name, ok_read in (
        ("open positions", positions_known),
        ("resting orders", orders_known)) if not ok_read]
    step.status = FAIL
    step.say(f"=> FAIL: book state UNKNOWN — {' and '.join(unread)} could "
             f"not be read, so this run says nothing about whether the "
             f"account is flat.")
    step.say("   This is NOT 'flat' and it is NOT 'not flat'. Do not close "
             "anything on the strength of this line.")
    step.say("   Remedy: this step needs a signed read, so it cannot pass "
             "until step 2 does — no answer from the venue is never a pass.")


def step_kill_switch(step):
    """Resting state = file absent. Engaging/releasing is the operator's."""
    from execution.safety import AUDIT_PATH, EXECUTION_DIR, kill_switch_present

    if kill_switch_present():
        step.status = FAIL
        step.say(f"{KILL_SWITCH_PATH} is PRESENT — every non-cancel order "
                 f"would be refused before it reaches sizing. This is the "
                 f"HARD-STOP state, not the go-live state.")
        step.say("=> FAIL: release is an operator action by hand "
                 "(no file in this tree may delete it — "
                 "tests/test_watchdog_autohalt.py).")
        return
    step.say(f"{KILL_SWITCH_PATH}: absent (resting/go-live state)")

    try:
        EXECUTION_DIR.mkdir(parents=True, exist_ok=True)
        writable = os.access(EXECUTION_DIR, os.W_OK)
    except OSError:
        writable = False
    step.say(f"audit trail dir writable: {writable} (audit at {AUDIT_PATH})")
    step.say("engage (operator, any time): `touch data/execution/KILL_SWITCH` "
             "or GUI Ctrl+Alt+K / toolbar button. While engaged, cancels stay "
             "possible (cancel exemption, drill 2026-10-16) and the always-on "
             "scanner also stops — paper accrual pauses too.")
    step.say("drill record: docs/KILL_SWITCH_DRILL_2026_10_16.md — 14 checks "
             "PASS, venue-proven. One pass from the running desktop app "
             "(physical keypress with a resting order) remains the "
             "operator's before first funds.")
    step.status = PASS if writable else FAIL
    if not writable:
        step.say("=> FAIL: audit trail would not record the session.")


def main():
    print("GO-LIVE-DAY RUNBOOK — read-only, ordered, fail-closed")
    print(f"started {datetime.now(timezone.utc).isoformat(timespec='seconds')}")
    print("this tool places no order, cancels nothing, arms nothing, and "
          "never touches the kill-switch file")

    steps = [
        Step(1, "three-key activation state"),
        Step(2, "live-key allowlist check (signed read + products probe)"),
        Step(3, "book-flat re-check (venue's own answer, settled)"),
        Step(4, "kill-switch readiness (resting state + operator commands)"),
    ]
    handlers = [step_three_keys, step_allowlist, step_book_flat,
                step_kill_switch]
    extra = {}

    for step, handler in zip(steps, handlers):
        _heading(step)
        try:
            result = handler(step)
            if step.number == 2 and isinstance(result, dict):
                extra = result
        except Exception as error:  # noqa: BLE001 - a crash must be a FAIL
            step.status = FAIL
            step.say(f"unexpected error: {error!r}")

    print()
    print("=" * 74)
    print("SUMMARY")
    print("=" * 74)
    for step in steps:
        print(f"  step {step.number}  {step.status:4}  {step.name}")

    receipt = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "steps": [{"number": s.number, "name": s.name, "status": s.status,
                   "notes": s.notes} for s in steps],
        "wallet_usd": (extra or {}).get("wallet_usd"),
    }
    try:
        RECEIPT_PATH.parent.mkdir(parents=True, exist_ok=True)
        RECEIPT_PATH.write_text(json.dumps(receipt, indent=2),
                                encoding="utf-8")
        print(f"\nreceipt written: {RECEIPT_PATH}")
    except OSError as error:
        print(f"\nreceipt NOT written ({error}) — not a step failure")

    if (extra or {}).get("unreachable"):
        print("\nVERDICT: exit 2 — the venue was unreachable; nothing was "
              "verified against it. NOT a pass.")
        return 2
    if all(s.status == PASS for s in steps):
        print("\nVERDICT: exit 0 — every step PASS. The book is flat, the "
              "keys resolve, the venue accepts this host, and the kill "
              "switch is in its resting state. Remaining authority is the "
              "operator's: start the app with the same environment and "
              "keep Ctrl+Alt+K in reach.")
        return 0
    print("\nVERDICT: exit 1 — one or more steps FAILED (named above). "
          "Do not arm the app until every step reads PASS.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
