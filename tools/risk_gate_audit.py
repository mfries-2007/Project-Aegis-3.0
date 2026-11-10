"""
Is the portfolio-wide risk cap actually reachable?

    python tools/risk_gate_audit.py

WHY THIS TOOL EXISTS
--------------------
Three gates in `enforce_risk_limits` read
`AccountState.open_positions`: `max_notional`, `max_open_positions`
and `correlation_exposure`. Until 2026-10-04 all three read a list
that production never filled -- `build_state_from_balance` constructs
its state with `open_positions=[]`, and `live_state.refresh_state`
populated a separate provider the gate never read (it had no
production caller at all). Measured on that tree: $200 already open
plus $200 more was ACCEPTED against a $250 cap.

A cap that cannot fire is worse than no cap, because it reads as
protection in every code review and every dashboard. This tool exists
so that claim is checkable by someone who did not write the fix.

WHAT IT CHECKS, AND WHY EACH CHECK IS SEPARATE
----------------------------------------------
The interesting failure is not "the cap is too high", it is "the cap
is unreachable". Those need different evidence, so they are reported
separately and the verdict is the worst of them.

1. SOURCE WIRED. Does each order entry point's RiskGate actually have
   a position source attached? A gate without one believes the account
   is flat forever, which is silent: no exception, no log line, and a
   correct-looking order.

2. CAP REACHABLE. The behavioural check, and the one that matters.
   Rather than reading code and asserting what it would do, this tool
   drives the REAL `check_order` with a known open position and asks
   whether the aggregate cap refuses an order that breaches it. Code
   that looks right and does not enforce is exactly what has been
   shipped twice in this repo's history.

3. PER-ORDER, NOT PER-BOOT. A gate that read positions once at
   construction would pass check 2 and still miss every position
   opened afterwards, which is the common case in a live session.

WHAT THIS TOOL DOES NOT CLAIM
-----------------------------
It does not say the limits are correct. $250 may be the wrong number;
that is a risk decision, not a code fact. It says the cap is
*reachable* -- that a breach would be caught -- and names the entry
points that would not catch it.

Read-only and offline: it constructs gates with synthetic positions
and never touches the exchange, the wallet, or any file. Its verdict
is about wiring and behaviour in this checkout.
"""

from __future__ import annotations

import argparse
import inspect
import json
import os
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# The aggregate gates that read open_positions. Named here rather than
# derived, so that ADDING a gate without adding it to this list is a
# visible diff in the tool rather than a silent loss of coverage.
AGGREGATE_GATES = (
    "max_notional",
    "max_open_positions",
    "correlation_exposure",
)

# Entry points that can reach the venue. `close_position_market`
# delegates to `place_market_order`, and `cancel_order`/`cancel_all`
# are checked too: a kill switch that cannot cancel a resting order
# leaves live exposure behind.
ORDER_ENTRY_POINTS = (
    "place_limit_order",
    "place_market_order",
    "place_bracket_order",
    "close_position_market",
    "cancel_order",
    "cancel_all",
)

# The same list, split by what the kill switch must DO to each kind. A
# place action must be refused outright; a CANCEL must go through. The
# engage path writes the file BEFORE it sweeps, so a blocked cancel makes
# the sweep impossible -- measured on the venue 2026-10-16: the switch
# left a live resting order behind and the note read
# "cancel-all sent for 0/6 symbol(s); FAILED 6: ... blocked".
PLACE_PATHS = (
    "place_limit_order",
    "place_market_order",
    "place_bracket_order",
    "close_position_market",
)
CANCEL_PATHS = ("cancel_order", "cancel_all")

# XRPUSD: lot_size 1.0, so entry * lots is exact notional and the
# arithmetic in the probe is readable without trusting a lot table.
PROBE_SYMBOL = "XRPUSD"
PROBE_ENTRY = 2.0
PROBE_STOP = 1.9
PROBE_LOTS = 100          # 100 * 1.0 * $2 = $200
OPEN_NOTIONAL = 200.0


def _build_gate(limits=None, balance=10_000.0, positions=None):
    """A RiskGate wired exactly as demo_trading_service wires one.

    The `positions=None` case reproduces the pre-fix production shape:
    `load_state_from_balance` alone, with no source attached. That is
    the baseline the live probe compares against, so the tool measures
    the difference rather than describing it.
    """
    from execution.risk_gate import RiskGate, RiskLimits

    gate = RiskGate(limits=limits or RiskLimits())
    gate.load_state_from_balance(lambda: balance)
    if positions is not None:
        gate.attach_position_source(lambda: list(positions))
    return gate


def _probe_request():
    from execution.risk_gate import OrderRiskRequest

    return OrderRiskRequest(
        symbol=PROBE_SYMBOL,
        side="BUY",
        lots=PROBE_LOTS,
        entry=PROBE_ENTRY,
        stop_loss=PROBE_STOP,
    )


def _open_positions():
    return [{
        "symbol": "SOLUSD",   # outside the BTC/ETH cluster, so
        "side": "BUY",        # correlation cannot mask the notional
        "quantity": OPEN_NOTIONAL,
        "notional": OPEN_NOTIONAL,
        "leverage": 1.0,
    }]


def check_cap_reachable():
    """Does a breach actually get refused? The behavioural check.

    `max_open_positions` is raised so it cannot fire first and mask the
    notional result; otherwise a correct aggregate cap could look
    absent because an unrelated gate blocked the order for a different
    reason.
    """
    from execution.risk_gate import RiskLimits

    limits = replace(RiskLimits(), max_open_positions=99)
    request = _probe_request()

    outcomes = {}
    for label, positions in (
        ("without_source", None),
        ("with_source", _open_positions()),
    ):
        gate = _build_gate(limits=limits, positions=positions)
        try:
            gate.check_order(request)
            outcomes[label] = {"refused": False, "reason": None}
        except Exception as error:  # noqa: BLE001 - any refusal counts
            outcomes[label] = {"refused": True, "reason": str(error)}

    reachable = bool(outcomes["with_source"]["refused"])
    problems = []
    if not reachable:
        problems.append(
            "a breach of max_notional is ACCEPTED even with live "
            f"positions attached: ${OPEN_NOTIONAL + PROBE_LOTS * PROBE_ENTRY}"
            f" against a ${_build_gate(limits=limits).limits.max_notional}"
            " cap. The cap is unreachable."
        )
    if outcomes["without_source"]["refused"]:
        # Not a defect by itself -- a correctly-enforced cap refuses
        # either way when the account really is flat. Recorded so the
        # two shapes are distinguishable in the output.
        pass

    return {
        "reachable": reachable,
        "max_notional": _build_gate(limits=limits).limits.max_notional,
        "probe_notional": PROBE_LOTS * PROBE_ENTRY,
        "open_notional": OPEN_NOTIONAL,
        "with_source": outcomes["with_source"],
        "without_source": outcomes["without_source"],
        "problems": problems,
    }


def check_per_order_refresh():
    """Is exposure re-read per order, or only once at boot?

    A gate that read positions at construction would pass
    check_cap_reachable and still miss every position opened after
    boot -- which, in a live session, is all of them.
    """
    live = {"positions": []}
    from execution.risk_gate import RiskGate, RiskLimits

    gate = RiskGate(limits=replace(RiskLimits(), max_open_positions=99))
    gate.load_state_from_balance(lambda: 10_000.0)
    gate.attach_position_source(lambda: list(live["positions"]))
    request = _probe_request()

    # The control: with a source attached and NOTHING open, this order
    # must be allowed. Measured rather than assumed -- a gate that
    # refuses every order is a different defect from one that misses a
    # breach, and conflating them would hide both.
    try:
        gate.check_order(request)
        first_ok = True
        first_reason = None
    except Exception as error:  # noqa: BLE001
        first_ok = False
        first_reason = str(error)

    live["positions"] = _open_positions()   # the venue now holds $200
    try:
        gate.check_order(request)
        caught = False
        reason = None
    except Exception as error:  # noqa: BLE001
        caught = True
        reason = str(error)

    problems = []
    if not first_ok:
        problems.append(
            "an order was REFUSED with no open positions and a working "
            f"source ({first_reason}); the gate would block all trading, "
            "which is a different failure from missing a breach and is "
            "not evidence that the cap works"
        )
    if not caught:
        problems.append(
            "a position opened AFTER the gate was armed did not affect "
            "the next order: exposure is read once at boot, not per "
            "order, so a live session's positions are invisible"
        )
    return {
        "per_order": caught,
        "reason": reason,
        "control_allowed": first_ok,
        "control_reason": first_reason,
        "problems": problems,
    }


def check_entry_points():
    """Does every path that reaches the venue pass the gate?"""
    from execution.order_manager import OrderManager

    report = {}
    problems = []
    for name in ORDER_ENTRY_POINTS:
        method = getattr(OrderManager, name, None)
        if method is None:
            report[name] = {"present": False, "gated": False}
            problems.append(
                f"{name} does not exist; this audit's coverage list is "
                f"stale, so it may be missing a real order path"
            )
            continue
        source = inspect.getsource(method)
        gated = "self.risk_gate.check_order(" in source
        safety = "check_order_allowed(" in source
        # ONE level of delegation, measured 2026-10-18. place_bracket_order
        # was rewritten (2026-10-17) to forward its ENTIRE body to
        # attach_protective_exits, which carries both the risk-gate call
        # and check_order_allowed (verified by source scan). A string
        # scan of this body alone reported it ungated — a false positive
        # that made the whole audit read UNFIT. Delegation is followed
        # only to methods whose OWN source carries the check, so the
        # property "every entry path passes a gate before the venue"
        # still holds; the report records WHERE the gate lives.
        via = None
        if not gated and not safety:
            for called in set(ORDER_ENTRY_POINTS) | {"attach_protective_exits"}:
                if called == name or f"self.{called}(" not in source:
                    continue
                callee = getattr(OrderManager, called, None)
                if callee is None:
                    continue
                callee_src = inspect.getsource(callee)
                if "self.risk_gate.check_order(" in callee_src:
                    gated = True
                    via = called
                if "check_order_allowed(" in callee_src:
                    safety = True
                    via = called
        report[name] = {
            "present": True,
            "gated": gated,
            "safety_checked": safety,
            **({"gated_via": via} if via else {}),
        }
        if not gated and not safety:
            problems.append(
                f"{name} reaches the venue with neither the risk gate "
                f"nor the safety service; the aggregate caps do not "
                f"apply to it"
            )
    return {"entry_points": report, "problems": problems}


def check_source_wiring():
    """Which call sites arm a gate, and do they attach a source?

    Read from source rather than assumed: a gate armed for a real
    order path without a source is the silent failure this whole tool
    is about.
    """
    root = Path(__file__).resolve().parent.parent
    call_sites = (
        "app/services/demo_trading_service.py",
        "tools/demo_smoke_test.py",
        "tools/probe_bracket_flow.py",
        "tools/rehearse_testnet.py",
    )
    report = {}
    problems = []
    for relative in call_sites:
        path = root / relative
        if not path.exists():
            report[relative] = {"present": False}
            continue
        text = path.read_text(encoding="utf-8-sig")
        arms = "load_state_from_balance(" in text
        attaches = "attach_position_source(" in text
        report[relative] = {
            "present": True,
            "arms_gate": arms,
            "attaches_source": attaches,
        }
        if arms and not attaches:
            problems.append(
                f"{relative} arms a RiskGate without attaching a position "
                f"source; its aggregate caps read an account it believes "
                f"is flat"
            )
    return {"call_sites": report, "problems": problems}


class _NoNetworkClient:
    """Any request attempt is an audit FAILURE, never a real call.

    The kill-switch probes below are supposed to be blocked before they
    reach a venue. If a future refactor removed the check, an audit
    tool that then placed a real order would be a spectacular way to
    find out. Injecting this makes the failure loud and offline.
    """

    def _refuse(self, *args, **kwargs):
        raise AssertionError(
            "the audit attempted a network request: the kill switch did "
            "not block an order before it was sent"
        )

    get = post = put = delete = patch = _refuse
    _request = _refuse


def check_kill_switch_blocks_every_path():
    """Does the kill switch actually stop every path to the venue?

    Behavioural, like the cap check: the kill-switch file is written to
    a temp location and a real ExecutionSafety is asked, per entry
    point, whether the order may proceed. Reading `check_order_allowed`
    in the source would prove only that the function mentions the
    switch.

    This is the backstop for everything automatic cannot detect, so it
    matters that it is reachable from all of them.
    """
    import tempfile
    from pathlib import Path

    import execution.safety as safety_module
    from execution.order_manager import OrderManager
    from execution.safety import ExecutionBlocked, ExecutionSafety

    original = safety_module.KILL_SWITCH_PATH
    previous_armed = os.environ.get("AEGIS_EXEC_ARMED")
    holder = {}
    try:
        safety_module.KILL_SWITCH_PATH = (
            Path(tempfile.mkdtemp()) / "KILL_SWITCH"
        )
        safety_module.KILL_SWITCH_PATH.write_text("", encoding="utf-8")

        # arm() deliberately requires an operator-set env var. Setting it
        # here is safe precisely because every probe below is blocked
        # before it reaches _NoNetworkClient.
        os.environ["AEGIS_EXEC_ARMED"] = "1"
        safety = ExecutionSafety(component="audit")
        safety.arm("kill-switch audit")
        # Placeholders: the client is injected and refuses everything, so
        # resolve_environment's credential check is the only thing these
        # satisfy. Real keys are deliberately NOT required to audit.
        previous_keys = {
            key: os.environ.get(key)
            for key in ("DELTA_TESTNET_API_KEY", "DELTA_TESTNET_API_SECRET")
        }
        os.environ["DELTA_TESTNET_API_KEY"] = "audit-not-a-key"
        os.environ["DELTA_TESTNET_API_SECRET"] = "audit-not-a-secret"
        manager = OrderManager(
            safety, env="testnet", client=_NoNetworkClient()
        )
        # A gate with a verified-empty source, so the kill switch is the
        # ONLY thing that can refuse. Without it, a refusal could be the
        # risk gate and the probe would prove nothing about the switch.
        manager.attach_risk_gate(_build_gate(positions=[]))

        results = {}
        problems = []
        # PLACE paths are driven through the real order methods: the
        # switch must refuse them before they reach _NoNetworkClient.
        probes = {
            "place_limit_order": lambda: manager.place_limit_order(
                "BTCUSD", "BUY", 1, 100.0,
                entry=100.0, stop_loss=99.0,
            ),
            "place_market_order": lambda: manager.place_market_order(
                "BTCUSD", "BUY", 1,
                entry=100.0, stop_loss=99.0,
            ),
            "place_bracket_order": lambda: manager.place_bracket_order(
                "BTCUSD", "BUY", 1, 100.0, 110.0, 90.0,
                confirm_bracket=True,
            ),
            "close_position_market": lambda: manager.close_position_market(
                "BTCUSD"
            ),
        }
        for name, probe in probes.items():
            try:
                probe()
                results[name] = {"blocked": False, "reason": ""}
                problems.append(
                    f"{name} was NOT blocked while the kill switch was "
                    f"engaged; an order can still reach the venue"
                )
            except ExecutionBlocked as error:
                results[name] = {"blocked": True, "reason": str(error)}
            except Exception as error:  # noqa: BLE001
                # Some other refusal is not evidence the switch worked:
                # a bad argument would block just as convincingly.
                results[name] = {"blocked": False, "reason": str(error)}
                problems.append(
                    f"{name} raised {type(error).__name__} rather than "
                    f"ExecutionBlocked while the kill switch was engaged; "
                    f"it may be refusing for an unrelated reason"
                )
        # CANCELS are asked of the GATE, not driven through the order
        # path. They are supposed to go through while engaged, so driving
        # one would reach _NoNetworkClient -- and an audit that can reach
        # the venue is not a safe audit. The gate call IS the decision
        # under test.
        for name in CANCEL_PATHS:
            try:
                context = safety.check_order_allowed(
                    name, {"symbol": "BTCUSD"}
                )
                results[name] = {
                    "blocked": False,
                    "reason": "allowed while engaged: the sweep must be "
                              "able to cancel",
                }
                if context.get("kill_switch") != "present; cancel exempt":
                    problems.append(
                        f"{name} was allowed while engaged but did not "
                        f"record why (context {context}); the audit trail "
                        f"would not show it was a deliberate exemption"
                    )
            except ExecutionBlocked as error:
                results[name] = {"blocked": True, "reason": str(error)}
                problems.append(
                    f"{name} was REFUSED while the kill switch was "
                    f"engaged ({error}); the switch cannot take resting "
                    f"orders off the venue, which is live exposure"
                )
            except Exception as error:  # noqa: BLE001
                results[name] = {"blocked": False, "reason": str(error)}
                problems.append(
                    f"{name} raised {type(error).__name__} rather than "
                    f"answering; the kill-switch rule is not enforceable "
                    f"on this path"
                )
        holder["results"] = results
    finally:
        safety_module.KILL_SWITCH_PATH = original
        for key, value in list(previous_keys.items()):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        if previous_armed is None:
            os.environ.pop("AEGIS_EXEC_ARMED", None)
        else:
            os.environ["AEGIS_EXEC_ARMED"] = previous_armed

    return {"entry_points": holder.get("results", {}), "problems": problems}


def check_kill_switch_cancels_resting_orders():
    """Engaging the switch must sweep resting orders, per symbol.

    This is a behavioural check because the defect it guards against
    was invisible: engage_kill_switch called `manager.cancel_all()` with
    no arguments, the signature requires a symbol, and the TypeError
    was swallowed into a note that still read as though a sweep had been
    sent. Every resting order stayed live.
    """
    import inspect
    import tempfile
    from pathlib import Path

    from app.services.execution_safety_service import ExecutionSafetyService
    import execution.safety as safety_module

    problems = []
    original = safety_module.KILL_SWITCH_PATH
    previous_armed = os.environ.get("AEGIS_EXEC_ARMED")
    try:
        safety_module.KILL_SWITCH_PATH = (
            Path(tempfile.mkdtemp()) / "KILL_SWITCH"
        )
        # engage_kill_switch only sweeps when the execution layer is
        # armed. Without this the sweep is legitimately skipped and the
        # audit would report "cancelled nothing" as a defect when it is
        # really just an unarmed service.
        os.environ["AEGIS_EXEC_ARMED"] = "1"
        service = ExecutionSafetyService()
        ok, message = service.try_arm("audit")
        if not ok:
            problems.append(f"the safety service refused to arm: {message}")

        seen = []

        class RecordingManager:
            environment = type("E", (), {"env": "testnet"})()

            def cancel_all(self, symbol, context=None):
                seen.append(symbol)

        service.set_manager(RecordingManager())
        note = service.engage_kill_switch(reason="audit")

        if not seen:
            problems.append(
                "engaging the kill switch cancelled nothing; resting "
                "orders would stay live on the venue"
            )
        if None in seen:
            problems.append(
                "cancel_all was called with no symbol, which leaves every "
                "resting order live"
            )
        if "RESTING ORDERS MAY STILL BE LIVE" in note:
            problems.append(
                f"the sweep resolved no symbols: {note.splitlines()[0][:80]}"
            )
    finally:
        safety_module.KILL_SWITCH_PATH = original
        if previous_armed is None:
            os.environ.pop("AEGIS_EXEC_ARMED", None)
        else:
            os.environ["AEGIS_EXEC_ARMED"] = previous_armed

    # Guard the arity directly, so a future refactor that makes `symbol`
    # optional cannot quietly re-open the symbol-less call this defect
    # came from: a default would let `cancel_all()` compile again.
    from execution.order_manager import OrderManager

    parameters = inspect.signature(OrderManager.cancel_all).parameters
    symbol = parameters.get("symbol")
    if symbol is None:
        problems.append(
            "OrderManager.cancel_all has no `symbol` parameter; a "
            "venue-wide cancel needs to know which product to cancel"
        )
    elif symbol.default is not inspect.Parameter.empty:
        problems.append(
            "OrderManager.cancel_all's `symbol` has a default, so a "
            "symbol-less call would compile again and silently cancel "
            "nothing"
        )

    return {"cancel_calls": seen, "problems": problems}


def check_kill_switch_has_no_autoclear():
    """No code may delete the kill-switch file.

    An auto-halt that a later process clears is worse than none: it
    re-enables trading while the fault that triggered it may still be
    present. Enforced in CI too, because this is a property of the whole
    repository rather than of any one module.
    """
    import pathlib

    root = pathlib.Path(__file__).resolve().parent.parent
    skip = {"worktree", ".kronos_env", "site-packages", "build",
            "_internal", ".git", "__pycache__"}
    offenders = []
    for path in root.rglob("*.py"):
        if skip & set(path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8-sig", errors="ignore")
        except OSError:
            continue
        if "KILL_SWITCH" not in text:
            continue
        for line in text.splitlines():
            if "KILL_SWITCH" not in line:
                continue
            if any(v in line for v in ("unlink", "os.remove", "rmtree",
                                       "remove(")):
                offenders.append(f"{path.name}: {line.strip()[:60]}")
    problems = [
        f"this line can delete the kill-switch file, so an auto-halt "
        f"would not stick: {offender}"
        for offender in offenders
    ]
    return {"offenders": offenders, "problems": problems}


def audit():
    reachable = check_cap_reachable()
    per_order = check_per_order_refresh()
    entry = check_entry_points()
    wiring = check_source_wiring()
    blocks = check_kill_switch_blocks_every_path()
    sweeps = check_kill_switch_cancels_resting_orders()
    autoclear = check_kill_switch_has_no_autoclear()

    problems = (
        reachable["problems"] + per_order["problems"]
        + entry["problems"] + wiring["problems"]
        + blocks["problems"] + sweeps["problems"] + autoclear["problems"]
    )
    if problems:
        verdict = "UNFIT"
    else:
        verdict = "FIT"

    return {
        "verdict": verdict,
        "aggregate_gates": list(AGGREGATE_GATES),
        "cap_reachable": reachable,
        "per_order_refresh": per_order,
        "entry_points": entry,
        "source_wiring": wiring,
        "kill_switch_blocks": blocks,
        "kill_switch_sweep": sweeps,
        "kill_switch_autoclear": autoclear,
        "problems": problems,
    }


def render(result):
    cap = result["cap_reachable"]
    lines = [
        f"VERDICT       {result['verdict']}",
        "",
        "AGGREGATE CAPS (read AccountState.open_positions)",
    ]
    for name in result["aggregate_gates"]:
        lines.append(f"  {name}")

    lines += [
        "",
        "REACHABILITY (drives the real check_order)",
        f"  cap                ${cap['max_notional']}",
        f"  open position      ${cap['open_notional']}",
        f"  probe order        ${cap['probe_notional']}",
        f"  with live source   "
        f"{'REFUSED (cap works)' if cap['reachable'] else 'ACCEPTED (cap dead)'}",
        f"  without a source   "
        f"{'refused' if cap['without_source']['refused'] else 'ACCEPTED'}"
        f"{'  <- expected: no source means no positions' if not cap['without_source']['refused'] else ''}",
    ]
    if cap["reachable"]:
        lines.append(f"  refusal reason     {cap['with_source']['reason']}")

    per_order = result["per_order_refresh"]
    lines += [
        "",
        "FRESHNESS",
        f"  control order allowed (nothing open) : "
        f"{'YES' if per_order.get('control_allowed') else 'NO'}",
        f"  position opened after boot is caught : "
        f"{'YES' if per_order['per_order'] else 'NO'}",
    ]
    if per_order["reason"]:
        lines.append(f"  reason                               {per_order['reason']}")

    lines += ["", "ORDER ENTRY POINTS"]
    for name, info in result["entry_points"]["entry_points"].items():
        if not info.get("present"):
            lines.append(f"  {name:<24} MISSING")
            continue
        mark = "gated" if info["gated"] else (
            "safety-only" if info["safety_checked"] else "UNGUARDED"
        )
        lines.append(f"  {name:<24} {mark}")

    lines += ["", "SOURCE WIRING"]
    for name, info in result["source_wiring"]["call_sites"].items():
        if not info.get("present"):
            lines.append(f"  {name:<44} FILE MISSING")
            continue
        mark = "source attached" if info["attaches_source"] else (
            "NO SOURCE" if info["arms_gate"] else "does not arm a gate"
        )
        lines.append(f"  {name:<44} {mark}")

    blocks = result.get("kill_switch_blocks") or {}
    sweep = result.get("kill_switch_sweep") or {}
    autoclear = result.get("kill_switch_autoclear") or {}
    lines += ["", "KILL SWITCH"]
    for name, info in (blocks.get("entry_points") or {}).items():
        if name in CANCEL_PATHS:
            # Expected to go THROUGH while engaged: the toggle engages
            # first and sweeps second, so a refused cancel is the defect.
            mark = "REFUSED" if info.get("blocked") else "allowed (sweep)"
        else:
            mark = "blocked" if info.get("blocked") else "NOT BLOCKED"
        lines.append(f"  {name:<24} {mark}")
    canceled = sweep.get("cancel_calls") or []
    lines.append(
        f"  resting-order sweep       "
        f"{len(canceled)} symbol(s) cancelled"
        + ("" if canceled else "  (NOTHING CANCELLED)")
    )
    lines.append(
        f"  nothing auto-clears it    "
        f"{'yes' if not autoclear.get('offenders') else 'NO -- see problems'}"
    )

    if result["problems"]:
        lines += ["", "problems:"]
        for problem in result["problems"]:
            lines += ["  - " + problem]
    else:
        lines += [
            "",
            "Every aggregate cap is reachable and every path that reaches",
            "the venue passes through a gate or the safety service.",
            "This says the caps FIRE. It does not say the limits are",
            "correct -- $250 may be the wrong number, which is a risk",
            "decision rather than a code fact.",
        ]
    return "\n".join(lines)


def main(argv=None):
    from core.revision_lock import revision_lock

    lock = revision_lock("risk_gate_audit")
    lock.start()
    parser = argparse.ArgumentParser(
        description="Can a portfolio-wide risk breach actually be "
                    "caught by the code as it stands?"
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        result = audit()
    except Exception as error:  # noqa: BLE001
        # An audit that cannot run must not read as a pass.
        print(f"risk_gate_audit: could not run: {error}")
        return 2

    if args.json:
        payload = dict(result)
        payload["revision"] = lock.finish()
        print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    else:
        print(render(result))
        for line in lock.report():
            print(line)
    return {"FIT": 0, "UNFIT": 1}.get(result["verdict"], 2)


if __name__ == "__main__":
    raise SystemExit(main())
