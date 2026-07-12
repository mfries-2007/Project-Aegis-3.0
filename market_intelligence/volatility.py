def volatility(ind):

    atr = ind["atr14"]

    if atr is None:
        return "UNKNOWN"

    if atr > 500:
        return "HIGH"

    if atr > 200:
        return "MEDIUM"

    return "LOW"