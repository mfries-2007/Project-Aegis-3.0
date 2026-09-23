"""
Maker-entry lever (RESEARCH_NOTES #7 — the ~30% fee lever).

The rounds keep measuring the same wall: at Delta's taker-taker fees
(0.05% + GST, both sides), a scalp's edge is smaller than its cost.
The maker fee is ~60% smaller per side. Entries at FVG/Pullback/Order-
Block levels are *placed* prices, not chases — the strategy already
computed the level; a post-only limit there converts a taker entry
into a maker entry whenever price trades back through it.

Policy (Hummingbot's pure-market-making defaults, adapted):

- REST at the level with post_only=True: the exchange rejects instead
  of filling as taker, so an entry is never accidentally a chase.
- TAKE-IF-CROSSED: price crossing the level without us means the
  opportunity is real and running — cancel and take (market) rather
  than watch it leave. Timeout: if the level has not filled within
  REST_TIMEOUT_CANDLES, the level is stale (the move came and went) —
  cancel, no chase.
- ADVERSE-SELECTION GUARD: only rest when the level is on the
  conservative side of the current price (BUY limit at/below price,
  SELL at/above). Resting through price (crossing) is prohibited for
  a post-only order by the exchange itself.

Dampen-only discipline: this module's verdicts never veto a candidate.
If maker conditions fail, the candidate still trades — as taker.
"""

from __future__ import annotations

from config.instruments import fee_rate

# Hummingbot default order-refresh: re-evaluate a resting order every
# N candles of the entry timeframe.
REST_TIMEOUT_CANDLES = 12

# A level further than this many ATRs from price is not a retest —
# resting there is hoping, not geometry. Dampen to taker instead.
MAX_REST_DISTANCE_ATR = 1.5


def maker_fee_savings(symbol: str = "BTCUSD") -> float:
    """Fraction of entry-leg fee saved by maker vs taker (GST-inclusive).

    Delta BTC: taker 0.05% + GST, maker 0.02% + GST -> ~0.59 savings
    share. This is the per-entry discount the lever is worth when a
    fill lands.
    """
    taker = fee_rate(symbol, "taker")
    maker = fee_rate(symbol, "maker")
    if taker <= 0:
        return 0.0
    return 1.0 - maker / taker


def decide(
    side: str,
    level: float,
    price: float,
    atr: float | None = None,
    *,  # keyword-only policy knobs (tests and callers)
    max_rest_distance_atr: float = MAX_REST_DISTANCE_ATR,
) -> dict:
    """Rest-or-take verdict for one entry candidate.

    Returns a verdict dict:
      action      : "MAKER_REST" | "TAKER"
      reason      : one human-readable line
      post_only   : True only for MAKER_REST
      limit_price : the rest level (None for TAKER)
    Never raises; bad inputs fall back to TAKER (dampen-only: a
    maker failure degrades to the current behavior, never blocks).
    """
    verdict = {
        "action": "TAKER",
        "reason": "default",
        "post_only": False,
        "limit_price": None,
    }
    try:
        side_u = str(side).upper()
        if side_u not in ("BUY", "SELL"):
            verdict["reason"] = "unknown side"
            return verdict
        level = float(level)
        price = float(price)
        if level <= 0 or price <= 0:
            verdict["reason"] = "bad level/price"
            return verdict

        # Pullback distance: how far price must retrace AGAINST the
        # trade to reach the level. BUY: level below price -> positive.
        # SELL: level above price -> positive. Positive = restable
        # maker territory; non-positive = price already at/beyond the
        # level (a post-only rest would be exchange-rejected).
        distance = (price - level) if side_u == "BUY" else (level - price)
        if distance > 0:
            # Level is a pullback target: restable (maker territory).
            if atr is not None and atr > 0:
                if distance / atr > max_rest_distance_atr:
                    verdict["reason"] = (
                        f"level {distance / atr:.2f} ATR away — stale"
                    )
                    return verdict
            verdict.update(
                {
                    "action": "MAKER_REST",
                    "reason": (
                        f"level {'below' if side_u == 'BUY' else 'above'} price: rest post-only"
                    ),
                    "post_only": True,
                    "limit_price": level,
                }
            )
            return verdict

        # distance <= 0: the level is already crossed by price — a
        # post-only rest there would be rejected; the move is live.
        # Take (market) instead of watching it leave (take-if-crossed).
        verdict["reason"] = "price already at/beyond level: take-if-crossed"
        return verdict
    except (TypeError, ValueError):
        verdict["reason"] = "bad inputs"
        return verdict
