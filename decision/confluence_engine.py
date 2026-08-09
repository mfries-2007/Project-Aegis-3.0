"""
Professional Confluence Engine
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

        # ----------------------------
        # Market Structure
        # ----------------------------

        if structure["bos"]:

            score += 18
            reasons.append("Break Of Structure")

        if structure["choch"]:

            score += 15
            reasons.append("Change Of Character")

        # ----------------------------
        # Order Block
        # ----------------------------

        if order_block["valid"]:

            score += order_block["score"]

            reasons.append(

                f'Order Block ({order_block["quality"]})'

            )

            if order_block["fresh"]:

                score += 5

                reasons.append(

                    "Fresh Order Block"

                )

            if order_block["impulse"]:

                score += 5

                reasons.append(

                    "Strong Institutional Impulse"

                )

        # ----------------------------
        # Fair Value Gap
        # ----------------------------

        if fvg["valid"]:

            score += fvg["score"]

            reasons.append(

                f'FVG ({fvg["quality"]})'

            )

        if not fvg.get("filled", False):

            score += 5

            reasons.append(

                "Open imbalance"

            )   
        # ----------------------------
        # Liquidity Sweep
        # ----------------------------

        if liquidity["valid"]:

            score += liquidity["score"]

            reasons.append(

                liquidity["reason"]

            )

        if liquidity["equal_highs"]:

            score += 3

            reasons.append(

                "Equal Highs"

            )

        if liquidity["equal_lows"]:

            score += 3

            reasons.append(

                "Equal Lows"

            )

        # ----------------------------
        # Premium Discount
        # ----------------------------

        if premium_discount["zone"] == "DISCOUNT":

            score += 8

            reasons.append(

                "Discount Zone"

            )

        elif premium_discount["zone"] == "PREMIUM":

            score += 8

            reasons.append(

                "Premium Zone"

            )

        # ----------------------------
        # Volume
        # ----------------------------

        if volume["confirmed"]:

            score += volume["score"]

            reasons.append(

                "Volume Confirmed"

            )

        # ----------------------------
        # Higher Timeframe
        # ----------------------------

        if mtf["confirmed"]:

            score += mtf["score"]

            reasons.append(

                "Higher TF Alignment"

            )

        score = min(score, max_score)

        if supply_demand["state"] == "ACTIVE":

            score += supply_demand["score"]

            reasons.append(

                "Supply/Demand zone active"

            )

        return {

            "score": score,

            "max_score": max_score,

            "strength": round(

                score / max_score,

                2,

            ),

            "reasons": reasons,

        }