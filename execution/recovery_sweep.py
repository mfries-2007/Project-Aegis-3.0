"""Startup orphan sweep -- the process-side half of Step C's gate.

WHY THIS EXISTS (measured 2026-10-28)
--------------------------------------
`docs/Phases.md` Step C requires: "deadman proven by killing the
process with resting orders". The kill-the-process drill series
(`tools/deadman_kill_drill.py`, receipts in
`data/execution/deadman_kill_drill_receipt.json`) proved the
EXCHANGE-side half does NOT hold on today's venue: a resting order
outlived 2 hours of heartbeat ack-starvation with
``unhealthy_count=3``/``ttl=30`` and was never cancelled
(`execution/deadman.py` findings 1-3). The report-only reconcile
(`execution/maker_state.reconcile_with_venue`) surfaces such an
orphan but cancels nothing by design, and nothing else runs on
startup. So after a process death with a resting order, the order
just sat there.

This module is the compensating control the gate's property actually
needs: **an armed process, before it starts managing orders, removes
resting orders that no live process here is managing.** The exchange
deadman stays armed as the redundant layer; this is the layer that is
proven.

WHAT IT CANCELS (three guards, all required)
--------------------------------------------
1. ARMED. ``safety.check_order_allowed`` gates every cancel -- the
   kill-switch file does not (cancels are exempt, `execution/safety.py`
   CANCEL_ACTIONS) but arming is required, exactly like the
   2026-10-16 kill-switch sweep.
2. OUR NAMESPACE. The venue row's ``client_order_id`` must start with
   ``AEGIS-`` (``new_client_order_id``'s prefix). A foreign order --
   placed by hand on the exchange UI, or by any other system -- is
   never touched.
3. NOT THIS PROCESS'S, NOT JOURNALED. Orders created at or after this
   process started are skipped (a mid-session re-arm must never sweep
   live orders of the running session). Orders the maker journal
   replays as live are skipped too: those are adopted by
   `app/services/maker_rest_service.py` on restart, which is the
   documented replacement for "manage them from scratch".

Everything is journaled: one STARTUP_SWEEP row with the counts, one
STARTUP_SWEEP_CANCEL per order, one STARTUP_SWEEP_DONE with the venue
re-read. "Sent" is not "cancelled" -- the result carries the venue's
own re-read.

FAILURE DIRECTION
-----------------
Venue unreachable, payload unexpected, journal unreadable enough that
the split cannot be established: the sweep cancels NOTHING and returns
``status="not_established"`` with the reason. It never guesses. That
errs toward leaving an orphan (report it loudly), which is the same
direction every reconcile in this codebase fails -- and unlike the
deadman case, the caller can see it: `try_arm` puts the outcome in the
arming note.

Importing this module touches no network. The sweep itself is the
only thing that talks to the venue.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from core.paths import DATA_DIR
from execution.maker_state import replay_live_rests, reconcile_with_venue
from execution.safety import _audit

MAKER_EVENTS_PATH = DATA_DIR / "execution" / "maker_events.jsonl"

# new_client_order_id(prefix=...) -- every order this codebase places.
CLIENT_ORDER_ID_PREFIX = "AEGIS-"

# Process start. Captured at import: the app imports this module on
# the arm path, so "created >= PROCESS_STARTED_AT" means "this process
# (or a newer one) could own it" and the sweep steps aside.
PROCESS_STARTED_AT = datetime.now(timezone.utc)


def _parse_created(value: Any) -> Optional[datetime]:
    """Venue timestamp -> aware datetime, or None if unreadable.

    None means "cannot prove this order predates us" -> skip. The
    sweep fails toward keeping, never toward cancelling an order it
    cannot date.
    """
    if not isinstance(value, str) or not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def sweep_startup_orphans(
    client,
    safety,
    *,
    journal_path=None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Cancel resting orders no live process here manages.

    :param client: signed exchange client (``get_live_orders()`` and
        ``_request("DELETE", ...)`` -- the same routes
        `execution/order_manager.py` uses for cancels).
    :param safety: the process's ``ExecutionSafety``; every cancel
        goes through ``check_order_allowed``.
    :param journal_path: maker journal to read claims from (defaults
        to ``data/execution/maker_events.jsonl``).
    :param dry_run: classify only; send nothing.

    Returns::

        {"status": "ok" | "not_established" | "refused",
         "reason": str | None,
         "cancelled": [order_id, ...],
         "skipped": [{"order_id", "reason"}, ...],
         "still_open": [order_id, ...],
         "venue_open_count": int | None,
         "dry_run": bool}
    """
    journal = journal_path if journal_path is not None else MAKER_EVENTS_PATH

    # 1. Armed (raises ExecutionBlocked -> caller reports; nothing sent).
    safety.check_order_allowed(
        "cancel_all",
        context={"via": "startup_recovery_sweep"},
    )

    claimed = replay_live_rests(journal)
    report = reconcile_with_venue(claimed, client)
    if not report.get("reconciled"):
        # Venue unreachable or payload unusable: cancel NOTHING.
        entry = {
            "status": "not_established",
            "reason": report.get("reason") or "reconcile not established",
            "cancelled": [],
            "skipped": [],
            "still_open": [],
            "venue_open_count": report.get("venue_open_count"),
            "dry_run": dry_run,
        }
        _audit({"event": "STARTUP_SWEEP_DONE", "component": "recovery_sweep",
                **{k: v for k, v in entry.items() if k != "dry_run"}})
        return entry

    # NOTE: journal-claimed ids ("confirmed_live") never reach this
    # loop -- reconcile_with_venue's venue_only split already excludes
    # them; maker_rest_service adopts those on restart.
    candidates = report.get("venue_only") or []

    cancelled: List[str] = []
    skipped: List[Dict[str, str]] = []
    _audit({
        "event": "STARTUP_SWEEP",
        "component": "recovery_sweep",
        "venue_open_count": report.get("venue_open_count"),
        "candidates": len(candidates),
        "dry_run": dry_run,
    })

    for entry in candidates:
        order_id = str(entry.get("order_id"))
        raw = entry.get("raw") or {}
        client_order_id = str(raw.get("client_order_id") or "")
        if not client_order_id.startswith(CLIENT_ORDER_ID_PREFIX):
            skipped.append({"order_id": order_id,
                            "reason": "not_our_namespace"})
            continue
        created = _parse_created(raw.get("created_at"))
        if created is None:
            skipped.append({"order_id": order_id, "reason": "undated"})
            continue
        if created >= PROCESS_STARTED_AT:
            skipped.append({"order_id": order_id,
                            "reason": "this_process"})
            continue

        product_id = raw.get("product_id")
        if product_id is None and raw.get("product_symbol"):
            product_id = _resolve_product_id(raw.get("product_symbol"))
        if product_id is None:
            skipped.append({"order_id": order_id,
                            "reason": "no_product_id"})
            continue

        if dry_run:
            cancelled.append(order_id)
            continue

        safety.check_order_allowed(
            "cancel_order",
            context={"via": "startup_recovery_sweep",
                     "order_id": order_id},
        )
        try:
            client._request(
                "DELETE",
                "/v2/orders",
                body={"id": order_id, "product_id": product_id},
            )
        except Exception as error:  # noqa: BLE001 - keep sweeping; report
            skipped.append({"order_id": order_id,
                            "reason": f"cancel_failed: {error}"})
            continue
        _audit({
            "event": "STARTUP_SWEEP_CANCEL",
            "component": "recovery_sweep",
            "order_id": order_id,
            "product_id": product_id,
            "client_order_id": client_order_id,
            "created_at": raw.get("created_at"),
        })
        cancelled.append(order_id)

    # Re-read: sent is not cancelled.
    verify = reconcile_with_venue(claimed, client) if not dry_run else None
    still_open: List[str] = []
    if verify is not None and verify.get("reconciled"):
        still_open = [
            str(row.get("order_id")) for row in (verify.get("venue_only") or [])
            if str(row.get("order_id")) in cancelled
        ]

    entry = {
        "status": "ok",
        "reason": None,
        "cancelled": cancelled,
        "skipped": skipped,
        "still_open": still_open,
        "venue_open_count": (verify.get("venue_open_count")
                             if verify is not None
                             else report.get("venue_open_count")),
        "dry_run": dry_run,
    }
    _audit({
        "event": "STARTUP_SWEEP_DONE",
        "component": "recovery_sweep",
        "status": entry["status"],
        "cancelled": cancelled,
        "still_open": still_open,
        "skipped_reasons": sorted({s["reason"] for s in skipped}),
        "venue_open_count": entry["venue_open_count"],
        "dry_run": dry_run,
    })
    return entry


def _resolve_product_id(symbol: str):
    """Reverse symbol -> product id via the same map orders resolve to."""
    try:
        from execution.config import resolve_environment
        from execution.order_manager import resolve_product_ids

        env = resolve_environment(
            "testnet" if _is_testnet() else "live"
        )
        mapping = resolve_product_ids(env.env)
        return mapping.get(symbol)
    except Exception:  # noqa: BLE001 - caller records no_product_id
        return None


def _is_testnet() -> bool:
    import os

    return os.environ.get("AEGIS_EXEC_ENV", "testnet") != "live"
