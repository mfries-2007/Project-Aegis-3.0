"""
XRP Trend Scalper — XRPTREND (2026-11-03)

Trend-following variant of XRP Quantum Scalper, built on the same three
mathematical layers but with opposite directional logic:

  1. Kalman filter  — fair value + micro-trend velocity; trend direction
                     determines trade side (continuation, not reversion).
  2. Black-Scholes  — GBM-with-drift barrier probability for P(hit trend
                     target before stop); drift follows Kalman velocity.
  3. Merton jump-diffusion — Poisson jump overlay; kills setups when gap
                     risk is elevated (news spikes, flash crashes).

Edge thesis: momentum continuation. In trending markets, price moves
away from Kalman fair value and keeps going. BUY when price is above
fair value with positive Kalman velocity; SELL when below with negative
velocity. Target = entry + trend_extension (ride the move), stop = entry
- stop_distance (tighter than target → R:R > 1).

Real-money constraints:
    * Starting balance: $1.00 -> target $5.00 in a week (compounding)
    * Leverage: 100x (XRP/DOGE), 200x (ETH)
    * Entry: MAKER limit orders only (0.02% + GST), FREE exits (Scalper Offer)
    * Win rate target: >= 75%
    * Profit factor target: >= 1.50
    * Max drawdown: <= 10% of starting balance

Contract: implements ``evaluate(analysis, symbol=...)`` returning a
``make_result(...)`` dict, consumed by decision/decision_engine.py.
"""

from __future__ import annotations

import math
import os
from collections import deque

import numpy as np

from strategy.helpers import make_result, resolve_price, clamp, num
from strategy.xrp_scalp.indicators.kalman import (
    KalmanFilter,
)
from strategy.xrp_scalp.indicators.black_scholes import (
    BlackScholesScalp,
)
from strategy.xrp_scalp.indicators.merton import MertonJumpDiffusion
from strategy.xrp_scalp.filters import (
    volatility_filter, liquidation_guard,
)
from decision.risk.maker_entry import decide as maker_decide
from config.instruments import FEE_GST_MULTIPLIER, max_leverage, lot_size


# ---------------------------------------------------------------------------
# Configuration — all env-overridable
# ---------------------------------------------------------------------------

def _env_float(name, default):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name, default):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


# ---- Kalman ----
TS_KALMAN_PROCESS_NOISE = _env_float("AEGIS_TS_KALMAN_PROCESS_NOISE", 1e-4)
TS_KALMAN_MEASUREMENT_NOISE = _env_float("AEGIS_TS_KALMAN_MEASUREMENT_NOISE", 0.01)

# ---- Deviation entry (absolute fraction of price from fair value) ----
# Price must be this far from fv AND moving in the same direction.
TS_DEVIATION_ENTRY = _env_float("AEGIS_TS_DEVIATION_ENTRY", 0.0005)
TS_DEVIATION_EXIT = _env_float("AEGIS_TS_DEVIATION_EXIT", 0.0002)

# ---- Black-Scholes probability floor ----
TS_BS_MIN_PROB = _env_float("AEGIS_TS_BS_MIN_PROB", 0.55)

# ---- Merton jump risk ceiling ----
TS_MERTON_MAX_RISK = _env_float("AEGIS_TS_MERTON_MAX_RISK", 40.0)
TS_MERTON_HORIZON = _env_float("AEGIS_TS_MERTON_HORIZON", 30.0)

# ---- Trend extension: how far past fv to target ----
TS_TREND_EXTENSION = _env_float("AEGIS_TS_TREND_EXTENSION", 0.003)  # 0.3% beyond fv
TS_STOP_PCT = _env_float("AEGIS_TS_STOP_PCT", 0.0015)               # 0.15% stop

# ---- Risk / sizing ----
TS_MIN_CONFIDENCE = _env_int("AEGIS_TS_MIN_CONFIDENCE", 55)
TS_MAX_RISK_PER_TRADE = _env_float("AEGIS_TS_MAX_RISK_PER_TRADE", 0.10)
TS_LEVERAGE = _env_float("AEGIS_TS_LEVERAGE", 100.0)
TS_MAX_LOTS = _env_float("AEGIS_TS_MAX_LOTS", 100.0)
TS_MIN_LOTS = _env_float("AEGIS_TS_MIN_LOTS", 0.01)
TS_MARGIN_CAP = _env_float("AEGIS_TS_MARGIN_CAP", 0.25)

# ---- Time / cooldown ----
TS_MAX_HOLD_MINUTES = _env_int("AEGIS_TS_MAX_HOLD_MINUTES", 60)
TS_COOLDOWN_CANDLES = _env_int("AEGIS_TS_COOLDOWN_CANDLES", 5)
TS_MIN_DATA_CANDLES = _env_int("AEGIS_TS_MIN_DATA_CANDLES", 60)

# ---- Circuit breakers ----
TS_MAX_CONSECUTIVE_LOSS = _env_int("AEGIS_TS_MAX_CONSECUTIVE_LOSS", 5)
TS_MAX_DAILY_LOSS_PCT = _env_float("AEGIS_TS_MAX_DAILY_LOSS_PCT", 0.15)
TS_MAX_ADVERSE_HOLD_MINUTES = _env_int("AEGIS_TS_MAX_ADVERSE_HOLD_MINUTES", 20)
TS_ADVERSE_DRIFT_PCT = _env_float("AEGIS_TS_ADVERSE_DRIFT_PCT", 0.005)

# ---- Lot tier sizing (balance caps for live compounding) ----
TS_LOT_TIER_1_BAL = _env_float("AEGIS_TS_LOT_TIER_1_BAL", 1.0)
TS_LOT_TIER_1_LOTS = _env_float("AEGIS_TS_LOT_TIER_1_LOTS", 10)
TS_LOT_TIER_2_BAL = _env_float("AEGIS_TS_LOT_TIER_2_BAL", 2.0)
TS_LOT_TIER_2_LOTS = _env_float("AEGIS_TS_LOT_TIER_2_LOTS", 20)
TS_LOT_TIER_3_BAL = _env_float("AEGIS_TS_LOT_TIER_3_BAL", 3.0)
TS_LOT_TIER_3_LOTS = _env_float("AEGIS_TS_LOT_TIER_3_LOTS", 40)
TS_LOT_TIER_4_BAL = _env_float("AEGIS_TS_LOT_TIER_4_BAL", 4.0)
TS_LOT_TIER_4_LOTS = _env_float("AEGIS_TS_LOT_TIER_4_LOTS", 50)
TS_LOT_TIER_5_BAL = _env_float("AEGIS_TS_LOT_TIER_5_BAL", 5.0)
TS_LOT_TIER_5_LOTS = _env_float("AEGIS_TS_LOT_TIER_5_LOTS", 50)

# ---- Fees ----
TS_FEE_RATE = _env_float("AEGIS_TS_FEE_RATE", 0.00059)
TS_MAKER_FEE_RATE = _env_float("AEGIS_TS_MAKER_FEE_RATE", 0.0002)
TS_MAX_FEE_SHARE = _env_float("AEGIS_TS_MAX_FEE_SHARE", 0.20)


class XRPTrendScalper:
    """
    XRPUSD trend-following scalp: Kalman velocity direction + BS barrier
    + Merton jump safety. Momentum continuation, not mean reversion.
    """

    name = "XRP Trend Scalper"
    MIN_CONFIDENCE = TS_MIN_CONFIDENCE

    def __init__(self, warmup_closes=None):
        self.kf = KalmanFilter(
            process_noise=TS_KALMAN_PROCESS_NOISE,
            measurement_noise=TS_KALMAN_MEASUREMENT_NOISE,
        )
        self.bs = BlackScholesScalp()
        self.merton = MertonJumpDiffusion()
        self._closes = deque(maxlen=TS_MIN_DATA_CANDLES + 50)
        self._highs = deque(maxlen=TS_MIN_DATA_CANDLES + 50)
        self._lows = deque(maxlen=TS_MIN_DATA_CANDLES + 50)
        self._volumes = deque(maxlen=TS_MIN_DATA_CANDLES + 50)
        self._rets = deque(maxlen=TS_MIN_DATA_CANDLES + 50)
        self.last_signal_candle = -999
        self.candle_count = 0
        self._open_trade = None
        self._consecutive_losses = 0
        self._daily_pnl = 0.0
        self._daily_date = None

    # ------------------------------------------------------------------ helpers

    def _feed(self, candles):
        c = candles[-1]
        close = float(c.get("close", 0.0) or 0.0)
        high = float(c.get("high", close) or close)
        low = float(c.get("low", close) or close)
        vol = float(c.get("volume", 0.0) or 0.0)
        self._closes.append(close)
        self._highs.append(high)
        self._lows.append(low)
        self._volumes.append(vol)
        if len(self._closes) > 1:
            prev_close = float(candles[-2].get("close", close) or close)
            if prev_close > 0:
                self._rets.append(math.log(close / prev_close))

    def _atr(self, period=14):
        n = len(self._closes)
        if n < period + 1:
            return None
        closes = self._closes
        highs = self._highs
        lows = self._lows
        start = max(1, n - period)
        trs = []
        for i in range(start, n):
            prev_close = closes[i - 1]
            tr = max(
                highs[i] - lows[i],
                abs(highs[i] - prev_close),
                abs(lows[i] - prev_close),
            )
            trs.append(tr)
        if not trs:
            return None
        return sum(trs) / len(trs)

    def _kelly_fraction(self, win_prob, avg_win_r, avg_loss_r):
        if avg_loss_r <= 0:
            return 0.05
        b = avg_win_r / avg_loss_r
        p = win_prob
        q = 1.0 - p
        f = (p * b - q) / b if b > 0 else 0.0
        return max(0.0, min(TS_MAX_RISK_PER_TRADE, f))

    def lots_for_balance(self, balance):
        tiers = [
            (TS_LOT_TIER_5_BAL, TS_LOT_TIER_5_LOTS),
            (TS_LOT_TIER_4_BAL, TS_LOT_TIER_4_LOTS),
            (TS_LOT_TIER_3_BAL, TS_LOT_TIER_3_LOTS),
            (TS_LOT_TIER_2_BAL, TS_LOT_TIER_2_LOTS),
            (TS_LOT_TIER_1_BAL, TS_LOT_TIER_1_LOTS),
        ]
        for min_bal, lots in tiers:
            if balance >= min_bal:
                return lots
        return TS_MIN_LOTS

    def _lots_for_risk(self, balance, entry, stop, risk_fraction):
        if balance <= 0 or entry <= 0 or stop is None:
            return TS_MIN_LOTS
        stop_distance = abs(entry - stop)
        if stop_distance <= 0:
            return TS_MIN_LOTS
        risk_amount = balance * risk_fraction
        lots = risk_amount / stop_distance
        max_lots_by_margin = balance * TS_MARGIN_CAP * TS_LEVERAGE / entry
        lots = min(lots, max_lots_by_margin)
        lots = min(lots, self.lots_for_balance(balance))
        return max(TS_MIN_LOTS, min(TS_MAX_LOTS, lots))

    # ------------------------------------------------------------------ evaluate

    def evaluate(self, analysis):
        candles = analysis.get("candles", [])
        if len(candles) < TS_MIN_DATA_CANDLES:
            return make_result(
                self.name, valid=False, side=None,
                reason=f"insufficient data ({len(candles)} < {TS_MIN_DATA_CANDLES})",
            )

        self._feed(candles)
        i = len(candles) - 1
        close = float(candles[-1]["close"])
        indicators = analysis.get("indicators", {}) or {}
        regime = str(analysis.get("regime", "")).upper()
        balance = num(analysis.get("balance", 1.0), 1.0)
        symbol = analysis.get("symbol", "XRPUSD")
        self.candle_count += 1

        # Date-based daily PnL reset
        c_time = candles[-1].get("time", i)
        c_date = str(c_time)[:8] if isinstance(c_time, (int, float)) else str(i)[:8]
        if self._daily_date is None:
            self._daily_date = c_date
        elif c_date != self._daily_date:
            self._daily_date = c_date
            self._daily_pnl = 0.0

        # Circuit breaker: consecutive losses
        if self._consecutive_losses >= TS_MAX_CONSECUTIVE_LOSS:
            return make_result(
                self.name, valid=False, side=None,
                reason="circuit_breaker: consecutive losses",
            )

        # Circuit breaker: daily loss limit
        if self._daily_pnl <= -balance * TS_MAX_DAILY_LOSS_PCT:
            return make_result(
                self.name, valid=False, side=None,
                reason="circuit_breaker: daily loss limit",
            )

        # ---- Kalman update ----
        fv, trend = self.kf.update(close)
        atr = self._atr(14)
        if atr is None or atr <= 0:
            atr = close * 0.002
        atr_pct = atr / close if close > 0 else 0.0

        deviation = (close - fv) / fv if fv > 0 else 0.0
        deviation_atr = deviation / atr_pct if atr_pct > 0 else 0.0

        # ---- Volatility filter ----
        vol_ok, vol_reason = volatility_filter(
            candles, atr_pct_min=0.0001, atr_pct_max=0.015)
        if not vol_ok:
            return make_result(self.name, valid=False, side=None, reason=vol_reason)

        # ---- Cooldown ----
        if i - self.last_signal_candle < TS_COOLDOWN_CANDLES:
            return make_result(self.name, valid=False, side=None, reason="cooldown")

        # ---- Manage open trade ----
        if self._open_trade is not None:
            exit_result = self._check_exit(close, i, candles)
            if exit_result is not None:
                return exit_result

        # ---- No open trade: look for entry ----

        # Merton jump-diffusion update
        if len(self._rets) > 1:
            self.merton.update(self._rets[-1])

        jump_risk = self.merton.jump_risk_score(TS_MERTON_HORIZON)
        try:
            jump_regime = self.merton.regime_tag()
        except Exception:
            jump_regime = "unknown"

        if jump_risk > TS_MERTON_MAX_RISK:
            return make_result(
                self.name, valid=False, side=None,
                reason=f"merton jump risk {jump_risk:.0f} > {TS_MERTON_MAX_RISK:.0f} ({jump_regime})",
            )

        # ---- Trend-following side from deviation + Kalman velocity ----
        candidate_side = None
        if deviation >= TS_DEVIATION_ENTRY and trend > 0:
            # Price above fv AND trending up -> BUY (continuation)
            candidate_side = "BUY"
        elif deviation <= -TS_DEVIATION_ENTRY and trend < 0:
            # Price below fv AND trending down -> SELL (continuation)
            candidate_side = "SELL"

        if candidate_side is None:
            return make_result(
                self.name, valid=False, side=None,
                reason=f"no trend setup: dev={deviation*100:.3f}% trend={trend:.6f}",
            )

        # Regime alignment: don't fight strong trend
        if regime == "TRENDING_BEAR" and candidate_side == "BUY":
            return make_result(
                self.name, valid=False, side=None,
                reason="BUY fights TRENDING_BEAR regime")
        if regime == "TRENDING_BULL" and candidate_side == "SELL":
            return make_result(
                self.name, valid=False, side=None,
                reason="SELL fights TRENDING_BULL regime")

        # ---- Geometry: target = entry + trend_extension, stop = entry - stop_pct ----
        merton_snap = self.merton.snapshot()
        sigma = max(merton_snap.get("sigma", atr_pct), 0.0003)

        stop_distance_pct = max(TS_STOP_PCT, sigma)
        stop_distance = stop_distance_pct * close

        # Target: extend in trend direction beyond entry
        if candidate_side == "BUY":
            stop = close - stop_distance
            target = close + TS_TREND_EXTENSION * close
        else:
            stop = close + stop_distance
            target = close - TS_TREND_EXTENSION * close

        # ---- Mean-reversion drift (now trend-following drift) ----
        # Price continues in trend direction: drift follows Kalman velocity
        trend_drift = trend * TS_MERTON_HORIZON / 60.0  # per horizon

        # BS barrier probability: P(hit target before stop) with trend drift
        horizon_min = int(TS_MERTON_HORIZON)
        bs_prob = self.bs.hit_probability(
            close, target, stop, sigma,
            time_horizon_minutes=horizon_min,
            drift=trend_drift,
        )

        # Merton jump-adjusted barrier probability
        jump_adj_prob = self.merton.jump_adjusted_barrier_probability(
            bs_prob, candidate_side, TS_MERTON_HORIZON)

        # Probability floor
        if jump_adj_prob < TS_BS_MIN_PROB:
            return make_result(
                self.name, valid=False, side=None,
                reason=f"BS jump-adj prob {jump_adj_prob:.2%} < floor {TS_BS_MIN_PROB:.2%}",
            )

        # ---- Fee check (maker entry, FREE exit via scalper offer) ----
        notional = close * TS_MIN_LOTS
        entry_fee = notional * TS_MAKER_FEE_RATE * FEE_GST_MULTIPLIER
        risk_amount = abs(close - stop) * TS_MIN_LOTS
        if risk_amount <= 0:
            return make_result(
                self.name, valid=False, side=None, reason="zero risk distance")
        fee_share = entry_fee / risk_amount
        if fee_share > TS_MAX_FEE_SHARE:
            return make_result(
                self.name, valid=False, side=None,
                reason=f"fee share {fee_share:.2%} > {TS_MAX_FEE_SHARE:.2%}")

        # ---- Liquidation guard ----
        leverage = min(TS_LEVERAGE, max_leverage(symbol))
        liq_ok, liq_reason = liquidation_guard(
            close, stop, leverage=leverage, balance=balance, lots=TS_MIN_LOTS)
        if not liq_ok:
            return make_result(
                self.name, valid=False, side=None, reason=liq_reason)

        # ---- Position sizing (Kelly, capped by tier and margin) ----
        risk_in_price = abs(close - stop)
        avg_win_r = abs(target - close) / risk_in_price if risk_in_price > 0 else 1.0
        avg_loss_r = 1.0
        win_prob = jump_adj_prob
        kelly_f = self._kelly_fraction(win_prob, avg_win_r, avg_loss_r)
        risk_fraction = min(kelly_f, TS_MAX_RISK_PER_TRADE)
        lots = self._lots_for_risk(balance, close, stop, risk_fraction)

        # ---- Confidence score tied to edge ----
        conf = 50
        conf += min(20, abs(deviation_atr) * 20)
        conf += int((jump_adj_prob - 0.5) * 60)
        conf += int((1.0 - jump_risk / 100.0) * 10)
        conf += 10  # trend alignment bonus (velocity aligned)
        conf = clamp(conf, 0, 95)

        if conf < TS_MIN_CONFIDENCE:
            return make_result(
                self.name, valid=False, side=None,
                reason=f"confidence {conf} < {TS_MIN_CONFIDENCE}",
            )

        # ---- Maker entry decision ----
        maker_level = close  # For trend following, enter at market close (momentum)
        # Could rest at fv + small offset, but trend following needs speed
        rest_level = None

        # ---- Arm the trade ----
        self.last_signal_candle = i
        self._open_trade = {
            "side": candidate_side,
            "entry": close,
            "stop": stop,
            "target": target,
            "maker_level": rest_level if rest_level else close,
            "opened_at": int(candles[-1].get("time", i)),
            "lots": lots,
            "confidence": conf,
        }

        return make_result(
            self.name,
            valid=True,
            side=candidate_side,
            confidence=conf,
            reason=(
                f"dev={deviation_atr:.2f}ATR trend={trend:.6f} "
                f"bs_prob={jump_adj_prob:.2%} jump_risk={jump_risk:.0f} "
                f"kelly={risk_fraction:.3f}"
            ),
            structural_sl=stop,
            structural_tp=target,
            rest_level=rest_level,
            lots=lots,
            leverage=leverage,
            max_hold_minutes=TS_MAX_HOLD_MINUTES,
            kalman_fv=fv,
            kalman_trend=trend,
            kalman_deviation=deviation,
            bs_probability=jump_adj_prob,
            bs_volatility=sigma,
            merton_jump_risk=jump_risk,
            merton_regime=jump_regime,
            atr=atr,
            stop_distance_pct=stop_distance / close if close > 0 else 0.0,
            entry_fee_rate=0.0002,
            regime=regime,
        )

    # ------------------------------------------------------------------ exit management

    def _check_exit(self, close, i, candles):
        trade = self._open_trade
        side = trade["side"]
        entry = trade["entry"]
        stop = trade["stop"]
        target = trade["target"]
        opened_at = trade["opened_at"]
        current_time = int(candles[-1].get("time", i))

        # Time stop
        if current_time - opened_at > TS_MAX_HOLD_MINUTES * 60:
            self._open_trade = None
            return make_result(
                self.name, valid=False, side=None,
                reason=f"time stop ({TS_MAX_HOLD_MINUTES}m)",
                exit_reason="time_stop", exit_price=close,
            )

        # Hard stop / target
        if side == "BUY":
            if close <= stop:
                self._open_trade = None
                return make_result(
                    self.name, valid=False, side=None,
                    reason="stop hit", exit_reason="stop", exit_price=close)
            if close >= target:
                self._open_trade = None
                return make_result(
                    self.name, valid=False, side=None,
                    reason="target hit", exit_reason="target", exit_price=close)
            # Trailing stop: trail toward fv as trend continues
            fv, _ = self.kf.state()
            atr = self._atr(14) or close * 0.002
            trailing_stop = fv - TS_DEVIATION_EXIT * atr
            if close > entry and trailing_stop > stop:
                trade["stop"] = trailing_stop
        else:
            if close >= stop:
                self._open_trade = None
                return make_result(
                    self.name, valid=False, side=None,
                    reason="stop hit", exit_reason="stop", exit_price=close)
            if close <= target:
                self._open_trade = None
                return make_result(
                    self.name, valid=False, side=None,
                    reason="target hit", exit_reason="target", exit_price=close)
            fv, _ = self.kf.state()
            atr = self._atr(14) or close * 0.002
            trailing_stop = fv + TS_DEVIATION_EXIT * atr
            if close < entry and trailing_stop < stop:
                trade["stop"] = trailing_stop

        # Adverse drift exit: held too long against position
        hold_minutes = (current_time - opened_at) / 60.0
        if hold_minutes > TS_MAX_ADVERSE_HOLD_MINUTES:
            adverse_pct = abs(close - entry) / entry if entry > 0 else 0
            if side == "BUY" and close < entry * (1 - TS_ADVERSE_DRIFT_PCT):
                self._open_trade = None
                return make_result(
                    self.name, valid=False, side=None,
                    reason="adverse drift exit", exit_reason="adverse_drift",
                    exit_price=close)
            if side == "SELL" and close > entry * (1 + TS_ADVERSE_DRIFT_PCT):
                self._open_trade = None
                return make_result(
                    self.name, valid=False, side=None,
                    reason="adverse drift exit", exit_reason="adverse_drift",
                    exit_price=close)

        return None

    def _record_trade_close(self, entry, side, lots, exit_price):
        """Update PnL tracking after trade close."""
        pnl = (exit_price - entry) * lots if side == "BUY" else (entry - exit_price) * lots
        self._daily_pnl += pnl
        if pnl < 0:
            self._consecutive_losses += 1
        else:
            self._consecutive_losses = 0
