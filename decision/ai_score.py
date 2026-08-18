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

        # -------------------------------------------------
        # Structure
        #
        # Existing maximum:
        # BOS       = 12
        # CHOCH     = 8
        # Liquidity = 5
        # Total     = 25
        #
        # New maximum = 15
        # -------------------------------------------------

        structure_raw = 0

        if structure["bos"]:
            structure_raw += 12

        if structure["choch"]:
            structure_raw += 8

        if structure["liquidity"]:
            structure_raw += 5

        structure_score = round(
            (structure_raw / 25) * 15
        )

        breakdown["Structure"] = structure_score

        total += structure_score

        # -------------------------------------------------
        # Setup
        #
        # Maximum = 10
        # -------------------------------------------------

        setup_score = (
            10
            if setup["valid"]
            else 0
        )

        breakdown["Setup"] = setup_score

        total += setup_score

        # -------------------------------------------------
        # Pullback
        #
        # Maximum = 10
        # -------------------------------------------------

        pullback_score = (
            10
            if pullback["valid"]
            else 0
        )

        breakdown["Pullback"] = pullback_score

        total += pullback_score

        # -------------------------------------------------
        # Trigger
        #
        # Maximum = 10
        # -------------------------------------------------

        trigger_score = (
            10
            if trigger["valid"]
            else 0
        )

        breakdown["Trigger"] = trigger_score

        total += trigger_score

        # -------------------------------------------------
        # Volume
        #
        # Existing maximum = 20
        # New maximum = 15
        # -------------------------------------------------

        volume_raw = max(
            0,
            min(
                volume.get("score", 0),
                20,
            ),
        )

        volume_score = round(
            (volume_raw / 20) * 15
        )

        breakdown["Volume"] = volume_score

        total += volume_score

        # -------------------------------------------------
        # Multi Timeframe
        #
        # Existing maximum = 85
        # New maximum = 20
        # -------------------------------------------------

        mtf_raw = max(
            0,
            min(
                mtf.get("score", 0),
                85,
            ),
        )

        mtf_score = round(
            (mtf_raw / 85) * 20
        )

        breakdown["MTF"] = mtf_score

        total += mtf_score

        # -------------------------------------------------
        # Risk Reward
        #
        # Maximum = 20
        # -------------------------------------------------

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

        # -------------------------------------------------
        # Safety Clamp
        # -------------------------------------------------

        total = max(
            0,
            min(
                total,
                100,
            ),
        )

        # -------------------------------------------------
        # Grade
        # -------------------------------------------------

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