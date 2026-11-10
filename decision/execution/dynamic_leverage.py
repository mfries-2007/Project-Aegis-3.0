"""
Professional Dynamic Leverage Engine

Leverage is determined ONLY from available account balance.

Confidence, market state, risk score, stop-loss distance,
and trade quality do NOT determine leverage.

EXCEPTION, operator order 2026-10-27 (funding phase): with
AEGIS_LEVERAGE_AT_MAX=1 the balance ladder below is skipped and the
per-symbol VENUE cap (config.instruments.max_leverage -- ETH 200x,
DOGE 100x, XRP 100x; official guides + live products endpoint,
verified 2026-10-27) is taken directly. The liquidation ceiling
clamp in decision_engine.decide() still lowers the result to whatever
THIS stop can survive, so "max leverage" can never put liquidation
ahead of the stop -- the env only removes the ladder as an ADDITIONAL,
lower ceiling while the account is being farmed. Any value other than
1/true/yes/on leaves the ladder in force (a typo must never yield
MORE leverage).
"""

import os


class DynamicLeverage:

    # Delta's documented ceiling. Was 150.0, which no Delta contract
    # offers -- XRPUSD's official spec is 100x. A solver may still be
    # handed a per-symbol cap (see config.instruments.max_leverage);
    # this default is the fallback and must never exceed what the
    # exchange lists.
    MAX_LEVERAGE = 100.0

    def calculate(
        self,
        balance,
        entry=None,
        stop_loss=None,
        risk_percent=None,
        maximum_leverage=None,
    ):

        # -------------------------------------------------
        # Validation
        # -------------------------------------------------

        if balance is None:
            return 1.0

        try:
            balance = float(balance)
        except (TypeError, ValueError):
            return 1.0

        if balance <= 0:
            return 1.0

        # -------------------------------------------------
        # Maximum Exchange Leverage
        # -------------------------------------------------

        if maximum_leverage is None:
            maximum_leverage = self.MAX_LEVERAGE

        try:
            maximum_leverage = float(
                maximum_leverage
            )
        except (TypeError, ValueError):
            maximum_leverage = self.MAX_LEVERAGE

        if maximum_leverage <= 0:
            maximum_leverage = self.MAX_LEVERAGE

        # -------------------------------------------------
        # -------------------------------------------------
        # OPERATOR MAX-LEVERAGE MODE (2026-10-27, funding phase)
        # "trade always on max leverage for each symbol" until the
        # funding goal is reached. See the module docstring: the
        # per-symbol venue cap directly, stop-geometry clamp intact.
        # -------------------------------------------------
        if os.environ.get(
            "AEGIS_LEVERAGE_AT_MAX", ""
        ).strip().lower() in ("1", "true", "yes", "on"):
            return round(float(maximum_leverage), 2)

        # BALANCE BASED LEVERAGE
        #
        # Smaller account:
        # Higher leverage is required to make practical
        # use of the available margin.
        #
        # Larger account:
        # Lower leverage is sufficient.
        # -------------------------------------------------

        if balance < 5:

            leverage = 100.0

        elif balance < 10:

            leverage = 100.0

        elif balance < 25:

            leverage = 100.0

        elif balance < 50:

            leverage = 75.0

        elif balance < 100:

            leverage = 50.0

        elif balance < 250:

            leverage = 40.0

        elif balance < 500:

            leverage = 30.0

        elif balance < 1000:

            leverage = 25.0

        elif balance < 2500:

            leverage = 20.0

        else:

            leverage = 15.0

        # -------------------------------------------------
        # Exchange / Account Cap
        # -------------------------------------------------

        leverage = min(
            leverage,
            maximum_leverage,
        )

        # -------------------------------------------------
        # Final
        # -------------------------------------------------

        return round(
            leverage,
            2,
        )