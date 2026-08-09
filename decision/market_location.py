class MarketLocation:

    def calculate(
        self,
        analysis,
        current_price,
    ):

        support = analysis["support"]
        resistance = analysis["resistance"]

        if support is None or resistance is None:

            return {

                "location": "UNKNOWN",

                "support_distance": None,

                "resistance_distance": None,

            }

        support_distance = current_price - support

        resistance_distance = resistance - current_price

        total = resistance - support

        if total <= 0:

            return {

                "location": "UNKNOWN",

                "support_distance": support_distance,

                "resistance_distance": resistance_distance,

            }

        position = support_distance / total

        if position <= 0.20:

            zone = "AT_SUPPORT"

        elif position <= 0.40:

            zone = "LOW"

        elif position <= 0.60:

            zone = "MIDDLE"

        elif position <= 0.80:

            zone = "HIGH"

        else:

            zone = "AT_RESISTANCE"

        return {

            "location": zone,

            "support_distance": support_distance,

            "resistance_distance": resistance_distance,

        }