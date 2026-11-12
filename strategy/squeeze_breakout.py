"""Squeeze Breakout strategy — volatility-coil expansion, ported.

Reference: the Bollinger-band squeeze breakout family (John Carter's
TTM squeeze; the "BBSqueeze" strategies across the freqtrade and
backtrader corpora). Canonical pattern: volatility coils (bands pinch,
range contracts) inside an established trend, then price expands out of
the coil in the trend's direction — the entry fires on the expansion,
not the coil.

Why this port: the indicator engine has always computed the Bollinger
payload (indicators/bollinger.py) but no strategy in the roster ever
consumed it — an orphaned signal sitting in every analysis dict. This
strategy uses it as expansion confirmation on top of the coil geometry.

AEGIS adaptations (documented deviations):
- Coil detection uses candle geometry (N-candle range vs ATR) rather
  than band-width history, which the single-snapshot payload cannot
  provide — the same anti-lookahead rule as the Donchian port applies
  (the breakout candle is excluded from its own coil).
- Exits are engine-managed: the strategy supplies entry + structural
  levels only, with the roster's fee-wall floor.
"""

from strategy.base_strategy import BaseStrategy
from strategy.confidence_score import ConfidenceScore
from strategy.helpers import (
    clamp,
    make_result,
    num,
    resolve_price,
    safe_dict,
    upper,
)

COIL_PERIOD = 20       # candles defining the coil
COIL_ATR_MULT = 4.0    # coil range must be <= 4x ATR (tight coil)
MIN_STOP_FRACTION = 0.0025   # fee-wall floor (same bar as Donchian)
STOP_ATR_MULT = 1.25
TP_R = 2.0


def _coil_extremes(candles, period):
    """Highest high / lowest low of the `period` candles BEFORE the last."""
    window = candles[-(period + 1) : -1]
    if len(window) < period:
        return None, None
    highs = [num(c.get("high")) for c in window]
    lows = [num(c.get("low")) for c in window]
    if any(h is None for h in highs) or any(l is None for l in lows):
        return None, None
    return max(highs), min(lows)


def _resample(candles, minutes):
    """Aggregate candles into `minutes` bars (open/high/low/close/volume).

    The ETH book is measured on 15m bars, and the app feeds 1m candles into
    every strategy. Without this the live book would be a 1m squeeze book --
    a different strategy with different economics (ETH squeeze measured PF
    0.59 at 5m against PF 1.34 at 15m).
    """
    if not minutes or minutes <= 1:
        return candles
    bucket = []
    for candle in candles:
        stamp = num(candle.get("time"))
        if stamp is None:
            continue
        slot = int(stamp // (minutes * 60))
        if bucket and bucket[-1][0] == slot:
            bucket[-1][1].append(candle)
        else:
            bucket.append((slot, [candle]))
    out = []
    for slot, group in bucket:
        highs = [num(c.get("high")) for c in group]
        lows = [num(c.get("low")) for c in group]
        vols = [num(c.get("volume")) or 0.0 for c in group]
        closes = [num(c.get("close")) for c in group]
        if any(h is None for h in highs) or any(l is None for l in lows):
            continue
        closes = [c for c in closes if c is not None]
        if not closes:
            continue
        out.append({
            "time": slot * minutes * 60,
            "open": num(group[0].get("open")),
            "high": max(highs),
            "low": min(lows),
            "close": closes[-1],
            "volume": sum(vols),
        })
    return out


def _atr(candles, period=14):
    """Simple ATR over the given bars, so a resampled book measures its own
    volatility rather than inheriting the 1m bundle's."""
    if len(candles) <= period:
        return None
    ranges = []
    for i in range(1, len(candles)):
        high = num(candles[i].get("high"))
        low = num(candles[i].get("low"))
        prev = num(candles[i - 1].get("close"))
        if high is None or low is None or prev is None:
            return None
        ranges.append(max(high - low, abs(high - prev), abs(low - prev)))
    return sum(ranges[-period:]) / period


class SqueezeBreakoutStrategy(BaseStrategy):

    name = "Squeeze Breakout"

    MIN_SCORE = 60

    # Measured moulding hook (2026-11-11, ETH). None = byte-identical legacy
    # behaviour: no resampling, the analysis' own ATR, the strategy's 1R ATR
    # geometry.
    RESAMPLE_MINUTES = None
    # Absolute target as a fraction of price -- never a fee multiple, which
    # would be re-priced by whichever round trip the process happens to hold.
    ANCHOR_TARGET_PCT = None
    ANCHOR_RR = 2.0

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)

        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        candles = analysis.get("candles") or []
        if self.RESAMPLE_MINUTES:
            candles = _resample(candles, self.RESAMPLE_MINUTES)
        if len(candles) < COIL_PERIOD + 15:
            return make_result(self.name, reason="Need more candles")

        indicators = safe_dict(analysis.get("indicators"))
        if self.RESAMPLE_MINUTES:
            atr = _atr(candles)
        else:
            atr = num(indicators.get("atr14"))
        if atr is None or atr <= 0:
            return make_result(self.name, reason="Missing ATR")

        coil_high, coil_low = _coil_extremes(candles, COIL_PERIOD)
        if coil_high is None or coil_low is None:
            return make_result(self.name, reason="No coil window")

        coil_range = coil_high - coil_low
        if coil_range <= 0:
            return make_result(self.name, reason="Degenerate coil")

        # -------------------------------------------------
        # SQUEEZE — the coil must actually be compressed
        # -------------------------------------------------
        if coil_range > COIL_ATR_MULT * atr:
            return make_result(
                self.name,
                reason=(
                    f"No squeeze: coil {coil_range:.4f} > "
                    f"{COIL_ATR_MULT}x ATR {atr:.4f}"
                ),
            )

        # -------------------------------------------------
        # EXPANSION — close beyond the coil extreme
        # -------------------------------------------------
        close = num(candles[-1].get("close"))
        if close is None:
            return make_result(self.name, reason="No close")

        if close > coil_high:
            side = "BUY"
        elif close < coil_low:
            side = "SELL"
        else:
            return make_result(
                self.name,
                reason="Squeezed but no expansion yet",
            )

        # -------------------------------------------------
        # FEE WALL — same floor as the rest of the roster
        # -------------------------------------------------
        stop_distance = STOP_ATR_MULT * atr
        if stop_distance < MIN_STOP_FRACTION * close:
            return make_result(
                self.name,
                side=side,
                reason=(
                    f"Stop {stop_distance:.4f} below the fee-wall floor "
                    f"({MIN_STOP_FRACTION * close:.4f})"
                ),
            )

        # -------------------------------------------------
        # CONFIRMATION SCORING
        # -------------------------------------------------
        score = ConfidenceScore(40, "squeeze_expansion")  # genuine squeeze + expansion
        reasons = [
            f"{COIL_PERIOD}-candle coil "
            f"{coil_range / atr:.1f}x ATR expanded"
        ]

        regime = upper(analysis.get("regime"))
        aligned = (side == "BUY" and regime == "TRENDING_BULL") or (
            side == "SELL" and regime == "TRENDING_BEAR"
        )
        if aligned:
            score.add(20, "regime_aligned")
            reasons.append("Regime aligned")
        elif regime == "RANGING":
            score.add(5, "range_expansion")

        # Bollinger payload confirmation (the orphaned signal): a BUY
        # expansion closing above the upper band (SELL below the lower)
        # is the textbook expansion start.
        bollinger = safe_dict(indicators.get("bollinger"))
        band_upper = num(bollinger.get("upper"))
        band_lower = num(bollinger.get("lower"))
        if band_upper is not None and band_lower is not None:
            if side == "BUY" and close >= band_upper:
                score.add(12, "band_break_long")
                reasons.append("Close above upper Bollinger band")
            elif side == "SELL" and close <= band_lower:
                score.add(12, "band_break_short")
                reasons.append("Close below lower Bollinger band")

        adx = num(indicators.get("adx14"))
        if adx is not None and adx >= 20:
            score.add(12, "adx_support")
            reasons.append(f"ADX {adx:.0f} supports expansion")

        if score.total < self.MIN_SCORE:
            return make_result(
                self.name,
                side=side,
                confidence=clamp(score.total),
                reason=f"Score {score} below floor {self.MIN_SCORE}",
            )

        confidence = clamp(score.total)

        if side == "BUY":
            structural_sl = close - stop_distance
            structural_tp = close + TP_R * stop_distance
        else:
            structural_sl = close + stop_distance
            structural_tp = close - TP_R * stop_distance

        # Fee-floor geometry: target = the measured wall, stop = target / RR.
        # Refuses the symbol outright when one lot cannot carry the stop.
        if self.ANCHOR_TARGET_PCT:
            from strategy.geometry import fit_stop_to_target

            target_distance = close * self.ANCHOR_TARGET_PCT
            anchored = fit_stop_to_target(
                close, target_distance, symbol=analysis.get("symbol"),
                rr=self.ANCHOR_RR,
            )
            if anchored is None:
                return make_result(
                    self.name,
                    reason="Stop too wide for one lot at this balance",
                )
            if side == "BUY":
                structural_sl = close - anchored
                structural_tp = close + target_distance
            else:
                structural_sl = close + anchored
                structural_tp = close - target_distance

        return self._valid(
            side,
            confidence,
            ", ".join(reasons),
            structural_sl=structural_sl,
            structural_tp=structural_tp,
            **score.as_extra(),
        )
