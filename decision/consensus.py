"""
Consensus Engine
"""


class ConsensusEngine:

    def calculate(self, votes):

        bull = votes["bull"]
        bear = votes["bear"]
        neutral = votes["neutral"]

        total = bull + bear + neutral

        if total == 0:

            return {

                "agreement": 0.0,

                "conflict": 100.0,

                "dominant": "NONE",

            }

        dominant = max(bull, bear)

        agreement = dominant / total * 100

        conflict = 100 - agreement

        if bull > bear:

            side = "BULL"

        elif bear > bull:

            side = "BEAR"

        else:

            side = "NEUTRAL"

        return {

            "agreement": round(agreement, 1),

            "conflict": round(conflict, 1),

            "dominant": side,

        }