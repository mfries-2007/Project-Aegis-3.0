"""
Swing fee-wall geometry — 2026-09-20 round evidence.

The 2026-09-20 4-launcher round showed SWING mode dying to its own stop
geometry: stops anchored to 1m ATR14 x 1.8-2.5 put ~0.28% of notional at
risk on a multi-hour thesis, so 361 of 561 BTC swing trades stopped out
within 15 minutes (15.5% win rate) and round-trip fees (~42% of the risk
distance per trade) dwarfed the 2.5R edge (27.5% win rate needs 28.6% to
break even BEFORE fees). Gross was -3.26 while fees were -46.80.

This module re-anchors SWING risk to the 15m chart, mirroring the SCALP
5m redesign in scalp_geometry.py:

- SL distance = SWING_STOP_ATR_MULT x ATR14 computed on 15m-aggregated
  candles (~4x the 1m stop distance, fee share drops to ~10-15%)
- TP = SWING_TP_R x risk (2.5R — the existing adaptive_take_profit
  multiple, so ONLY the stop anchor changes)

When the 1m window is too short to build 15m ATR14, the caller falls back
to the 1m adaptive path for backtest warm-up continuity; live refuses the
1m fallback (same policy as the scalp redesign).
"""

import os

from decision.risk.fee_wall import min_stop_fraction
from decision.risk.scalp_geometry import _round_up
from indicators.atr import atr as atr14

SWING_STOP_ATR_MULT = 2.0
SWING_TP_R = 2.5

# ---------------------------------------------------------------------
# Research knobs (2026-10-31, XRP SWING winrate campaign).
#
# Win rate is not a filter property, it is a RATIO property: with a
# target at 2.5R the break-even win rate is 28.6% and the measured XRP
# cells sit at ~35%, so the geometry itself pins the result. Moving the
# target closer than the stop (TP < 1R) moves the break-even win rate up
# toward 65-70% and makes a 75% cell arithmetically reachable.
#
# These knobs exist so a registered round sets them on its launch line
# instead of editing this module (the code path stays one path, and the
# defaults below are byte-identical to the pre-2026-10-31 behaviour).
#
#   AEGIS_SWING_TP_R                 global target multiple of risk
#   AEGIS_SWING_TP_R_<SYMBOL>        per-symbol target (XRPUSD etc.)
#   AEGIS_SWING_STOP_ATR_MULT        global stop = mult x 15m ATR14
#   AEGIS_SWING_STOP_ATR_MULT_<SYM>  per-symbol stop multiplier
#
# Per-symbol beats global; unset falls through to the constants above
# (and SWING_TP_R_BY_SYMBOL for the target), so no existing cell moves.
# ---------------------------------------------------------------------


def _env_float(*names):
    """First parseable float among ``names``; None when none is set.

    Read per call, not at import: a research round that iterates
    configs inside one process must see its own overrides.
    """
    for name in names:
        if not name:
            continue
        raw = os.environ.get(name)
        if raw is None or not str(raw).strip():
            continue
        try:
            return float(str(raw).strip())
        except ValueError:
            continue
    return None


def swing_stop_atr_mult(symbol=None):
    """Stop-distance multiplier for this symbol (env override aware)."""
    value = _env_float(
        f"AEGIS_SWING_STOP_ATR_MULT_{symbol}" if symbol else None,
        "AEGIS_SWING_STOP_ATR_MULT",
    )
    return SWING_STOP_ATR_MULT if value is None else value


def swing_tp_r(symbol=None):
    """Target multiple of risk for this symbol (env override aware)."""
    value = _env_float(
        f"AEGIS_SWING_TP_R_{symbol}" if symbol else None,
        "AEGIS_SWING_TP_R",
    )
    if value is not None:
        return value
    return SWING_TP_R_BY_SYMBOL.get(symbol, SWING_TP_R)

# D6b (2026-10-23, ETH swing procedure): per-symbol TP overrides for
# the mode-default path. After D5 emptied SWING_STRUCTURAL_STRATEGIES,
# ETH ADX's mould is inert on SWING -- TP comes from SWING_TP_R -- so
# D6a (mould TP_R 2.5 -> 3.5) produced a byte-identical run. ETH's
# pre-registered target moves HERE instead. Dev evidence for 3.5R:
# gross = WR*4.5 - 1 clears the 0.24R fee-share hurdle iff post-change
# WR >= 27.6% (29% measured at 2.5R, avg win pinned exactly at the
# target, so the tail beyond 2.5R is currently truncated for free).
# Symbols not listed keep SWING_TP_R byte for byte -- other cells are
# untouched (operator: ETH swing only, keep the rest aside).
SWING_TP_R_BY_SYMBOL = {
    "ETHUSD": 3.5,
}

# Fee-wall floor, DERIVED from decision/risk/fee_wall.py rather than
# hand-copied here: 2 x 0.059% taker / stop_fraction <= 0.25 => stop
# >= 0.472% of price, and this module used to carry its own literal
# 0.0048. Two copies of one wall drift — a fee tier (AEGIS_FEE_DISCOUNT,
# or Delta moving the tier) would shift the wall while this constant
# stayed put. At Delta's list tier the derived value is still 0.0048,
# so no stop on disk moves.
#
# Round-8 autopsy: 487 of 952 swing fires died on the fee wall in an
# 8k-candle probe because the 15m-ATR stop contracted below the wall in
# quiet regimes. Same viability-by-construction clamp as scalp.
#
# MAKER-AWARE (2026-10-03): as in scalp_geometry, this clamp is what
# actually sets the stop distance — the wall only refuses. Pass
# ``min_stop_fraction`` per call for a maker entry; omitting it keeps
# the taker floor exactly as before. See decision/risk/fee_wall.py.


def stop_fraction_floor(entry_leg="taker", maker_fill_probability=0.0,
                        symbol=None, exit_leg=None):
    """Stop floor for the entry leg this candidate will actually use.

    Resolves decision/risk/fee_wall.min_stop_fraction and rounds it UP
    (see _round_up), so it tracks the configured fee tier.
    """
    return _round_up(
        min_stop_fraction(
            symbol,
            entry_leg=entry_leg,
            maker_fill_probability=maker_fill_probability,
            exit_leg=exit_leg,
        )
    )


# The taker floor at import time, for readers that want a named
# constant. swing_stop_loss() re-derives per decision.
MIN_VIABLE_STOP_FRACTION = stop_fraction_floor()

# ATR14 on the 15m aggregate needs 15 buckets = 225 one-minute candles.
SWING_MIN_1M_CANDLES = 225

BUCKET_SECONDS = 15 * 60


def aggregate_15m_candles(candles):
    """
    Merge one-minute candles into aligned 15m OHLC buckets.

    Buckets align on epoch time (time - time % 900), so the aggregate
    matches the exchange's own 15m boundaries. Same merge semantics as
    scalp_geometry.aggregate_5m_candles (kept separate so the tested 5m
    module is untouched): a partial trailing bucket is still emitted.
    """
    buckets = {}
    for candle in candles or []:
        if not isinstance(candle, dict):
            continue
        time = candle.get("time")
        if time is None:
            continue
        key = int(time) // BUCKET_SECONDS
        bucket = buckets.get(key)
        if bucket is None:
            buckets[key] = {
                "time": key * BUCKET_SECONDS,
                "open": candle.get("open"),
                "high": candle.get("high"),
                "low": candle.get("low"),
                "close": candle.get("close"),
                "volume": candle.get("volume") or 0,
            }
            continue
        bucket["high"] = max(bucket["high"], candle.get("high"))
        bucket["low"] = min(bucket["low"], candle.get("low"))
        bucket["close"] = candle.get("close")
        bucket["volume"] = bucket["volume"] + (candle.get("volume") or 0)
    return [buckets[key] for key in sorted(buckets)]


def atr_15m(candles, precomputed=None):
    """
    ATR14 of the 15m aggregate of a 1m candle window; None when the
    window is too short for a meaningful 15m ATR.

    `precomputed`: engine-built 15m buckets (see scalp_geometry.atr_5m
    for the measured rationale — same double-build disease, 15m side).
    """
    buckets = precomputed if precomputed is not None else aggregate_15m_candles(candles)
    if len(buckets) < 15:
        return None
    return atr14(buckets, 14)


def swing_stop_loss(side, entry, atr_15m_value, min_stop_fraction=None,
                    symbol=None):
    """SL = entry -/+ max(SWING_STOP_ATR_MULT x 15m ATR, fee-wall floor).

    The same viability-by-construction clamp as the scalp geometry:
    quiet regimes get the fee-floor stop instead of producing geometry
    the decision layer then refuses (round-8 funnel: 487/952 fires).

    ``min_stop_fraction`` overrides the floor for a maker entry; None
    (the default) re-derives the taker floor from
    decision/risk/fee_wall on every call, so the clamp tracks the
    configured fee tier instead of a stale literal.
    """
    if atr_15m_value is None:
        return None
    floor = (
        stop_fraction_floor()
        if min_stop_fraction is None
        else float(min_stop_fraction)
    )
    distance = max(
        atr_15m_value * swing_stop_atr_mult(symbol),
        entry * floor,
    )
    if side == "BUY":
        return entry - distance
    return entry + distance


def swing_take_profit(side, entry, stop, tp_r=None, symbol=None):
    """TP = tp_r x risk; None resolves the symbol/default multiple.

    ``tp_r`` is how a caller-forced multiple reaches the target;
    otherwise the per-symbol env override, then SWING_TP_R_BY_SYMBOL,
    then SWING_TP_R apply — so an unset environment is byte-identical
    to the pre-2026-10-31 behaviour.
    """
    if stop is None:
        return None
    risk = abs(entry - stop)
    mult = swing_tp_r(symbol) if tp_r is None else float(tp_r)
    if side == "BUY":
        return entry + risk * mult
    return entry - risk * mult


def swing_levels(side, entry, candles, precomputed_15m=None,
                 min_stop_fraction=None, symbol=None):
    """
    Full swing SL/TP pair from a 1m candle window.

    Returns (stop_loss, take_profit, atr_15m). (None, None, None) when
    the window is too short for 15m ATR14 — the caller falls back to the
    1m adaptive path in backtests and refuses the trade live.

    `precomputed_15m` skips re-aggregating the 1m window when the
    caller already holds the 15m buckets (backtest engine hot path).
    """
    value = atr_15m(candles, precomputed=precomputed_15m)
    if value is None:
        return None, None, None
    stop = swing_stop_loss(
        side, entry, value, min_stop_fraction=min_stop_fraction,
        symbol=symbol,
    )
    target = swing_take_profit(side, entry, stop, symbol=symbol)
    return stop, target, value
