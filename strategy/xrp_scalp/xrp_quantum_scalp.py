"""
XRP Quantum Scalper — XRPQS (2026-11-03, real-money viable)

A real-money-grade XRPUSD scalp strategy built on three mathematical
layers:

  1. Kalman filter  — fair value + micro-trend; price deviation from
                      fair value is the setup (mean-reversion extreme).
  2. Black-Scholes  — GBM-with-drift + GARCH(1,1) barrier probability
                      for P(hit fair-value target before stop); sets the
                      target = fair value and stop geometry.
  3. Merton jump-diffusion — Poisson jump overlay; estimates jump
                      intensity and down-weights the BS edge when gap
                      risk is elevated.

Real-money constraints (operator mandate, 2026-11-03):
    * Starting balance: $1.00 -> target $5.00 in a week (compounding)
    * Leverage: 100x (tiny account needs max capital efficiency)
    * Entry: MAKER limit orders only (post-only) to pay 0.02% + GST
      instead of 0.05% + GST (~60% fee saving on the entry leg)
    * Exit: Scalper Offer makes closing fills FREE (0.00%), so round
      trip costs ~0.0236% (maker entry only) instead of 0.1180%
    * Win rate target: >= 75%
    * Profit factor target: >= 1.50
    * Max drawdown: <= 10% of starting balance

Edge thesis: mean reversion to Kalman fair value. BUY when price is
below fair value (negative deviation), target = fair value. SELL when
price is above fair value, target = fair value. The drift toward fair
value lifts the Black-Scholes hit probability above 50%; the Merton
jump overlay kills setups when gap risk is high.

Contract: implements ``evaluate(analysis, symbol=...)`` returning a
``make_result(...)`` dict, consumed by decision/decision_engine.py.
"""

from __future__ import annotations

import datetime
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
from config.instruments import FEE_GST_MULTIPLIER


# ---------------------------------------------------------------------------
# Configuration — all env-overridable, no code edits per cell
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
QS_KALMAN_PROCESS_NOISE = _env_float("AEGIS_QS_KALMAN_PROCESS_NOISE", 1e-2)
QS_KALMAN_MEASUREMENT_NOISE = _env_float("AEGIS_QS_KALMAN_MEASUREMENT_NOISE", 0.05)

# ---- Deviation entry (absolute fraction of price) ----
# Price must be this far from Kalman fair value to qualify.
# 0.0005 = 0.05% away. Lower = more trades; combined with target extension
# this still gives R:R > 1 so Kelly sizing stays positive.
QS_DEVIATION_ENTRY = _env_float("AEGIS_QS_DEVIATION_ENTRY", 0.0003)
QS_DEVIATION_EXIT = _env_float("AEGIS_QS_DEVIATION_EXIT", 0.0001)

# ---- Black-Scholes probability floor ----
QS_BS_MIN_PROB = _env_float("AEGIS_QS_BS_MIN_PROB", 0.55)

# ---- Merton jump risk ceiling ----
QS_MERTON_MAX_RISK = _env_float("AEGIS_QS_MERTON_MAX_RISK", 40.0)
QS_MERTON_HORIZON = _env_float("AEGIS_QS_MERTON_HORIZON", 30.0)  # minutes

# ---- Mean-reversion drift (toward Kalman fair value) ----
QS_MR_SPEED = _env_float("AEGIS_QS_MR_SPEED", 0.20)   # fraction of deviation closed per hour

# ---- Risk / sizing (100x leverage, $1 start) ----
QS_MIN_CONFIDENCE = _env_int("AEGIS_QS_MIN_CONFIDENCE", 50)
QS_MAX_RISK_PER_TRADE = _env_float("AEGIS_QS_MAX_RISK_PER_TRADE", 0.10)
QS_LEVERAGE = _env_float("AEGIS_QS_LEVERAGE", 100.0)
QS_MAX_LOTS = _env_float("AEGIS_QS_MAX_LOTS", 100.0)
QS_MIN_LOTS = _env_float("AEGIS_QS_MIN_LOTS", 0.01)
QS_MARGIN_CAP = _env_float("AEGIS_QS_MARGIN_CAP", 0.25)  # max balance fraction as margin

# ---- Geometry ----
# Target = fair value + extension (momentum continuation past fv).
# Stop = max(QS_STOP_PCT * close, QS_SL_R * sigma * close).
# R:R = (deviation + extension) / stop_pct. Must exceed 1 for Kelly > 0.
QS_STOP_PCT = _env_float("AEGIS_QS_STOP_PCT", 0.001)     # 0.1% minimum stop
QS_SL_R = _env_float("AEGIS_QS_SL_R", 1.0)              # stop multiplier on sigma
QS_TARGET_EXTENSION = _env_float("AEGIS_QS_TARGET_EXTENSION", 0.003)  # 0.3% beyond fv
QS_TARGET_AT_FAIR_VALUE = False                         # target = fv + extension
QS_FEE_RATE = _env_float("AEGIS_QS_FEE_RATE", 0.00059)
QS_MAKER_FEE_RATE = _env_float("AEGIS_QS_MAKER_FEE_RATE", 0.0002)
QS_MAX_FEE_SHARE = _env_float("AEGIS_QS_MAX_FEE_SHARE", 0.20)

# ---- Time / cooldown ----
QS_MAX_HOLD_MINUTES = _env_int("AEGIS_QS_MAX_HOLD_MINUTES", 60)
QS_COOLDOWN_CANDLES = _env_int("AEGIS_QS_COOLDOWN_CANDLES", 5)
QS_MIN_DATA_CANDLES = _env_int("AEGIS_QS_MIN_DATA_CANDLES", 60)

# ---- Lot tier sizing (balance-tier caps for live compounding) ----
QS_LOT_TIER_1_BAL = _env_float("QS_LOT_TIER_1_BAL", 1.0)
QS_LOT_TIER_1_LOTS = _env_float("QS_LOT_TIER_1_LOTS", 10)
QS_LOT_TIER_2_BAL = _env_float("QS_LOT_TIER_2_BAL", 2.0)
QS_LOT_TIER_2_LOTS = _env_float("QS_LOT_TIER_2_LOTS", 20)
QS_LOT_TIER_3_BAL = _env_float("QS_LOT_TIER_3_BAL", 3.0)
QS_LOT_TIER_3_LOTS = _env_float("QS_LOT_TIER_3_LOTS", 40)
QS_LOT_TIER_4_BAL = _env_float("QS_LOT_TIER_4_BAL", 4.0)
QS_LOT_TIER_4_LOTS = _env_float("QS_LOT_TIER_4_LOTS", 50)
QS_LOT_TIER_5_BAL = _env_float("QS_LOT_TIER_5_BAL", 5.0)
QS_LOT_TIER_5_LOTS = _env_float("QS_LOT_TIER_5_LOTS", 50)

# ---- Circuit breakers ----
QS_MAX_CONSECUTIVE_LOSS = _env_int("QS_MAX_CONSECUTIVE_LOSS", 5)
QS_MAX_DAILY_LOSS_PCT = _env_float("QS_MAX_DAILY_LOSS_PCT", 0.15)

# ---- Time-based adverse drift exit ----
QS_MAX_ADVERSE_HOLD_MINUTES = _env_int("QS_MAX_ADVERSE_HOLD_MINUTES", 20)
QS_ADVERSE_DRIFT_PCT = _env_float("QS_ADVERSE_DRIFT_PCT", 0.005)


class XRPQuantumScalper:
    """
    XRPUSD scalp strategy: Kalman deviation -> fair-value target + BS
    probability + Merton jump safety. Maker entries, 100x leverage.
    """

    name = "XRP Quantum Scalper"
    MIN_CONFIDENCE = QS_MIN_CONFIDENCE

    def __init__(self, warmup_closes=None):
        self.kf = KalmanFilter(
            process_noise=QS_KALMAN_PROCESS_NOISE,
            measurement_noise=QS_KALMAN_MEASUREMENT_NOISE,
        )
        self.bs = BlackScholesScalp()
        self.merton = MertonJumpDiffusion()
        self._closes = deque(maxlen=QS_MIN_DATA_CANDLES + 50)
        self._highs = deque(maxlen=QS_MIN_DATA_CANDLES + 50)
        self._lows = deque(maxlen=QS_MIN_DATA_CANDLES + 50)
        self._volumes = deque(maxlen=QS_MIN_DATA_CANDLES + 50)
        self._rets = deque(maxlen=QS_MIN_DATA_CANDLES + 50)
        self.last_signal_candle = -999
        self.candle_count = 0
        self._open_trade = None  # {side, entry, stop, target, opened_at, lots}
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
        if len(self._closes) < period + 1:
            return None
        closes = list(self._closes)
        highs = list(self._highs)
        lows = list(self._lows)
        trs = []
        for i in range(1, len(closes)):
            tr = max(
                highs[i] - lows[i],
                abs(highs[i] - closes[i - 1]),
                abs(lows[i] - closes[i - 1]),
            )
            trs.append(tr)
        if not trs:
            return None
        return sum(trs[-period:]) / period

    def _kelly_fraction(self, win_prob, avg_win_r, avg_loss_r):
        if avg_loss_r <= 0:
            return 0.05
        b = avg_win_r / avg_loss_r
        p = win_prob
        q = 1.0 - p
        f = (p * b - q) / b if b > 0 else 0.0
        return max(0.0, min(QS_MAX_RISK_PER_TRADE, f))

    def _lots_for_risk(self, balance, entry, stop, risk_fraction):
        if balance <= 0 or entry <= 0 or stop is None:
            return QS_MIN_LOTS
        stop_distance = abs(entry - stop)
        if stop_distance <= 0:
            return QS_MIN_LOTS
        risk_amount = balance * risk_fraction
        # 1 lot = 1 XRP -> PnL per lot per $1 price move = $1 (before leverage)
        lots = risk_amount / stop_distance
        # Margin cap: at 100x leverage, max notional = balance * margin_cap * leverage
        max_lots_by_margin = balance * QS_MARGIN_CAP * QS_LEVERAGE / entry
        lots = min(lots, max_lots_by_margin)
        return max(QS_MIN_LOTS, min(QS_MAX_LOTS, lots))

    def lots_for_balance(self, balance):
        """Return the max lot cap for the given balance tier (stepwise)."""
        if balance >= QS_LOT_TIER_5_BAL:
            return QS_LOT_TIER_5_LOTS
        if balance >= QS_LOT_TIER_4_BAL:
            return QS_LOT_TIER_4_LOTS
        if balance >= QS_LOT_TIER_3_BAL:
            return QS_LOT_TIER_3_LOTS
        if balance >= QS_LOT_TIER_2_BAL:
            return QS_LOT_TIER_2_LOTS
        if balance >= QS_LOT_TIER_1_BAL:
            return QS_LOT_TIER_1_LOTS
        return QS_MIN_LOTS

    # ------------------------------------------------------------------ evaluate

    def evaluate(self, analysis):
        candles = analysis.get("candles", [])
        if len(candles) < QS_MIN_DATA_CANDLES:
            return make_result(
                self.name, valid=False, side=None,
                reason=f"insufficient data ({len(candles)} < {QS_MIN_DATA_CANDLES})",
            )

        self._feed(candles)
        i = len(candles) - 1
        close = float(candles[-1]["close"])
        indicators = analysis.get("indicators", {}) or {}
        regime = str(analysis.get("regime", "")).upper()
        balance = num(analysis.get("balance", 1.0), 1.0)
        self.candle_count += 1

        # ---- Circuit breakers ----
        # Reset daily PnL when the calendar date changes (per candle time)
        candle_time = int(candles[-1].get("time", 0))
        try:
            current_date = datetime.datetime.fromtimestamp(candle_time).date()
        except (ValueError, OSError, OverflowError):
            current_date = self._daily_date
        if self._daily_date != current_date:
            self._daily_date = current_date
            self._daily_pnl = 0.0

        if self._consecutive_losses >= QS_MAX_CONSECUTIVE_LOSS:
            return make_result(
                self.name, valid=False, side=None,
                reason="circuit_breaker: consecutive losses")
        if self._daily_pnl <= -balance * QS_MAX_DAILY_LOSS_PCT:
            return make_result(
                self.name, valid=False, side=None,
                reason="circuit_breaker: daily loss limit")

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
        if i - self.last_signal_candle < QS_COOLDOWN_CANDLES:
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

        jump_risk = self.merton.jump_risk_score(QS_MERTON_HORIZON)
        try:
            jump_regime = self.merton.regime_tag()
        except Exception:
            jump_regime = "unknown"

        if jump_risk > QS_MERTON_MAX_RISK:
            return make_result(
                self.name, valid=False, side=None,
                reason=f"merton jump risk {jump_risk:.0f} > {QS_MERTON_MAX_RISK:.0f} ({jump_regime})",
            )

        # ---- Setup side from deviation from fair value ----
        # Use absolute deviation (fraction of price), not ATR-relative.
        candidate_side = None
        if deviation <= -QS_DEVIATION_ENTRY:
            candidate_side = "BUY"      # price below fv -> mean reversion up
        elif deviation >= QS_DEVIATION_ENTRY:
            candidate_side = "SELL"     # price above fv -> mean reversion down

        if candidate_side is None:
            return make_result(
                self.name, valid=False, side=None,
                reason=f"deviation {deviation*100:.3f}% below entry {QS_DEVIATION_ENTRY*100:.3f}%",
            )

        # Regime filter (soft): don't fade a strong trend
        if regime == "TRENDING_BULL" and candidate_side == "SELL":
            return make_result(
                self.name, valid=False, side=None,
                reason="SELL fights TRENDING_BULL regime")
        if regime == "TRENDING_BEAR" and candidate_side == "BUY":
            return make_result(
                self.name, valid=False, side=None,
                reason="BUY fights TRENDING_BEAR regime")

        # ---- Geometry: target = fair value + extension, stop = max(min_pct, SL_R x sigma) ----
        merton_snap = self.merton._snapshot()
        sigma = max(merton_snap.get("sigma", atr_pct), 0.0003)

        # ---- Maker entry decision (post-only limit at fair value) ----
        maker_level = fv
        verdict = maker_decide(
            side=candidate_side, level=maker_level, price=close, atr=atr,
            max_rest_distance_atr=QS_DEVIATION_ENTRY * 2.0)
        rest_level = None
        if verdict.get("action") == "MAKER_REST":
            rest_level = verdict.get("limit_price")

        # Entry at maker level when resting, else take-if-crossed at close
        entry = rest_level if rest_level else close

        # Target = Kalman fair value + extension (momentum continuation past fv),
        # scaled by entry (rest_level when resting, close when take-if-crossed)
        if candidate_side == "BUY":
            target = fv + QS_TARGET_EXTENSION * entry
        else:
            target = fv - QS_TARGET_EXTENSION * entry
        # Ensure target is on the correct side of entry (never cross through entry)
        if candidate_side == "BUY" and target <= entry:
            target = entry * (1.0 + QS_DEVIATION_EXIT)
        if candidate_side == "SELL" and target >= entry:
            target = entry * (1.0 - QS_DEVIATION_EXIT)

        # Stop relative to entry
        stop_distance_pct = max(QS_STOP_PCT, QS_SL_R * sigma)
        stop_distance = stop_distance_pct * entry
        stop = entry - stop_distance if candidate_side == "BUY" else entry + stop_distance

        # ---- Mean-reversion drift: price -> fair value ----
        # Expected log-drift per minute = -deviation * mr_speed / 60
        mr_speed_per_min = QS_MR_SPEED / 60.0
        mr_drift = -deviation * mr_speed_per_min

        # BS barrier probability: P(hit target before stop) with MR drift
        horizon_min = int(QS_MERTON_HORIZON)
        bs_prob = self.bs.hit_probability(
            close, target, stop, sigma,
            time_horizon_minutes=horizon_min,
            drift=mr_drift,
        )

        # Merton jump-adjusted barrier probability
        jump_adj_prob = self.merton.jump_adjusted_barrier_probability(
            bs_prob, candidate_side, QS_MERTON_HORIZON)

        # Probability floor
        if jump_adj_prob < QS_BS_MIN_PROB:
            return make_result(
                self.name, valid=False, side=None,
                reason=f"BS jump-adj prob {jump_adj_prob:.2%} < floor {QS_BS_MIN_PROB:.2%}",
            )

        # ---- Position sizing (Kelly, capped by tier and margin) ----
        risk_in_price = abs(entry - stop)
        avg_win_r = abs(target - entry) / risk_in_price if risk_in_price > 0 else QS_SL_R
        avg_loss_r = QS_SL_R
        win_prob = jump_adj_prob
        kelly_f = self._kelly_fraction(win_prob, avg_win_r, avg_loss_r)
        risk_fraction = min(kelly_f, QS_MAX_RISK_PER_TRADE)
        lots = self._lots_for_risk(balance, entry, stop, risk_fraction)
        lots = min(lots, self.lots_for_balance(balance))

        # ---- Fee check (maker entry, FREE exit via scalper offer) ----
        # Round trip: maker entry (0.02% + 18% GST = 0.0236%) + free exit.
        # Fee share = entry_fee / risk_amount must be <= max_fee_share.
        # Computed with the Kelly-sized lots (after tier cap), not QS_MIN_LOTS.
        notional = entry * lots
        entry_fee = notional * QS_MAKER_FEE_RATE * FEE_GST_MULTIPLIER
        risk_amount = abs(entry - stop) * lots
        if risk_amount <= 0:
            return make_result(
                self.name, valid=False, side=None, reason="zero risk distance")
        fee_share = entry_fee / risk_amount
        if fee_share > QS_MAX_FEE_SHARE:
            return make_result(
                self.name, valid=False, side=None,
                reason=f"fee share {fee_share:.2%} > {QS_MAX_FEE_SHARE:.2%}")

        # ---- Liquidation guard (100x: stop must be < 0.8% away) ----
        # Pass the Kelly-sized lots so margin requirement is correct.
        liq_ok, liq_reason = liquidation_guard(
            entry, stop, leverage=QS_LEVERAGE,
            balance=balance, lots=lots)
        if not liq_ok:
            return make_result(
                self.name, valid=False, side=None, reason=liq_reason)

        # ---- Confidence score (tied to BS edge probability) ----
        conf = 50 + int((jump_adj_prob - 0.5) * 80) + int(min(abs(deviation_atr), 3) * 10) + int((1.0 - jump_risk / 100.0) * 10)
        conf = min(conf, 95)

        if conf < QS_MIN_CONFIDENCE:
            return make_result(
                self.name, valid=False, side=None,
                reason=f"confidence {conf} < {QS_MIN_CONFIDENCE}",
            )

        # ---- Arm the trade ----
        self.last_signal_candle = i
        self._open_trade = {
            "side": candidate_side,
            "entry": entry,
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
                f"dev={deviation_atr:.2f}ATR bs_prob={jump_adj_prob:.2%} "
                f"jump_risk={jump_risk:.0f} kelly={risk_fraction:.3f} "
                f"target=fv"
            ),
            structural_sl=stop,
            structural_tp=target,
            rest_level=rest_level,
            lots=lots,
            leverage=QS_LEVERAGE,
            max_hold_minutes=QS_MAX_HOLD_MINUTES,
            kalman_fv=fv,
            kalman_trend=trend,
            kalman_deviation=deviation,
            bs_probability=jump_adj_prob,
            bs_volatility=sigma,
            merton_jump_risk=jump_risk,
            merton_regime=jump_regime,
            atr=atr,
            stop_distance_pct=stop_distance / entry if entry > 0 else 0.0,
            entry_fee_rate=QS_MAKER_FEE_RATE,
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
        lots = trade.get("lots", 1.0)
        current_time = int(candles[-1].get("time", i))

        # Time stop
        if current_time - opened_at > QS_MAX_HOLD_MINUTES * 60:
            self._open_trade = None
            self._record_trade_close(close, entry, side, lots, candles)
            return make_result(
                self.name, valid=False, side=None,
                reason=f"time stop ({QS_MAX_HOLD_MINUTES}m)",
                exit_reason="time_stop", exit_price=close,
            )

        # Time-based adverse drift exit: held too long and price moved
        # against the position beyond the drift threshold without hitting target.
        hold_minutes = (current_time - opened_at) / 60.0
        if hold_minutes > QS_MAX_ADVERSE_HOLD_MINUTES:
            if side == "BUY" and close < entry * (1.0 - QS_ADVERSE_DRIFT_PCT):
                self._open_trade = None
                self._record_trade_close(close, entry, side, lots, candles)
                return make_result(
                    self.name, valid=False, side=None,
                    reason=f"adverse drift exit ({hold_minutes:.0f}m, {QS_ADVERSE_DRIFT_PCT:.2%})",
                    exit_reason="adverse_drift", exit_price=close,
                )
            if side == "SELL" and close > entry * (1.0 + QS_ADVERSE_DRIFT_PCT):
                self._open_trade = None
                self._record_trade_close(close, entry, side, lots, candles)
                return make_result(
                    self.name, valid=False, side=None,
                    reason=f"adverse drift exit ({hold_minutes:.0f}m, {QS_ADVERSE_DRIFT_PCT:.2%})",
                    exit_reason="adverse_drift", exit_price=close,
                )

        # Hard stop / target
        if side == "BUY":
            if close <= stop:
                self._open_trade = None
                self._record_trade_close(close, entry, side, lots, candles)
                return make_result(
                    self.name, valid=False, side=None,
                    reason="stop hit", exit_reason="stop", exit_price=close)
            if close >= target:
                self._open_trade = None
                self._record_trade_close(close, entry, side, lots, candles)
                return make_result(
                    self.name, valid=False, side=None,
                    reason="target hit", exit_reason="target", exit_price=close)
            # Trailing: trail toward fair value as price approaches
            fv, _ = self.kf.state()
            atr = self._atr(14) or close * 0.002
            trailing_stop = fv - QS_DEVIATION_EXIT * atr
            if close > entry and trailing_stop > stop:
                trade["stop"] = trailing_stop
        else:
            if close >= stop:
                self._open_trade = None
                self._record_trade_close(close, entry, side, lots, candles)
                return make_result(
                    self.name, valid=False, side=None,
                    reason="stop hit", exit_reason="stop", exit_price=close)
            if close <= target:
                self._open_trade = None
                self._record_trade_close(close, entry, side, lots, candles)
                return make_result(
                    self.name, valid=False, side=None,
                    reason="target hit", exit_reason="target", exit_price=close)
            fv, _ = self.kf.state()
            atr = self._atr(14) or close * 0.002
            trailing_stop = fv + QS_DEVIATION_EXIT * atr
            if close < entry and trailing_stop < stop:
                trade["stop"] = trailing_stop

        return None

    def _record_trade_close(self, close, entry, side, lots, candles):
        """Update daily PnL and consecutive-loss streak after a trade closes."""
        if side == "BUY":
            pnl = (close - entry) * lots
        else:
            pnl = (entry - close) * lots

        # Reset daily PnL when the calendar date changes (per candle time)
        candle_time = int(candles[-1].get("time", 0))
        try:
            current_date = datetime.datetime.fromtimestamp(candle_time).date()
        except (ValueError, OSError, OverflowError):
            current_date = self._daily_date
        if self._daily_date != current_date:
            self._daily_date = current_date
            self._daily_pnl = 0.0
        self._daily_pnl += pnl

        # Consecutive loss streak: a win resets, a loss increments
        if pnl > 0:
            self._consecutive_losses = 0
        else:
            self._consecutive_losses += 1
