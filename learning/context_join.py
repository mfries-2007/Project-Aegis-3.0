"""
Market-state enrichment for learning records (Phase 9).

Joins each closed paper trade to the FULL decision context captured at
entry (decision_context.jsonl carries the complete market state: regime,
indicators, orderbook, candles, risk), so models train on the market
condition the trade was taken in — not just the trade's shape.

Extraction is intentionally shallow and deterministic: a flat subset of
the context goes into the record, the full context is kept under
`context` for auditability, and nothing is invented when data is missing.
"""

from pathlib import Path
import json


def _regime_from_context(context):
    """Extract a regime label from a decision context, or None."""
    if not context:
        return None
    regime = context.get("regime")
    if isinstance(regime, dict):
        return regime.get("state") or regime.get("regime") or None
    return regime or None


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _decision(context):
    return (context or {}).get("decision") or {}


def extract_market_state(context):
    """
    Flatten the entry decision context into record fields.

    Returns a dict that may contain (all None when unavailable):
    regime, session, market_state, trend, momentum, strength,
    rsi, atr, ema20, ema50, macd, confidence, spread,
    bid_depth, ask_depth, decision_context (full context).
    """
    if not context:
        return {}

    decision = _decision(context)
    indicators = context.get("indicators") or {}
    orderbook = context.get("orderbook") or {}
    risk = context.get("risk") or {}

    regime_state = None
    regime = context.get("regime")
    if isinstance(regime, dict):
        regime_state = regime.get("state") or regime.get("regime")

    market_state = (
        decision.get("market_state")
        or regime_state
        or _regime_from_context(context)
    )

    # Orderbook snapshot: bid/ask best levels are stored either as
    # {"bids": [...], "asks": [...]} lists or as flat scalars; accept both.
    spread = None
    bid_depth = None
    ask_depth = None
    bids = orderbook.get("bids") or []
    asks = orderbook.get("asks") or []
    try:
        best_bid = float(bids[0][0]) if bids and isinstance(bids[0], (list, tuple)) else _number(orderbook.get("best_bid"))
        best_ask = float(asks[0][0]) if asks and isinstance(asks[0], (list, tuple)) else _number(orderbook.get("best_ask"))
        if best_bid and best_ask and best_ask >= best_bid:
            spread = round((best_ask - best_bid) / best_bid * 100, 6)
        if bids:
            bid_depth = round(sum(float(level[1]) for level in bids), 8)
        if asks:
            ask_depth = round(sum(float(level[1]) for level in asks), 8)
    except (TypeError, ValueError, IndexError):
        pass

    record_fields = {
        "regime": market_state,
        "session": context.get("session")
        or decision.get("trade_mode"),
        "market_state": decision.get("market_state"),
        "trend": decision.get("market_bias", {}).get("trend")
        if isinstance(decision.get("market_bias"), dict)
        else None,
        "momentum": decision.get("market_bias", {}).get("momentum")
        if isinstance(decision.get("market_bias"), dict)
        else None,
        "strength": decision.get("market_bias", {}).get("strength")
        if isinstance(decision.get("market_bias"), dict)
        else None,
        "rsi": _number(indicators.get("rsi14")),
        "atr": _number(indicators.get("atr14")),
        "ema20": _number(indicators.get("ema20")),
        "ema50": _number(indicators.get("ema50")),
        "macd": _number(indicators.get("macd")),
        "confidence": decision.get("confidence"),
        "volume_bucket_ratio": _number(
            decision.get("volume_bucket_ratio")
        ),
        "risk_score": decision.get("risk_score") or risk.get("risk_score"),
        "spread": spread,
        "bid_depth": bid_depth,
        "ask_depth": ask_depth,
    }
    # Omit unknown fields so record defaults stay intact.
    return {
        key: value for key, value in record_fields.items()
        if value is not None
    }
