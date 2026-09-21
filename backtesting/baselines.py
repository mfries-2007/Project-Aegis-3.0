"""Research-only baseline strategies — the yardsticks every run answers to.

Phase B of the research-validity plan (docs/UPGRADE_ROADMAP.md). A backtest
result is only interpretable against baselines computed on the SAME candle
window with the SAME cost model:

- buy_and_hold   : 1 lot held from first to last candle. The market itself.
- no_trade       : zero activity. The null strategy.
- fee_only       : the pure churn cost of N same-size round trips, no edge.
- simple_trend   : EMA20/EMA50 cross, stop at 1x ATR14, target 2R, 1 lot.
- random_entry   : seeded coin flips on the same SL/TP geometry as
  simple_trend — separates geometry luck from entry signal.

All baselines use the exchange economics from config/instruments.py (the
single source of truth) and the same taker/taker cost model as the engine.
Deterministic: no clocks, no RNG outside the seeded random-entry baseline.
Outputs are advisory research numbers and never change execution.
"""

from __future__ import annotations

import random

from config.instruments import lot_size, net_pnl

TREND_FAST = 20
TREND_SLOW = 50
TREND_STOP_ATR_MULT = 1.0
TREND_TP_R = 2.0

# Re-entry cooldown after an exit. Without it the always-in rule
# re-enters the candle after every stop-out and the baseline degenerates
# into a fee churner (probe: 2129 trades, 3% WR — a strawman, not a
# yardstick). One bar of the slow EMA between trades is the minimum
# honest frequency for a 50-period trend rule.
TREND_COOLDOWN_CANDLES = TREND_SLOW


def _closes(candles):
    return [float(c.get("close") or 0.0) for c in candles or []]


def _ema_series(values, span):
    if not values:
        return []
    alpha = 2.0 / (span + 1.0)
    out = [values[0]]
    for value in values[1:]:
        out.append(alpha * value + (1.0 - alpha) * out[-1])
    return out


def _true_range(candles):
    out = []
    for i, candle in enumerate(candles):
        high = float(candle.get("high") or 0.0)
        low = float(candle.get("low") or 0.0)
        if i == 0:
            out.append(high - low)
            continue
        prev_close = float(candles[i - 1].get("close") or 0.0)
        out.append(
            max(high - low, abs(high - prev_close), abs(low - prev_close))
        )
    return out


def _atr14(candles):
    trs = _true_range(candles or [])
    window = trs[-14:]
    if len(window) < 14:
        return None
    return sum(window) / len(window)


def _atr_before(candles, index):
    """Rolling ATR14 over the 14 candles ENDING at index-1.

    A static whole-window ATR made the trend baseline churn thousands of
    trades at a tail-of-window volatility level (probe: 2428 trades, 0%
    WR on one BTC window) — a strawman, not a yardstick. Stops must
    reflect the volatility AT ENTRY, so both geometry consumers compute
    the ATR of the 14 candles immediately preceding each entry.

    Efficiency: slice ONLY the 15 candles needed (14 TRs require their
    previous closes). Slicing candles[:index] copied the whole prefix
    per call — O(n^2) across an archive run; the tail window is O(1).
    """
    if index < 15:
        return None
    trs = _true_range(candles[index - 15 : index])
    if len(trs) < 14:
        return None
    return sum(trs[-14:]) / 14.0


def buy_and_hold(candles, symbol, lots=1):
    """1 lot held from first open to last close; entry+exit fees only."""
    if not candles:
        return {"sufficient": False, "note": "no candles"}
    entry = float(candles[0].get("open") or candles[0].get("close") or 0.0)
    exit_ = float(candles[-1].get("close") or 0.0)
    quantity = int(lots) * lot_size(symbol)
    pnl = net_pnl(symbol, "BUY", entry, exit_, quantity)
    return {
        "sufficient": True,
        "baseline": "buy_and_hold",
        "trades": 1,
        "pnl": pnl,
        "entry": entry,
        "exit": exit_,
        "quantity": quantity,
    }


def no_trade(candles, symbol, lots=1):
    """The null strategy: zero activity, zero pnl, zero fees."""
    del candles, symbol, lots
    return {
        "sufficient": True,
        "baseline": "no_trade",
        "trades": 0,
        "pnl": 0.0,
    }


def fee_only(candles, symbol, round_trips=100, lots=1):
    """Pure churn cost: N round trips at the window's own price level.

    No edge, no charts — just the taker+taker fee bill the strategy
    count implies at the same notional the window traded at.
    """
    if not candles:
        return {"sufficient": False, "note": "no candles"}
    price = float(candles[-1].get("close") or 0.0)
    if price <= 0:
        return {"sufficient": False, "note": "no reference price"}
    quantity = int(lots) * lot_size(symbol)
    if quantity <= 0:
        return {"sufficient": False, "note": "unknown symbol"}
    from config.instruments import round_trip_fee

    per_trip = round_trip_fee(symbol, quantity, price, price)
    total = per_trip * int(round_trips)
    return {
        "sufficient": True,
        "baseline": "fee_only",
        "trades": int(round_trips),
        "pnl": -total,
        "per_trip_fee": per_trip,
        "reference_price": price,
        "note": "{} round trips at the window's closing price".format(round_trips),
    }


def simple_trend(candles, symbol, lots=1):
    """EMA20/EMA50 cross, stop 1x rolling ATR14, target 2R, 1 lot."""
    closes = _closes(candles)
    if len(closes) < TREND_SLOW + 15:
        return {"sufficient": False, "note": "candle window too short"}
    fast = _ema_series(closes, TREND_FAST)
    slow = _ema_series(closes, TREND_SLOW)

    trades = []
    position = None
    cooldown_until = 0
    for i in range(TREND_SLOW, len(candles)):
        candle = candles[i]
        high = float(candle.get("high") or 0.0)
        low = float(candle.get("low") or 0.0)
        close = float(candle.get("close") or 0.0)

        if position is not None:
            stop, target, entry, qty, side = position
            hit_stop = (side == "BUY" and low <= stop) or (
                side == "SELL" and high >= stop
            )
            hit_target = (side == "BUY" and high >= target) or (
                side == "SELL" and low <= target
            )
            # Conservative: when both could hit in one candle, stop wins.
            if hit_stop or hit_target:
                exit_price = stop if hit_stop else target
                pnl = net_pnl(symbol, side, entry, exit_price, qty)
                trades.append(
                    {
                        "side": side,
                        "entry": entry,
                        "stop": stop,
                        "exit": exit_price,
                        "pnl": pnl,
                        "exit_reason": (
                            "STOP_LOSS" if hit_stop else "TAKE_PROFIT"
                        ),
                    }
                )
                position = None
                cooldown_until = i + TREND_COOLDOWN_CANDLES
                continue

        # Entry only after the cooldown: when flat and past
        # cooldown_until, enter in the direction of the current EMA
        # state at this candle's close (stop 1x rolling ATR14, target
        # 2R). Exits come from the stop/target checks above.
        if position is None and i >= cooldown_until:
            atr = _atr_before(candles, i)
            if atr is None or atr <= 0:
                continue
            desired = "BUY" if fast[i] > slow[i] else "SELL"
            entry = close
            if desired == "BUY":
                stop = entry - TREND_STOP_ATR_MULT * atr
                target = entry + TREND_TP_R * (entry - stop)
            else:
                stop = entry + TREND_STOP_ATR_MULT * atr
                target = entry - TREND_TP_R * (stop - entry)
            position = (stop, target, entry, int(lots) * lot_size(symbol), desired)

    if position is not None:
        stop, target, entry, qty, side = position
        exit_ = float(candles[-1].get("close") or 0.0)
        trades.append(
            {
                "side": side,
                "entry": entry,
                "stop": stop,
                "exit": exit_,
                "pnl": net_pnl(symbol, side, entry, exit_, qty),
                "exit_reason": "END_OF_WINDOW",
            }
        )

    pnls = [t["pnl"] for t in trades]
    return {
        "sufficient": True,
        "baseline": "simple_trend",
        "trades": len(trades),
        "pnl": sum(pnls),
        "win_rate": (
            round(100.0 * sum(1 for p in pnls if p > 0) / len(pnls), 2)
            if pnls
            else 0.0
        ),
        "detail": trades,
    }


def random_entry(candles, symbol, lots=1, seed=0, max_trades=None):
    """Seeded coin-flip entries on simple_trend's SL/TP geometry.

    Same stop distance (1x ATR14) and 2R target as simple_trend so the
    comparison isolates the entry signal from the geometry. A new trade
    opens only after the previous one resolves; entries occur at most
    once per candle at that candle's close.
    """
    closes = _closes(candles)
    if len(closes) < TREND_SLOW + 15:
        return {"sufficient": False, "note": "candle window too short"}

    rng = random.Random(seed)
    limit = int(max_trades) if max_trades else max(1, len(closes) // TREND_SLOW)

    trades = []
    position = None
    for i in range(TREND_SLOW, len(candles)):
        if len(trades) >= limit:
            break
        candle = candles[i]
        high = float(candle.get("high") or 0.0)
        low = float(candle.get("low") or 0.0)
        close = float(candle.get("close") or 0.0)

        if position is not None:
            stop, target, entry, qty, side = position
            hit_stop = (side == "BUY" and low <= stop) or (
                side == "SELL" and high >= stop
            )
            hit_target = (side == "BUY" and high >= target) or (
                side == "SELL" and low <= target
            )
            if hit_stop or hit_target:
                exit_price = stop if hit_stop else target
                trades.append(
                    {
                        "side": side,
                        "entry": entry,
                        "exit": exit_price,
                        "pnl": net_pnl(symbol, side, entry, exit_price, qty),
                        "exit_reason": (
                            "STOP_LOSS" if hit_stop else "TAKE_PROFIT"
                        ),
                    }
                )
                position = None
                continue

        if position is None and rng.random() < 0.5:
            atr = _atr_before(candles, i)
            if atr is None or atr <= 0:
                continue
            side = "BUY" if rng.random() < 0.5 else "SELL"
            entry = close
            if side == "BUY":
                stop = entry - TREND_STOP_ATR_MULT * atr
                target = entry + TREND_TP_R * (entry - stop)
            else:
                stop = entry + TREND_STOP_ATR_MULT * atr
                target = entry - TREND_TP_R * (stop - entry)
            position = (stop, target, entry, int(lots) * lot_size(symbol), side)

    if position is not None:
        stop, target, entry, qty, side = position
        exit_ = float(candles[-1].get("close") or 0.0)
        trades.append(
            {
                "side": side,
                "entry": entry,
                "exit": exit_,
                "pnl": net_pnl(symbol, side, entry, exit_, qty),
                "exit_reason": "END_OF_WINDOW",
            }
        )

    pnls = [t["pnl"] for t in trades]
    return {
        "sufficient": True,
        "baseline": "random_entry",
        "trades": len(trades),
        "pnl": sum(pnls),
        "seed": seed,
        "win_rate": (
            round(100.0 * sum(1 for p in pnls if p > 0) / len(pnls), 2)
            if pnls
            else 0.0
        ),
        "detail": trades,
    }


def compute_baselines(candles, symbol, lots=1, seed=0):
    """All baselines on one window; the dict launchers can print directly."""
    return {
        "buy_and_hold": buy_and_hold(candles, symbol, lots),
        "no_trade": no_trade(candles, symbol, lots),
        "simple_trend": simple_trend(candles, symbol, lots),
        "random_entry": random_entry(candles, symbol, lots, seed=seed),
    }
