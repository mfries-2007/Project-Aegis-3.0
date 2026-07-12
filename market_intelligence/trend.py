def trend(ind):

    ema20 = ind["ema20"]
    ema50 = ind["ema50"]

    if ema20 is None or ema50 is None:
        return "SIDEWAYS"

    if ema20 > ema50:
        return "BULLISH"

    if ema20 < ema50:
        return "BEARISH"

    return "SIDEWAYS"