"""Operator decisions for maker reconcile findings — adopt, cancel, or drop.

WHY THIS EXISTS
---------------
The venue watch journals a RECONCILE row every cycle, and it caught the
first divergence on its very first live pass: a DOGEUSD order the venue
held that replay could not see. A finding nobody can act on is a log
line, not a control. This tool is the act-on-it half: every venue-only
or vanished finding gets an explicit, REASONED, journaled decision.

    python -X utf8 -m tools.maker_reconcile_decisions            # list
    python -X utf8 -m tools.maker_reconcile_decisions \
        --adopt 2174454830 --reason "mine: manual order from the CLI"
    python -X utf8 -m tools.maker_reconcile_decisions \
        --cancel 2174454830 --reason "not ours, price is stale"
    python -X utf8 -m tools.maker_reconcile_decisions \
        --drop 2174454830 --reason "our own probe from rehearsal"

THE THREE DECISIONS
-------------------
ADOPT   the order is OURS. The tool journals a REST_PLACED-shaped row
        (marked operator="adopt") so the running app's journal replay
        re-adopts the rest on its next boot and manages it (timeout,
        crossed, fill) like any other. Adoption never touches the
        venue: the order is already live.
CANCEL  the order is not ours (or must die). The tool signs a real
        DELETE against the venue and journals the exchange's answer.
        This is the only decision that reaches the venue, which is why
        it demands an explicit --reason.
DROP    reviewed and deliberately ignored, with the reason recorded so
        the next reconcile cycle does not re-litigate it.

A decision without a reason is how accidents repeat, so --reason is
required for all three. Every decision is journaled as a
RECONCILE_DECISION row; decided order ids stop appearing as pending.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from core.jsonl_append import append_jsonl
from core.paths import DATA_DIR

MAKER_EVENTS_PATH = DATA_DIR / "execution" / "maker_events.jsonl"


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _venue_id(entry):
    return entry.get("order_id") or (entry.get("raw") or {}).get("id")


def _raw(entry):
    return entry.get("raw") or entry


def _rows(path=MAKER_EVENTS_PATH):
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def findings(path=MAKER_EVENTS_PATH):
    """Pending findings: venue-only ids from RECONCILE rows that no
    RECONCILE_DECISION has yet resolved."""
    decided = {
        row.get("order_id")
        for row in _rows(path)
        if row.get("event") == "RECONCILE_DECISION"
    }
    seen = {}
    for row in _rows(path):
        if row.get("event") != "RECONCILE":
            continue
        for entry in row.get("venue_only") or []:
            if not isinstance(entry, dict):
                continue
            # The journal wraps the venue row: {order_id, raw}.
            order_id = entry.get("order_id") or (entry.get("raw") or {}).get("id")
            if order_id is None or order_id in decided:
                continue
            seen[order_id] = entry
    return sorted(seen.values(), key=lambda e: str(_venue_id(e)))


def _journal(row, path=MAKER_EVENTS_PATH):
    append_jsonl({"at": _now(), **row}, path)


def _rest_row(entry):
    """A REST_PLACED-shaped row the app's replay adopts on next boot."""
    raw = _raw(entry)
    return {
        "event": "REST_PLACED",
        "symbol": str(raw.get("product_symbol") or raw.get("symbol") or "").upper(),
        "side": str(raw.get("side") or "").upper(),
        "limit_price": (
            float(raw["limit_price"]) if raw.get("limit_price") else None
        ),
        "order_id": _venue_id(entry),
        "strategy": "OPERATOR_ADOPTED",
        "post_only": bool((raw.get("meta_data") or {}).get("post_only", True)),
        "operator": "adopt",
    }


def adopt(order_id, reason, client=None, path=MAKER_EVENTS_PATH):
    """Adopt a venue-only order as ours: journal the replay row and the
    decision. The venue is not touched -- the order is already live."""
    entry = next(
        (f for f in findings(path) if str(_venue_id(f)) == str(order_id)),
        None,
    )
    if entry is None:
        return {"status": "not_pending", "order_id": order_id}
    _journal(_rest_row(entry), path)
    decision = {
        "event": "RECONCILE_DECISION",
        "decision": "ADOPT",
        "order_id": order_id,
        "reason": reason,
        "finding": entry,
    }
    _journal(decision, path)
    return {"status": "adopted", "order_id": order_id, "journal": str(path)}


def cancel(order_id, reason, client, path=MAKER_EVENTS_PATH):
    """Cancel the venue order for real -- the one decision that reaches
    the venue -- and journal the exchange's answer either way."""
    if client is None:
        from app.services.demo_trading_service import demo_trading_service

        client = demo_trading_service.testnet_client()
    outcome = {}
    try:
        response = client.delete("/v2/orders", params={"id": order_id})
        result = (response or {}).get("result") or {}
        outcome = {
            "venue_state": result.get("state"),
            "venue_response": response if isinstance(response, dict) else str(response),
        }
    except Exception as error:  # noqa: BLE001 - the failure is the evidence
        outcome = {"venue_error": f"{type(error).__name__}: {error}"}
    decision = {
        "event": "RECONCILE_DECISION",
        "decision": "CANCEL",
        "order_id": order_id,
        "reason": reason,
        **outcome,
    }
    _journal(decision, path)
    return {"status": "cancelled" if not outcome.get("venue_error") else "cancel_failed",
            "order_id": order_id, **outcome}


def drop(order_id, reason, path=MAKER_EVENTS_PATH):
    """Record a reviewed-and-ignored decision so the finding stops
    re-appearing as pending."""
    _journal({
        "event": "RECONCILE_DECISION",
        "decision": "DROP",
        "order_id": order_id,
        "reason": reason,
    }, path)
    return {"status": "dropped", "order_id": order_id}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Adopt, cancel, or drop maker reconcile findings."
    )
    parser.add_argument("--adopt", metavar="ORDER_ID", default=None)
    parser.add_argument("--cancel", metavar="ORDER_ID", default=None)
    parser.add_argument("--drop", metavar="ORDER_ID", default=None)
    parser.add_argument("--reason", default=None,
                        help="required for every decision; journaled verbatim")
    args = parser.parse_args(argv)

    commands = [c for c in (args.adopt, args.cancel, args.drop) if c]
    if len(commands) > 1:
        parser.error("one decision per invocation")
    if commands and not (args.reason or "").strip():
        parser.error("--reason is required: a decision without a why is "
                     "how accidents repeat")
    if commands and len(str(args.reason).strip()) < 4:
        parser.error("--reason too short to be a reason")

    if args.adopt:
        result = adopt(args.adopt, args.reason.strip())
    elif args.cancel:
        result = cancel(args.cancel, args.reason.strip())
    elif args.drop:
        result = drop(args.drop, args.reason.strip())
    else:
        pending = findings()
        print(f"pending reconcile findings: {len(pending)}")
        for entry in pending:
            raw = _raw(entry)
            print(
                f"  id={_venue_id(entry)} "
                f"{str(raw.get('product_symbol') or raw.get('symbol', '?')).upper()} "
                f"{str(raw.get('side', '?')).upper()} "
                f"@ {raw.get('limit_price')} "
                f"state={raw.get('state')} "
                f"client_order_id={raw.get('client_order_id')} "
                f"created={raw.get('created_at')}"
            )
        if pending:
            print(
                "  note: client_order_id says who placed it -- "
                "AEGIS-* means our own tooling"
            )
        decided = [
            r for r in _rows() if r.get("event") == "RECONCILE_DECISION"
        ]
        print(f"decided: {len(decided)}")
        for row in decided[-8:]:
            print(f"  {row.get('at')} {row.get('decision')} "
                  f"id={row.get('order_id')} -- {row.get('reason')}")
        return 0

    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("status") not in ("not_pending", "cancel_failed") else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
