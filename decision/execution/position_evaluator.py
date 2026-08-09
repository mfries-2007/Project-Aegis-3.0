class PositionEvaluator:

    def evaluate(self, position, decision):

        if not position:
            return {
                "status": "NO_POSITION",
                "message": "No open position."
            }

        side = str(position.get("side", "")).upper()
        ai_side = decision["side"]

        if ai_side == "WAIT":
            return {
                "status": "HOLD",
                "message": "Market is uncertain."
            }

        if side == ai_side:
            return {
                "status": "HOLD",
                "message": "Current position agrees with AI."
            }

        return {
            "status": "EXIT",
            "message": "AI disagrees with current position."
        }