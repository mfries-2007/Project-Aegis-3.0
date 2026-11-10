"""The phase registry must not lag the phases that have started.

Rot this pins, found 2026-10-12: Phase 11 was registered with
`builder=None, status="PLANNED"` and rendered the placeholder "Report
opens once this phase's work begins" — while docs/Phases.md recorded its
exit items as ALL CLOSED on 2026-09-20. A started phase that reads as
"planned" is the GUI lying to the operator about what is built, and
nothing in the codebase would have caught it.

Two invariants, deliberately chosen to be checkable without reading the
docs (which are prose and rot silently):

  1. `status != PLANNED` implies a real builder — a phase cannot be
     marked started and still be a placeholder.
  2. The panel's dropdown is fed by `phase_metadata()`, so that must
     cover every registered phase, or phases vanish from the GUI
     entirely without anyone noticing.

The broken-chain test monkeypatches rather than deleting: unlinking the
live journal to prove a fallback works would risk another process's
real events.

Phase 12 is pinned as PLANNED on purpose: docs/Phases.md says it
"requires explicit approval before any work begins", so the honest state
is placeholder, and over-claiming it would be the same rot in the other
direction.
"""

from __future__ import annotations

from app.services.phase_analytics_service import (
    PHASE_REPORTS,
    available_phases,
    build_phase_report,
    phase_analytics_service,
    phase_metadata,
)


def test_every_started_phase_has_a_real_builder():
    """No phase may be marked ACTIVE while still a placeholder."""
    placeholders = [
        meta["phase"]
        for meta in phase_metadata()
        if meta["status"] != "PLANNED"
        and PHASE_REPORTS[meta["phase"]].builder is None
    ]
    assert placeholders == [], (
        "these phases are marked started but have no report: "
        f"{placeholders}"
    )


def test_no_started_phase_renders_the_placeholder():
    """The placeholder payload must never surface for a started phase."""
    for meta in phase_metadata():
        if meta["status"] == "PLANNED":
            continue
        report = build_phase_report(meta["phase"])
        assert report.get("planned") is not True, (
            f"phase {meta['phase']} is {meta['status']} but rendered "
            "the planned placeholder"
        )
        assert not report.get("error"), (
            f"phase {meta['phase']} report failed: {report.get('error')}"
        )


def test_the_dropdown_lists_every_registered_phase():
    """phase_metadata() feeds the combo box, so it must be complete."""
    from_meta = sorted(meta["phase"] for meta in phase_metadata())
    assert from_meta == available_phases()
    assert 11 in from_meta, "Phase 11 must be reachable from the GUI"


def test_phase_11_reports_live_execution_evidence():
    """The fix: Phase 11 shows its own state, not 'planned'."""
    meta = next(m for m in phase_metadata() if m["phase"] == 11)
    assert meta["status"] == "ACTIVE"

    report = phase_analytics_service.report(11)
    assert "error" not in report, report.get("error")
    text = report["text"]
    # Its standing and its safety envelope, read from live files.
    assert "STANDING: in progress" in text
    assert "LIVE_ALLOWED" in text
    assert "kill switch" in text
    assert "hash chain" in text
    # The report must AGREE with the policy in EITHER direction: it
    # says LIVE PATH OPEN if and only if the flag is open. (The flag
    # flipped to True on 2026-10-18 with the operator §J signature, so
    # a bare "not in" would now fail on a CORRECT report; the property
    # being pinned is agreement, not a fixed polarity.)
    from config.exec_policy import LIVE_ALLOWED

    assert ("LIVE PATH OPEN" in text) == bool(LIVE_ALLOWED)


def test_phase_11_report_never_raises_on_a_broken_journal(monkeypatch):
    """A broken chain degrades to a line in the report, not a crash.

    Deliberately NON-DESTRUCTIVE: it monkeypatches `verify_chain`
    instead of deleting data/execution/events.jsonl. Deleting the live
    journal to prove a fallback works would be a worse bug than the one
    it guards — this tree is shared, and another process's events during
    the window would be lost on restore.
    """
    import execution.event_journal as journal

    def broken(path=None):
        return {"events": 7, "ok": False, "first_break": 3}

    monkeypatch.setattr(journal, "verify_chain", broken)

    report = phase_analytics_service.report(11)
    assert "error" not in report, report.get("error")
    assert "BROKEN at index 3" in report["text"]


def test_phase_12_stays_a_placeholder_until_it_is_approved():
    """Over-claiming a not-started phase is the same rot, mirrored."""
    meta = next(m for m in phase_metadata() if m["phase"] == 12)
    assert meta["status"] == "PLANNED"
    assert PHASE_REPORTS[12].builder is None
    assert build_phase_report(12).get("planned") is True
