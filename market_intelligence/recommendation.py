def recommendation(score):

    if score >= 70:
        return "STRONG BUY"

    if score >= 40:
        return "BUY"

    if score <= -70:
        return "STRONG SELL"

    if score <= -40:
        return "SELL"

    return "HOLD"