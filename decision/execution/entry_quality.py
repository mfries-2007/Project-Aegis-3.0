class EntryQuality:

    def calculate(
        self,
        confidence,
        probability,
        risk_score,
    ):

        score = (
            confidence * 0.45 +
            max(
                probability["bull"],
                probability["bear"],
            ) * 0.35 +
            (100 - risk_score) * 0.20
        )

        score = round(score)

        if score >= 90:
            return "PERFECT"

        if score >= 80:
            return "EXCELLENT"

        if score >= 70:
            return "GOOD"

        if score >= 55:
            return "AVERAGE"

        return "POOR"