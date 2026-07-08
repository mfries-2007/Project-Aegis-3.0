def momentum_score(indicators):

    score = 0

    rsi = indicators["rsi14"]

    if rsi is not None:

        if rsi < 30:
            score += 10

        elif rsi > 70:
            score -= 10

    macd = indicators["macd"]

    if macd:

        if macd["histogram"] > 0:
            score += 15

        else:
            score -= 15

    if indicators["momentum"] > 0:
        score += 10

    else:
        score -= 10

    return score