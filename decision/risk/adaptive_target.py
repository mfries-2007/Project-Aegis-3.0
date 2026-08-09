def adaptive_take_profit(
    side,
    entry,
    stop,
):

    risk = abs(entry - stop)

    reward = risk * 2.5

    if side == "BUY":
        return entry + reward

    return entry - reward