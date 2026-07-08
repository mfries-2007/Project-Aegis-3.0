def trend_score(indicators):

    score = 0

    if indicators["ema20"] > indicators["sma20"]:
        score += 20
    else:
        score -= 20

    if indicators["adx14"] is not None:

        if indicators["adx14"] > 25:
            score += 10

    return score