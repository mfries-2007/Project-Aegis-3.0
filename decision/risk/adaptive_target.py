def adaptive_take_profit(
    side,
    entry,
    stop,
):

    # Fail closed: a missing stop (warm-up, missing ATR) cannot produce a
    # target — callers treat WAIT/None as no actionable trade.
    if stop is None or entry is None:
        return None

    risk = abs(entry - stop)

    reward = risk * 2.5

    if side == "BUY":
        return entry + reward

    return entry - reward