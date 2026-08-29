"""
Execution Risk
"""


class ExecutionRisk:

    def calculate(
        self,
        rr,
        volume,
        mtf,
    ):
        score = 100

        reasons = []

        # -------------------------------------------------
        # RISK / REWARD
        #
        # RR is a genuine execution-risk factor.
        # -------------------------------------------------

        if rr < 2:
            score -= 25

            reasons.append(
                "Poor Risk Reward",
            )

        # -------------------------------------------------
        # VOLUME / MTF
        #
        # Volume and MTF are already incorporated into
        # AIScore. They remain independent execution
        # confirmations inside VerdictEngine.
        #
        # Do NOT penalize them again here.
        # This prevents double-counting execution weakness.
        # -------------------------------------------------

        if not volume["confirmed"]:
            reasons.append(
                "Weak Volume",
            )

        if not mtf["confirmed"]:
            reasons.append(
                "Higher TF not aligned",
            )

        return {
            "score": max(score, 0),
            "reasons": reasons,
        }