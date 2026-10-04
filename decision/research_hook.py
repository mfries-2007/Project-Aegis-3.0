"""Decision-layer research hook.

WHY THIS EXISTS
---------------
The engine-level capture (backtesting/research_recorder.py) sits
after `approved`, which is set at the decision layer AFTER
`clears_fee_wall()` has already refused roughly 99% of candidates.
Measured: it returns 0 candidates on 12,000 candles. It removes
position-opening cost, which was never the binding constraint.

So the capture has to happen where the refusal happens -- inside
decision_engine, at the geometry seam, BEFORE the economics check.

WHAT IT CAPTURES
----------------
Every candidate at the seam, with:
  * the geometry the STRATEGY proposed (structural_sl / structural_tp),
  * the fee-wall verdict (structural_viable) and the TP-distance floor,
  * which rule actually refused it.

That last field is the whole point. "Refused by the fee wall" and
"refused by the TP-distance floor" and "strategy proposed nothing"
are three different diagnoses that look identical downstream, and
today none of them are recorded.

WHY A MODULE-LEVEL SINGLETON
---------------------------
decision_engine is being refactored concurrently (ConfidenceScore).
Adding a `research=` parameter would mean touching every signature in
the file, which is exactly where a collision does damage. A module
attribute set by the caller changes one line inside decide() and
nothing else. It defaults to None, so no normal path is affected.
"""

# Set by the caller before a research run; None means "no capture".
_recorder = None


def set_recorder(recorder):
    """Install a recorder for the duration of a research run."""
    global _recorder
    previous = _recorder
    _recorder = recorder
    return previous


def get_recorder():
    return _recorder


def clear():
    global _recorder
    _recorder = None


def capture(**kwargs):
    """Record one candidate. Never raises into the decision path.

    A research run must not be able to break live trading, so every
    failure here is swallowed -- the alternative is a diagnostic
    feature that can take down the thing it is measuring.
    """
    if _recorder is None:
        return False
    try:
        _recorder.capture(**kwargs)
        return True
    except Exception:  # noqa: BLE001
        return False