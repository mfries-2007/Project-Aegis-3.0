class BaseStrategy:

    name = "Base Strategy"

    def evaluate(self, analysis):

        return {
            "valid": False,
            "strategy": self.name,
            "side": None,
            "confidence": 0,
            "reason": "Not implemented",
        }