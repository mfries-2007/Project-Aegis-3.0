"""Donchian channel breakout strategy — ported from turtle trading.

Reference: the original Turtles' Donchian system (widely reproduced;
e.g. github.com/sunlightd/follow-the-trend and the freqtrade/backtrader
ports). Canonical rules: buy an N-day high breakout, sell an N-day low
breakout, initial stop at 2N where N is ATR, exit on the opposite
10-day extreme. This port takes the entry/stop skeleton and adapts the
rest to AEGIS:

- AEGIS positions are engine-managed, so the strategy supplies entry +
  structural levels only; the turtle time/opposite-extreme exits map
  onto the engine's stop/target model.
- The channel is computed over the candles the analysis dict already
  carries (bounded lookback), using closes strictly BEFORE the current
  candle — the breakout candle itself must not be part of the channel,
  otherwise every new high "breaks out" trivially (a classic porting
  bug in retail Donchian implementations).
- Volatility filter: the turtle 2N stop makes tiny-ATR regimes
  fee-dominated in this cost model, so the strategy declines to trade
  when the stop distance would fail the same noise bar other strategies
  use (min stop distance as a fraction of price).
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

CHANNEL_PERIOD = 20          # turtle entry channel (they used 20 for
                             # system 1 on the timeframes AEGIS trades)
MIN_STOP_FRACTION = 0.0025   # stop must be >= 0.25% of price (fee wall)
STOP_ATR_MULT = 1.5          # N-based initial stop (turtle used 2N; see
                             # module docstring — 1.5 keeps 2R targets
                             # reachable on 1m crypto ranges)
TP_R = 2.0


def _donchian(candles, period):
    """Highest high / lowest low of the `period` candles BEFORE the last.

    Returns (channel_high, channel_low) or (None, None) when the window
    is too short. Excludes the final candle by construction.
    """
    window = candles[-(period + 1) : -1]
    if len(window) < period:
        return None, None
    highs = [num(c.get("high")) for c in window]
    lows = [num(c.get("low")) for c in window]
    if any(h is None for h in highs) or any(l is None for l in lows):
        return None, None
    return max(highs), min(lows)


class DonchianBreakoutStrategy(BaseStrategy):

    name = "Donchian Breakout"

    MIN_SCORE = 60

    # Instance-level parameter defaults (module constants mirrored so
    # get_symbol_params() can mould them per symbol without forking code).
    CHANNEL_PERIOD = CHANNEL_PERIOD
    STOP_ATR_MULT = STOP_ATR_MULT
    MIN_STOP_FRACTION = MIN_STOP_FRACTION
    TP_R = TP_R

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)

        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        candles = analysis.get("candles") or []
        if len(candles) < self.CHANNEL_PERIOD + 15:
            return make_result(self.name, reason="Need more candles")

        indicators = safe_dict(analysis.get("indicators"))
        atr = num(indicators.get("atr14"))
        if atr is None or atr <= 0:
            return make_result(self.name, reason="Missing ATR")

        channel_high, channel_low = _donchian(candles, self.CHANNEL_PERIOD)
        if channel_high is None or channel_low is None:
            return make_result(self.name, reason="No channel")

        # -------------------------------------------------
        # BREAKOUT — close beyond the prior channel extreme
        # -------------------------------------------------
        close = num(candles[-1].get("close"))
        if close is None:
            return make_result(self.name, reason="No close")

        if close > channel_high:
            side = "BUY"
            breakout_level = channel_high
        elif close < channel_low:
            side = "SELL"
            breakout_level = channel_low
        else:
            return make_result(
                self.name,
                reason="Inside the Donchian channel",
            )

        # -------------------------------------------------
        # VOLATILITY / FEE WALL — the stop must clear the
        # same noise bar as the rest of the roster
        # -------------------------------------------------
        stop_distance = max(self.STOP_ATR_MULT * atr, 0.75 * (close - breakout_level))
        if stop_distance < self.MIN_STOP_FRACTION * close:
            # The INSTANCE's wall, not the module constant: per-symbol
            # moulding (config/strategy_config.py params) sets this class
            # attribute, and a message quoting the shared 0.25% while the
            # gate applied XRP's 0.472% would misreport why the breakout
            # was rejected (2026-10-10).
            return make_result(
                self.name,
                side=side,
                reason=(
                    f"Stop {stop_distance:.4f} below the fee-wall floor "
                    f"({self.MIN_STOP_FRACTION * close:.4f})"
                ),
            )

        # -------------------------------------------------
        # CONFIRMATION SCORING
        #
        # Rescaled 2026-10-02. The old bands were 40 base / +25 aligned
        # / +10 ranging / +15 ADX>=20, so the ONLY reachable total at
        # or above BTC's floor of 75 was the single "aligned AND
        # ADX>=20" combination at 80; every other path topped out at
        # 65, TEN points under the floor. That is a cliff, not a
        # gradient: one tweak to the regime label or a one-point ADX
        # change silenced the strategy outright. It also made the
        # strategy's ceiling (80) coincide exactly with ETH's floor
        # (80), so ETH could only ever fire on perfect confluence.
        #
        # The bonuses are now graduated and the ADX confirmation has a
        # second tier, so strength is expressed rather than switched:
        #
        #   breakout only                      45
        #   + ADX >= 20                        60
        #   + ADX >= 30                        67
        #   + ranging + ADX >= 20              70
        #   + ranging + ADX >= 30              77   clears BTC (75)
        #   + aligned + ADX >= 20              78   clears BTC (75)
        #   + aligned + ADX >= 30              85   clears BTC and ETH
        #
        # NOTE, deliberately not claimed otherwise: this does NOT by
        # itself fix the 20-trade starvation. Measured with
        # tools/confidence_funnel.py on 2026-10-02, Donchian produced
        # ZERO valid signals on 93/93 evaluated candles on BTC swing
        # and BTC scalp — 81 of them "Inside the Donchian channel".
        # The binding constraint is signal generation, not scoring.
        # -------------------------------------------------
        score = ConfidenceScore(45, "breakout")
        reasons = [f"Close beyond {CHANNEL_PERIOD}-candle channel"]

        regime = upper(analysis.get("regime"))
        aligned = (side == "BUY" and regime == "TRENDING_BULL") or (
            side == "SELL" and regime == "TRENDING_BEAR"
        )
        if aligned:
            score.add(18, "regime_aligned")
            reasons.append("Regime aligned")
        elif regime == "RANGING":
            # Breakouts from a labeled range are the legitimate case for
            # this strategy; a range regime neither adds nor removes.
            score.add(10, "range_expansion")
            reasons.append("Range expansion attempt")

        adx = num(indicators.get("adx14"))
        if adx is not None and adx >= 20:
            score.add(15, "adx_support")
            reasons.append(f"ADX {adx:.0f} supports expansion")
        if adx is not None and adx >= 30:
            # Second tier: a strong-trend expansion is a materially
            # different bet from a marginal one, and the old binary
            # ADX band could not tell them apart.
            score.add(7, "adx_strong")
            reasons.append(f"ADX {adx:.0f} strong expansion")

        confidence = clamp(score.total)

        if side == "BUY":
            structural_sl = close - stop_distance
            structural_tp = close + TP_R * stop_distance
        else:
            structural_sl = close + stop_distance
            structural_tp = close - TP_R * stop_distance

        return self._valid(
            side,
            confidence,
            ", ".join(reasons),
            structural_sl=structural_sl,
            structural_tp=structural_tp,
            **score.as_extra(),
        )
