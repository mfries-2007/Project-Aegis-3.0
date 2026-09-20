def adaptive_stop_loss(
    side,
    entry,
    atr,
):

    if atr is None:
        return None

    multiplier = 1.8

    if atr > 40:
        multiplier = 2.5

    elif atr > 20:
        multiplier = 2.1

    distance = atr * multiplier

    if side == "BUY":
        return entry - distance

    return entry + distance