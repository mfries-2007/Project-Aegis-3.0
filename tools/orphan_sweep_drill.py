"""Orphan-sweep drill -- Phase-12 Step C, the relaunch half.

WHAT THIS PROVES
----------------
`docs/Phases.md` Step C requires the property "deadman proven by
killing the process with resting orders". The exchange-side deadman
was measured NOT to deliver it (2026-10-28: a resting order outlived
2h of ack starvation -- `execution/deadman.py` findings 1-3), so the
property now rests on the process-side chain, and this drill is the
end-to-end proof of THAT chain:

  1. a process places a resting AEGIS order and DIES (child exits
     with the order still resting -- no cleanup of ours can run);
  2. the next armed process starts (parent, standing in for the
     watchdog relaunch + autostart);
  3. `execution/recovery_sweep.sweep_startup_orphans` cancels the
     orphan at arm time;
  4. the venue's own re-read shows it gone.

PASS requires the re-read, not the send: "sent" is not "cancelled".

Run:  AEGIS_EXEC_ARMED=1 python -X utf8 -m tools.orphan_sweep_drill
Receipt: data/execution/orphan_sweep_drill_receipt.json (the same
pattern as the deadman drill's receipt).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from core.paths import PROJECT_ROOT

MARKER = PROJECT_ROOT / "data" / "execution" / "orphan_sweep_drill_marker.json"
RECEIPT = PROJECT_ROOT / "data" / "execution" / "orphan_sweep_drill_receipt.json"
CHILD_LOG = PROJECT_ROOT / "data" / "reports" / "orphan_sweep_drill_child.log"
SYMBOL = "XRPUSD"


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _note(timeline, stage, detail=None):
    entry = {"at": _now(), "stage": stage}
    if detail is not None:
        entry["detail"] = detail
    timeline.append(entry)
    print(f"[{entry['at']}] {stage}" + (f" :: {detail}" if detail else ""),
          flush=True)


def _write_receipt(timeline, verdict, reason):
    payload = {"verdict": verdict, "reason": reason,
               "timeline": timeline, "written_at": _now()}
    tmp = RECEIPT.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, RECEIPT)
    print(f"\nVERDICT: {verdict} -- {reason}", flush=True)


def _child():
    """Place one resting, unfillable AEGIS order; write marker; EXIT.

    Exiting (not sleeping) is the point: the process is simply gone,
    exactly like the crash the watchdog relaunches from.
    """
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env", override=False)

    from config.instruments import get_spec
    from execution.config import resolve_environment
    from execution.live_state import open_positions_reader
    from execution.order_manager import OrderManager, new_client_order_id
    from execution.risk_gate import RiskGate
    from execution.safety import ExecutionSafety
    from urllib.request import urlopen

    environment = resolve_environment("testnet")
    if environment.is_live:
        raise SystemExit("live environment resolved - refusing")

    safety = ExecutionSafety("orphan-sweep-drill-child")
    safety.arm(reason="orphan-sweep drill child (Phase 12 Step C)")

    manager = OrderManager(safety, env="testnet")
    gate = RiskGate()
    gate.load_state_from_balance(lambda: 1_000.0)
    manager.attach_risk_gate(gate)
    gate.attach_position_source(open_positions_reader(manager.client))

    with urlopen(f"{environment.base_url}/v2/tickers/{SYMBOL}",
                 timeout=10) as r:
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

    price = at_tick(reference * 0.5)          # unfillable: rests, never fills
    client_order_id = new_client_order_id(prefix="AEGIS-ORPHSW")
    placed = manager.place_limit_order(
        SYMBOL, "BUY", lots=1, limit_price=price,
        entry=price, stop_loss=at_tick(price * 0.9),
        risk_per_trade_pct=0.01,
        client_order_id=client_order_id,
        context={"rehearsal": "orphan_sweep_drill"},
    )
    order_id = placed.get("order_id")
    if not order_id:
        raise SystemExit(f"no order_id from placement: {placed!r}")

    marker = {
        "pid": os.getpid(),
        "order_id": order_id,
        "client_order_id": client_order_id,
        "product_id": manager._product_id(SYMBOL),
        "limit_price": price,
        "placed_at": _now(),
    }
    tmp = MARKER.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(marker, fh)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, MARKER)

    # Exit immediately: no cleanup, no cancel, no heartbeat. The order
    # is now an orphan by construction.
    print(f"child placed order {order_id} and is exiting", flush=True)


def _venue_rows(client, product_id):
    payload = client.get("/v2/orders", params={"product_id": product_id}) or {}
    rows = payload.get("result") if isinstance(payload, dict) else payload
    if isinstance(rows, dict):
        rows = [rows]
    return [row for row in (rows or []) if isinstance(row, dict)]


def _parent():
    timeline = []

    if MARKER.exists():
        MARKER.unlink()
    env = os.environ.copy()
    env["AEGIS_EXEC_ARMED"] = "1"
    with open(CHILD_LOG, "w", encoding="utf-8") as log:
        child = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-m",
             "tools.orphan_sweep_drill", "--child"],
            cwd=str(PROJECT_ROOT), env=env,
            stdout=log, stderr=subprocess.STDOUT,
        )
    _note(timeline, "child_spawned", f"pid={child.pid}")

    deadline = time.time() + 180
    marker = None
    while time.time() < deadline:
        if MARKER.exists():
            try:
                marker = json.loads(MARKER.read_text(encoding="utf-8"))
                break
            except json.JSONDecodeError:
                pass
        if child.poll() is not None:
            tail = CHILD_LOG.read_text(encoding="utf-8")[-800:]
            _note(timeline, "child_died_before_marker",
                  f"exit={child.returncode} log={tail}")
            _write_receipt(timeline, "FAIL", "child died before marker")
            return 1
        time.sleep(1)
    if marker is None:
        child.kill()
        child.wait()
        _write_receipt(timeline, "FAIL", "no marker within 180s")
        return 1

    # The child has EXITED: the process that placed the order is gone.
    child.wait(timeout=30)
    _note(timeline, "child_exited",
          f"exit={child.returncode}; order {marker['order_id']} is an orphan")
    order_id = str(marker["order_id"])
    product_id = marker["product_id"]

    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env", override=False)
    from execution.config import resolve_environment
    from execution.safety import ExecutionSafety
    from tools.deadman_kill_drill import _venue_open_orders

    environment = resolve_environment("testnet")
    if environment.is_live:
        _write_receipt(timeline, "FAIL", "live environment - refusing")
        return 1

    rows, client = _venue_open_orders(product_id)
    resting = [r for r in rows if str(r.get("id")) == order_id]
    if not resting:
        _write_receipt(timeline, "FAIL",
                       "order not resting after child exit - drill void")
        return 1
    _note(timeline, "orphan_resting",
          f"order {order_id} open; no process of ours manages it")

    # The relaunched process: import AFTER the child died, so this
    # process provably started after the orphan was created (the
    # sweep's this-process guard depends on it).
    from execution.recovery_sweep import sweep_startup_orphans

    safety = ExecutionSafety("orphan-sweep-drill-parent")
    safety.arm(reason="orphan-sweep drill relaunch (Phase 12 Step C)")

    started = time.time()
    report = sweep_startup_orphans(client, safety)
    elapsed = round(time.time() - started, 2)
    _note(timeline, "sweep_ran", json.dumps(
        {k: v for k, v in report.items() if k != "skipped"}))
    _note(timeline, "sweep_skipped", json.dumps(report.get("skipped")))

    rows_after, _ = _venue_open_orders(product_id)
    still = [r for r in rows_after if str(r.get("id")) == order_id]

    ok = (
        report.get("status") == "ok"
        and order_id in (report.get("cancelled") or [])
        and not still
        and not (report.get("still_open") or [])
    )
    if ok:
        _note(timeline, "venue_confirmed",
              f"order {order_id} gone {elapsed}s after the relaunched "
              "process armed (venue re-read, not the send)")
        _write_receipt(timeline, "PASS",
                       "dead process left a resting order; the next armed "
                       "process cancelled it before managing anything")
        return 0

    # FAILED: cancel by hand so the drill leaves nothing behind.
    _note(timeline, "cleanup",
          f"sweep did not clear the orphan (status={report.get('status')})")
    try:
        client._request("DELETE", "/v2/orders",
                        body={"id": order_id, "product_id": product_id})
        _note(timeline, "cleanup_cancelled", order_id)
    except Exception as error:  # noqa: BLE001 - report, do not mask FAIL
        _note(timeline, "cleanup_failed", str(error))
    _write_receipt(timeline, "FAIL",
                   f"sweep status={report.get('status')} "
                   f"cancelled={report.get('cancelled')} "
                   f"still_open={report.get('still_open')} "
                   f"venue_still_has_order={bool(still)}")
    return 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if os.environ.get("AEGIS_EXEC_ARMED", "").strip() != "1":
        print("refusing: set AEGIS_EXEC_ARMED=1 (this drill places a "
              "real resting testnet order)")
        return 2
    if "--child" in argv:
        _child()
        return 0
    return _parent()


if __name__ == "__main__":
    sys.exit(main())
