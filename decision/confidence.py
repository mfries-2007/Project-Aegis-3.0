def confidence(score):

    score = abs(score)

    if score >= 90:
        return "VERY HIGH"

    if score >= 70:
        return "HIGH"

    if score >= 50:
        return "MEDIUM"

    if score >= 30:
        return "LOW"

    return "VERY LOW"