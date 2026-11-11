"""DOGE — wick reversion: fade the failed breakout (stop-hunt fade).

WHY THIS EXISTS (measured 2026-11-11)
-------------------------------------
DOGE is the symbol the measurement picked for movement and granularity:

    symbol    5m median ATR   p90 ATR   one-lot sizeable stop at $5/5%
    DOGEUSD   0.125%          0.347%    3.65%
    PAXGUSD   0.061%          0.164%    6.21%
    ETHUSD    ~0.147%         -         1.24%
    BTCUSD    -               -         0.34%

DOGE carries 2x PAXG's movement AND the widest sizeable stop outside PAXG,
so the 0.944% fee wall is reachable without fighting the lot granularity
(100 DOGE per lot means a $0.0025 risk unit, not $25 as on ETH).

The six research models were all below PF 1.0 on this symbol (0.73-0.94
after the 0.118% round trip), and the reason is structural rather than
cosmetic: they aim at 1-2 ATR targets that the fee eats, or at fee-clearing
targets their entry has no edge for. So this is a DIFFERENT mechanism.

MODEL
-----
A failed breakout is a liquidity event with a directional prediction: price
trades beyond a level where resting orders sit, finds no follow-through,
and closes back inside the range. The wick is the footprint of the swept
orders; the close back inside is the evidence that the sweep failed.

    SELL: last high > prior LOOKBACK high, close back below it
    BUY : last low  < prior LOOKBACK low,  close back above it

Only fades where the wick is at least WICK_MIN_ATR x ATR count -- a
breakout that fails by a tick is noise, not a sweep.

EXIT
----
Target = the fee floor (FEE_MULT x round trip = 0.944%), stop = target / 2
so the decision filter's MIN_RR 2.0 accepts it and the risk survives one
lot. Both come from `strategy.geometry.fit_stop_to_target`, which refuses
the symbol outright when one lot cannot hold the stop.

MEASURED VERDICT (2026-11-11): FAILS -- DO NOT ENABLE
-----------------------------------------------------
Probe on DOGEUSD, 90 days, $5 at 100x, anchored RR 2, hold scaled per bar:

    bar   trades   per day   WR      net        PF    fee/gross
    1m     1262    14.04    35.3%   -66.655    0.70    1297%
    5m      653     7.31    35.4%   -28.443    0.77     415%
    15m     303     3.45    33.0%   -18.527    0.68    1631%

Frequency was never the problem -- it fires 3-14 times a day and sizes every
signal (unsized=0, because the 0.472% stop fits DOGE's 3.65% lot headroom).
The mechanism is the problem: at RR 2 break-even is a 33.3% hit rate BEFORE
costs and the realised rate is 33-35%, i.e. the failed-breakout fade predicts
direction about as well as a coin flip, and fees are 4-16x the gross. The
pattern exists; the directional information does not.

Kept with its numbers so the next round does not re-measure it, and left out
of the roster.
"""

from __future__ import annotations

from strategy.base_strategy import BaseStrategy
from strategy.geometry import fit_stop_to_target
from strategy.helpers import make_result, resolve_price, safe_dict
from strategy.math_kernel import atr, fee_floor


class DOGEWickReversion(BaseStrategy):

    name = "DOGE Wick Reversion"

    LOOKBACK = 24              # bars defining the range that gets swept
    WICK_MIN_ATR = 0.15        # sweep must exceed the level by this much ATR
    FEE_MULT = 8.0
    RR_TARGET = 2.0

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)
        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        candles = analysis.get("candles") or []
        if len(candles) < self.LOOKBACK + 3:
            return make_result(self.name, reason="Not enough history")

        window = candles[-(self.LOOKBACK + 1):-1]
        last = candles[-1]
        try:
            prior_high = max(float(c["high"]) for c in window)
            prior_low = min(float(c["low"]) for c in window)
            high = float(last["high"])
            low = float(last["low"])
            close = float(last["close"])
        except (KeyError, TypeError, ValueError):
            return make_result(self.name, reason="Bad candle data")

        atr_value = atr(candles)
        if not atr_value or atr_value <= 0:
            return make_result(self.name, reason="ATR unavailable")

        side = None
        wick = 0.0
        if high > prior_high and close < prior_high:
            side = "SELL"
            wick = high - max(prior_high, close)
        elif low < prior_low and close > prior_low:
            side = "BUY"
            wick = min(prior_low, close) - low

        if side is None:
            return make_result(self.name, reason="No failed breakout")

        if wick < self.WICK_MIN_ATR * atr_value:
            return make_result(self.name, reason="Wick too shallow to be a sweep")

        target_distance = fee_floor(price, self.FEE_MULT)
        stop_distance = fit_stop_to_target(
            price,
            target_distance,
            symbol=analysis.get("symbol"),
            rr=self.RR_TARGET,
        )
        if stop_distance is None:
            return make_result(
                self.name, reason="Stop too wide for one lot at this balance"
            )

        sign = 1.0 if side == "BUY" else -1.0
        strength = min(1.0, wick / (3.0 * atr_value))
        confidence = 70.0 + 15.0 * strength

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=confidence,
            reason=f"Failed breakout, wick {wick / atr_value:.2f} ATR",
            structural_sl=price - sign * stop_distance,
            structural_tp=price + sign * target_distance,
        )
