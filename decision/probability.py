"""
Professional Probability Engine 2.0
Directional market probability engine.

Purpose:
- Calculate bullish and bearish probability independently.
- Respect directional market structure.
- Respect directional Order Blocks.
- Respect directional FVGs.
- Respect liquidity sweeps.
- Respect volume and higher-timeframe confirmation.
- Avoid assuming BOS is always bullish or CHoCH is always bearish.
"""


class ProbabilityEngine:

    def calculate(
        self,
        analysis,
        structure,
        order_block,
        fvg,
        liquidity,
        volume,
        mtf,
        debug=False,
    ):

        from decision.debug_gate import maybe_print

        p = maybe_print(debug)

        bull_score = 50
        bear_score = 50

        # -------------------------------------------------
        # TREND
        # -------------------------------------------------

        trend = analysis.get(
            "trend",
            "NEUTRAL",
        )

        if trend == "BULLISH":

            bull_score += 12
            bear_score -= 12

        elif trend == "BEARISH":

            bear_score += 12
            bull_score -= 12

        # -------------------------------------------------
        # MOMENTUM
        # -------------------------------------------------

        momentum = analysis.get(
            "momentum",
            "NEUTRAL",
        )

        if momentum in (
            "BULLISH",
            "STRONG_BULLISH",
        ):

            bull_score += 8

        elif momentum in (
            "BEARISH",
            "STRONG_BEARISH",
        ):

            bear_score += 8

        # -------------------------------------------------
        # MARKET STRUCTURE
        # -------------------------------------------------

        bos = structure.get(
            "bos",
            False,
        )

        choch = structure.get(
            "choch",
            False,
        )

        structure_direction = structure.get(
            "direction",
            structure.get(
                "trend",
                None,
            ),
        )

        if isinstance(
            structure_direction,
            str,
        ):

            structure_direction = (
                structure_direction.upper()
            )

        # Directional BOS

        if bos:

            if structure_direction in (
                "BULLISH",
                "BULL",
                "BUY",
            ):

                bull_score += 10

            elif structure_direction in (
                "BEARISH",
                "BEAR",
                "SELL",
            ):

                bear_score += 10

            else:

                # Unknown BOS direction.
                # Use current market trend as fallback.

                if trend == "BULLISH":

                    bull_score += 6

                elif trend == "BEARISH":

                    bear_score += 6

        # Directional CHoCH

        if choch:

            if structure_direction in (
                "BULLISH",
                "BULL",
                "BUY",
            ):

                bull_score += 8

            elif structure_direction in (
                "BEARISH",
                "BEAR",
                "SELL",
            ):

                bear_score += 8

            else:

                if trend == "BULLISH":

                    bull_score += 5

                elif trend == "BEARISH":

                    bear_score += 5

        # -------------------------------------------------
        # ORDER BLOCK
        # -------------------------------------------------

        if isinstance(
            order_block,
            dict,
        ):

            if order_block.get(
                "valid",
                False,
            ):

                direction = order_block.get(
                    "direction",
                    "NONE",
                )

                if direction == "BUY":

                    bull_score += 10

                elif direction == "SELL":

                    bear_score += 10

        # -------------------------------------------------
        # FAIR VALUE GAP
        # -------------------------------------------------

        if isinstance(
            fvg,
            dict,
        ):

            if fvg.get(
                "valid",
                False,
            ):

                direction = fvg.get(
                    "direction",
                    "NONE",
                )

                quality = fvg.get(
                    "quality",
                    "NONE",
                )

                if direction == "BUY":

                    bull_score += 6

                elif direction == "SELL":

                    bear_score += 6

                # Quality bonus

                if quality in (
                    "HIGH",
                    "VERY_HIGH",
                ):

                    if direction == "BUY":

                        bull_score += 3

                    elif direction == "SELL":

                        bear_score += 3

        # -------------------------------------------------
        # LIQUIDITY SWEEP
        # -------------------------------------------------

        if isinstance(
            liquidity,
            dict,
        ):

            # Buy-side liquidity sweep:
            # Stops above highs are taken.
            # This can support bearish reversal.

            if liquidity.get(
                "buy_side",
                False,
            ):

                bear_score += 8

            # Sell-side liquidity sweep:
            # Stops below lows are taken.
            # This can support bullish reversal.

            if liquidity.get(
                "sell_side",
                False,
            ):

                bull_score += 8

        # -------------------------------------------------
        # VOLUME
        # -------------------------------------------------

        if isinstance(
            volume,
            dict,
        ):

            if volume.get(
                "confirmed",
                False,
            ):

                if trend == "BULLISH":

                    bull_score += 5

                elif trend == "BEARISH":

                    bear_score += 5

        # -------------------------------------------------
        # HIGHER TIMEFRAME
        # -------------------------------------------------

        if isinstance(
            mtf,
            dict,
        ):

            if mtf.get(
                "confirmed",
                False,
            ):

                mtf_trend = mtf.get(
                    "trend",
                    "NEUTRAL",
                )

                if mtf_trend == "BULLISH":

                    bull_score += 8

                elif mtf_trend == "BEARISH":

                    bear_score += 8

        # -------------------------------------------------
        # CLAMP RAW SCORES
        # -------------------------------------------------

        bull_score = max(
            0,
            min(
                100,
                bull_score,
            ),
        )

        bear_score = max(
            0,
            min(
                100,
                bear_score,
            ),
        )

        # -------------------------------------------------
        # NORMALIZE
        # -------------------------------------------------

        total = (
            bull_score
            + bear_score
        )

        if total <= 0:

            bull = 50
            bear = 50

        else:

            bull = round(
                (
                    bull_score
                    / total
                ) * 100
            )

            bear = (
                100
                - bull
            )

        # -------------------------------------------------
        # DEBUG
        # -------------------------------------------------

        p(
            "\n========== PROBABILITY =========="
        )

        p(
            "Trend          :",
            trend,
        )

        p(
            "Momentum       :",
            momentum,
        )

        p(
            "Bull Score     :",
            bull_score,
        )

        p(
            "Bear Score     :",
            bear_score,
        )

        p(
            "Bull Probability:",
            bull,
        )

        p(
            "Bear Probability:",
            bear,
        )

        p(
            "================================\n"
        )

        return {

            "bull": bull,

            "bear": bear,

        }