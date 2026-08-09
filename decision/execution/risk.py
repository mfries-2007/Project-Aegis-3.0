"""
Professional Position Size Engine
"""


def position_size(

    account_balance,

    risk_percent,

    entry,

    stop,

    confidence=50,

):

    if (

        account_balance is None

        or entry is None

        or stop is None

    ):

        return 0

    risk_distance = abs(

        entry - stop

    )

    if risk_distance <= 0:

        return 0

    capital_at_risk = (

        account_balance * risk_percent

    )

    base_size = capital_at_risk / risk_distance

    # -----------------------------
    # Confidence Multiplier
    # -----------------------------

    if confidence >= 90:

        multiplier = 1.50

    elif confidence >= 80:

        multiplier = 1.30

    elif confidence >= 70:

        multiplier = 1.15

    elif confidence >= 60:

        multiplier = 1.00

    elif confidence >= 50:

        multiplier = 0.80

    else:

        multiplier = 0.60

    qty = base_size * multiplier

    return round(

        qty,

        6,

    )