"""
AEGIS Account Projection

Converts a proposed trade into account-level
risk and reward estimates.

This module does NOT execute trades.
"""


import os


def _max_notional_cap(balance=None):
    """Per-position notional ceiling.

    Default is 1x account balance: a single position is never larger than
    the account that funds it. This is a self-scaling pathology guard, not
    a target — risk-percent sizing already keeps normal positions well
    under it. It exists to stop the risk-parity blowup (quantity =
    risk_amount / stop_distance) from opening five-figure notionals on a
    micro-live account, which is exactly what poisoned the paper evidence
    store with 169k-unit / $55k positions.

    Override with AEGIS_MAX_NOTIONAL (absolute dollars) when a stricter
    micro-live ceiling is wanted. Never negative.
    """
    raw = os.environ.get("AEGIS_MAX_NOTIONAL")
    if raw:
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = 0.0
        if value > 0:
            return value
    if balance is not None:
        try:
            balance = float(balance)
        except (TypeError, ValueError):
            balance = 0.0
        if balance > 0:
            return balance
    return 0.0


class AccountProjection:

    def calculate(
        self,
        balance,
        entry,
        stop_loss,
        take_profit,
        leverage=1,
        risk_percent=0.01,
        maximum_leverage=100.0,
        max_notional=None,
    ):

        # -------------------------------------------------
        # Validation
        # -------------------------------------------------

        if balance is None or balance <= 0:
            return self._empty()

        if entry is None or entry <= 0:
            return self._empty()

        if stop_loss is None:
            return self._empty()

        if take_profit is None:
            return self._empty()

        if leverage is None or leverage <= 0:
            leverage = 1.0

        if risk_percent is None or risk_percent <= 0:
            risk_percent = 0.01

        balance = float(balance)
        entry = float(entry)
        stop_loss = float(stop_loss)
        take_profit = float(take_profit)
        leverage = float(leverage)
        risk_percent = float(risk_percent)

        # -------------------------------------------------
        # Account Risk
        # -------------------------------------------------

        risk_amount = (
            balance
            * risk_percent
        )

        # -------------------------------------------------
        # Price Risk
        # -------------------------------------------------

        stop_distance = abs(
            entry - stop_loss
        )

        target_distance = abs(
            take_profit - entry
        )

        if stop_distance <= 0:
            return self._empty()

        # -------------------------------------------------
        # Risk-Based Position Size
        # -------------------------------------------------

        quantity = (
            risk_amount
            / stop_distance
        )

        # -------------------------------------------------
        # Position Notional
        # -------------------------------------------------

        notional = (
            quantity
            * entry
        )

        if notional <= 0:
            return self._empty()

        # -------------------------------------------------
        # Notional Ceiling (risk-parity guard)
        #
        # quantity = risk_amount / stop_distance explodes when
        # stop_distance is tiny relative to entry (tight stop on a
        # low-priced coin), producing a five-figure notional on a
        # micro-live account. This is the sizing blowup that poisoned
        # the paper evidence store with 169k-unit / $55k positions.
        # Cap notional at the sanctioned per-position ceiling and scale
        # quantity down to match, so potential loss/profit and margin
        # all shrink together and the projection stays self-consistent.
        # A cap can only ever reduce size — never enlarge it.
        # -------------------------------------------------
        cap = (
            _max_notional_cap(balance)
            if max_notional is None
            else float(max_notional)
        )
        if cap > 0 and notional > cap:
            shrink = cap / notional
            quantity *= shrink
            notional = cap

        # -------------------------------------------------
        # Required Leverage
        #
        # Theoretical leverage required to hold the
        # risk-sized position using the available balance.
        # -------------------------------------------------

        required_leverage = (
            notional
            / balance
            if balance > 0
            else float("inf")
        )

        # -------------------------------------------------
        # Recommended Leverage
        #
        # Supplied by DynamicLeverage.
        # This is account-balance based.
        # -------------------------------------------------

        effective_leverage = max(
            leverage,
            1.0,
        )

        # -------------------------------------------------
        # Maximum Leverage
        #
        # Caller-supplied per-symbol exchange cap. The default is the
        # documented Delta ceiling (XRPUSD 100x); the old hardcoded
        # 150.0 was not a contract Delta lists.
        # -------------------------------------------------

        try:
            maximum_leverage = float(maximum_leverage)
        except (TypeError, ValueError):
            maximum_leverage = 100.0
        if maximum_leverage <= 0:
            maximum_leverage = 100.0

        effective_leverage = min(
            effective_leverage,
            maximum_leverage,
        )

        # -------------------------------------------------
        # Margin Required
        # -------------------------------------------------

        margin_required = (
            notional
            / effective_leverage
        )

        available_margin = balance

        # -------------------------------------------------
        # Affordability
        # -------------------------------------------------

        margin_tolerance = max(
            available_margin * 1e-10,
            1e-12,
        )

        affordable = (
            margin_required
            <= available_margin
            + margin_tolerance
        )

        # -------------------------------------------------
        # Potential Loss
        # -------------------------------------------------

        potential_loss = (
            stop_distance
            * quantity
        )

        # -------------------------------------------------
        # Potential Profit
        # -------------------------------------------------

        potential_profit = (
            target_distance
            * quantity
        )

        # -------------------------------------------------
        # Account Return
        # -------------------------------------------------

        loss_percent = (
            potential_loss
            / balance
        ) * 100

        profit_percent = (
            potential_profit
            / balance
        ) * 100

        # -------------------------------------------------
        # Risk / Reward
        # -------------------------------------------------

        rr = (
            potential_profit
            / potential_loss
            if potential_loss > 0
            else 0
        )

        # -------------------------------------------------
        # Validity
        # -------------------------------------------------

        valid = affordable

        # -------------------------------------------------
        # Result
        # -------------------------------------------------

        # -------------------------------------------------
        # Reason
        # -------------------------------------------------
        reason = None
        if not affordable:
            reason = "Required margin exceeds available margin"

        return {

            "balance": balance,

            "risk_percent": (
                risk_percent * 100
            ),

            "risk_amount": risk_amount,

            "entry": entry,

            "stop_loss": stop_loss,

            "take_profit": take_profit,

            "stop_distance": stop_distance,

            "target_distance": target_distance,

            "quantity": quantity,

            "notional": notional,

            "margin_required": margin_required,

            "leverage": effective_leverage,

            "recommended_leverage": effective_leverage,

            "required_leverage": required_leverage,

            "maximum_leverage": maximum_leverage,

            "available_margin": available_margin,

            "affordable": affordable,

            "valid": valid,

            "reason": reason,

            "potential_loss": potential_loss,

            "potential_profit": potential_profit,

            "loss_percent": loss_percent,

            "profit_percent": profit_percent,

            "risk_reward": rr,

        }

    # -------------------------------------------------
    # Empty Result
    # -------------------------------------------------

    def _empty(self, reason="Required margin exceeds available margin"):

        return {

            "balance": 0,

            "risk_percent": 0,

            "risk_amount": 0,

            "entry": None,

            "stop_loss": None,

            "take_profit": None,

            "stop_distance": 0,

            "target_distance": 0,

            "quantity": 0,

            "notional": 0,

            "margin_required": 0,

            "leverage": 1,

            "recommended_leverage": 1,

            "required_leverage": None,

            "maximum_leverage": 100.0,

            "available_margin": 0,

            "affordable": False,

            "valid": False,

            "potential_loss": 0,

            "potential_profit": 0,

            "loss_percent": 0,

            "profit_percent": 0,

            "risk_reward": 0,

            "reason": reason,

        }