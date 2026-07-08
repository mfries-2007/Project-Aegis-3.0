def position_size(
    balance,
    risk_percent,
    entry,
    stop,
):

    risk_amount = balance * risk_percent

    loss = abs(entry - stop)

    if loss == 0:
        return 0

    return risk_amount / loss