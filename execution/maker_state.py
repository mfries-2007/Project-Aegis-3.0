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
Asking is strictly more truthful, and it is what
:meth:`reconcile_with_venue` should do before this is trusted with real
money. But it needs credentials and a network round trip on a startup
path, and it cannot answer the question at all when the process comes
up with no session. The journal is available immediately, is the record
of what WE sent, and is enough to stop the orphan. Venue reconciliation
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