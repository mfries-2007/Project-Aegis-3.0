"""
Label definitions for the learning database.

A label is the outcome the models try to predict. Labels are derived from
stored, realized results — never from optimistic assumptions.
"""

WIN = "WIN"
LOSS = "LOSS"
BREAK_EVEN = "BREAK EVEN"

OUTCOME_LABELS = [WIN, LOSS, BREAK_EVEN]

# The classification target: was the trade profitable after costs?
PROFITABILITY_LABEL = "profitable"

# Regression targets, kept as research-only observations.
REGRESSION_LABELS = ["pnl", "r_multiple"]


def label_record(record):
    """
    Attach labels to one trade record.

    Returns (labels, None) with labels {name: value}, or (None, reason)
    when the record cannot be labelled (e.g., still open).
    """
    pnl = record.get("pnl")
    if pnl is None:
        return None, "pnl is unknown; trade not closed or record incomplete"

    if pnl > 0:
        profitable = True
    elif pnl < 0:
        profitable = False
    else:
        profitable = None  # break-even is not a profitable outcome

    labels = {
        PROFITABILITY_LABEL: profitable,
        "outcome": record.get("result"),
        "pnl": pnl,
        "r_multiple": record.get("r_multiple"),
    }
    return labels, None
