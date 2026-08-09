"""
Professional AI Narrative Engine
"""


class NarrativeEngine:

    def build(

        self,

        analysis,

        structure,

        order_block,

        fvg,

        liquidity,

        premium_discount,

        volume,

        mtf,

        strategy,

        rr,

        confidence,

    ):

        story = []

        # -------------------------
        # Trend
        # -------------------------

        story.append(

            f"Trend : {analysis['trend']}"

        )

        # -------------------------
        # Structure
        # -------------------------

        if structure["bos"]:

            story.append(

                "Market Structure : BOS"

            )

        if structure["choch"]:

            story.append(

                "Market Structure : CHoCH"

            )

        # -------------------------
        # Order Block
        # -------------------------

        if order_block["valid"]:

            story.append(

                f"Order Block : {order_block['quality']}"

            )

        # -------------------------
        # Fair Value Gap
        # -------------------------

        if fvg["valid"]:

            if fvg["filled"]:

                story.append(

                    "FVG : Filled"

                )

            else:

                story.append(

                    "FVG : Open"

                )

        # -------------------------
        # Liquidity
        # -------------------------

        if liquidity["buy_side"]:

            story.append(

                "Liquidity : Buy-side Sweep"

            )

        if liquidity["sell_side"]:

            story.append(

                "Liquidity : Sell-side Sweep"

            )

        # -------------------------
        # Premium Discount
        # -------------------------

        story.append(

            f"Location : {premium_discount['zone']}"

        )

        # -------------------------
        # Volume
        # -------------------------

        if volume["confirmed"]:

            story.append(

                "Volume : Confirmed"

            )

        else:

            story.append(

                "Volume : Weak"

            )

        # -------------------------
        # MTF
        # -------------------------

        if mtf["confirmed"]:

            story.append(

                "Higher TF : Confirmed"

            )

        else:

            story.append(

                "Higher TF : Not Confirmed"

            )

        # -------------------------
        # Strategy
        # -------------------------

        story.append(

            f"Strategy : {strategy['strategy']}"

        )

        # -------------------------
        # Risk Reward
        # -------------------------

        story.append(

            f"Risk Reward : {rr:.2f}"

        )

        # -------------------------
        # Confidence
        # -------------------------

        story.append(

            f"Confidence : {confidence}%"

        )

        return story