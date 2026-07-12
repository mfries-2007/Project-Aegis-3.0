def strength(ind):

    adx = ind["adx14"]

    if adx is None:
        return "WEAK"

    if adx >= 35:
        return "STRONG"

    if adx >= 20:
        return "MODERATE"

    return "WEAK"