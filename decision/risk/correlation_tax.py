"""Correlation tax (Markowitz 1952 applied) — dampen-only portfolio guard.

Risk lives in the portfolio, not the symbol. BTCUSD and ETHUSD are
highly correlated (~0.8+): a long on one while holding a long on the
other is nearly one doubled bet, and the diversification the two-symbol
roster appears to offer is ~2% variance reduction by Markowitz's math.

Rule (dampen-only, consistent with the learning layers): when the SAME
side is already exposed on a correlated symbol, the new candidate's
confidence is multiplied by a fixed 0.85 — never zeroed, never boosted.
A multiplicative veto is impossible (a fixed factor cannot reach zero).

Precise boundary, so promise and behavior are the same thing: verdict
bands are confidence-thresholded, so a taxed candidate CAN be demoted
across a band (e.g. 81 -> round(81*0.85)=69: HIGH CONVICTION becomes
WATCH on a SCALP), and the standing verdict thresholds then govern
execution. That demotion is the intended Markowitz behavior — a
conviction-grade entry on a portfolio already exposed to the same
side IS a riskier entry — not a violation of dampen-only. It is the
same interaction every other confidence-influencing layer has with
thresholds. Veto power stays with the gates and the operator.
Opposite-side exposure is a hedge, not concentration, and pays no tax.

This is a decision-time guard, not a learning layer: it reads live
exposure from the paper store (decision/risk/open_paper_positions.py),
not the evidence store, so it needs no history and cannot be starved
by small samples. The single-symbol trade manager is never a peer:
its active trade is always the deciding symbol itself.
"""

from __future__ import annotations

# Symbol correlation buckets: symbols inside one bucket are treated as
# one exposure (crypto majors correlate far above any tax threshold).
CORRELATION_BUCKETS = (
    ("BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD"),
)

# Same-side correlated exposure lowers confidence by this factor.
CORRELATION_TAX = 0.85

SIDE_BUY = "BUY"
SIDE_SELL = "SELL"


def _normalize(symbol):
    return str(symbol or "").strip().upper()


def correlated_symbols(symbol):
    """All symbols in `symbol`'s correlation bucket (excluding itself)."""
    symbol = _normalize(symbol)
    for bucket in CORRELATION_BUCKETS:
        normalized = {_normalize(s) for s in bucket}
        if symbol in normalized:
            return normalized - {symbol}
    return set()


def same_side_exposure(symbol, side, open_positions):
    """True when a correlated symbol already runs the same side.

    `open_positions` is any iterable of mappings (or objects) exposing
    `symbol` and `side` fields — live trade-manager rows, paper
    positions, or test fixtures.
    """
    symbol = _normalize(symbol)
    side = str(side or "").strip().upper()
    if side not in (SIDE_BUY, SIDE_SELL):
        return False
    peers = correlated_symbols(symbol)
    for position in open_positions or []:
        get = getattr(position, "get", None)
        pos_symbol = _normalize(
            get("symbol") if get else getattr(position, "symbol", None)
        )
        pos_side = str(
            (get("side") if get else getattr(position, "side", "")) or ""
        ).strip().upper()
        if pos_symbol in peers and pos_side == side:
            return True
    return False


def evaluate(symbol, side, open_positions):
    """(multiplier, reason) for one candidate given current exposure.

    Dampen-only and fail-open: no peers, no same-side exposure, or
    unusual sides all return (1.0, ...). Never raises.
    """
    try:
        if not same_side_exposure(symbol, side, open_positions):
            peers = correlated_symbols(symbol)
            if not peers:
                return 1.0, "no correlated peers"
            return 1.0, "no same-side exposure on correlated peers"
        return (
            CORRELATION_TAX,
            f"same-side correlated exposure ({_normalize(symbol)} vs peers)",
        )
    except Exception:  # noqa: BLE001 - risk guard must never block a decision
        return 1.0, "correlation lookup failed"
