"""
Professional Trade Quality Engine
"""


class TradeQuality:

    def calculate(

        self,

        analysis,

        strategy,

        confidence,

        probability,

        risk_score,

        confluence,

    ):

        # -------------------------------------------------
        # Components
        # -------------------------------------------------

        confidence_score = max(
            0,
            min(
                float(confidence or 0),
                100,
            ),
        )

        confluence_score = max(
            0,
            min(
                float(
                    confluence.get(
                        "score",
                        0,
                    )
                    or 0
                ),
                100,
            ),
        )

        bull_probability = max(
            0,
            min(
                float(
                    probability.get(
                        "bull",
                        0,
                    )
                    or 0
                ),
                100,
            ),
        )

        bear_probability = max(
            0,
            min(
                float(
                    probability.get(
                        "bear",
                        0,
                    )
                    or 0
                ),
                100,
            ),
        )

        risk_score = max(
            0,
            min(
                float(risk_score or 0),
                100,
            ),
        )

        # -------------------------------------------------
        # Directional Probability
        #
        # Use the stronger directional probability.
        # This prevents BUY setups from being unfairly
        # penalized when the candidate is SELL.
        # -------------------------------------------------

        probability_score = max(
            bull_probability,
            bear_probability,
        )

        # -------------------------------------------------
        # Risk Component
        #
        # Lower risk = better quality.
        # -------------------------------------------------

        risk_quality = (
            100
            - risk_score
        )

        # -------------------------------------------------
        # Weighted Quality Score
        #
        # Confidence      30%
        # Confluence      25%
        # Probability     20%
        # Risk Quality    25%
        # -------------------------------------------------

        score = (

            confidence_score * 0.30

            + confluence_score * 0.25

            + probability_score * 0.20

            + risk_quality * 0.25

        )

        score = round(

            max(

                0,

                min(

                    score,

                    100,

                ),

            )

        )

        # -------------------------------------------------
        # Grade
        # -------------------------------------------------

        if score >= 90:

            grade = "A+"

        elif score >= 80:

            grade = "A"

        elif score >= 70:

            grade = "B"

        elif score >= 60:

            grade = "C"

        elif score >= 50:

            grade = "D"

        else:

            grade = "F"

        # -------------------------------------------------
        # Return
        # -------------------------------------------------

        return grade