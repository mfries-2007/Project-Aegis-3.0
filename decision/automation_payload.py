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

import os

from config.symbol_env import symbol_env

# The SAME variable backtesting/backtest_engine.py gates on (its D11
# admission gate, MIN_ENTRY_CONFIDENCE). Read at call time, like the
# engine reads it at import, so both sides resolve the process env.
_MIN_ENTRY_CONFIDENCE_ENV = "AEGIS_MIN_ENTRY_CONFIDENCE"


def min_entry_confidence(symbol=None):
    """The admission floor for `symbol`, or 0.0 when unset (legacy).

    Per-symbol override (2026-10-27, three frozen cells in one
    process): AEGIS_MIN_ENTRY_CONFIDENCE_<SYMBOL> wins when that key
    exists, so DOGE's registered 85 coexists with the global 80 that
    XRP and ETH are frozen at. No per-symbol key = the old global
    read, byte for byte (config/symbol_env.py).

    Pipeline parity, operator-approved 2026-10-26 after step 8's STOP:
    this gate lived ONLY in backtesting/backtest_engine.py's open loop,
    so a paper/demo/live order could open a candidate the frozen
    backtest refused before sizing (XRPUSD floors 50/60/75 against a
    frozen gate of 80; DOGE 70/75 vs 85; ETH 62-80 vs 80) -- every
    cell's quality-side gain rested on a gate the live side never had.

    The engine's own semantics, mirrored exactly: unset or unparsable
    -> 0.0, which means NO gate and a payload byte-identical to before
    this module existed; a positive float -> the same floor the engine
    applies before it sizes anything.
    """
    raw = symbol_env(_MIN_ENTRY_CONFIDENCE_ENV, symbol).strip()
    if not raw:
        return 0.0
    try:
        value = float(raw)
    except ValueError:
        return 0.0
    return value if value > 0 else 0.0


def automation_decision(analysis, decision, trade_candidate, price):
    """Project the decision into the automation tick payload."""
    payload = {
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

    # D11 admission gate, mirrored onto the live seam
    # (min_entry_confidence above). The engine refuses a valid
    # decision below the floor BEFORE sizing and counts it in
    # FUNNEL["open_refused_low_confidence"]; every automation
    # consumer gates on `valid`, so refusing here is the same
    # refusal at the same point of the decision's life. The two
    # stamps keep it NAMED for the accrual ledger, whose whole
    # purpose is answering "why is the system not trading?" --
    # without them the row would read only not_valid.
    floor = min_entry_confidence(analysis.get("symbol"))
    if floor > 0:
        payload["min_entry_confidence"] = floor
        refused = bool(payload.get("valid")) and float(
            payload.get("confidence") or 0
        ) < floor
        payload["low_confidence_refused"] = refused
        if refused:
            payload["valid"] = False

    return payload
