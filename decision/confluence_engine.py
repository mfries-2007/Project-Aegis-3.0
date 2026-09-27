"""
Professional Directional Confluence Engine 2.0

Calculates bullish and bearish confluence independently.

The engine does NOT treat every market feature as generic
"trade quality".

Each feature contributes according to its direction:

    BUY  -> bullish confluence
    SELL -> bearish confluence

Neutral information does not artificially inflate the score.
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
        debug=False,
    ):

        from decision.debug_gate import maybe_print

        p = maybe_print(debug)

        bull_score = 0
        bear_score = 0

        bull_reasons = []
        bear_reasons = []

        # -------------------------------------------------
        # MARKET STRUCTURE
        # -------------------------------------------------

        bos = structure.get(
            "bos",
            {},
        )

        if isinstance(bos, dict):

            if bos.get(
                "confirmed",
                False,
            ):

                direction = bos.get(
                    "direction",
                    "NONE",
                )

                score = bos.get(
                    "score",
                    0,
                )

                if direction == "BULLISH":

                    bull_score += score

                    bull_reasons.append(
                        "Bullish Break Of Structure"
                    )

                elif direction == "BEARISH":

                    bear_score += score

                    bear_reasons.append(
                        "Bearish Break Of Structure"
                    )

        # -------------------------------------------------
        # CHANGE OF CHARACTER
        # -------------------------------------------------

        choch = structure.get(
            "choch",
            {},
        )

        if isinstance(choch, dict):

            if choch.get(
                "confirmed",
                False,
            ):

                direction = choch.get(
                    "direction",
                    "NONE",
                )

                score = choch.get(
                    "score",
                    0,
                )

                if direction == "BULLISH":

                    bull_score += score

                    bull_reasons.append(
                        "Bullish Change Of Character"
                    )

                elif direction == "BEARISH":

                    bear_score += score

                    bear_reasons.append(
                        "Bearish Change Of Character"
                    )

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

                score = order_block.get(
                    "score",
                    0,
                )

                if order_block.get(
                    "fresh",
                    False,
                ):

                    score += 5

                if order_block.get(
                    "impulse",
                    False,
                ):

                    score += 5

                score = min(
                    score,
                    30,
                )

                quality = order_block.get(
                    "quality",
                    "UNKNOWN",
                )

                if direction == "BUY":

                    bull_score += score

                    bull_reasons.append(
                        f"BUY Order Block ({quality})"
                    )

                    if order_block.get(
                        "fresh",
                        False,
                    ):

                        bull_reasons.append(
                            "Fresh BUY Order Block"
                        )

                    if order_block.get(
                        "impulse",
                        False,
                    ):

                        bull_reasons.append(
                            "BUY Institutional Impulse"
                        )

                elif direction == "SELL":

                    bear_score += score

                    bear_reasons.append(
                        f"SELL Order Block ({quality})"
                    )

                    if order_block.get(
                        "fresh",
                        False,
                    ):

                        bear_reasons.append(
                            "Fresh SELL Order Block"
                        )

                    if order_block.get(
                        "impulse",
                        False,
                    ):

                        bear_reasons.append(
                            "SELL Institutional Impulse"
                        )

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
                    "LOW",
                )

                score = fvg.get(
                    "score",
                    0,
                )

                # Mitigated FVGs should not receive the
                # open-imbalance bonus.

                if not fvg.get(
                    "filled",
                    False,
                ):

                    score += 5

                # Quality limits.

                score = min(
                    score,
                    15,
                )

                if direction == "BUY":

                    bull_score += score

                    bull_reasons.append(
                        f"BUY FVG ({quality})"
                    )

                    if not fvg.get(
                        "filled",
                        False,
                    ):

                        bull_reasons.append(
                            "Open BUY imbalance"
                        )

                elif direction == "SELL":

                    bear_score += score

                    bear_reasons.append(
                        f"SELL FVG ({quality})"
                    )

                    if not fvg.get(
                        "filled",
                        False,
                    ):

                        bear_reasons.append(
                            "Open SELL imbalance"
                        )

        # -------------------------------------------------
        # LIQUIDITY SWEEP
        # -------------------------------------------------

        if isinstance(
            liquidity,
            dict,
        ):

            if liquidity.get(
                "valid",
                False,
            ):

                direction = liquidity.get(
                    "direction",
                    "NONE",
                )

                score = liquidity.get(
                    "score",
                    0,
                )

                quality = liquidity.get(
                    "quality",
                    "UNKNOWN",
                )

                if direction == "BUY":

                    bull_score += score

                    bull_reasons.append(
                        f"Sell-side Liquidity Sweep ({quality})"
                    )

                elif direction == "SELL":

                    bear_score += score

                    bear_reasons.append(
                        f"Buy-side Liquidity Sweep ({quality})"
                    )

        # -------------------------------------------------
        # PREMIUM / DISCOUNT
        # -------------------------------------------------

        zone = premium_discount.get(
            "zone",
            "NONE",
        )

        if zone == "DISCOUNT":

            bull_score += 8

            bull_reasons.append(
                "Discount Zone"
            )

        elif zone == "PREMIUM":

            bear_score += 8

            bear_reasons.append(
                "Premium Zone"
            )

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

                score = volume.get(
                    "score",
                    0,
                )

                trend = (
                    volume.get(
                        "direction"
                    )
                    or
                    volume.get(
                        "trend"
                    )
                )

                if trend == "BULLISH":

                    bull_score += score

                    bull_reasons.append(
                        "Bullish Volume Confirmation"
                    )

                elif trend == "BEARISH":

                    bear_score += score

                    bear_reasons.append(
                        "Bearish Volume Confirmation"
                    )

                else:

                    # Existing volume engine may not expose
                    # direction. In that case use no
                    # directional score rather than
                    # falsely rewarding one side.

                    pass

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

                direction = mtf.get(
                    "trend",
                    "NONE",
                )

                score = mtf.get(
                    "score",
                    0,
                )

                if direction == "BULLISH":

                    bull_score += score

                    bull_reasons.append(
                        "Bullish Higher TF Alignment"
                    )

                elif direction == "BEARISH":

                    bear_score += score

                    bear_reasons.append(
                        "Bearish Higher TF Alignment"
                    )

        # -------------------------------------------------
        # SUPPLY / DEMAND
        # -------------------------------------------------
        #
        # IMPORTANT:
        #
        # Current SupplyDemand engine reports:
        #
        #     state = ACTIVE
        #     score = 50
        #
        # but does NOT report direction.
        #
        # Therefore we deliberately DO NOT award the
        # existing 50 points here.
        #
        # Otherwise an undirected zone can manufacture
        # enormous confluence scores.
        # -------------------------------------------------

        if isinstance(
            supply_demand,
            dict,
        ):

            direction = supply_demand.get(
                "direction",
                "NONE",
            )

            if (
                supply_demand.get(
                    "state"
                ) == "ACTIVE"
                and direction in (
                    "BUY",
                    "BULLISH",
                )
            ):

                score = min(
                    supply_demand.get(
                        "score",
                        0,
                    ),
                    10,
                )

                bull_score += score

                bull_reasons.append(
                    "Active Demand Zone"
                )

            elif (
                supply_demand.get(
                    "state"
                ) == "ACTIVE"
                and direction in (
                    "SELL",
                    "BEARISH",
                )
            ):

                score = min(
                    supply_demand.get(
                        "score",
                        0,
                    ),
                    10,
                )

                bear_score += score

                bear_reasons.append(
                    "Active Supply Zone"
                )

        # -------------------------------------------------
        # SCORE CAPS
        # -------------------------------------------------

        bull_score = min(
            bull_score,
            100,
        )

        bear_score = min(
            bear_score,
            100,
        )

        # -------------------------------------------------
        # OVERALL CONFLUENCE
        # -------------------------------------------------

        score = max(
            bull_score,
            bear_score,
        )

        if bull_score > bear_score:

            bias = "BUY"

            reasons = bull_reasons

        elif bear_score > bull_score:

            bias = "SELL"

            reasons = bear_reasons

        else:

            bias = "NEUTRAL"

            reasons = (
                bull_reasons
                + bear_reasons
            )

        strength = round(
            score / 100,
            2,
        )

        # -------------------------------------------------
        # DEBUG
        # -------------------------------------------------

        p(
            "\n========== DIRECTIONAL CONFLUENCE =========="
        )

        p(
            "Bull Score :",
            bull_score,
        )

        p(
            "Bear Score :",
            bear_score,
        )

        p(
            "Bias       :",
            bias,
        )

        p(
            "Score      :",
            score,
        )

        p(
            "Strength   :",
            strength,
        )

        p(
            "Bull Reasons:",
            bull_reasons,
        )

        p(
            "Bear Reasons:",
            bear_reasons,
        )

        p(
            "============================================\n"
        )

        # -------------------------------------------------
        # RESULT
        # -------------------------------------------------

        return {

            "score": score,

            "max_score": 100,

            "strength": strength,

            "bias": bias,

            "bull_score": bull_score,

            "bear_score": bear_score,

            "bull_reasons": bull_reasons,

            "bear_reasons": bear_reasons,

            "reasons": reasons,

        }