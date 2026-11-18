"""The execution mode survives a restart, and a bad file cannot stop one.

The failure this exists for: the mode reset to ANALYSIS on every launch,
so the panels hid the paper book while paper automation -- which is
deliberately independent of the mode (see app/application.py) -- kept
adding rows to it. Two service instances stand in for two launches here;
that is the whole contract.
"""

from app.services.trade_mode_service import (
    ExecutionModeService,
    load_mode,
    store_mode,
)


def test_a_fresh_install_is_analysis():
    assert ExecutionModeService().current() == "ANALYSIS"


def test_the_operators_choice_survives_a_restart():
    first = ExecutionModeService()
    first.set("PAPER")

    # A second instance is a second launch: it must boot into what the
    # operator left behind, not into the default that hid the book.
    assert ExecutionModeService().current() == "PAPER"
    assert load_mode() == "PAPER"


def test_an_unknown_or_corrupt_mode_file_degrades_to_analysis():
    """A hand-edited file must not boot the app into a mode it does not
    have, and must not raise on the way to choosing one."""
    from app.services import trade_mode_service

    path = trade_mode_service._active_path()
    path.write_text('{"mode": "LIVE"}', encoding="utf-8")
    assert ExecutionModeService().current() == "ANALYSIS"

    path.write_text("not json at all", encoding="utf-8")
    assert load_mode() is None
    assert ExecutionModeService().current() == "ANALYSIS"


def test_a_failed_write_still_switches_the_mode(tmp_path):
    """Remembering is best effort, like the heartbeat: a read-only data
    dir must not make the dropdown refuse to switch."""
    blocked = tmp_path / "not_a_dir"
    blocked.write_text("x", encoding="utf-8")

    service = ExecutionModeService()
    store_mode("DEMO", path=blocked / "execution_mode.json")

    service.set("DEMO")
    assert service.current() == "DEMO"
