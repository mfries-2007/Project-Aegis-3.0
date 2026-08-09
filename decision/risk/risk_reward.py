"""
Risk Reward Validation
"""


def risk_reward(

    entry,

    stop,

    target,

):

    if None in (

        entry,

        stop,

        target,

    ):

        return 0

    risk = abs(

        entry - stop

    )

    reward = abs(

        target - entry

    )

    if risk == 0:

        return 0

    return round(

        reward / risk,

        2,

    )