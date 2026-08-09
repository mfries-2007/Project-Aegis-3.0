class ExitEngine:

    def calculate(

        self,

        position,

        confidence,

        probability,

    ):

        if not position:

            return "NO_POSITION"

        side = position.get("side", "").upper()

        if side == "BUY":

            if probability["bear"] >= 70:
                return "EXIT"

            if confidence < 40:
                return "REDUCE"

            return "HOLD"

        if side == "SELL":

            if probability["bull"] >= 70:
                return "EXIT"

            if confidence < 40:
                return "REDUCE"

            return "HOLD"

        return "NO_POSITION"