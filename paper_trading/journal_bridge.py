"""
Step 2 of docs/REAL_MONEY_READINESS.md: the paper-trading to
JournalEngine bridge.

Every closed paper trade lands in the hash-chained journal
(``data/journal/trades.jsonl``) as a schema-valid v1.0.0 JournalRecord
carrying the full decision context captured at entry (market snapshot,
indicators, orderbook, regime, confidence, risk) plus the realized
outcome (exit, fees, PnL, duration).

Design:
- PaperTradingEngine.close_position() calls record_closed_position()
  through a failure-hardened hook: a journal problem can never break
  trading, but is printed so silence cannot hide data loss.
- Entry context is recovered from decision_context.jsonl (the open-time
  snapshot the engine already persists); a trade with no stored context
  still produces a valid record with empty context maps — never a
  skipped trade and never an invented one.
- record_id is deterministic ("paper-<position.id>") so re-recording
  the same close is detectable by the journal's duplicate detection.
"""

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from journal.journal_engine import JournalEngine, JournalRecord
from paper_trading.context import json_safe
from paper_trading.models import TradeDirection

DEFAULT_JOURNAL: Optional[JournalEngine] = None


def set_default_journal(journal: Optional[JournalEngine]) -> None:
    """Redirect the bridge's journal (tests; production uses the real one)."""
    global DEFAULT_JOURNAL
    DEFAULT_JOURNAL = journal


def _parse_iso(value) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _regime_label(regime_value) -> str:
    """Regime arrives as a dict (live path) or a string (legacy)."""
    if isinstance(regime_value, dict):
        for key in ("label", "regime", "name", "state"):
            if regime_value.get(key):
                return str(regime_value[key])
        return ""
    return str(regime_value or "")


def _lifecycle_events(position) -> list:
    events = [
        {
            "event": "OPENED",
            "price": position.entry_price,
            "quantity": position.quantity,
            "at": position.opened_at,
        }
    ]
    for exit_event in position.exits:
        events.append(
            {
                "event": "EXIT",
                "price": exit_event.price,
                "quantity": exit_event.quantity,
                "reason": exit_event.reason,
                "pnl": exit_event.pnl,
                "at": exit_event.timestamp,
            }
        )
    events.append(
        {
            "event": "CLOSED",
            "price": position.exit_price,
            "quantity": position.remaining_quantity,
            "reason": position.close_reason,
            "pnl": position.realized_pnl,
            "at": position.closed_at,
        }
    )
    return json_safe(events)


def _duration_seconds(position) -> float:
    opened = _parse_iso(position.opened_at)
    closed = _parse_iso(position.closed_at)
    if opened is None or closed is None:
        return 0.0
    return max(0.0, (closed - opened).total_seconds())


def _find_open_context(trade_id: str, storage) -> Dict[str, Any]:
    """Latest open-time context row for this trade, if one was stored."""
    if storage is None:
        return {}
    try:
        rows = storage.load_context()
    except Exception:  # noqa: BLE001 - context loss must not block the record
        return {}
    found: Dict[str, Any] = {}
    for row in rows:
        if row.get("trade_id") == trade_id and row.get("decision"):
            found = row
    return found


def build_journal_record(
    position, context: Optional[Dict[str, Any]] = None
) -> JournalRecord:
    """Map a closed PaperPosition (+ entry context) to a JournalRecord."""
    context = context or {}
    decision = context.get("decision") or {}
    metadata = position.metadata or {}
    indicators = json_safe(context.get("indicators") or {})
    volatility = {
        key: indicators[key]
        for key in ("atr", "atr_pct", "atr14")
        if key in indicators
    }
    net = float(position.realized_pnl or 0.0)
    planned_r = 0.0
    entry = float(position.entry_price)
    stop_distance = abs(entry - float(position.stop_loss))
    if stop_distance > 0:
        planned_r = abs(float(position.take_profit) - entry) / stop_distance
    return JournalRecord(
        record_id=f"paper-{position.id}",
        schema_version="1.0.0",
        symbol=position.symbol,
        timestamp=position.closed_at
        or datetime.now(timezone.utc).isoformat(),
        timeframe=metadata.get("timeframe") or position.timeframe or "",
        market_snapshot=json_safe(context.get("market_snapshot") or {}),
        indicators=indicators,
        orderbook_summary=json_safe(context.get("orderbook") or {}),
        volatility=volatility,
        market_regime=_regime_label(
            context.get("regime") or metadata.get("regime")
        ),
        strategy=position.strategy or str(decision.get("strategy") or ""),
        setup=position.strategy or str(decision.get("strategy") or ""),
        recommendation=position.side.value
        if isinstance(position.side, TradeDirection)
        else str(position.side),
        signal=str(position.signal_id or decision.get("signal_id") or ""),
        confidence=float(decision.get("confidence") or 0.0),
        reasons=[str(reason) for reason in decision.get("reasons") or []],
        risk_score=float(decision.get("risk_score") or 0.0),
        risk_breakdown=json_safe(context.get("risk") or {}),
        entry_price=entry,
        stop_loss=float(position.stop_loss),
        take_profit_targets=[float(position.take_profit)],
        leverage=float(position.leverage),
        lifecycle_events=_lifecycle_events(position),
        exit_price=float(position.exit_price or 0.0),
        exit_reason=str(position.close_reason or ""),
        realized_pnl=net,
        fees=float(position.fees or 0.0),
        slippage=float(metadata.get("slippage") or 0.0),
        duration_seconds=_duration_seconds(position),
        session=str(metadata.get("session") or "default"),
        trade_quality={"rr_planned": planned_r},
        outcome="WIN" if net > 0 else ("LOSS" if net < 0 else "FLAT"),
        source_label=str(metadata.get("source") or "PAPER_SYSTEM"),
    )


def record_closed_position(
    position,
    storage=None,
    journal: Optional[JournalEngine] = None,
) -> Dict[str, Any]:
    """
    Append the closed position to the journal. Raises on invalid
    records (caller decides policy); the engine hook wraps this in a
    try/except so trading never depends on it.
    """
    engine = journal or DEFAULT_JOURNAL or JournalEngine()
    context = _find_open_context(position.id, storage)
    record = build_journal_record(position, context)
    return engine.append(record)
