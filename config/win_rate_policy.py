"""Every win-rate target in the project, in one place, with its reason.

Four different numbers were in the tree, in seven modules, with nothing
tying them together: 80, 75, 70 and 65. Two of them were the *same*
decision written twice, and the other two were display bands that looked
like decisions. That is the failure mode `docs/PRE_LIVE_REQUIREMENTS_2026_10_13.md`
records: "a setup could be 'validated' and 'not approved' at once with no
way to read which question was being answered".

So: one definition per *question*, and every consumer imports the answer
instead of repeating the number. `tests/test_win_rate_policy.py` fails if
any module starts carrying its own literal again.

THE FOUR QUESTIONS
------------------
1. ``VALIDATION_GATE_WIN_RATE`` (80) -- "may this setup be traded on a
   live account?" The nominal floor of the P0-2 composite. The composite
   also demands the 95% Wilson lower bound, positive net-of-cost
   expectancy, profit factor >= 1.5 and drawdown <= 10%. The approval bar
   in ``backtesting/validation_pipeline.py`` reads this same value on
   purpose: before P0-2 the gate asked 80 while the approval bar asked
   something else, so a setup could be validated and unapproved at once.

2. ``PAPER_VALIDATION_WIN_RATE`` (75) -- "is the paper-trading record good
   enough to ask the gate question?" A Phase-8/9 reporting threshold. It
   is deliberately BELOW the gate: the paper report is allowed to say
   "this looks promising" about something the live gate would still
   refuse, and if the two were equal the report could not distinguish
   "promising but unproven" from "cleared to trade".

3. ``EVIDENCE_DISPLAY_WIN_RATE`` (70) -- "is this cell close enough to
   keep looking at?" Used by the accrual dashboard and the geometry
   sweeps to decide which rows get highlighted. It approves nothing; it
   exists so a dashboard that filtered on 80 would not be permanently
   empty. Below the paper target for the same reason that one is below
   the gate.

4. ``LEGACY_METRICS_WIN_RATE`` (65) -- the historical default of
   ``paper_trading/metrics.py``'s summary function. Kept because callers
   pass it explicitly in tests, and named here rather than silently
   raised: changing it changes reported research output, which is a
   separate decision from this file's.

Nothing in this module may be raised to make a result look better. The
ordering matters and is asserted: display < paper < gate.
"""

# The live gate's nominal floor, and the approval bar's number by
# construction (validation_pipeline.P0_2_NOMINAL_WIN_RATE derives from it).
VALIDATION_GATE_WIN_RATE = 80.0

# Paper-trading research/reporting target, shared by the Phase 8/9
# evidence chain (paper_trading/validation.py, learning/statistical_validation.py)
# and the strategy-research report.
PAPER_VALIDATION_WIN_RATE = 75.0

# Display/scan band: highlights cells worth watching, approves nothing.
EVIDENCE_DISPLAY_WIN_RATE = 70.0

# The legacy default of the paper metrics summary.
LEGACY_METRICS_WIN_RATE = 65.0

# Ordering is the policy, not an accident of editing: a display band that
# drifted above the gate would mark a cell "on track" that cannot trade.
POLICY_ORDER = (
    LEGACY_METRICS_WIN_RATE,
    EVIDENCE_DISPLAY_WIN_RATE,
    PAPER_VALIDATION_WIN_RATE,
    VALIDATION_GATE_WIN_RATE,
)

WIN_RATE_TARGETS = {
    "validation_gate": VALIDATION_GATE_WIN_RATE,
    "paper_validation": PAPER_VALIDATION_WIN_RATE,
    "evidence_display": EVIDENCE_DISPLAY_WIN_RATE,
    "legacy_metrics": LEGACY_METRICS_WIN_RATE,
}

__all__ = [
    "VALIDATION_GATE_WIN_RATE",
    "PAPER_VALIDATION_WIN_RATE",
    "EVIDENCE_DISPLAY_WIN_RATE",
    "LEGACY_METRICS_WIN_RATE",
    "POLICY_ORDER",
    "WIN_RATE_TARGETS",
]
