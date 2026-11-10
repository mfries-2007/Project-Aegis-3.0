"""Mean-reversion scoring authority.

WHY THIS EXISTS
---------------
ConfluenceEngine and ProbabilityEngine are *trend* scorers: a bullish BOS, a
bullish order block, higher-timeframe alignment, a directional volume push.
They answer "how much of the trend does this side agree with?".

A mean-reversion entry is a lone dissenter by construction -- it fades the
tape those engines score. Measured on XRPUSD SWING (2026-11-02 probe, 2880
bars): 136 strategy fires -> 95 candidates valid -> **0 execute-grade**. The
funnel showed verdict_execute_grade = 0 with every candidate failing the
tier, because confidence ~24-35 and edge ~38-45 against floors of 75/65.
Those numbers are not evidence that the reversion setups were weak; they are
the trend scorers grading a contrarian setup with the wrong rubric.

This module scores a reversion setup on ITS OWN evidence, all of it
observable on the current bar (no look-ahead):

    stretch    how far price sits from the mean, in ATR units
    exhaustion how extreme RSI is at that stretch
    breach     whether price has actually broken the Bollinger band
    context    whether the tape is ranging (ADX) or trending (do not fade)
    turn       whether momentum is starting to come back

Every component only earns points when the fact is true on this bar, and a
reason is only emitted when the component is materially true -- so the
downstream confluence-count gate keeps meaning something.

`score` is the reversion confidence (0-100) and `edge` is a probability
(30-88) derived monotonically from it, so a deeper, better-located stretch
outranks a shallow one instead of both landing in the same tier.
"""

from __future__ import annotations

import os

# Strategy families that mean-revert. Resolved through
# strategy.registry.base_strategy_name first, so "XRP RSI Reversion" and
# "RSI Reversion" are the same family.
REVERSION_FAMILIES = (
    "VWAP Reversion",
    "RSI Reversion",
    "BB RSI Reversion",
    "Connors RSI",
    "Mean Reversion",
    # 2026-11-03 XRP SWING pair (strategy/xrp_swing). They are
    # mean-reversion by construction -- they fade a displacement from a
    # mean -- so they must be scored by THIS authority, not by the trend
    # scorers that would grade a contrarian setup with the wrong rubric.
    "Swing VWAP Reversion",
    "Swing Range Reversion",
)

# Minimum score for a reversion signal to be admissible at all. Below this
# a band touch is just noise, and admitting noise is how a reversion roster
# turns into a losing one.
MIN_SCORE_ENV = "AEGIS_REVERSION_MIN_SCORE"
MIN_SCORE_DEFAULT = 55.0

# Hard tape veto (registered 2026-11-03).
#
# Component 4 below only SUBTRACTS points for a trending tape, so a large
# enough stretch can still buy admission into an ADX-40 trend -- which is
# exactly the trade that pays 1R of stop for a bounce that never comes.
# Measured on the corrected reversion roster (10d XRPUSD SWING, 1m,
# 2026-11-03): 23 trades, 78.3% WR, average +0.041R gross -- and still net
# negative, because at a 6xATR stop the round-trip fee is 0.076R. Winning
# more often is the only way to beat a fee that costs more than the edge,
# and refusing counter-trend fades is the cheapest way to win more often.
#
# Unset (the live default) keeps today's behaviour: penalty only.
MAX_ADX_ENV = "AEGIS_REVERSION_MAX_ADX"


def _max_adx():
    raw = os.environ.get(MAX_ADX_ENV, "").strip()
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _min_score():
    raw = os.environ.get(MIN_SCORE_ENV, "").strip()
    if not raw:
        return MIN_SCORE_DEFAULT
    try:
        return float(raw)
    except ValueError:
        return MIN_SCORE_DEFAULT


def is_reversion(strategy_name):
    """True when the named strategy is a mean-reversion family member."""
    if not strategy_name:
        return False
    try:
        from strategy.registry import base_strategy_name

        name = base_strategy_name(strategy_name)
    except Exception:  # noqa: BLE001 - never let a name lookup block a decision
        name = strategy_name
    return name in REVERSION_FAMILIES


def _clamp(value, low, high):
    return max(low, min(value, high))


class ReversionAuthority:
    """Scores a reversion setup on reversion-native evidence."""

    def evaluate(self, analysis, strategy_name, side, trade_mode="SWING"):
        side = str(side or "").upper()
        if side not in ("BUY", "SELL") or not is_reversion(strategy_name):
            return {"applicable": False}

        indicators = analysis.get("indicators") or {}
        close = indicators.get("close") or analysis.get("price")
        atr = indicators.get("atr14")
        rsi = indicators.get("rsi14")
        adx = indicators.get("adx14")
        vwap = indicators.get("vwap")
        bands = indicators.get("bollinger") or {}
        macd = indicators.get("macd") or {}

        try:
            close = float(close)
            atr = float(atr)
        except (TypeError, ValueError):
            return {"applicable": False}

        if close <= 0 or atr <= 0:
            return {"applicable": False}

        # Signed stretch: positive when price is on the side a reversion
        # entry would fade (below the mean for BUY, above it for SELL).
        mean = float(vwap) if isinstance(vwap, (int, float)) and vwap else None
        if mean is None:
            middle = bands.get("middle")
            mean = float(middle) if isinstance(middle, (int, float)) else close
        stretch_atr = (
            (mean - close) / atr if side == "BUY" else (close - mean) / atr
        )

        reasons = []
        score = 0.0

        # ---- 1. Displacement from the mean (max 42) -------------------
        stretch_points = _clamp(stretch_atr * 16.0, 0.0, 42.0)
        score += stretch_points
        if stretch_atr >= 1.0:
            reasons.append(
                f"Price {stretch_atr:.2f} ATR "
                f"{'below' if side == 'BUY' else 'above'} VWAP"
            )

        # ---- 2. RSI exhaustion (max 24) ------------------------------
        if isinstance(rsi, (int, float)):
            extremity = (50.0 - float(rsi)) if side == "BUY" else (float(rsi) - 50.0)
            rsi_points = _clamp(extremity * 0.7, 0.0, 24.0)
            score += rsi_points
            if extremity >= 15.0:
                reasons.append(
                    f"RSI {float(rsi):.1f} "
                    f"{'oversold' if side == 'BUY' else 'overbought'}"
                )

        # ---- 3. Bollinger breach (max 14) ----------------------------
        band = bands.get("lower") if side == "BUY" else bands.get("upper")
        if isinstance(band, (int, float)) and band:
            band = float(band)
            beyond = (band - close) if side == "BUY" else (close - band)
            if beyond >= 0:
                score += 14.0
                reasons.append(
                    "Close beyond "
                    f"{'lower' if side == 'BUY' else 'upper'} Bollinger band"
                )
            elif beyond >= -0.05 * atr:
                score += 7.0

        # ---- 4. Context: fade a range, never a trend (max 12, min -12) --
        if isinstance(adx, (int, float)):
            adx = float(adx)
            if adx >= 35.0:
                # A 35+ ADX is a directional regime; fading it is the single
                # most expensive mistake a reversion book makes.
                score -= 12.0
            elif adx >= 28.0:
                pass
            elif adx >= 20.0:
                score += 8.0
                reasons.append(f"Range context (ADX {adx:.0f})")
            else:
                score += 12.0
                reasons.append(f"Flat tape (ADX {adx:.0f})")

        # ---- 5. Turn: momentum starting to come back (max 8) ----------
        histogram = macd.get("histogram") if isinstance(macd, dict) else None
        prev = macd.get("histogram_prev") if isinstance(macd, dict) else None
        if isinstance(histogram, (int, float)) and isinstance(prev, (int, float)):
            turning = histogram > prev if side == "BUY" else histogram < prev
            if turning:
                score += 8.0

        score = int(round(_clamp(score, 0.0, 100.0)))

        # ---- hard tape veto -----------------------------------------
        # Refuse the fade outright when the tape is directional, instead
        # of letting displacement outvote the context penalty.
        max_adx = _max_adx()
        tape_veto = False
        if (
            max_adx is not None
            and isinstance(adx, (int, float))
            and float(adx) >= max_adx
        ):
            tape_veto = True

        min_score = _min_score()
        admissible = (
            bool(reasons)
            and len(reasons) >= 2
            and score >= min_score
            and not tape_veto
        )

        # Edge is monotone in the score so the verdict's edge floor and the
        # confidence tier move together instead of fighting each other.
        edge = int(round(_clamp(42.0 + 0.5 * score, 30.0, 88.0)))

        return {
            "applicable": True,
            "side": side,
            "score": score,
            # Carried so the funnel can say WHY a tape veto never fired:
            # a missing/None ADX and a genuinely calm tape look identical
            # from the outside.
            "adx": float(adx) if isinstance(adx, (int, float)) else None,
            "edge": edge,
            "reasons": reasons,
            "admissible": admissible,
            "tape_veto": tape_veto,
            "max_adx": max_adx,
            "stretch_atr": round(stretch_atr, 3),
            "min_score": min_score,
        }
