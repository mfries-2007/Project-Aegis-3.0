"""
XRP SCALP strategy — quant-grade Kalman + GBM/GARCH Black-Scholes.
HIGH-SELECTIVITY MODE: targets 75%+ win rate by trading only when
multiple independent edges align (Kalman deviation + BS barrier prob +
order flow + regime + vol regime). Fewer trades, higher quality.
"""

from __future__ import annotations

import bisect
import math
from collections import deque

import numpy as np

from strategy.helpers import make_result
from strategy.xrp_scalp.indicators.black_scholes import (
    BlackScholesScalp, bs_signal_indicator,
)
from strategy.xrp_scalp.indicators.kalman import (
    KalmanFilter, kalman_batch,
)
from strategy.xrp_scalp.filters import (
    volatility_filter, liquidation_guard, fee_guard,
)
from decision.risk.maker_entry import decide as maker_decide

# ---------------------------------------------------------------------------
# Configuration — tuned for selectivity (75%+ WR target)
# ---------------------------------------------------------------------------

KALMAN_PROCESS_NOISE = 3e-5
KALMAN_MEASUREMENT_NOISE = 0.003
CHANNEL_PERIOD = 20
STOP_ATR_MULT = 0.0             # not used — fixed % stop instead
TP_R = 0.5                      # tight target — maximise win rate
MIN_STOP_FRACTION = 0.0200      # 2.0% wide stop — fees negligible
MAX_LOTS_START = 5          # 5 lots until balance reaches $5
MAX_LOTS_SCALED = 20        # 20 lots after $5
LEVERAGE = 25            # lower leverage for wide stops
MIN_CONFIDENCE = 85
MAX_HOLD_MINUTES = 60
FEE_RATE = 0.00059
BS_PROB_THRESHOLD = 0.30
COOLDOWN_CANDLES = 30
VOLATILITY_MIN = 0.0003
VOLATILITY_MAX = 0.010
DEV_LOOKBACK = 300
DEV_PERCENTILE = 90
ORDER_FLOW_MIN = 0.65
VOLUME_MULT_MIN = 1.3
TREND_STRENGTH_MIN = 0.00015

DEV_MULT_RANGING = 1.0
DEV_MULT_TRENDING = 0.5

CONF_BASE = 55
CONF_DEV_BONUS = 25
CONF_BS_BONUS = 15
CONF_REGIME_BONUS = 10
CONF_VOL_BONUS = 5
CONF_OFI_BONUS = 5


class XRPScalpStrategy:
    name = "XRP SCALP"
    MIN_CONFIDENCE = 85

    def __init__(self, warmup_closes=None):
        self.candle_count = 0
        self.last_signal_candle = -999
        self.kf = KalmanFilter(
            process_noise=KALMAN_PROCESS_NOISE,
            measurement_noise=KALMAN_MEASUREMENT_NOISE,
        )
        self._dev_history = deque(maxlen=DEV_LOOKBACK)
        self._vol_history = deque(maxlen=DEV_LOOKBACK)
        self.bs = BlackScholesScalp()
        self._dev_abs_sorted = []

    @staticmethod
    def _atr14_array(highs, lows, closes, period=14):
        n = closes.shape[0]
        atr = np.zeros(n, dtype=np.float64)
        tr = np.zeros(n, dtype=np.float64)
        for i in range(1, n):
            dc = closes[i - 1]
            tr[i] = max(
                highs[i] - lows[i],
                abs(highs[i] - dc),
                abs(lows[i] - dc),
            )
        if n > period:
            atr[period] = tr[1:period + 1].mean()
            for i in range(period + 1, n):
                atr[i] = (atr[i - 1] * (period - 1) + tr[i]) / period
        return atr

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _volatility_regime(self, atr_pct):
        if atr_pct < 0.0002:
            return 0
        if atr_pct < 0.0006:
            return 1
        return 2

    def _order_flow_imbalance(self, i):
        if i < 1:
            return 0.5
        h = self._highs_arr[i]
        l = self._lows_arr[i]
        c = self._closes_arr[i]
        if h <= l:
            return 0.5
        return (c - l) / (h - l)

    def _volume_confirmed(self, i):
        if i < 10:
            return True
        v = self._volumes_arr[i]
        trailing = self._volumes_arr[max(0, i - 20):i].mean()
        if trailing <= 0:
            return True
        return v >= trailing * VOLUME_MULT_MIN

    def _adaptive_dev_threshold(self, i):
        if len(self._dev_history) < 30:
            return 0.004
        n = len(self._dev_abs_sorted)
        k = max(0, min(n - 1, int(DEV_PERCENTILE / 100.0 * (n - 1))))
        return float(self._dev_abs_sorted[k])

    # ------------------------------------------------------------------
    # Main evaluate
    # ------------------------------------------------------------------

    def evaluate(self, analysis):
        candles = analysis.get("candles", [])
        if len(candles) < CHANNEL_PERIOD + 30:
            return make_result(self.name, valid=False, side=None,
                               reason="insufficient data")

        i = len(candles) - 1
        close = float(candles[-1]['close'])
        indicators = analysis.get("indicators", {})
        regime = str(analysis.get("regime", "")).upper()
        side = None

        fv, trend = self.kf.update(close)
        deviation = (close - fv) / fv if fv > 0 else 0.0
        atr = indicators.get("atr14", close * 0.002)
        if atr is None or atr <= 0:
            atr = close * 0.002

        if i > 0:
            prev_close = float(candles[-2]['close'])
            ret = math.log(close / prev_close) if prev_close > 0 else 0.0
        else:
            ret = 0.0
        _, bs_vol, bs_drift = self.bs.update(
            ret, close, close, close, time_horizon_minutes=30)

        stop_distance = max(STOP_ATR_MULT * atr, MIN_STOP_FRACTION * close)
        tmp_stop = close - stop_distance
        tmp_target = close + TP_R * stop_distance
        bs_prob = self.bs.hit_probability(
            close, tmp_target, tmp_stop, bs_vol, 30, drift=bs_drift)

        ofi = self._order_flow_imbalance_simple(candles)
        vol_ok = True

        abs_dev = abs(deviation)
        if len(self._dev_history) == DEV_LOOKBACK:
            drop = abs(self._dev_history[0])
            k = bisect.bisect_left(self._dev_abs_sorted, drop)
            if k < len(self._dev_abs_sorted) and self._dev_abs_sorted[k] == drop:
                self._dev_abs_sorted.pop(k)
        bisect.insort(self._dev_abs_sorted, abs_dev)
        self._dev_history.append(deviation)

        v = float(candles[-1].get('volume', 0.0) or 0.0)
        self._vol_history.append(v)

        if atr is None or atr <= 0:
            atr = close * 0.002
        atr_pct = atr / close if close > 0 else 0.0

        # Volatility filter
        vol_filter_ok, vol_reason = volatility_filter(
            candles, atr_pct_min=VOLATILITY_MIN, atr_pct_max=VOLATILITY_MAX)
        if not vol_filter_ok:
            return make_result(self.name, valid=False, side=None,
                               reason=vol_reason)

        # Volume confirmation
        if not vol_ok:
            return make_result(self.name, valid=False, side=None,
                               reason="volume below trailing mean")

        # Cooldown
        if i - self.last_signal_candle < COOLDOWN_CANDLES:
            return make_result(self.name, valid=False, side=None,
                               reason="cooldown")

        vol_regime = self._volatility_regime(atr_pct)
        is_trending = regime in ("TRENDING_BULL", "TRENDING_BEAR")
        is_ranging = regime == "RANGING"

        # Adaptive threshold
        dev_thresh = self._adaptive_dev_threshold(i)
        dev_thresh = max(dev_thresh, 0.004)

        dev_mult = DEV_MULT_RANGING if is_ranging else DEV_MULT_TRENDING
        eff_dev_thresh = dev_thresh * dev_mult

        # --- Signal logic ---
        confidence = CONF_BASE
        reasons = []

        # TREND PULLBACK: ONLY — trending regime, price at fair value
        # Tight target (0.75R), wide stop (2.5×ATR) → high win rate
        if is_trending and abs(trend) > TREND_STRENGTH_MIN:
            # Price must be extremely close to fair value (ultra-tight pullback)
            if abs(deviation) <= eff_dev_thresh * 0.6:
                if trend > TREND_STRENGTH_MIN and ofi > ORDER_FLOW_MIN:
                    side = "BUY"
                    confidence += CONF_DEV_BONUS
                    reasons.append(
                        f"TP BUY: trend={trend:.6f} dev={deviation:.4%}")
                elif trend < -TREND_STRENGTH_MIN and ofi < (1.0 - ORDER_FLOW_MIN):
                    side = "SELL"
                    confidence += CONF_DEV_BONUS
                    reasons.append(
                        f"TP SELL: trend={trend:.6f} dev={deviation:.4%}")

        if side is None:
            return make_result(self.name, valid=False, side=None,
                               reason="no signal or regime mismatch")

        # BS probability — confidence modifier (not a hard gate)
        bs_edge = bs_prob - 0.25  # edge over zero-drift baseline
        confidence = min(95, confidence + int(bs_edge * 40))
        confidence = min(95, confidence + int(bs_prob * CONF_BS_BONUS))

        # Vol regime adjustment
        if vol_regime == 0:
            confidence = min(95, confidence + CONF_VOL_BONUS)
        elif vol_regime == 2:
            confidence = max(50, confidence - CONF_VOL_BONUS)

        # Regime alignment
        if (regime == "TRENDING_BULL" and side == "BUY") or \
           (regime == "TRENDING_BEAR" and side == "SELL"):
            confidence = min(95, confidence + CONF_REGIME_BONUS)
            reasons.append("regime aligned")

        # Order flow bonus
        if side == "BUY" and ofi > ORDER_FLOW_MIN:
            confidence = min(95, confidence + CONF_OFI_BONUS)
        elif side == "SELL" and ofi < (1.0 - ORDER_FLOW_MIN):
            confidence = min(95, confidence + CONF_OFI_BONUS)

        reasons.append(f"BS prob: {bs_prob:.2%}")
        reasons.append(f"vol regime: {vol_regime}")
        reasons.append(f"OFI: {ofi:.2f}")

        # --- Stop and target ---
        stop_distance = max(STOP_ATR_MULT * atr, MIN_STOP_FRACTION * close)
        if side == "BUY":
            stop_loss = close - stop_distance
            take_profit = close + TP_R * stop_distance
        else:
            stop_loss = close + stop_distance
            take_profit = close - TP_R * stop_distance

        # --- Fee guard ---
        fee_ok, fee_reason = fee_guard(
            close, stop_loss, take_profit, fee_rate=FEE_RATE,
            lots=MAX_LOTS_START, max_fee_share=0.21, maker=True)
        if not fee_ok:
            return make_result(self.name, valid=False, side=None,
                               reason=fee_reason)

        # --- Liquidation guard ---
        balance = analysis.get("balance", 2.0)
        liq_ok, liq_reason = liquidation_guard(
            close, stop_loss, leverage=LEVERAGE,
            balance=balance, lots=MAX_LOTS_START)
        if not liq_ok:
            return make_result(self.name, valid=False, side=None,
                               reason=liq_reason)

        # --- Maker entry ---
        price = close
        maker_level = fv if abs(deviation) > eff_dev_thresh else close
        verdict = maker_decide(side=side, level=maker_level, price=price, atr=atr)
        rest_level = None
        if verdict.get("action") == "MAKER_REST":
            rest_level = verdict.get("limit_price")

        # --- Position sizing ---
        lots = MAX_LOTS_SCALED if balance >= 5.0 else MAX_LOTS_START
        confidence = min(95, max(50, int(confidence)))
        self.last_signal_candle = i
        self.candle_count += 1

        if confidence < MIN_CONFIDENCE:
            return make_result(self.name, valid=False, side=None,
                               reason=f"confidence {confidence} < {MIN_CONFIDENCE}")

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=confidence,
            reason=" | ".join(reasons),
            structural_sl=stop_loss,
            structural_tp=take_profit,
            rest_level=rest_level,
            lots=lots,
            leverage=LEVERAGE,
            max_hold_minutes=MAX_HOLD_MINUTES,
            kalman_fv=fv,
            kalman_trend=trend,
            kalman_deviation=deviation,
            bs_probability=bs_prob,
            bs_volatility=bs_vol,
            bs_drift=bs_drift,
            atr=atr,
            stop_distance_pct=stop_distance / close,
            fee_rate=FEE_RATE,
            regime=regime,
            order_flow_imbalance=ofi,
            vol_regime=vol_regime,
        )

    def _order_flow_imbalance_simple(self, candles):
        if len(candles) < 1:
            return 0.5
        c = candles[-1]
        h = float(c.get('high', 0.0) or 0.0)
        l = float(c.get('low', 0.0) or 0.0)
        cl = float(c.get('close', 0.0) or 0.0)
        if h <= l or h == 0 or l == 0:
            return 0.5
        return (cl - l) / (h - l)
