"""The allowlist must agree with the exports, without a human re-reading.

WHY THIS EXISTS
--------------
`MEASURED_POSITIVE_CELLS` drifted for weeks. It is a hand-kept copy of a
measured fact, and nothing compared it to the exports, so each drift was
found late and by hand (2026-10-11, 2026-10-18, 2026-11-13).

This is that comparison, made automatic. Two directions, because the set
rots both ways:

  * a LISTED cell that no longer passes  -> it is still allowed to trade
  * a PASSING cell that is not listed    -> it is refused for no reason

Cheap by construction: it reads the handful of `*_latest.json` exports
and calls the same `_cell_export_positive()` the autopilot runs, so the
check cannot disagree with the gate it is protecting. No engine, no
candles, no lock.

WHAT'S NEW (2026-11-15)
----------------------
A review-by horizon has been added to `MICRO_PILOT_BYPASS_NOTES`: a note
older than STALE_HORIZON_DAYS days cannot indefinitely justify a
negative-cell bypass. The operator must either record a fresh decision
or drop the cell from `MICRO_PILOT_CELLS`. This prevents stale notes
from silently blocking cells that may have since recovered.
"""

import pytest

import tools.demo_autopilot as ap

MODES = ("SWING", "SCALP")


def _cell_exports():
    """{(symbol, mode): pass?} for every real cell export on disk.

    `DOGEUSD_SWING_w10_latest.json` is a variant window, not a cell, so
    only names with exactly three parts are counted. Returns None when
    there are no exports at all (a checkout without data), which the
    tests skip on rather than reporting a false pass.
    """
    root = ap.DATA_DIR / "backtests"
    if not root.is_dir():
        return None
    cells = {}
    for path in sorted(root.glob("*_latest.json")):
        parts = path.stem.split("_")          # SYMBOL_MODE_latest
        if len(parts) != 3 or parts[2] != "latest":
            continue
        symbol, mode = parts[0], parts[1]
        if mode not in MODES:
            continue
        cells[(symbol, mode)] = ap._cell_export_positive(symbol, mode)
    return cells or None


def _note_problem(cell, today=None):
    """Why this cell's bypass note is unacceptable, or None if it stands.

    Delegates to the production validator. The note is now read by
    `symbol_allowed()` on the launch line, so a second copy here could
    disagree with the gate that actually refuses the cell -- the same rot
    the export checks in this file already avoid by calling
    `_cell_export_positive()` rather than re-deriving the bar (2026-11-16).
    """
    return ap.micro_pilot_bypass_problem(cell, today=today)


def test_every_listed_cell_still_passes_its_own_export():
    """A cell allowed to trade must still clear the bar on its export.

    Fails loudly and names the cell with its numbers, because the whole
    point is that nobody is re-reading these by hand any more.
    """
    cells = _cell_exports()
    if not cells:
        pytest.skip("no backtest exports on this checkout")

    offenders = []
    for cell in sorted(ap.MEASURED_POSITIVE_CELLS):
        if cells.get(cell) is True:
            continue
        offenders.append(
            "%s %s: export says %s (None = missing/unreadable)"
            % (cell[0], cell[1], cells.get(cell))
        )

    assert not offenders, (
        "MEASURED_POSITIVE_CELLS lists cells that no longer pass their own "
        "export:\n  " + "\n  ".join(offenders)
        + "\nRetire them from tools/demo_autopilot.py, or re-run the cell's "
        "export -- do not edit the numbers into a comment.\n"
    )


def test_every_passing_cell_is_listed():
    """A cell that clears the bar must not be silently refused.

    The other half of the drift: the set can fall behind upward too, and
    that costs the same money by refusing a working cell.
    """
    cells = _cell_exports()
    if not cells:
        pytest.skip("no backtest exports on this checkout")

    passing = {cell for cell, ok in cells.items() if ok is True}
    missing = sorted(passing - set(ap.MEASURED_POSITIVE_CELLS))

    assert not missing, (
        "these cells clear the bar on their own export but are not in "
        "MEASURED_POSITIVE_CELLS, so the autopilot refuses them:\n  "
        + "\n  ".join("%s %s" % cell for cell in missing)
        + "\nAdmit them deliberately, or fix the export.\n"
    )


# ---------------------------------------------------------------------------
# MICRO_PILOT_CELLS: the bypass is allowed, but it has to be ANSWERED FOR.
#
# A micro-pilot cell trades while its own export says the cell does not clear
# the bar. That is a deliberate operator decision, and the danger is the same
# one MEASURED_POSITIVE_CELLS already had: an unexamined list quietly carrying
# a bypass whose reason nobody can date. So a negative reading is permitted
# only against a dated operator note; with no note, the bypass must go.
# ---------------------------------------------------------------------------

def test_negative_micro_pilot_cells_need_a_dated_operator_note():
    """A listed cell that does not pass must carry a dated operator note.

    Failing here is the drift check doing its job: either the operator
    records who granted the bypass and when, or the cell leaves the set.
    """
    cells = _cell_exports()
    if not cells:
        pytest.skip("no backtest exports on this checkout")

    problems = []
    for cell in sorted(ap.MICRO_PILOT_CELLS):
        if cells.get(cell) is True:
            continue
        problem = _note_problem(cell)
        if problem:
            problems.append(
                "%s %s: export says %s (None = missing/unreadable); %s"
                % (cell[0], cell[1], cells.get(cell), problem)
            )

    assert not problems, (
        "MICRO_PILOT_CELLS lets these cells trade past the measured-positive "
        "bar while their own exports do not clear it:\n  "
        + "\n  ".join(problems)
        + "\nAdd a dated operator note to MICRO_PILOT_BYPASS_NOTES in "
        "tools/demo_autopilot.py ('YYYY-MM-DD operator: <why, and what would "
        "end it>'), or drop the cell from MICRO_PILOT_CELLS so the bypass is "
        "gone. Do not leave the reading unexamined.\n"
    )


def test_a_note_must_name_who_granted_the_bypass(monkeypatch):
    """A dated reason is not an OPERATOR note until it attributes the call.

    Each string below is rejected today for a different reason, and the
    first two are the ones that used to get through: a bare reason, and a
    note that merely contains the word "operator" somewhere.
    """
    cell = sorted(ap.MICRO_PILOT_CELLS)[0]
    bad_notes = (
        "2026-10-18 because I said so, that is why",
        "2026-10-18 the operator dashboard was slow, so we let it run",
        "2026-10-18 operator:",
        "2026-10-18 operator:   ",
        "2026-10-18 operator: ok",
    )
    for bad in bad_notes:
        monkeypatch.setitem(ap.MICRO_PILOT_BYPASS_NOTES, cell, bad)
        problem = _note_problem(cell)
        assert problem, bad
        assert "operator" in problem or "reason" in problem, (bad, problem)


def test_an_attributed_note_with_a_reason_passes(monkeypatch):
    """The shape the shipped notes use is still accepted.

    Without this, the rule above could be tightened into a validator that
    rejects everything, including the two notes it is meant to protect.
    """
    cell = sorted(ap.MICRO_PILOT_CELLS)[0]
    monkeypatch.setitem(
        ap.MICRO_PILOT_BYPASS_NOTES, cell,
        "2026-10-18 operator: admitted as a supervised evidence-collection "
        "cell before it cleared P(exp<=0)<=0.20 at n>=30",
    )
    assert _note_problem(cell) is None


def _outlived_note_problems(notes, cells, micro_pilot=None):
    """Notes whose reason is gone, per cell -> [problem] (one per cell).

    Split out so the RULE can be exercised with synthetic maps instead of
    whatever the real exports happen to say today -- the branches this
    guards (a passing export, a cell that left the set) are not reachable
    on a checkout where both cells are still negative.
    """
    if micro_pilot is None:
        micro_pilot = ap.MICRO_PILOT_CELLS
    problems = []
    for cell in sorted(notes):
        if cell not in micro_pilot:
            problems.append(
                "%s %s: note exists but the cell is not in MICRO_PILOT_CELLS"
                % cell
            )
            continue
        if cells.get(cell) is not True:
            continue
        # The export now passes. That is only a stale note if nobody
        # recorded the decision to KEEP the cell supervised anyway: a
        # deliberate retention is a decision, and deleting the note was
        # the only way to express one before 2026-11-16.
        if ap.micro_pilot_retention_reason(notes[cell]):
            continue
        problems.append(
            "%s %s: its export now passes and the note records no "
            "retention decision -- add 'retain bypass: <why the cell "
            "stays supervised>' or delete the note" % cell
        )
    return problems


def test_micro_pilot_notes_cannot_outlive_their_reason():
    """The other direction: a note for a cell that no longer needs one rots.

    A note claims "this cell is traded against its own numbers". Once the
    cell passes, or leaves the set, that claim is false and would keep a
    stale bypass readable as current fact -- UNLESS the note records an
    explicit decision to keep the bypass, which is a different, current
    claim and therefore still true.
    """
    cells = _cell_exports()
    if not cells:
        pytest.skip("no backtest exports on this checkout")

    problems = _outlived_note_problems(ap.MICRO_PILOT_BYPASS_NOTES, cells)
    assert not problems, (
        "MICRO_PILOT_BYPASS_NOTES records a bypass that is no longer the "
        "situation:\n  " + "\n  ".join(problems)
        + "\nRecord the decision to keep it ('retain bypass: <why>'), "
        "delete the note (and the bypass with it), or fix the export.\n"
    )


def test_a_note_may_record_keeping_the_bypass_after_the_export_passes():
    """A deliberate retention is expressible; deletion is not the only way.

    This is the case the old rule got wrong: a cell whose export turned
    positive while the operator chose to keep watching it had no way to
    say so, and the check forced the decision to be erased.
    """
    cell = ("XRPUSD", "SWING")
    notes = {
        cell: "2026-11-16 operator: admitted as a Step-D evidence cell; "
              "retain bypass: keeping it supervised for one more round "
              "while the managed exit is retested"
    }
    assert _outlived_note_problems(
        notes, {cell: True}, micro_pilot={cell}
    ) == []


def test_a_retention_claim_without_a_reason_is_not_a_decision():
    """'retain bypass:' on its own must not answer the question.

    Without this the marker would become a checkbox that silences the
    drift check while recording nothing -- the failure mode the dated
    operator note exists to prevent, one layer down.
    """
    cell = ("XRPUSD", "SWING")
    for tail in ("", "   ", "ok"):
        notes = {
            cell: "2026-11-16 operator: admitted as a Step-D evidence cell; "
                  "retain bypass: " + tail
        }
        assert ap.micro_pilot_retention_reason(notes[cell]) is None, tail
        problems = _outlived_note_problems(
            notes, {cell: True}, micro_pilot={cell}
        )
        assert problems, tail
        assert "retention decision" in problems[0], problems


def test_a_passing_export_with_an_ordinary_note_is_still_a_problem():
    """The retention clause is additive: it does not loosen the old rule."""
    cell = ("XRPUSD", "SWING")
    notes = {
        cell: "2026-10-18 operator: admitted as a supervised evidence-"
              "collection cell before it cleared P(exp<=0)<=0.20 at n>=30"
    }
    problems = _outlived_note_problems(notes, {cell: True}, micro_pilot={cell})
    assert len(problems) == 1
    assert "retention decision" in problems[0]


def test_a_note_for_a_cell_outside_the_set_still_has_to_go():
    """No bypass exists to retain, so a retention clause cannot save it."""
    cell = ("XRPUSD", "SWING")
    notes = {
        cell: "2026-11-16 operator: admitted as a Step-D evidence cell; "
              "retain bypass: keeping it supervised while the exit is "
              "retested"
    }
    problems = _outlived_note_problems(notes, {cell: False}, micro_pilot=set())
    assert len(problems) == 1
    assert "not in MICRO_PILOT_CELLS" in problems[0]


# ---------------------------------------------------------------------------
# THE GATE ITSELF (2026-11-16)
#
# The rules above ran only in this file. `symbol_allowed()` is what a
# launch line actually consults, and it did not read the note at all, so
# `--mode micro-pilot` traded a negative cell whether or not anyone had
# answered for it. These tests drive that method, not the helper.
# ---------------------------------------------------------------------------

def _micro_pilot_cell():
    return sorted(ap.MICRO_PILOT_CELLS)[0]


def test_a_negative_micro_pilot_cell_without_a_note_is_refused_by_the_gate(
    monkeypatch,
):
    """No note, negative export -> the gate refuses before the scan."""
    cell = _micro_pilot_cell()
    monkeypatch.setattr(ap, "_cell_export_positive", lambda s, m: False)
    monkeypatch.delitem(ap.MICRO_PILOT_BYPASS_NOTES, cell, raising=False)

    allowed, why = ap.AutopilotRun(mode="micro-pilot").symbol_allowed(*cell)
    assert allowed is False
    assert why.startswith("micro_pilot_bypass_unexcused:"), why
    assert "MICRO_PILOT_BYPASS_NOTES" in why, why


def test_an_unreadable_export_is_treated_as_negative_by_the_gate(monkeypatch):
    """UNKNOWN fails CLOSED: an unreadable export still needs the note."""
    cell = _micro_pilot_cell()
    monkeypatch.setattr(ap, "_cell_export_positive", lambda s, m: None)
    monkeypatch.delitem(ap.MICRO_PILOT_BYPASS_NOTES, cell, raising=False)

    allowed, why = ap.AutopilotRun(mode="micro-pilot").symbol_allowed(*cell)
    assert allowed is False
    assert why.startswith("micro_pilot_bypass_unexcused:"), why


def test_a_negative_micro_pilot_cell_with_a_dated_operator_note_is_admitted(
    monkeypatch,
):
    """The rule must still admit the bypass it is meant to police.

    Without this, the gate could be tightened into a blanket refusal and
    every test above would still pass.
    """
    cell = _micro_pilot_cell()
    monkeypatch.setattr(ap, "_cell_export_positive", lambda s, m: False)
    monkeypatch.setitem(
        ap.MICRO_PILOT_BYPASS_NOTES, cell,
        "2026-11-16 operator: supervised evidence collection under the "
        "micro-pilot caps; ends when the cell clears P(exp<=0)<=0.20 at n>=30",
    )

    assert ap.AutopilotRun(mode="micro-pilot").symbol_allowed(*cell) == (
        True, ""
    )


def test_a_passing_export_needs_no_note(monkeypatch):
    """A cell that clears its own bar is not bypassing anything."""
    cell = _micro_pilot_cell()
    monkeypatch.setattr(ap, "_cell_export_positive", lambda s, m: True)
    monkeypatch.delitem(ap.MICRO_PILOT_BYPASS_NOTES, cell, raising=False)

    assert ap.AutopilotRun(mode="micro-pilot").symbol_allowed(*cell) == (
        True, ""
    )


def test_a_stale_note_does_not_excuse_the_bypass(monkeypatch):
    """The 90-day horizon is enforced on the launch line, not just here."""
    cell = _micro_pilot_cell()
    old = ap.date.today() - ap.timedelta(days=ap.STALE_HORIZON_DAYS + 5)
    monkeypatch.setattr(ap, "_cell_export_positive", lambda s, m: False)
    monkeypatch.setitem(
        ap.MICRO_PILOT_BYPASS_NOTES, cell,
        "%s operator: admitted before the cell cleared the bar; review due"
        % old.isoformat(),
    )

    allowed, why = ap.AutopilotRun(mode="micro-pilot").symbol_allowed(*cell)
    assert allowed is False
    assert "stale" in why, why
