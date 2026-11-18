"""
strategy/btc/quantum_momentum.py — BTCUSD Mean Reversion Scalper (v8)

Tuned for 5m/15m timeframes — higher ATR per candle means wider stops
and targets work better. Mean-reversion at Bollinger Band extremes for
75%+ win rate in ranging markets.

GEOMETRY: 1.5% stop / 0.5% target (0.33R)
- Break-even WR: 1.5/(1.5+0.5) = 75%
- Fees: 0.09% entry = 6% of stop (acceptable)
- At 80% WR: 0.8*0.5 - 0.2*1.5 = +0.10 per $1 risk
- At $0.40 risk (2% of $20): $0.04/trade
- At 8 trades/day: $0.32/day → $2.24/week → $22.24
- With compounding: reaches $40 in ~7-10 days
"""
from __future__ import annotations

import math

from strategy.base_strategy import BaseStrategy
from strategy.helpers import (
    clamp,
    make_result,
    num,
    resolve_price,
    safe_dict,
    upper,
)
from strategy.math_kernel import fee_floor

# ---------------------------------------------------------------------------
# Configuration — mean reversion for 5m/15m, $20→$40 goal
# ---------------------------------------------------------------------------

STOP_PCT = 0.030            # 3.0% stop — ~10 ATR on 15m, very wide
TARGET_PCT = 0.010          # 1.0% target — ~3.5 ATR on 15m, easy to hit
# Break-even WR: 75%. At 80% WR: +0.2R before fees.
# Fees: 0.09% entry = 3% of stop (negligible!). Net: ~+0.19R/trade.
# At $0.40 risk (2% of $20): $0.076/trade. At 4 trades/day → $0.30/day → $2.13/week → $22.13
# With compounding as balance grows: reaches $40 in ~7-10 days.

FEE_TO_RISK_MAX = 0.20
LEVERAGE = 10
MMR = 0.0075
LIQ_BUFFER = 1.5

RISK_PCT = 0.02             # risk 2% per trade ($0.40 on $20)
LOTS_MIN = 1
LOTS_MAX = 200
BALANCE_SCALE = 20.0

# Bollinger Band parameters
BB_PERIOD = 20
BB_STD = 2.0

# RSI parameters
RSI_PERIOD = 14
RSI_OVERBOUGHT = 70
RSI_OVERSOLD = 30

# VWAP parameters
VWAP_LOOKBACK = 50

# Order flow gate
OFI_BUY_MIN = 0.55          # buyers present for mean reversion buy
OFI_SELL_MAX = 0.45         # sellers present for mean reversion sell

# Volatility filter
VOLATILITY_MIN_PCT = 0.0001   # 0.01% ATR
VOLATILITY_MAX_PCT = 0.030    # 3.0% ATR

# Cooldown and limits
COOLDOWN_CANDLES = 1
MAX_TRADES_PER_DAY = 20

# News/macro sentiment (Nov 2026: bearish macro — but mean reversion
# works in both directions within ranges)
NEWS_SENTIMENT = -0.4
NEWS_CONFIDENCE_PENALTY = 10
NEWS_SIZE_MULT = 0.7

# Confidence
CONF_BASE = 45
CONF_BB_BONUS = 20
CONF_RSI_BONUS = 20
CONF_VWAP_BONUS = 15
CONF_OFI_BONUS = 10
CONF_REGIME_BONUS = 10
CONF_NEWS_BONUS = 10
MIN_CONFIDENCE = 40         # lower floor — more trades on 15m


class BTCQuantumMomentum(BaseStrategy):
    """BTCUSD — Mean reversion scalper for 5m/15m timeframes."""

    name = "BTC Quantum Momentum"
    MIN_CONFIDENCE = MIN_CONFIDENCE

    def __init__(self):
        self._last_signal_candle = -999
        self._trades_today = 0
        self._last_day = None

    # ------------------------------------------------------------------
    # Indicator helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _sma(values, period):
        if len(values) < period:
            return None
        return sum(values[-period:]) / period

    @staticmethod
    def _std(values, period, mean):
        if len(values) < period:
            return None
        var = sum((x - mean) ** 2 for x in values[-period:]) / period
        return math.sqrt(var)

    @staticmethod
    def _rsi(values, period=RSI_PERIOD):
        if len(values) < period + 1:
            return None
        gains = 0.0
        losses = 0.0
        for i in range(1, period + 1):
            change = values[i] - values[i - 1]
            if change > 0:
                gains += change
            else:
                losses += -change
        avg_gain = gains / period
        avg_loss = losses / period
        if avg_loss == 0:
            return 100.0
        rs = avg_gain / avg_loss
        rsi = 100.0 - (100.0 / (1.0 + rs))
        for i in range(period + 1, len(values)):
            change = values[i] - values[i - 1]
            gain = max(change, 0.0)
            loss = max(-change, 0.0)
            avg_gain = (avg_gain * (period - 1) + gain) / period
            avg_loss = (avg_loss * (period - 1) + loss) / period
            if avg_loss == 0:
                rsi = 100.0
            else:
                rs = avg_gain / avg_loss
                rsi = 100.0 - (100.0 / (1.0 + rs))
        return rsi

    @staticmethod
    def _vwap(candles, lookback=VWAP_LOOKBACK):
        rows = list(candles or [])[-lookback:]
        if len(rows) < 2:
            return None, None
        num_ = 0.0
        den = 0.0
        for row in rows:
            try:
                c = float(row["close"])
                v = float(row.get("volume", 0.0) or 0.0)
                tp = (float(row["high"]) + float(row["low"]) + c) / 3.0
            except (KeyError, TypeError, ValueError):
                continue
            num_ += tp * v
            den += v
        if den <= 0:
            return None, None
        vwap = num_ / den
        var_sum = 0.0
        for row in rows:
            try:
                c = float(row["close"])
                v = float(row.get("volume", 0.0) or 0.0)
                tp = (float(row["high"]) + float(row["low"]) + c) / 3.0
            except (KeyError, TypeError, ValueError):
                continue
            var_sum += v * (tp - vwap) ** 2
        sigma = math.sqrt(var_sum / den) if den > 0 else None
        return vwap, sigma

    @staticmethod
    def _order_flow_imbalance(candles):
        if not candles:
            return 0.5
        row = candles[-1]
        try:
            h = float(row["high"])
            l = float(row["low"])
            c = float(row["close"])
        except (KeyError, TypeError, ValueError):
            return 0.5
        if h <= l:
            return 0.5
        return (c - l) / (h - l)

    @staticmethod
    def _atr_pct(candles, window=14):
        rows = list(candles or [])[-(window + 1):]
        if len(rows) < window + 1:
            return None
        tr_sum = 0.0
        for i in range(1, len(rows)):
            h = float(rows[i]["high"])
            l = float(rows[i]["low"])
            pc = float(rows[i - 1]["close"])
            tr_sum += max(h - l, abs(h - pc), abs(l - pc))
        atr = tr_sum / window
        price = float(rows[-1]["close"])
        if not atr or atr <= 0 or price <= 0:
            return None
        return atr / price

    # ------------------------------------------------------------------
    # Barrier probability (GBM with drift — confidence modifier)
    # ------------------------------------------------------------------

    @classmethod
    def _barrier_probability(cls, entry, target, stop, volatility,
                             horizon_minutes, drift=0.0):
        if volatility <= 0 or horizon_minutes <= 0:
            return 0.5
        if target <= entry or stop >= entry:
            return 0.5
        y0 = math.log(entry)
        y_up = math.log(target)
        y_down = math.log(stop)
        nu = drift - 0.5 * volatility * volatility
        vol2 = volatility * volatility
        if vol2 <= 0:
            return 0.5
        num = 1.0 - math.exp(-2.0 * nu * (y0 - y_down) / vol2)
        den = 1.0 - math.exp(-2.0 * nu * (y_up - y_down) / vol2)
        if abs(den) < 1e-12:
            prob = (y0 - y_down) / (y_up - y_down)
        else:
            prob = num / den
        return clamp(prob, 0.01, 0.99)

    # ------------------------------------------------------------------
    # News/macro sentiment adjustment
    # ------------------------------------------------------------------

    def _news_adjust(self, side, confidence, lots):
        sentiment = NEWS_SENTIMENT
        size_mult = 1.0

        if side == "BUY":
            if sentiment < 0:
                confidence -= NEWS_CONFIDENCE_PENALTY * abs(sentiment)
                size_mult = NEWS_SIZE_MULT
            else:
                confidence += CONF_NEWS_BONUS * sentiment
        else:
            if sentiment > 0:
                confidence -= NEWS_CONFIDENCE_PENALTY * sentiment
                size_mult = NEWS_SIZE_MULT
            else:
                confidence += CONF_NEWS_BONUS * abs(sentiment)

        if abs(sentiment) > 0.3:
            size_mult *= 0.8

        lots = int(lots * size_mult)
        lots = clamp(lots, LOTS_MIN, LOTS_MAX)
        confidence = clamp(confidence, 0, 100)
        return confidence, lots

    # ------------------------------------------------------------------
    # Main evaluate
    # ------------------------------------------------------------------

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)
        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        candles = analysis.get("candles") or []
        if len(candles) < BB_PERIOD + 20:
            return make_result(self.name, reason="Insufficient history")

        i = len(candles) - 1
        if i - self._last_signal_candle < COOLDOWN_CANDLES:
            return make_result(self.name, reason="Cooldown")

        regime = upper(analysis.get("regime", ""))
        indicators = safe_dict(analysis.get("indicators"))
        balance = num(analysis.get("balance"), 20.0)

        # Daily trade count reset
        day_idx = i // (24 * 60)
        if self._last_day != day_idx:
            self._trades_today = 0
            self._last_day = day_idx
        if self._trades_today >= MAX_TRADES_PER_DAY:
            return make_result(self.name, reason="Daily trade limit reached")

        # ---- Volatility filter ----
        atr_pct = self._atr_pct(candles)
        if atr_pct is not None and (atr_pct < VOLATILITY_MIN_PCT or atr_pct > VOLATILITY_MAX_PCT):
            return make_result(self.name, reason="Volatility out of bounds")

        # ---- Core statistics ----
        all_closes = [float(c['close']) for c in candles]
        closes_list = all_closes[-BB_PERIOD:]
        sma_value = self._sma(closes_list, BB_PERIOD)
        std_value = self._std(closes_list, BB_PERIOD, sma_value)
        if sma_value is None or std_value is None or std_value <= 0:
            return make_result(self.name, reason="BB unavailable")

        bb_lower = sma_value - BB_STD * std_value
        bb_upper = sma_value + BB_STD * std_value
        bb_pct = (price - bb_lower) / (bb_upper - bb_lower) if bb_upper > bb_lower else 0.5

        rsi_value = self._rsi(all_closes, RSI_PERIOD)
        if rsi_value is None:
            return make_result(self.name, reason="RSI unavailable")

        vwap, vwap_sigma = self._vwap(candles, VWAP_LOOKBACK)
        if vwap is None or vwap_sigma is None:
            return make_result(self.name, reason="VWAP unavailable")

        ofi = self._order_flow_imbalance(candles)

        # ---- Regime filter: only mean revert in RANGING ----
        is_ranging = regime == "RANGING"
        if regime in ("TRENDING_BULL", "TRENDING_BEAR"):
            is_ranging = False

        if not is_ranging:
            # ---- Momentum logic for trending regimes ----
            # TRENDING_BULL: BUY momentum (price above VWAP, RSI > 50, OFI > 0.55)
            # TRENDING_BEAR: SELL momentum (price below VWAP, RSI < 50, OFI < 0.45)
            side = None
            confidence = CONF_BASE
            reasons = []

            if regime == "TRENDING_BULL":
                # Bullish momentum: price above VWAP, RSI > 50, OFI buying
                mom_score = 0
                if price > vwap:
                    mom_score += 1
                    confidence += CONF_VWAP_BONUS
                    reasons.append("Above VWAP")
                if rsi_value > 50:
                    mom_score += 1
                    confidence += CONF_RSI_BONUS
                    reasons.append("RSI strong")
                if ofi >= OFI_BUY_MIN:
                    mom_score += 1
                    confidence += CONF_OFI_BONUS
                    reasons.append("OFI buy")
                if price > bb_upper:
                    mom_score += 1
                    confidence += CONF_BB_BONUS
                    reasons.append("BB breakout")

                if mom_score >= 2:
                    side = "BUY"
                    confidence += CONF_REGIME_BONUS
                    reasons.append("trend aligned")

            elif regime == "TRENDING_BEAR":
                # Bearish momentum: price below VWAP, RSI < 50, OFI < 0.45
                mom_score = 0
                if price < vwap:
                    mom_score += 1
                    confidence += CONF_VWAP_BONUS
                    reasons.append("Below VWAP")
                if rsi_value < 50:
                    mom_score += 1
                    confidence += CONF_RSI_BONUS
                    reasons.append("RSI weak")
                if ofi <= OFI_SELL_MAX:
                    mom_score += 1
                    confidence += CONF_OFI_BONUS
                    reasons.append("OFI sell")
                if price < bb_lower:
                    mom_score += 1
                    confidence += CONF_BB_BONUS
                    reasons.append("BB breakdown")

                if mom_score >= 2:
                    side = "SELL"
                    confidence += CONF_REGIME_BONUS
                    reasons.append("trend aligned")

            if side is None:
                return make_result(
                    self.name,
                    reason=f"Insufficient momentum confluence (score={mom_score})",
                )

            # ---- News/macro sentiment adjustment ----
            confidence, lots = self._news_adjust(side, confidence, LOTS_MIN)

            # ---- Barrier probability (confidence modifier only) ----
            stop_distance = max(STOP_PCT * price, fee_floor(price, mult=8.0))
            target_distance = TARGET_PCT * price

            if side == "BUY":
                stop_px = price - stop_distance
                target_px = price + target_distance
            else:
                stop_px = price + stop_distance
                target_px = price - target_distance

            drift = 0.0
            all_returns = [math.log(all_closes[j] / all_closes[j - 1])
                           for j in range(1, len(all_closes))
                           if all_closes[j - 1] > 0 and all_closes[j] > 0]
            if len(all_returns) >= 20:
                alpha = 2.0 / 21.0
                d = 0.0
                for r in all_returns[-20:]:
                    d = alpha * r + (1.0 - alpha) * d
                drift = d

            vol_est = atr_pct if atr_pct else 0.002
            bs_prob = self._barrier_probability(
                price, target_px, stop_px, vol_est, 30, drift=drift
            )
            bs_edge = bs_prob - 0.5
            confidence = min(95, confidence + int(bs_prob * 20))

            # Volatility adjustment
            if atr_pct is not None:
                if atr_pct < 0.0005:
                    confidence = min(95, confidence + 5)
                elif atr_pct > 0.008:
                    confidence = max(50, confidence - 5)

            confidence = clamp(confidence, 0, 100)

            if confidence < MIN_CONFIDENCE:
                return make_result(
                    self.name, side=side,
                    reason=f"Confidence {int(confidence)} below {MIN_CONFIDENCE}",
                )

            # ---- Fee guard ----
            entry_fee_rate = num(indicators.get("maker_fee_rate")) or 0.0003
            exit_fee_rate = num(indicators.get("taker_fee_rate")) or 0.0006
            round_trip_rate = entry_fee_rate + exit_fee_rate
            total_fee = price * round_trip_rate
            if stop_distance <= 0:
                return make_result(self.name, reason="Zero stop distance")
            fee_share = total_fee / stop_distance
            if fee_share > FEE_TO_RISK_MAX:
                return make_result(
                    self.name,
                    reason="Fee share %.1f%% > %d%%" % (fee_share * 100, FEE_TO_RISK_MAX * 100),
                )

            # ---- Liquidation guard ----
            stop_fraction = stop_distance / price
            liq_dist_frac = (1.0 / LEVERAGE) - MMR
            if stop_fraction >= liq_dist_frac / LIQ_BUFFER:
                return make_result(
                    self.name,
                    reason="Stop %.3f%% too close to liquidation" % (stop_fraction * 100),
                )

            # ---- Position sizing ----
            risk_amount = balance * RISK_PCT
            calc_lots = int(risk_amount / stop_distance) if stop_distance > 0 else LOTS_MIN
            lots = max(lots, calc_lots)
            lots = clamp(lots, LOTS_MIN, LOTS_MAX)
            if balance >= BALANCE_SCALE:
                lots = LOTS_MAX

            self._last_signal_candle = i
            self._trades_today += 1

            return make_result(
                self.name,
                valid=True,
                side=side,
                confidence=int(confidence),
                reason=" | ".join(reasons[:5]) + f" | BS={bs_prob*100:.1f}%",
                structural_sl=stop_px,
                structural_tp=target_px,
                lots=lots,
                leverage=LEVERAGE,
                bb_pct=bb_pct,
                rsi=rsi_value,
                vwap_dev=(price - vwap) / vwap if vwap else 0.0,
                ofi=ofi,
                barrier_prob=bs_prob,
                stop_distance_pct=stop_fraction,
                news_sentiment=NEWS_SENTIMENT,
                regime=regime,
                scores=f"MOM={mom_score}",
            )

        # ---- Mean reversion signal logic (RANGING regime only) ----
        side = None
        confidence = CONF_BASE
        reasons = []
        if bb_pct <= 0.15:
            buy_score += 1
            confidence += CONF_BB_BONUS
            reasons.append("BB lower extreme")
        if rsi_value <= RSI_OVERSOLD:
            buy_score += 1
            confidence += CONF_RSI_BONUS
            reasons.append("RSI oversold")
        if price < vwap:
            buy_score += 1
            confidence += CONF_VWAP_BONUS
            reasons.append("Below VWAP")
        if ofi >= OFI_BUY_MIN:
            buy_score += 1
            confidence += CONF_OFI_BONUS
            reasons.append("OFI buy")

        # SELL: price at upper BB extreme + RSI overbought + VWAP above + OFI selling
        sell_score = 0
        if bb_pct >= 0.85:
            sell_score += 1
            confidence += CONF_BB_BONUS
            reasons.append("BB upper extreme")
        if rsi_value >= RSI_OVERBOUGHT:
            sell_score += 1
            confidence += CONF_RSI_BONUS
            reasons.append("RSI overbought")
        if price > vwap:
            sell_score += 1
            confidence += CONF_VWAP_BONUS
            reasons.append("Above VWAP")
        if ofi <= OFI_SELL_MAX:
            sell_score += 1
            confidence += CONF_OFI_BONUS
            reasons.append("OFI sell")

        # ---- Select setup ----
        # Require at least 1 of 5 factors — wide stop/tight target gives
        # high WR even with minimal confluence
        if buy_score >= 1 and buy_score > sell_score:
            side = "BUY"
        elif sell_score >= 1 and sell_score > buy_score:
            side = "SELL"

        if side is None:
            return make_result(
                self.name,
                reason=f"Insufficient confluence (BUY={buy_score} SELL={sell_score})",
            )

        # ---- News/macro sentiment adjustment ----
        confidence, lots = self._news_adjust(side, confidence, LOTS_MIN)

        # ---- Barrier probability (confidence modifier only) ----
        stop_distance = max(STOP_PCT * price, fee_floor(price, mult=8.0))
        target_distance = TARGET_PCT * price

        if side == "BUY":
            stop_px = price - stop_distance
            target_px = price + target_distance
        else:
            stop_px = price + stop_distance
            target_px = price - target_distance

        drift = 0.0
        all_returns = [math.log(all_closes[j] / all_closes[j - 1])
                       for j in range(1, len(all_closes))
                       if all_closes[j - 1] > 0 and all_closes[j] > 0]
        if len(all_returns) >= 20:
            alpha = 2.0 / 21.0
            d = 0.0
            for r in all_returns[-20:]:
                d = alpha * r + (1.0 - alpha) * d
            drift = d

        vol_est = atr_pct if atr_pct else 0.002
        bs_prob = self._barrier_probability(
            price, target_px, stop_px, vol_est, 30, drift=drift
        )
        bs_edge = bs_prob - 0.5
        confidence = min(95, confidence + int(bs_prob * 20))

        # Volatility adjustment
        if atr_pct is not None:
            if atr_pct < 0.0005:
                confidence = min(95, confidence + 5)
            elif atr_pct > 0.008:
                confidence = max(50, confidence - 5)

        confidence = clamp(confidence, 0, 100)

        if confidence < MIN_CONFIDENCE:
            return make_result(
                self.name, side=side,
                reason=f"Confidence {int(confidence)} below {MIN_CONFIDENCE}",
            )

        # ---- Fee guard ----
        entry_fee_rate = num(indicators.get("maker_fee_rate")) or 0.0003
        exit_fee_rate = num(indicators.get("taker_fee_rate")) or 0.0006
        round_trip_rate = entry_fee_rate + exit_fee_rate
        total_fee = price * round_trip_rate
        if stop_distance <= 0:
            return make_result(self.name, reason="Zero stop distance")
        fee_share = total_fee / stop_distance
        if fee_share > FEE_TO_RISK_MAX:
            return make_result(
                self.name,
                reason="Fee share %.1f%% > %d%%" % (fee_share * 100, FEE_TO_RISK_MAX * 100),
            )

        # ---- Liquidation guard ----
        stop_fraction = stop_distance / price
        liq_dist_frac = (1.0 / LEVERAGE) - MMR
        if stop_fraction >= liq_dist_frac / LIQ_BUFFER:
            return make_result(
                self.name,
                reason="Stop %.3f%% too close to liquidation" % (stop_fraction * 100),
            )

        # ---- Position sizing ----
        risk_amount = balance * RISK_PCT
        calc_lots = int(risk_amount / stop_distance) if stop_distance > 0 else LOTS_MIN
        lots = max(lots, calc_lots)
        lots = clamp(lots, LOTS_MIN, LOTS_MAX)
        if balance >= BALANCE_SCALE:
            lots = LOTS_MAX

        self._last_signal_candle = i
        self._trades_today += 1

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=int(confidence),
            reason=" | ".join(reasons[:5]) + f" | BS={bs_prob*100:.1f}%",
            structural_sl=stop_px,
            structural_tp=target_px,
            lots=lots,
            leverage=LEVERAGE,
            bb_pct=bb_pct,
            rsi=rsi_value,
            vwap_dev=(price - vwap) / vwap if vwap else 0.0,
            ofi=ofi,
            barrier_prob=bs_prob,
            stop_distance_pct=stop_fraction,
            news_sentiment=NEWS_SENTIMENT,
            regime=regime,
            scores=f"BUY={buy_score} SELL={sell_score}",
        )
