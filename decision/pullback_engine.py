"""
Professional Pullback Engine
"""


class PullbackEngine:

    def build(

        self,

        analysis,

        setup,

        price,

    ):

        result = {

            "valid": False,

            "location": "NONE",

            "quality": 0,

            "reason": "",

        }

        if not setup["valid"]:

            result["reason"] = "No setup"

            return result

        ob = analysis["order_block"]

        fvg = analysis["fvg"]

        pd = analysis["premium_discount"]

        direction = setup["direction"]

        score = 0

        location = []

        # -----------------------
        # BUY
        # -----------------------

        if direction == "BUY":

            if pd["zone"] == "DISCOUNT":

                score += 4

                location.append("Discount")

            if (

                ob["valid"]

                and ob["direction"] == "BUY"

                and ob["lower"] <= price <= ob["upper"]

            ):

                score += 3

                location.append("Order Block")

            if (

                fvg["valid"]

                and fvg["lower"] <= price <= fvg["upper"]

            ):

                score += 3

                location.append("FVG")

        # -----------------------
        # SELL
        # -----------------------

        if direction == "SELL":

            if pd["zone"] == "PREMIUM":

                score += 4

                location.append("Premium")

            if (

                ob["valid"]

                and ob["direction"] == "SELL"

                and ob["lower"] <= price <= ob["upper"]

            ):

                score += 3

                location.append("Order Block")

            if (

                fvg["valid"]

                and fvg["lower"] <= price <= fvg["upper"]

            ):

                score += 3

                location.append("FVG")

        if score >= 5:

            result["valid"] = True

        result["quality"] = score

        result["location"] = ", ".join(location)

        result["reason"] = result["location"]

        return result