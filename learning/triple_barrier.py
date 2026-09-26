"""
Triple-barrier labeling — López de Prado, Advances in Financial
Machine Learning (2018), Ch. 3.

Instead of labeling a trade by its realized pnl sign, label it by
WHICH BARRIER WAS TOUCHED FIRST after entry:

  - upper barrier: the take-profit level -> +1
  - lower barrier: the stop-loss level -> -1
  - vertical barrier: a time expiry (horizon candles) -> the sign of
    the return at expiry (0 on an exactly-flat expiry)

This is the label finance ML should train on: it matches how the
position is actually managed (TP/SL brackets with a timeout), it uses
the full price PATH (a trade that touched -1R before recovering to
+0.5R is a loss in reality — the pnl>0 label would have called it a
win), and it enables meta-labeling: the primary signal proposes the
trade, the ML model learns WHICH of those signals to take.

In AEGIS this maps 1:1 onto the backtest engine's exit semantics
(TAKE PROFIT / STOP LOSS / timeout), so backtest trades can be
re-labeled from their own paths, and any trade with candle context
can be labeled the same way.

Conservative-rule flag mirrors the engine: when BOTH barriers are
touched inside one candle, the STOP counts first (worst case).
"""

from __future__ import annotations


LABEL_TP = 1
LABEL_SL = -1
LABEL_TIMEOUT = 0


def triple_barrier_label(
    candles,
    entry_index,
    entry_price,
    take_profit,
    stop_loss,
    side="BUY",
    horizon=None,
):
    """
    Walk the candle path after entry and return (label, exit_index,
    exit_price, barrier).

    candles: chronological OHLC dicts. entry_index is the position in
    that list of the entry candle (evaluation starts at the NEXT
    candle — the entry fills at entry_price on entry_index's close).
    horizon: vertical barrier in candles (None = no expiry).
    """
    side = str(side or "BUY").upper()
    if not candles or entry_price is None:
        return None, None, None, "invalid"
    try:
        entry_price = float(entry_price)
        take_profit = float(take_profit) if take_profit is not None else None
        stop_loss = float(stop_loss) if stop_loss is not None else None
    except (TypeError, ValueError):
        return None, None, None, "invalid"

    if take_profit is None and stop_loss is None:
        return None, None, None, "invalid"

    if side == "SELL":
        pass  # handled directly in the walk below (no mirror swap)

    n = len(candles)
    last_index = n - 1
    expiry_index = (
        min(last_index, entry_index + int(horizon))
        if horizon is not None
        else last_index
    )

    is_buy = side != "SELL"

    for index in range(entry_index + 1, expiry_index + 1):
        candle = candles[index]
        try:
            high = float(candle["high"])
            low = float(candle["low"])
            close = float(candle["close"])
        except (KeyError, TypeError, ValueError):
            continue

        if is_buy:
            hit_tp = take_profit is not None and high >= take_profit
            hit_sl = stop_loss is not None and low <= stop_loss
        else:
            # Short: profit as price FALLS (TP below), stop above.
            hit_tp = take_profit is not None and low <= take_profit
            hit_sl = stop_loss is not None and high >= stop_loss

        if hit_tp and hit_sl:
            # Both barriers inside one candle: STOP first
            # (conservative, mirrors the backtest engine's rule).
            stop_price = stop_loss if stop_loss is not None else take_profit
            return LABEL_SL, index, stop_price, "stop_loss"
        if hit_tp:
            return LABEL_TP, index, take_profit, "take_profit"
        if hit_sl:
            return LABEL_SL, index, stop_loss, "stop_loss"

        if index == expiry_index:
            # Vertical barrier touched: sign of the return at expiry.
            if close > entry_price:
                return LABEL_TP, index, close, "vertical_up"
            if close < entry_price:
                return LABEL_SL, index, close, "vertical_down"
            return LABEL_TIMEOUT, index, close, "vertical_flat"

    # Ran out of candles before any barrier (and no vertical barrier
    # fired inside the data): label by the last close vs entry.
    if n > entry_index + 1:
        close = float(candles[min(last_index, expiry_index)]["close"])
        if close > entry_price:
            return LABEL_TP, expiry_index, close, "data_end_up"
        if close < entry_price:
            return LABEL_SL, expiry_index, close, "data_end_down"
        return LABEL_TIMEOUT, expiry_index, close, "data_end_flat"
    return None, None, None, "invalid"


def label_distribution(labels):
    """{+1: n, -1: n, 0: n} counts over an iterable of labels."""
    counts = {LABEL_TP: 0, LABEL_SL: 0, LABEL_TIMEOUT: 0}
    for label in labels or []:
        try:
            counts[int(label)] = counts.get(int(label), 0) + 1
        except (TypeError, ValueError):
            continue
    return counts


def meta_label_weight(label, pnl=None):
    """
    Sample weight for meta-labeling: TP and SL labels train with
    weight 1; vertical/timeouts carry less signal about the strategy
    (the position was closed by the clock, not by the thesis), so they
    train with weight 0.5. This is the standard meta-labeling trick of
    separating "the signal fired" from "the thesis completed".
    """
    try:
        label = int(label)
    except (TypeError, ValueError):
        return 0.0
    if label == LABEL_TIMEOUT:
        return 0.5
    return 1.0