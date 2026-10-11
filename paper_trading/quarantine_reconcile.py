"""One-shot reconciliation for a quarantined paper position.

An unrestorable OPEN row in paper_trading/trades.jsonl is a position the
engine cannot load (its stop/take_profit geometry is unreachable, usually
because a trailing stop moved past the target). It is the one case where
recovery writes back to the store: the row is marked CLOSED with reason
QUARANTINE and a current-market closing price, so the row stops being an
OPEN exposure and the SKIPPED boot message does not reappear on the next
restart.

The reconciliation is OWNING and IDEMPOTENT: it is called from
PaperTradingEngine._recover() once per skipped row per boot, and it
refuses to re-write a row it already reconciled (the row it produces is
CLOSED with close_reason=QUARANTINE, which _recover's OPEN filter never
picks up again).

The fact is recorded, not hidden: each reconciliation writes a
RECONCILE_QUARANTINE row to the paper rotation ledger
(paper_trading/rotation_log.jsonl) so a future reader can see what was
lost and when, and the positions panel can surface it (see
app/widgets/terminal/positions_panel.py).
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.jsonl_append import append_jsonl
from core.paths import DATA_DIR


ROTATION_LOG = DATA_DIR / "paper_trading" / "rotation_log.jsonl"

QUARANTINE_EVENT = "RECONCILE_QUARANTINE"


def _ledger_path() -> Path:
    return ROTATION_LOG


def _log_row(row: Dict[str, Any]) -> None:
    try:
        append_jsonl(row, _ledger_path())
    except Exception:  # noqa: BLE001 - the boot must not die here
        pass


def reconcile_quarantined(
    storage: Any,
    skipped: List[Dict[str, Any]],
    current_prices: Optional[Dict[str, float]] = None,
) -> List[Dict[str, Any]]:
    """Quarantine each skipped OPEN row once.

    Returns the reconciliation records written (one per row that still
    needed quarantining this call — empty when all were already done).
    """
    reconciled: List[Dict[str, Any]] = []

    for item in skipped:
        trade_id = item.get("id")
        if trade_id is None:
            continue
        if _already_quarantined(storage, trade_id):
            continue
        closing_price = _closing_price(item, current_prices)
        _quarantine_trade(storage, item, closing_price)
        _log_reconciliation(item, storage, closing_price)
        reconciled.append({
            "trade_id": trade_id,
            "symbol": item.get("symbol"),
            "closing_price": closing_price,
            "reason": item.get("reason"),
            "ts": int(time.time()),
        })

    return reconciled


def _already_quarantined(storage: Any, trade_id: str) -> bool:
    """True when the store already carries a CLOSED row for this id that
    was produced by a prior quarantine (close_reason=QUARANTINE)."""
    try:
        rows = storage.load() if hasattr(storage, "load") else []
    except Exception:  # noqa: BLE001
        return False
    for row in rows:
        if row.get("id") != trade_id:
            continue
        if row.get("status") != "CLOSED":
            continue
        if row.get("close_reason") == "QUARANTINE":
            return True
    return False


def _closing_price(
    item: Dict[str, Any],
    current_prices: Optional[Dict[str, float]] = None,
) -> float:
    """A current-market closing price for the quarantined row.

    The position is unrecoverable, so the closing price is whatever the
    market is now (or the entry if no price is available) — it is not a
    judgmental exit, it is a factual mark so the row stops being an OPEN
    exposure with an unreachable stop.
    """
    symbol = str(item.get("symbol") or "").upper()
    if current_prices and symbol in current_prices:
        return float(current_prices[symbol])
    entry = float(item.get("entry_price") or 0.0)
    return entry if entry > 0 else 0.0


def _quarantine_trade(
    storage: Any,
    item: Dict[str, Any],
    closing_price: float,
) -> None:
    """Rewrite the OPEN row in place as a CLOSED QUARANTINE row.

    The row keeps its trade_id and original fields so audit trails stay
    whole; only status / close_reason / closed_at / exit_price /
    realized_pnl / remaining_quantity change.
    """
    try:
        rows = storage.load() if hasattr(storage, "load") else []
    except Exception:  # noqa: BLE001
        rows = []
    target: Optional[Dict[str, Any]] = None
    for row in rows:
        if row.get("id") == item.get("id"):
            target = row
            break
    if target is None:
        return
    realized = _pnl(target, closing_price)
    target["status"] = "CLOSED"
    target["close_reason"] = "QUARANTINE"
    target["closed_at"] = datetime.now(timezone.utc).isoformat()
    target["exit_price"] = closing_price
    target["realized_pnl"] = float(realized)
    target["remaining_quantity"] = 0.0
    if hasattr(storage, "save"):
        storage.save(target)


def _pnl(record: Dict[str, Any], exit_price: float) -> float:
    """Realized PnL of closing the position at exit_price (paper economics:
    direction-based gross, no fees on a quarantine mark)."""
    try:
        side = str(record.get("side") or "BUY").upper()
        entry = float(record.get("entry_price") or 0.0)
        qty = float(record.get("quantity") or 0.0)
    except (TypeError, ValueError):
        return 0.0
    direction = 1 if side == "BUY" else -1
    return (exit_price - entry) * qty * direction


def _log_reconciliation(
    item: Dict[str, Any],
    storage: Any,
    closing_price: float,
) -> None:
    """One RECONCILE_QUARANTINE row in the paper rotation ledger, per
    boot per trade_id. Repeated calls for the same trade_id in the same
    boot (which can happen when load() returns multiple historical rows
    for one id) write at most one ledger row."""
    trade_id = item.get("id")
    if trade_id is None:
        return
    # Only log if this boot has not already logged a reconciliation for
    # this trade_id. The log itself is the deduplication record.
    if _already_logged_this_boot(storage, trade_id):
        return
    _log_row({
        "ts": int(time.time()),
        "event": QUARANTINE_EVENT,
        "symbol": item.get("symbol"),
        "trade_id": trade_id,
        "entry_price": item.get("entry_price"),
        "stop_loss": item.get("stop_loss"),
        "take_profit": item.get("take_profit"),
        "closing_price": closing_price,
        "reason": item.get("reason"),
        "reconciled_at": datetime.now(timezone.utc).isoformat(),
    })


def _already_logged_this_boot(
    storage: Any,
    trade_id: str,
) -> bool:
    """True when a RECONCILE_QUARANTINE row for trade_id was already
    written in this boot's run."""
    try:
        rows = storage.load_events() if hasattr(storage, "load_events") else []
    except Exception:  # noqa: BLE001
        rows = []
    for row in rows:
        if row.get("event") != QUARANTINE_EVENT:
            continue
        if row.get("trade_id") == trade_id:
            return True
    return False
