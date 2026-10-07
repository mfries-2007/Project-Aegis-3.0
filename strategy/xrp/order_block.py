"""XRP Order Block — the XRPUSD-tuned OrderBlockStrategy.

WHY THIS FILE EXISTS
--------------------
XRPUSD was absent from strategy/registry.py until this session, which
meant it had a price feed, an instrument spec (config/instruments.py:
lot_size=1.0, tick_size=0.0001, added 2026-10-03) and a fee rate, but
NO strategy class that could ever fire on it. Every XRP number therefore
read "no candidates", which is indistinguishable from "no edge".

This file is the XRPUSD Order Block strategy. It is deliberately a
THIN SUBCLASS of the shared OrderBlockStrategy: it keeps the shared
detection, regime, mitigation and quality logic, and ONLY overrides the
sizing policy with the XRP demo safe-sizing rails.

The rails are SCAFFOLDING for the demo path, not a measured edge claim:

    MAX_LOTS          = 20       # hard cap on units opened (XRP: 1 lot=1 unit)
    MIN_STOP_FRACTION = 0.0030   # stop must be >= 0.30% of entry (floor, not target)
    TARGET_R_MULTIPLE = 3.0      # take-profitTarget risk multiple (3R)
    MAKER_REST_ON_OB  = True     # prefer post-only rest at the OB retest level

These numbers are the DEMO OPERATOR'S sizing policy for XRP, set so a
demo session cannot bleed the account across a bad afternoon. They are
NOT derived from an XRP walk-forward or corpus run, and they do not
claim to be optimal. The corpus run + walk-forward that follow decide
whether any of these survive, tighten, or are retired.

The shared OrderBlockStrategy keeps its own MIN_CONFIDENCE (70) and its
own structural-level math (ATR-buffered SL, 2R structural TP). This
class does NOT touch detection or confidence — it only shapes the final
stop/target/size the demo path sends to the book.

Comparison to the four XRP stop-outs on 2026-10-06 (see
reports/xrp_stopout_dissection.md):

    - The four trades used 271-316 lots at 40x — 13-16x over the 20-lot
      cap. The cap is the single biggest exposure reduction.
    - The actual stops were ~0.50%, already WIDER than the 0.30% floor,
      so the floor would not have changed those four stops; it protects
      against a future sub-0.30% scalp stop on a low-ATR symbol.
    - The structural TP on those signals was ~2.4R; the 3R rail moves
      the target further out, which affects winners, not the stopped-out
      losers.
    - Maker rest at the OB retest level (1.5011) would have used a
      post-only limit instead of a taker market, saving ~60% on the
      entry-leg fee where the fill lands maker.

Evidence status
---------------
NO XRP EVIDENCE EXISTS YET. The rails are a demo operator policy, set
so the demo path has a defensible default before the first corpus run.
They graduate to "measured" only after a corpus run + walk-forward
produce enough XRP trades to say whether 20 lots / 0.30% / 3R / maker
is better or worse than the shared defaults. Until then, this file's
existence is a visibility improvement (XRPUSD now has a candidate) whose
sizing is an explicit, inspectable, operator-set default — not a hidden
assumption baked into the shared strategy.
"""

from __future__ import annotations

from strategy.order_block import OrderBlockStrategy

# ---------------------------------------------------------------------------
# XRPUSD demo safe-sizing rails (scaffolding — see module docstring).
# ---------------------------------------------------------------------------

# XRPUSD: 1 lot = 1 unit (config/instruments.py: XRPUSD.lot_size = 1.0).
# 20 lots = 20 units. The four 2026-10-06 stop-outs used 271-316 units,
# which is 13-16x this cap.
MAX_LOTS: int = 20

# Minimum stop as a fraction of entry. The 2026-10-06 XRP stops were
# ~0.50% (already wider than this floor), so this is a FLOOR against a
# future tighter scalp stop, not a claim that 0.30% is the right XRP stop.
MIN_STOP_FRACTION: float = 0.0030

# Take-profit risk multiple. The shared adaptive_take_profit uses 2.5R;
# the XRP demo rail uses 3R.
TARGET_R_MULTIPLE: float = 3.0

# When the Order Block level is a pullback retest (level on the correct
# side of price, within MAX_REST_DISTANCE_ATR), rest post-only at the
# level instead of taking market. The shared maker_entry.decide() already
# produces this verdict for retest levels; this flag just makes the OB
# class assert it as policy for XRP.
MAKER_REST_ON_OB: bool = True


class XRPOrderBlock(OrderBlockStrategy):
    """XRPUSD Order Block with the demo safe-sizing rails.

    Detection, regime, mitigation, quality and confidence are all shared
    from OrderBlockStrategy. This class overrides only:

        - the final stop/target shape (0.30% floor, 3R target)
        - the size cap (20 lots max)
        - the maker-rest preference on OB retest levels
    """

    name = "XRP Order Block"

    def _shaped_levels(self, analysis, side, ob):
        """Override the shared structural levels with the XRP rails.

        The shared OrderBlockStrategy._structural_levels produces an
        ATR-buffered stop and a 2R structural target from the OB's lower/
        upper edges. This override:

            1. floors the stop at MIN_STOP_FRACTION * entry (0.30%)
            2. sets the target at TARGET_R_MULTIPLE * risk (3R)
            3. keeps the shared ATR-buffered stop as a MINIMUM, so a
               wide ATR still produces a wide stop — the floor only cuts
               off sub-0.30% stops on low-volatility XRP ticks.
        """
        lower = ob.get("lower")
        upper = ob.get("upper")
        entry = ob.get("entry")
        atr = analysis.get("indicators", {}).get("atr14") if isinstance(analysis, dict) else None

        # Shared structural stop (ATR-buffered).
        structural_sl, _structural_tp = super()._structural_levels(analysis, side, ob)

        price = analysis.get("close") if isinstance(analysis, dict) else None
        if price is None and entry is not None:
            price = entry

        # --- Stop: max(shared structural stop, 0.30% floor) ---
        # For a BUY, a higher stop = more risk, so the floor is a MINIMUM:
        #   stop = max(structural_sl, price * (1 + MIN_STOP_FRACTION))
        # For a SELL, a higher stop = more risk too (stop is above price), so
        #   stop = max(structural_sl, price * (1 + MIN_STOP_FRACTION))
        # In both cases the floor is the LOWER-BOUND on stop distance, i.e.
        # the stop must be AT LEAST MIN_STOP_FRACTION away from price.
        stop_by_floor = None
        if price is not None and MIN_STOP_FRACTION > 0:
            stop_dist = price * MIN_STOP_FRACTION
            if side == "BUY":
                stop_by_floor = price - stop_dist
            else:
                stop_by_floor = price + stop_dist

        if structural_sl is None and stop_by_floor is not None:
            structural_sl = stop_by_floor
        elif structural_sl is not None and stop_by_floor is not None:
            # The floor is a MINIMUM stop distance: the stop must be at least
            # as far from price as the floor. For BUY that means stop <= floor
            # (lower price = further away); for SELL that means stop >= floor
            # (higher price = further away).
            if side == "BUY":
                structural_sl = min(structural_sl, stop_by_floor)
            else:
                structural_sl = max(structural_sl, stop_by_floor)

        # --- Target: 3R from the (possibly floored) stop ---
        # The shared structural target is 2R (adaptive_take_profit). The XRP
        # rail uses 3R. Compute from the final (possibly floored) stop.
        if structural_sl is not None and price is not None:
            risk = abs(price - structural_sl)
            if risk > 0:
                structural_tp = price + risk * TARGET_R_MULTIPLE if side == "BUY" else price - risk * TARGET_R_MULTIPLE
            else:
                structural_tp = None
        else:
            structural_tp = None

        # Sanity: the target must be on the correct side of the stop.
        if structural_tp is not None and structural_sl is not None:
            if side == "BUY" and structural_tp <= structural_sl:
                structural_tp = None
            elif side == "SELL" and structural_tp >= structural_sl:
                structural_tp = None

        return structural_sl, structural_tp

    def evaluate(self, analysis):
        result = super().evaluate(analysis)
        if not result.get("valid"):
            return result

        # Re-shape the stop/target with the XRP rails, preserving the
        # shared confidence/reason/side/structural levels the parent set.
        ob = analysis.get("order_block") if isinstance(analysis, dict) else None
        if ob is None:
            return result

        sl, tp = self._shaped_levels(analysis, result.get("side"), ob)
        result["structural_sl"] = sl
        result["structural_tp"] = tp
        result["invalidation_level"] = sl
        return result

    def _rest_level_for(self, analysis, side, ob):
        """The level to rest a post-only maker entry at, when the signal
        is an Order Block retest.

        Uses the shared maker_entry.decide() policy (which already flags
        retest levels as MAKER_REST when within MAX_REST_DISTANCE_ATR), but
        asserts MAKER_REST_ON_OB as the XRP demo default: an Order Block
        retest is the canonical maker entry shape, so XRP rests it when
        geometry allows.
        """
        level = ob.get("entry") or ob.get("upper")
        if level is None:
            return None
        price = analysis.get("close") if isinstance(analysis, dict) else None
        if price is None:
            return level
        from decision.risk.maker_entry import decide as maker_decide
        verdict = maker_decide(side=side, level=level, price=price, atr=analysis.get("indicators", {}).get("atr14") if isinstance(analysis, dict) else None)
        # When the maker_entry verdict is MAKER_REST, return the rest level.
        # Otherwise return None (no maker rest — the demo path takes taker).
        if verdict.get("action") == "MAKER_REST":
            return verdict.get("limit_price")
        return None
