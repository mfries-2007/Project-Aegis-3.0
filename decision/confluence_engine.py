"""
Professional Confluence Engine

Combines directional market structure, smart-money concepts,
volume, higher-timeframe alignment, and market location into
one normalized confluence score.
"""


class ConfluenceEngine:

    def calculate(
        self,
        structure,
        order_block,
        fvg,
        liquidity,
        premium_discount,
        supply_demand,
        volume,
        mtf,
    ):

        score = 0
        reasons = []

        max_score = 100

        # -------------------------------------------------
        # MARKET STRUCTURE
        # -------------------------------------------------

        if structure.get(
            "bos",
            False,
        ):

            score += 18

            reasons.append(
                "Break Of Structure"
            )

        if structure.get(
            "choch",
            False,
        ):

            score += 15

            reasons.append(
                "Change Of Character"
            )

        # -------------------------------------------------
        # ORDER BLOCK
        # -------------------------------------------------

        if order_block.get(
            "valid",
            False,
        ):

            score += order_block.get(
                "score",
                0,
            )

            reasons.append(
                f'Order Block '
                f'({order_block.get("quality", "UNKNOWN")})'
            )

            if order_block.get(
                "fresh",
                False,
            ):

                score += 5

                reasons.append(
                    "Fresh Order Block"
                )

            if order_block.get(
                "impulse",
                False,
            ):

                score += 5

                reasons.append(
                    "Strong Institutional Impulse"
                )

        # -------------------------------------------------
        # FAIR VALUE GAP
        # -------------------------------------------------

        if fvg.get(
            "valid",
            False,
        ):

            score += fvg.get(
                "score",
                0,
            )

            reasons.append(
                f'FVG '
                f'({fvg.get("quality", "UNKNOWN")})'
            )

            # Only award open-imbalance points when
            # an actual valid FVG exists.

            if not fvg.get(
                "filled",
                False,
            ):

                score += 5

                reasons.append(
                    "Open imbalance"
                )

            else:

                reasons.append(
                    "FVG already mitigated"
                )

        # -------------------------------------------------
        # LIQUIDITY SWEEP
        # -------------------------------------------------

        if liquidity.get(
            "valid",
            False,
        ):

            score += liquidity.get(
                "score",
                0,
            )

            reason = liquidity.get(
                "reason",
                "",
            )

            if reason:

                reasons.append(
                    reason
                )

            else:

                reasons.append(
                    "Liquidity Sweep"
                )

        # Equal highs / lows provide additional
        # liquidity evidence.

        if liquidity.get(
            "equal_highs",
            False,
        ):

            score += 3

            reasons.append(
                "Equal Highs"
            )

        if liquidity.get(
            "equal_lows",
            False,
        ):

            score += 3

            reasons.append(
                "Equal Lows"
            )

        # -------------------------------------------------
        # PREMIUM / DISCOUNT
        # -------------------------------------------------

        zone = premium_discount.get(
            "zone"
        )

        if zone == "DISCOUNT":

            score += 8

            reasons.append(
                "Discount Zone"
            )

        elif zone == "PREMIUM":

            score += 8

            reasons.append(
                "Premium Zone"
            )

        # -------------------------------------------------
        # VOLUME
        # -------------------------------------------------

        if volume.get(
            "confirmed",
            False,
        ):

            score += volume.get(
                "score",
                0,
            )

            reasons.append(
                "Volume Confirmed"
            )

        # -------------------------------------------------
        # HIGHER TIMEFRAME
        # -------------------------------------------------

        if mtf.get(
            "confirmed",
            False,
        ):

            score += mtf.get(
                "score",
                0,
            )

            reasons.append(
                "Higher TF Alignment"
            )

        # -------------------------------------------------
        # SUPPLY / DEMAND
        # -------------------------------------------------

        if supply_demand.get(
            "state"
        ) == "ACTIVE":

            score += supply_demand.get(
                "score",
                0,
            )

            reasons.append(
                "Supply/Demand zone active"
            )

        # -------------------------------------------------
        # FINAL SCORE CAP
        # -------------------------------------------------

        score = min(
            score,
            max_score,
        )

        # -------------------------------------------------
        # NORMALIZED STRENGTH
        # -------------------------------------------------

        strength = round(
            score / max_score,
            2,
        )

        # -------------------------------------------------
        # DEBUG
        # -------------------------------------------------

        print(
            "\n========== CONFLUENCE =========="
        )

        print(
            "Score    :",
            score,
        )

        print(
            "Strength :",
            strength,
        )

        print(
            "Reasons  :",
            reasons,
        )

        print(
            "================================\n"
        )

        # -------------------------------------------------
        # RESULT
        # -------------------------------------------------

        return {

            "score": score,

            "max_score": max_score,

            "strength": strength,

            "reasons": reasons,

        }