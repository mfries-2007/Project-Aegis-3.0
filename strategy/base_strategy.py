from strategy.helpers import make_result


class BaseStrategy:

    name = "Base Strategy"

    # Strategies only emit a candidate once confidence clears this bar.
    MIN_CONFIDENCE = 70

    def evaluate(self, analysis):

        return make_result(
            self.name,
            reason="Not implemented",
        )

    # ------------------------------------------------------------------
    # RESULT BUILDERS
    # ------------------------------------------------------------------

    def _valid(self, side, confidence, reason, **extra):

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=confidence,
            reason=reason,
            **extra,
        )

    def _invalid(self, side, confidence, reason, **extra):

        return make_result(
            self.name,
            valid=False,
            side=side,
            confidence=confidence,
            reason=reason,
            **extra,
        )