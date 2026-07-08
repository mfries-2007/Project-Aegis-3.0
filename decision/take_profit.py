def take_profit(price, atr, side):

    if atr is None:
        return None

    distance = atr * 3

    if side == "LONG":
        return price + distance

    return price - distance