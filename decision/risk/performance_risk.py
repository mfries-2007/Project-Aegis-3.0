"""
Performance Risk
"""


class PerformanceRisk:

    def calculate(

        self,

        stats,

    ):

        score = 0

        reasons = []

        # NO-EVIDENCE IS NOT BAD EVIDENCE (2026-10-02).
        #
        # `stats.get("win_rate", 50)` looked safe but was not: the
        # default only applies when the key is ABSENT, and
        # TradeStatistics.summary() always RETURNS the key - setting it
        # to 0 when the store holds no closed trades yet. So a brand-new
        # or empty store reported a 0% win rate and took the full 30-point
        # penalty plus a "Poor win rate" reason on EVERY bar.
        #
        # Measured on 900 real BTCUSD SCALP bars: "Poor win rate" fired on
        # 900/900. With the store empty there is no performance evidence
        # to be poor about, so the gate is SKIPPED entirely until trades
        # actually exist - not merely softened, because substituting a
        # neutral-looking 50% would still land in the "middling" band
        # and charge 15 points for knowing nothing.
        settled = int(stats.get("wins", 0) or 0) + int(
            stats.get("losses", 0) or 0
        )

        if settled > 0:

            winrate = stats.get("win_rate", 50)

            if winrate < 40:

                score += 30

                reasons.append(

                    "Poor win rate",

                )

            elif winrate < 55:

                score += 15

        loss_streak = stats.get(

            "loss_streak",

            0,

        )

        score += loss_streak * 5

        if loss_streak:

            reasons.append(

                f"{loss_streak} consecutive losses",

            )

        return {

            "score": min(score, 100),

            "reasons": reasons,

        }