"""Which maker rests are still live on the venue after a restart?

THE ORPHAN
----------
`MakerRestService._rests` is in-memory. It is built as `{}` at
construction and filled as rests are placed. A restart therefore forgets
every post-only order it had resting, while the VENUE does not: the
order stays live, unmanaged, with nobody timing it out, nobody
cancelling it when it is crossed, and nobody replacing it. When it
finally fills, the fill arrives for a position nothing in this process
placed. That is the worst shape a restart failure can take on a trading
system -- not a missed trade, an unmanaged one.

The journal is the record that survives. `maker_events.jsonl` gets a
REST_PLACED row for every order sent and a terminal row when it leaves.
So the live set is recoverable by replay: an order is live if its last
mention is a placement.

WHY REPLAY AND NOT "ASK THE VENUE"
----------------------------------
Asking is strictly more truthful, so it happens too:
:func:`reconcile_with_venue` takes the replayed set and a live client
and reports the three differences that matter -- confirmed still
resting, vanished while we were down, and live on the venue with no
journal entry here at all. It needs credentials and a network round
trip, so it runs on demand rather than on the startup path, and it
fails towards "keep everything" rather than towards "nothing is live".
The journal is available immediately, is the record of what WE sent,
and is enough to stop the orphan in the meantime. Venue reconciliation
is layered on top, not instead.

THE FAILURE DIRECTION THAT MATTERS
----------------------------------
An unreadable or truncated journal yields ``[]`` -- "nothing known to be
live". That errs toward orphans, which is the less bad of the two
failures here:

  * replaying an order that already filled means re-managing a phantom
    and potentially cancelling an unrelated live order;
  * forgetting an order that is still resting means the orphan above.

It is the less bad, not the good one. `restore_report()` therefore also
returns what it could not read, so the caller can say so loudly instead
of starting clean and pretending.

A torn final line -- the process died mid-append -- is dropped, exactly
as in `execution/realised_fees.load_measurements`. Half a JSON object is
not evidence of a live order.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

__all__ = [
    "PLACED_EVENT",
    "TERMINAL_EVENTS",
    "replay_live_rests",
    "reconcile_with_venue",
    "restore_report",
]

PLACED_EVENT = "REST_PLACED"

# Every event after which the order is no longer resting. TAKER_FALLBACK
# and MISSED_OPPORTUNITY belong here even though neither says "cancel":
# both are written once the rest has been resolved and taken or expired,
# so treating them as live would resurrect a dead order.
TERMINAL_EVENTS = frozenset({
    "REST_FILLED",
    "REST_CANCELLED_CROSSED",
    "REST_CANCELLED_TIMEOUT",
    "REST_CANCELLED_DISARMED",
    "REST_CANCELLED_DISARM",
    "TAKER_FALLBACK",
    "MISSED_OPPORTUNITY",
})


def _rows(path: Path) -> tuple[List[Dict[str, Any]], int]:
    """Parse the journal. Returns (rows, unreadable_count)."""
    rows: List[Dict[str, Any]] = []
    unreadable = 0
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    # A torn final line is the normal crash artifact and
                    # is not an error. A corrupt line in the middle is,
                    # and is counted rather than silently dropped.
                    unreadable += 1
                    continue
                if isinstance(row, dict):
                    rows.append(row)
                else:
                    unreadable += 1
    except FileNotFoundError:
        return [], 0
    except OSError:
        return [], 1
    return rows, unreadable


def replay_live_rests(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Rests that may still be resting on the venue, oldest first.

    Keyed by ``order_id`` rather than symbol, so two symbols whose rows
    interleave cannot cancel each other, and a terminal row only closes
    the order it names.

    Returns [] when the file is absent. An absent journal means the
    maker path never ran here; it does not mean every order is dead.
    """
    target = Path(path) if path is not None else None
    if target is None:
        return []
    rows, _unreadable = _rows(target)

    live: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        event = str(row.get("event") or "")
        order_id = row.get("order_id")
        if event == PLACED_EVENT:
            # No order_id means the venue never gave us one back, so
            # there is nothing to reconcile against later. Recording it
            # would put an unmanageable entry into _rests.
            if not order_id:
                continue
            live[str(order_id)] = {
                "order_id": str(order_id),
                "symbol": row.get("symbol"),
                "side": row.get("side"),
                "limit_price": row.get("limit_price"),
                "strategy": row.get("strategy"),
                "opened_at": row.get("opened_at"),
                "post_only": row.get("post_only", True),
            }
        elif event in TERMINAL_EVENTS:
            if order_id is not None:
                live.pop(str(order_id), None)
    return list(live.values())


def reconcile_with_venue(rests, client):
    """Ask the venue which of `rests` are ACTUALLY open, and say what differs.

    THE HALF REPLAY CANNOT DO
    ------------------------
    :func:`replay_live_rests` reconstructs from what WE sent. It is
    right about our intent and blind to everything that happened while
    the process was down. Two things it therefore gets wrong, and both
    are the orphan this module was built to stop:

      1. A rest the venue FILLED or CANCELLED during downtime still
         replays as live. Re-managing it means cancelling an unrelated
         live order or timing out something already gone.
      2. An order the venue holds that WE do not have in the journal --
         placed by a previous process whose journal was lost -- is
         invisible to replay entirely. That is the purest form of the
         orphan: unmanaged, untracked, and nobody knows it exists.

    Both directions come back, because both matter.

    IT CANCELS NOTHING
    ------------------
    This is a REPORT. Cancelling is the caller's decision, made with the
    whole picture in hand; a reconcile that cancelled as a side effect
    could lose money without a human ever seeing why.

    WHY IT FAILS TOWARDS "KEEP EVERYTHING"
    --------------------------------------
    An unreachable venue, an unexpected payload, a missing session --
    all of them return `confirmed_live` as None, meaning "not
    established", and the caller keeps the replayed set. That is the
    failure direction :func:`replay_live_rests` documents and for the
    same reason: forgetting an order that is still resting produces the
    unmanaged orphan, which is the worse mistake. A reconciliation that
    could not be performed says so rather than quietly shrinking the
    set.

    `client` is anything with `get_live_orders()` returning
    `{"result": [...]}`, which is DeltaExchangeClient's own method.
    It is injected rather than constructed so this stays a pure
    function of (journal, venue) and is exercisable with no credentials.
    """
    replayed = [dict(rest) for rest in (rests or [])]
    ids = {str(rest["order_id"]) for rest in replayed
           if rest.get("order_id") is not None}

    def unresolved(reason):
        return {
            "reconciled": False,
            "reason": reason,
            # None, never a list: "not established" must not be
            # readable as "established as empty", which would drop
            # every rest on a venue that merely did not answer.
            "confirmed_live": None,
            "vanished": [],
            "venue_only": [],
            "venue_open_count": None,
            "unmatched_venue_rows": 0,
        }

    try:
        payload = client.get_live_orders()
    except Exception as error:  # noqa: BLE001 - never shrink on doubt
        return unresolved(
            f"venue unreachable: {type(error).__name__}: {error}. The "
            "replayed set is returned UNCHANGED -- forgetting an order "
            "that is still resting produces the orphan, which is worse "
            "than re-managing one that is already gone."
        )

    rows = payload.get("result") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return unresolved(
            f"venue returned an unreadable payload ({type(rows).__name__},"
            " not a list of orders); the replayed set is returned UNCHANGED"
        )

    venue_rows = []
    unreadable = 0
    for row in rows:
        if not isinstance(row, dict):
            unreadable += 1
            continue
        order_id = row.get("id") or row.get("order_id")
        if order_id is None:
            unreadable += 1
            continue
        venue_rows.append((str(order_id), row))

    venue_ids = {order_id for order_id, _row in venue_rows}

    confirmed = [rest for rest in replayed
                 if str(rest.get("order_id")) in venue_ids]
    # Vanished: WE think it is resting, the venue does not. Either it
    # filled or it was cancelled while we were down -- both material,
    # and neither is safe to resolve by guessing which.
    vanished = [rest for rest in replayed
                if str(rest.get("order_id")) not in venue_ids]
    # Venue-only: the purest orphan, an order nobody here is managing.
    venue_only = [{"order_id": order_id, "raw": row}
                  for order_id, row in venue_rows if order_id not in ids]

    return {
        "reconciled": True,
        "reason": None,
        "confirmed_live": confirmed,
        "vanished": vanished,
        "venue_only": venue_only,
        "venue_open_count": len(venue_ids),
        "unmatched_venue_rows": unreadable,
    }


def restore_report(path: Optional[Path] = None) -> Dict[str, Any]:
    """The live set plus what was unreadable, for a loud startup note."""
    target = Path(path) if path is not None else None
    if target is None:
        return {"live": [], "unreadable": 0, "path": None, "exists": False}
    exists = target.exists()
    rows, unreadable = _rows(target)
    live = replay_live_rests(target)
    return {
        "live": live,
        "unreadable": unreadable,
        "path": str(target),
        "exists": exists,
        "rows": len(rows),
    }