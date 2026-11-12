"""RSI(2) Scalp Reversion — the high-frequency, high-winrate scalp engine.

Evidence basis (research pass 2026-09-29): Larry Connors' RSI(2) mean
reversion is the most widely replicated 70-79% win-rate short-horizon
pattern (quantifiedstrategies.com, toptradingstrategy.com backtests):
buy a stretch EXTREME against a calm tape, exit fast at a modest
target. It is the complement of every trend strategy in the roster —
it wants exhaustion, they want continuation.

Why AEGIS needs it (round-5 scalp audit, 2026-09-29):
  - "scalp" holds p50 100m / p90 23h — swing trades in scalp clothes
  - 61-75% of scalp trades hit the full stop (geometry loses, not edge)
  - the 81+ band exists only ~32-36 times per 90 days per symbol
    (~50 trades/quarter total — the operator's rate complaint)

Design targets: holds of tens of minutes (1R target on a 5m-ATR stop,
fees ~25-35% of a win — survivable where sub-fee targets are not),
entries many times a day (RSI(2) extremes are 1m-frequent), win rate
>60% before moulding (Connors' edge is frequency x win rate, not R).

Confidence honesty: mean reversion never earns "high conviction" —
scores cap at 86 so this strategy cannot out-rank Donchian's breakouts
in the blended decision.
"""

from strategy.base_strategy import BaseStrategy
from strategy.resample import atr_of as _atr, resample_candles as _resample
from strategy.confidence_score import ConfidenceScore
from strategy.helpers import (
    clamp,
    make_result,
    num,
    resolve_price,
    safe_dict,
    upper,
)

# --- Signal parameters (per-symbol subclasses mould these) ------------
RSI_PERIOD = 2               # Connors' engine: RSI(2), not RSI(14)
RSI_EXTREME_BUY = 10         # entry when RSI2 drops below (Connors: 10)
RSI_EXTREME_SELL = 90
STRETCH_ATR_MIN = 1.2        # price at least this far from EMA anchor
EMA_ANCHOR_PERIOD = 50       # short-horizon fair value
VOL_SPIKE_MULT = 1.4         # capitulation bar vs 30-bar average volume
MIN_SCORE = 60
MAX_SCORE = 86               # MR never out-ranks trend conviction

# --- Geometry (1m bars in, 5m-ATR risk out) ---------------------------
STOP_ATR_MULT = 1.5          # x 5m ATR14 — beyond the noise band
TP_R = 1.0                   # 1R target: the high-winrate geometry
MAKER_REST_ATR_OFFSET = 0.25 # buy the flush: rest 0.25 ATR worse than here


def _rsi(closes, period):
    """Wilder RSI as list (None until `period` deltas exist)."""
    gains, losses = [], []
    out = [None] * len(closes)
    avg_gain = avg_loss = None
    for i in range(1, len(closes)):
        delta = closes[i] - closes[i - 1]
        gain, loss = max(delta, 0.0), max(-delta, 0.0)
        if avg_gain is None:
            gains.append(gain)
            losses.append(loss)
            if len(gains) < period:
                continue
            avg_gain = sum(gains) / period
            avg_loss = sum(losses) / period
        else:
            avg_gain = (avg_gain * (period - 1) + gain) / period
            avg_loss = (avg_loss * (period - 1) + loss) / period
        if avg_loss == 0:
            out[i] = 100.0 if avg_gain > 0 else 50.0
        else:
            rs = avg_gain / avg_loss
            out[i] = 100.0 - 100.0 / (1.0 + rs)
    return out


def _ema(values, period):
    if len(values) < period:
        return None
    k = 2.0 / (period + 1)
    ema = sum(values[:period]) / period
    for v in values[period:]:
        ema = v * k + ema * (1 - k)
    return ema


class RSIScalpReversionStrategy(BaseStrategy):

    name = "RSI Reversion"

    MIN_SCORE = MIN_SCORE

    # Instance-level tunables (module constants mirrored) so
    # StrategyEngine.apply_params -> config.get_symbol_params can
    # mould them per symbol WITHOUT forking this file. Before this,
    # only MIN_SCORE was an instance attribute, so get_symbol_params
    # had nothing valid to override on this strategy and the whole
    # per-symbol moulding layer was inert for the reversion family.
    # Mirrors the pattern donchian_breakout.py already uses.
    RSI_EXTREME_BUY = RSI_EXTREME_BUY
    RSI_EXTREME_SELL = RSI_EXTREME_SELL
    STRETCH_ATR_MIN = STRETCH_ATR_MIN
    VOL_SPIKE_MULT = VOL_SPIKE_MULT
    MAX_SCORE = MAX_SCORE
    STOP_ATR_MULT = STOP_ATR_MULT
    TP_R = TP_R
    # Maker rest depth: how far BELOW the flush we are willing to wait
    # before giving up and taking. Reversion is the single best maker
    # candidate in the roster — the limit sits where price is coming
    # BACK to, not chasing a move away from us — but without an
    # explicit level the maker verdict saw level == price, got
    # distance 0, and returned TAKER every single time.
    MAKER_REST_ATR_OFFSET = MAKER_REST_ATR_OFFSET

    # FEE-FLOOR GEOMETRY (2026-11-11, off unless set per symbol).
    #
    # The measured DOGE book does not use the 1R ATR geometry below: it aims at
    # a target that clears the fee wall by ANCHOR_FEE_MULT and derives the stop
    # from that target at ANCHOR_RR, which is what strategy.geometry does in the
    # probe. Without this switch the live book would trade different levels from
    # the ones that measured +4.916 / PF 1.05, so the measurement would not
    # carry over. None = legacy geometry, byte-for-byte unchanged.
    ANCHOR_FEE_MULT = None
    # Absolute target as a FRACTION of price, and the one to prefer. A fee
    # multiple is relative to whatever round-trip constant the process holds:
    # the measurement ran with the MAKER round trip (0.0472%), so 20x meant
    # 0.944%, while the live app holds the TAKER constant (0.118%), where the
    # same 20x means 2.36%. That silently re-priced the book -- measured live
    # at a 1.180% stop / 2.360% target instead of 0.472% / 0.944%. Pinning the
    # fraction takes the ambient fee constant out of the geometry.
    ANCHOR_TARGET_PCT = None
    ANCHOR_RR = 2.0

    # THE BAR THE BOOK WAS MEASURED ON (2026-11-12). None = whatever bars the
    # feed hands us, i.e. the historical behaviour. DOGE sets 5.
    #
    # This is not cosmetic. Connors reversion on DOGE measured PF 1.17 / 4.34
    # +65.410 net on 5m bars and PF 0.91 / -58.512 on the 1m bars the app
    # actually fed it -- the same code, the same thresholds, opposite results.
    # A resampled book also measures its OWN ATR: the analysis bundle's atr14
    # is a 1m ATR, a fifth of a 5m one, so inheriting it would multiply every
    # stretch threshold by five.
    #
    # CORRECTION (2026-11-12): those 5m numbers were measured with
    # regime="RANGING" stamped on every bar (`tools/signal_probe._run_one`),
    # which this book then accepts. Under the engine's REAL regime label the
    # same DOGE 5m book does 1.35 trades/day (not 5.12) and nets +27.529 (not
    # +65.410) at $30 with maker fees -- profitable, 74% less frequent. Use
    # `tools/tune_entries.py --live-regime` for any figure you intend to
    # compare with the live scanner. See report section 17.4.
    RESAMPLE_MINUTES = None

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)

        regime = upper(analysis.get("regime"))
        # Ranges and volatility spikes are reversion fuel; a strong
        # trend turns dips into knives (that loss mode belongs to the
        # trend roster, not this one). TRANSITION is banned engine-wide.
        if regime not in ("RANGING", "RANGE", "VOLATILE"):
            return make_result(
                self.name,
                reason=f"Regime {regime or '?'} not reversion-friendly",
            )

        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        candles = analysis.get("candles") or []
        candles = _resample(candles, self.RESAMPLE_MINUTES)
        if len(candles) < 80:
            return make_result(self.name, reason="Need 80+ candles")

        closes = [
            num(c.get("close")) for c in candles
        ]
        if any(v is None for v in closes):
            return make_result(self.name, reason="Bad closes")

        # -------------------------------------------------
        # RSI(2) stretch extreme
        # -------------------------------------------------
        rsi2 = _rsi(closes, RSI_PERIOD)[-1]
        if rsi2 is None:
            return make_result(self.name, reason="RSI2 warming up")

        if rsi2 <= self.RSI_EXTREME_BUY:
            side = "BUY"
        elif rsi2 >= self.RSI_EXTREME_SELL:
            side = "SELL"
        else:
            return make_result(
                self.name,
                reason=f"RSI2 {rsi2:.0f} inside extreme band",
            )

        # -------------------------------------------------
        # Stretch: price far from short-horizon fair value
        # -------------------------------------------------
        if self.RESAMPLE_MINUTES:
            atr = _atr(candles)
        else:
            atr = num((safe_dict(analysis.get("indicators"))).get("atr14"))
        if atr is None or atr <= 0:
            return make_result(self.name, reason="Missing ATR")
        anchor = _ema(closes, EMA_ANCHOR_PERIOD)
        if anchor is None:
            return make_result(self.name, reason="EMA anchor warming up")
        stretch_atr = abs(price - anchor) / atr
        if stretch_atr < self.STRETCH_ATR_MIN:
            return make_result(
                self.name,
                reason=f"Stretch {stretch_atr:.2f} ATR below entry bar",
            )

        # -------------------------------------------------
        # Confidence: extremes + capitulation + pin bar
        # -------------------------------------------------
        score = ConfidenceScore(55.0, "rsi_extreme")
        reasons = []
        if (side == "BUY" and rsi2 <= 5) or (side == "SELL" and rsi2 >= 95):
            score.add(8, "extreme_rsi2")
            reasons.append("RSI2 extreme")
        if stretch_atr >= self.STRETCH_ATR_MIN + 0.5:
            score.add(6, "atr_stretch")
            reasons.append(f"stretch {stretch_atr:.1f} ATR")
        vol_now = num(candles[-1].get("volume")) or 0.0
        vol_avg = sum(
            num(c.get("volume")) or 0.0 for c in candles[-31:-1]
        ) / 30.0
        if vol_avg > 0 and vol_now >= self.VOL_SPIKE_MULT * vol_avg:
            score.add(5, "capitulation_volume")
            reasons.append("capitulation volume")
        bar = candles[-1]
        rng = (num(bar.get("high")) or 0.0) - (num(bar.get("low")) or 0.0)
        if rng > 0:
            body_low = max(
                num(bar.get("open")) or 0.0, num(bar.get("close")) or 0.0
            )
            lower_wick = body_low - (num(bar.get("low")) or 0.0)
            upper_wick = (num(bar.get("high")) or 0.0) - body_low
            if side == "BUY" and lower_wick >= 0.6 * rng:
                score.add(5, "rejection_wick")
                reasons.append("rejection wick")
            elif side == "SELL" and upper_wick >= 0.6 * rng:
                score.add(5, "rejection_wick")
                reasons.append("rejection wick")
        if regime == "VOLATILE":
            score.add(4, "volatile_tape")
            reasons.append("volatile tape resolves stretches")

        confidence = clamp(min(score.total, self.MAX_SCORE))
        if confidence < self.MIN_SCORE:
            return make_result(
                self.name,
                side=side,
                confidence=confidence,
                reason=f"Score {confidence:.0f} below floor {self.MIN_SCORE}",
            )

        # -------------------------------------------------
        # Geometry: 5m-ATR risk (fee-wall safe), 1R target.
        # Uses the 5m aggregate of the 1m window — the same
        # anchor the engine's scalp_levels uses — so the stop
        # sits outside 1m noise and TP clears the 0.118% fee.
        # Emitted as structural levels: the decision engine
        # prefers a strategy's own geometry over mode defaults
        # when present.
        # -------------------------------------------------
        from decision.risk.scalp_geometry import atr_5m

        atr5 = atr_5m(candles)
        if atr5 is None or atr5 <= 0:
            atr5 = atr  # warm-up fallback: 1m ATR, tighter but sane
        stop_distance = self.STOP_ATR_MULT * atr5
        if side == "BUY":
            structural_sl = price - stop_distance
            structural_tp = price + self.TP_R * stop_distance
        else:
            structural_sl = price + stop_distance
            structural_tp = price - self.TP_R * stop_distance

        # Fee-floor geometry, when the symbol registers it. Target = the wall
        # the book was measured against, stop = target / ANCHOR_RR, and the
        # symbol is refused outright when one lot cannot hold that stop.
        if self.ANCHOR_TARGET_PCT or self.ANCHOR_FEE_MULT:
            from strategy.geometry import fit_stop_to_target
            from strategy.math_kernel import fee_floor

            target_distance = (
                price * self.ANCHOR_TARGET_PCT
                if self.ANCHOR_TARGET_PCT
                else fee_floor(price, self.ANCHOR_FEE_MULT)
            )
            anchored_stop = fit_stop_to_target(
                price,
                target_distance,
                symbol=analysis.get("symbol"),
                rr=self.ANCHOR_RR,
            )
            if anchored_stop is None:
                return make_result(
                    self.name,
                    reason="Stop too wide for one lot at this balance",
                )
            if side == "BUY":
                structural_sl = price - anchored_stop
                structural_tp = price + target_distance
            else:
                structural_sl = price + anchored_stop
                structural_tp = price - target_distance

        return self._valid(
            side,
            confidence,
            "; ".join(reasons) or "RSI2 extreme",
            structural_sl=structural_sl,
            structural_tp=structural_tp,
            # Maker limit: a touch beyond the extreme, so the rest is a
            # genuine "buy the flush" queue rather than a cross. The
            # decision engine prefers this over `entry` for the
            # maker verdict.
            rest_level=(
                price - self.MAKER_REST_ATR_OFFSET * atr
                if side == "BUY"
                else price + self.MAKER_REST_ATR_OFFSET * atr
            ),
            **score.as_extra(),
        )
