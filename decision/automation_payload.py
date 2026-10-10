"""The tick payload handed to the automation layers.

One owner for the field whitelist analysis_service builds per analysis
and passes to paper_trading_service.automation_tick() and
demo_trading_service.tick(). A field missing here is invisible to every
automation consumer — the maker-entry verdict was stamped onto the
candidate but never carried, which is exactly the dead-seam class this
module exists to end: the integration test
(test_automation_payload.test_tick_payload_carries_maker_verdict)
asserts the field survives, so a future edit cannot silently drop it.
"""

from __future__ import annotations


def automation_decision(analysis, decision, trade_candidate, price):
    """Project the decision into the automation tick payload."""
    return {
        "symbol": analysis.get("symbol"),
        "price": price,
        "execution_ready": bool(
            trade_candidate.get("execution_ready", False)
        ),
        "valid": trade_candidate.get("valid"),
        "side": trade_candidate.get("side"),
        "entry": trade_candidate.get("entry"),
        "stop_loss": trade_candidate.get("stop_loss"),
        "take_profit": trade_candidate.get("take_profit"),
        # Maker-entry verdict (decision.risk.maker_entry): the rest
        # loop reads action/limit_price from here.
        "maker_entry": trade_candidate.get("maker_entry"),
        # Verdict confirmation stamp (decision/verdict_engine.py):
        # {trigger, volume, mtf} booleans. The paper-accrual tier
        # reads it; the field survives the payload so a future edit
        # cannot silently drop it (test_automation_payload pins it).
        "confirmations": trade_candidate.get(
            "confirmations"
        ),
        # Decision-origin stamp (execution/latency.py). This payload is
        # a hand-rebuilt dict, so anything omitted is lost in transit
        # with no error: when the stamp was missing here, every
        # decision_to_* segment was never written and decision_to_ack_ms
        # - the headline number - read null in all 208 journal rows.
        "decided_at_epoch_ms": decision.get("decided_at_epoch_ms"),
        "position_size": decision.get("position_size"),
        "recommended_leverage": decision.get("recommended_leverage"),
        "leverage": decision.get("leverage"),
        "strategy": decision.get("strategy"),
        "confidence": decision.get("confidence"),
        "timeframe": analysis.get("timeframe"),
        "trade_mode": analysis.get("trade_mode"),
        "market_state": decision.get("market_state"),
        "risk": decision.get("risk"),
        "risk_score": decision.get("risk_score"),
        "indicators": {},
        "candles": [],
        "break_even": decision.get("break_even"),
        "trailing_stop": decision.get("trailing_stop"),
        # Trailing take-profit (decision/risk/adaptive_trailing.py). The
        # automation layer extends the target with it; a field missing
        # here is invisible to every automation consumer, which is the
        # dead-seam class this whitelist exists to prevent.
        "trailing_take_profit": decision.get("trailing_take_profit"),
        "partial_exit": decision.get("partial_exit"),
        "trade_management": decision.get("trade_management"),
    }
