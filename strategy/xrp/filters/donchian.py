"""XRP Donchian Breakout filters — the per-symbol, per-strategy filter layer.

WHY A FOLDER AND NOT MORE CLASS ATTRIBUTES
------------------------------------------
`strategy/donchian_breakout.py` is shared by BTC, ETH and XRP. Its
class attributes (CHANNEL_PERIOD, STOP_ATR_MULT, TP_R) are the SHARED
geometry, and `strategy/xrp/donchian.py` already moulds them per symbol
via config/strategy_config.py params. That is the right split for
GEOMETRY: a channel period is a property of the instrument's trend
structure, and the 2026-10-10 scan chose 34 on XRP's own tape.

But the CONFIRMATION filters are a different question. A confirmation
filter is a bet about WHICH breakouts will follow through, and that
bet is made on evidence from one symbol's ledger. Putting it on the
shared class means every symbol inherits a filter tuned on someone
else's tape, and the audit trail cannot say which symbol a filter came
from. So the XRP Donchian confirmation logic lives HERE, and
`XRPDonchianBreakout.evaluate` delegates to it. The shared class keeps
the geometry and the base scoring; its own confirmation filters
(regime alignment, ADX tiers) are untouched.

Each gate below is a named function with a docstring saying what it
measures, so a filter can be removed or tuned by name without reading
the shared file. Nothing here changes a decision until the gate is
measured on the dev ledger and the holdout is re-run to confirm it
survived.

    python -m strategy.xrp.filters.donchian --help
"""
from __future__ import annotations

from strategy.donchian_breakout import _donchian


def regime_aligned(side, regime):
    """True when the breakout direction agrees with the labeled regime.

    Mirrors the shared check exactly (side == BUY and TRENDING_BULL, or
    SELL and TRENDING_BEAR). Wrapped rather than imported so the XRP
    filter module owns the call site and a future XRP-specific regime
    mapping edits here without touching the shared class.
    """
    regime = str(regime or "").upper()
    return (side == "BUY" and regime == "TRENDING_BULL") or (
        side == "SELL" and regime == "TRENDING_BEAR"
    )


def adx_tier(adx):
    """The ADX confirmation tier the shared scorer uses.

    Returns the (label, points) pair, or None when ADX is unreadable.
    Mirrors donchian_breakout's two-tier ADX so the filter module can
    substitute a measured XRP threshold without rewriting the shared
    arithmetic.
    """
    if adx is None:
        return None
    try:
        adx = float(adx)
    except (TypeError, ValueError):
        return None
    if adx >= 30:
        return ("adx_strong", 7)
    if adx >= 20:
        return ("adx_support", 15)
    return None


def channel(candles, period=34):
    """The Donchian channel over `period` candles BEFORE the last.

    Re-export of the shared `_donchian` so the filter module is the single
    call site for XRP's channel geometry; changing the period here is a
    one-line edit with the measurement attached.
    """
    return _donchian(candles, period)