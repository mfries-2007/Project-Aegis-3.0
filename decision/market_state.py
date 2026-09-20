class MarketState:

    # Regime vocabulary fix (2026-09-20): MarketRegime/analysis emit
    # TRENDING_BULL / TRENDING_BEAR (never the bare "TRENDING" these
    # comparisons used to expect), so market_state collapsed to
    # TRANSITION for ~every candle and the decision-layer TRANSITION
    # ban blocked all trading (0 trades at every archive offset).
    # MODERATE directional trends are real trends, not transition
    # chop; only WEAK-direction fall-through stays TRANSITION.
    TRENDING_REGIMES = (
        "TRENDING",
        "TRENDING_BULL",
        "TRENDING_BEAR",
        "DEVELOPING",
        "DEVELOPING_BULL",
        "DEVELOPING_BEAR",
    )

    def calculate(self, analysis):

        regime = analysis["regime"]
        strength = analysis["strength"]
        volatility = analysis["volatility"]

        if (
            regime in self.TRENDING_REGIMES
            and strength in ("STRONG", "MODERATE")
        ):
            return "EXPANSION"

        if regime in ("RANGING", "RANGE"):
            return "CONSOLIDATION"

        if volatility == "HIGH":
            return "VOLATILE"

        return "TRANSITION"