def volatility_score(indicators):

    score = 0

    bb = indicators["bollinger"]

    if bb:

        if indicators["ema20"] < bb["lower"]:
            score += 10

        elif indicators["ema20"] > bb["upper"]:
            score -= 10

    return score