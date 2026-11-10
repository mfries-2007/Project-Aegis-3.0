"""Kill-the-process deadman drill — the Phase 12 gate from Phases.md Step C.

Step C requires: "deadman proven by killing the process with resting
orders." The rehearsal (tools/rehearse_testnet.py) proves the heartbeat
round-trips (create/ack/stop) and its footer names this as the manual
Phase 12 gate; this tool performs it end to end.

Protocol
--------
CHILD (armed, then hard-killed):
  1. resolve the testnet environment (refuses live),
  2. arm in-process (requires AEGIS_EXEC_ARMED=1 in the environment,
     set by the operator's shell -- this tool never sets it itself),
  3. place ONE deliberately unfillable resting limit order (buy at ~50%
     of market, on-tick, with a stop so the risk gate accepts it),
  4. create the venue heartbeat (action=cancel_orders, ttl=30,
     unhealthy_count=3, scoped to XRPUSD) and start the ack thread,
  5. write an atomic marker file with the order id + heartbeat id,
  6. sleep forever -- NO cancel, NO heartbeat disable.
  The parent then kills it (SIGKILL/TerminateProcess: untrappable,
  exactly a crash), so no cleanup code of ours ever runs.

PARENT:
  7. verify the order is resting at the venue BEFORE the kill,
  8. kill the child and wait for it,
  9. poll the venue until the orphaned order disappears (the venue's
     cancel_orders action fires on heartbeat inactivity -- "a few TTLs",
     measured 2026-10-17 and recorded in execution/deadman.py),
 10. on timeout: record FAIL and cancel the orphan by hand so the drill
     never leaves a resting order behind,
 11. disable the heartbeat (ttl=0) and write a receipt.

Usage:
    AEGIS_EXEC_ARMED=1 python -X utf8 -m tools.deadman_kill_drill

Exit 0 only when the venue -- and not our process -- cancelled the
orphaned order. Receipt: data/execution/deadman_kill_drill_receipt.json
"""

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from core.paths import PROJECT_ROOT

MARKER = PROJECT_ROOT / "data" / "execution" / "deadman_kill_drill_marker.json"
RECEIPT = PROJECT_ROOT / "data" / "execution" / "deadman_kill_drill_receipt.json"
CHILD_LOG = PROJECT_ROOT / "data" / "execution" / "deadman_kill_drill_child.log"

SYMBOL = "XRPUSD"
TTL = 30
POLL_SECONDS = 10
# 5 min default. Overridable because the venue's actual starvation
# latency is exactly what is unmeasured: 300s did NOT fire at
# unhealthy_count 3 OR 1 (two runs 2026-10-28), so a long window is
# itself the observation.
TIMEOUT_SECONDS = int(os.environ.get("AEGIS_DRILL_TIMEOUT_SECONDS", "300"))


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _child(marker_path: str, unhealthy_count=None):
    """Place a resting order, start the heartbeat, write the marker, sleep."""
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env", override=False)

    from config.instruments import get_spec
    from execution.deadman import DeadmanSwitch
    from execution.live_state import open_positions_reader
    from execution.order_manager import OrderManager, new_client_order_id
    from execution.risk_gate import RiskGate
    from execution.safety import ExecutionSafety
    from urllib.request import urlopen

    environment = None
    from execution.config import resolve_environment

    environment = resolve_environment("testnet")
    if environment.is_live:
        raise SystemExit("live environment resolved - refusing")

    safety = ExecutionSafety("deadman-kill-drill")
    safety.arm(reason="kill-the-process deadman drill (Phase 12 Step C)")

    manager = OrderManager(safety, env="testnet")
    gate = RiskGate()
    # Rehearsal constants: a generous fake balance, real positions.
    gate.load_state_from_balance(lambda: 1_000.0)
    manager.attach_risk_gate(gate)
    gate.attach_position_source(open_positions_reader(manager.client))

    with urlopen(f"{environment.base_url}/v2/tickers/{SYMBOL}", timeout=10) as r:
        payload = json.loads(r.read().decode("utf-8"))
    result = payload.get("result") or {}
    reference = None
    for key in ("close", "mark_price", "spot_price", "last_price"):
        if result.get(key):
            reference = float(result[key])
            break
    if reference is None:
        raise SystemExit(f"no reference price in ticker: {list(result)}")

    tick = get_spec(SYMBOL).tick_size

    def at_tick(value):
        return round(round(value / tick) * tick, 8)

    # ARM FIRST, THEN place the order. Measured 2026-10-28 (two failed
    # attempts): the venue cancels an order that rested BEFORE its
    # switch was registered -- cancellation_reason
    # "cancelled_due_to_deadman_switch_trigger" fired 2s after create.
    # Also: create() must be called exactly ONCE. Calling create() and
    # then start() (which creates again) reset the health state and the
    # venue tripped the switch immediately (audit: two deadman_create
    # rows at 12:22:59Z, cancel at 12:23:01Z).
    switch = DeadmanSwitch(
        safety, manager.client, interval_seconds=TTL, symbols=(SYMBOL,),
        unhealthy_count=unhealthy_count,
    )
    switch.start()          # create() once + ack thread (TTL/2 cadence)
    switch.acknowledge()    # one healthy ack BEFORE any order rests

    price = at_tick(reference * 0.5)          # unfillable: rests, never fills
    client_order_id = new_client_order_id(prefix="AEGIS-KILLDM")
    placed = manager.place_limit_order(
        SYMBOL, "BUY", lots=1, limit_price=price,
        entry=price, stop_loss=at_tick(price * 0.9),
        risk_per_trade_pct=0.01,
        client_order_id=client_order_id,
        context={"rehearsal": "deadman_kill_drill"},
    )
    order_id = placed.get("order_id")
    if not order_id:
        raise SystemExit(f"no order_id from placement: {placed!r}")

    # Child-side guard: give the venue 3s to prove the order RESTS under
    # an armed switch; if the switch swept it, fail loudly here instead
    # of letting the parent discover a vanished order.
    time.sleep(3)
    rows, _client = _venue_open_orders(manager._product_id(SYMBOL))
    if not [r for r in rows if str(r.get("id")) == str(order_id)]:
        raise SystemExit(
            f"order {order_id} did not rest under the armed switch "
            "(deadman sweep on arming?)"
        )

    marker = {
        "pid": os.getpid(),
        "order_id": order_id,
        "client_order_id": client_order_id,
        "heartbeat_id": switch.heartbeat_id,
        "product_id": manager._product_id(SYMBOL),
        "limit_price": price,
        "placed_at": _now(),
        "unhealthy_count": unhealthy_count,
    }
    tmp = marker_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(marker, fh)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, marker_path)

    # NO cleanup from here on: the parent kills us mid-heartbeat.
    while True:
        time.sleep(60)


def _venue_open_orders(product_id):
    """Read the product's resting orders through a testnet-pinned client."""
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env", override=False)
    from exchange.client import ExchangeClient
    from execution.config import resolve_environment

    environment = resolve_environment("testnet")
    client = ExchangeClient()
    client.base_url = environment.base_url
    client.api_key = environment.api_key
    client.api_secret = environment.api_secret
    payload = client.get("/v2/orders", params={"product_id": product_id}) or {}
    rows = payload.get("result") if isinstance(payload, dict) else payload
    if isinstance(rows, dict):
        rows = [rows]
    return [row for row in (rows or []) if isinstance(row, dict)], client


def _parent(marker_path: Path, unhealthy_count=None):
    timeline = []

    def note(stage, detail=None):
        entry = {"at": _now(), "stage": stage}
        if detail is not None:
            entry["detail"] = str(detail)[:400]
        timeline.append(entry)
        print(f"[{_now()}] {stage}" + (f" :: {detail}" if detail else ""))

    if marker_path.exists():
        marker_path.unlink()
    if RECEIPT.exists():
        RECEIPT.unlink()

    note("spawn_child",
         f"AEGIS_EXEC_ARMED={os.environ.get('AEGIS_EXEC_ARMED')!r} "
         f"unhealthy_count={unhealthy_count}")
    child_args = [sys.executable, "-X", "utf8", "-m", "tools.deadman_kill_drill",
                  "--child", str(marker_path)]
    if unhealthy_count is not None:
        child_args.append(f"--unhealthy-count={unhealthy_count}")
    with open(CHILD_LOG, "w", encoding="utf-8") as log:
        child = subprocess.Popen(
            child_args,
            cwd=str(PROJECT_ROOT),
            env={**os.environ},
            stdout=log,
            stderr=subprocess.STDOUT,
        )

    # 1. marker appears once the order rests AND the heartbeat is live.
    deadline = time.time() + 120
    while time.time() < deadline:
        if marker_path.exists():
            try:
                marker = json.loads(marker_path.read_text(encoding="utf-8"))
                break
            except json.JSONDecodeError:
                pass
        if child.poll() is not None:
            note("child_died_before_marker", f"exit={child.returncode}")
            note("child_log", CHILD_LOG.read_text(encoding="utf-8")[-800:])
            _write_receipt(timeline, "FAIL", "child died before writing marker")
            return 1
        time.sleep(1)
    else:
        note("marker_timeout")
        child.kill()
        child.wait()
        _write_receipt(timeline, "FAIL", "no marker within 120s")
        return 1

    note("marker_written", json.dumps(marker))
    product_id = marker["product_id"]
    order_id = marker["order_id"]

    # 2. resting BEFORE the kill -- the drill must start with a live order.
    rows, client = _venue_open_orders(product_id)
    before = [r for r in rows if str(r.get("id")) == str(order_id)]
    if not before:
        note("pre_kill_check", f"order {order_id} NOT resting: {rows!r}")
        _cleanup(child, marker)
        _write_receipt(timeline, "FAIL", "order not resting before kill")
        return 1
    note("pre_kill_resting", f"order_id={order_id} state={before[0].get('state')}")

    # 3. KILL: untrappable, no cleanup of ours can run in the child.
    killed_at = time.time()
    child.kill()          # SIGKILL on POSIX, TerminateProcess on Windows
    child.wait(timeout=30)
    note("child_killed", f"pid={child.pid} exit={child.returncode}")

    # 4. the venue must cancel the orphan, not us.
    verdict = "FAIL"
    cancel_seen_at = None
    while time.time() - killed_at < TIMEOUT_SECONDS:
        time.sleep(POLL_SECONDS)
        rows, client = _venue_open_orders(product_id)
        still = [r for r in rows if str(r.get("id")) == str(order_id)]
        elapsed = round(time.time() - killed_at, 1)
        if not still:
            cancel_seen_at = elapsed
            verdict = "PASS"
            note("venue_cancelled", f"order gone after {elapsed}s (no process of ours ran)")
            break
        note("poll", f"still resting after {elapsed}s")

    if verdict == "FAIL":
        note("timeout", f"order still resting after {TIMEOUT_SECONDS}s - cancelling by hand")
        from dotenv import load_dotenv

        load_dotenv(PROJECT_ROOT / ".env", override=False)
        from execution.safety import ExecutionSafety

        safety = ExecutionSafety("deadman-kill-drill-cleanup")
        safety.arm(reason="drill timeout cleanup: cancel the orphan")
        from execution.order_manager import OrderManager

        manager = OrderManager(safety, env="testnet", client=client)
        try:
            manager.cancel_order(SYMBOL, order_id, context={"via": "drill_cleanup"})
            note("cleanup_cancel", "orphan cancelled by hand")
        except Exception as error:  # noqa: BLE001 - report, never mask
            note("cleanup_cancel_failed", repr(error))

    # 5. disable our heartbeat (ttl=0) so the venue stops health-checking.
    try:
        client.post("/v2/heartbeat",
                    body={"ttl": 0, "heartbeat_id": marker["heartbeat_id"]})
        note("heartbeat_disabled", marker["heartbeat_id"])
    except Exception as error:  # noqa: BLE001
        note("heartbeat_disable_failed", repr(error))

    _write_receipt(
        timeline,
        verdict,
        f"venue cancelled the orphan {cancel_seen_at}s after the kill"
        if verdict == "PASS" else "venue never cancelled the orphan",
        extra={"marker": marker, "cancel_after_seconds": cancel_seen_at},
    )
    return 0 if verdict == "PASS" else 1


def _cleanup(child, marker):
    if child.poll() is None:
        child.kill()
        child.wait(timeout=30)


def _write_receipt(timeline, verdict, summary, extra=None):
    payload = {
        "drill": "kill-the-process deadman (Phase 12 Step C gate)",
        "at": _now(),
        "verdict": verdict,
        "summary": summary,
        "timeline": timeline,
        **(extra or {}),
    }
    tmp = RECEIPT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, RECEIPT)
    print(f"\n{verdict}: {summary}\nreceipt: {RECEIPT}")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    count = None
    for arg in argv:
        if arg.startswith("--unhealthy-count="):
            count = int(arg.split("=", 1)[1])
    if argv and argv[0] == "--child":
        _child(argv[1], unhealthy_count=count)
        return 0
    return _parent(MARKER, unhealthy_count=count)


if __name__ == "__main__":
    sys.exit(main())
