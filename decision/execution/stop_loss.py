def stop_loss(price, atr, side):

    if atr is None:
        return None

    distance = atr * 1.5

    if side == "LONG":
        return price - distance

    return price + distance