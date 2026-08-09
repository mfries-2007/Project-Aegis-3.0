"""
Professional AI Score Engine
"""


class AIScore:

    def calculate(

        self,

        setup,

        structure,

        pullback,

        trigger,

        volume,

        mtf,

        rr,

    ):

        breakdown = {}

        total = 0

        # -----------------------
        # Structure
        # -----------------------

        structure_score = 0

        if structure["bos"]:

            structure_score += 12

        if structure["choch"]:

            structure_score += 8

        if structure["liquidity"]:

            structure_score += 5

        breakdown["Structure"] = structure_score

        total += structure_score

        # -----------------------
        # Setup
        # -----------------------

        setup_score = 10 if setup["valid"] else 0

        breakdown["Setup"] = setup_score

        total += setup_score

        # -----------------------
        # Pullback
        # -----------------------

        pullback_score = 10 if pullback["valid"] else 0

        breakdown["Pullback"] = pullback_score

        total += pullback_score

        # -----------------------
        # Trigger
        # -----------------------

        trigger_score = 10 if trigger["valid"] else 0

        breakdown["Trigger"] = trigger_score

        total += trigger_score

        # -----------------------
        # Volume
        # -----------------------

        volume_score = volume["score"]

        breakdown["Volume"] = volume_score

        total += volume_score

        # -----------------------
        # Multi Timeframe
        # -----------------------

        mtf_score = mtf["score"]

        breakdown["MTF"] = mtf_score

        total += mtf_score

        # -----------------------
        # Risk Reward
        # -----------------------

        if rr >= 3:

            rr_score = 20

        elif rr >= 2:

            rr_score = 15

        elif rr >= 1.5:

            rr_score = 10

        elif rr >= 1:

            rr_score = 5

        else:

            rr_score = 0

        breakdown["RiskReward"] = rr_score

        total += rr_score

        # -----------------------

        if total >= 90:

            grade = "A+"

        elif total >= 80:

            grade = "A"

        elif total >= 70:

            grade = "B"

        elif total >= 60:

            grade = "C"

        elif total >= 50:

            grade = "D"

        else:

            grade = "F"

        return {

            "score": total,

            "grade": grade,

            "breakdown": breakdown,

        }