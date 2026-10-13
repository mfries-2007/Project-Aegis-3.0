"""Gate 0.4 follow-up: a restart must not hand the run three fresh lives.

THE DEFECT
----------
`AutopilotRun._consecutive_losses` and `._day_start_balance` were
memory-only. `_roll_day()` reset both to a fresh-session value on every
process start, which produced this:

    loss, loss   -> streak 2, no halt
    <restart>    -> streak 0
    loss         -> streak 1. No halt.

`execution/risk_state_store.py` already existed and already fixed
exactly this for the GUI path (`RiskGate`), but the autopilot never
called it -- its anchors had no reader and no writer.

These tests drive real files under tmp_path. Nothing here is mocked at
the store boundary: a test that stubs `save` would pass whether or not
the run could actually survive a restart.

The load-bearing one is
`test_a_restart_does_not_hand_the_run_three_fresh_lives`. It is the
whole reason the change exists, and it should be the first thing that
breaks if anyone reverts it.
"""

import json

import pytest

from tools import demo_autopilot as ap


def _run(path, **kwargs):
    run = ap.AutopilotRun(mode="demo", risk_state_path=path, **kwargs)
    run._balance = lambda: 100.0
    run._roll_day()
    return run


def _loss(run, n, net=-1.0, balance=None):
    run.note_close(
        net=net,
        balance=balance,
        trade_id=f"BTCUSD|BUY|2026-10-13T{10 + n:02d}:00:00Z",
    )


# -------------------------------------------------------------------
# The load-bearing case
# -------------------------------------------------------------------


class TestRestartDoesNotDisarmTheStop:
    def test_a_restart_does_not_hand_the_run_three_fresh_lives(self, tmp_path):
        """loss, loss, RESTART, loss -> halt.

        Before the change the fourth line was `streak 1, no halt` and
        the run carried on placing orders.
        """
        state = tmp_path / "risk.json"

        first = _run(state)
        _loss(first, 1)
        _loss(first, 2)
        assert first._consecutive_losses == 2
        assert first.check_halt() is None

        # The process dies here.
        second = _run(state)
        assert second._consecutive_losses == 0   # not read yet...
        second._restore_risk_state(balance=100.0)
        assert second._consecutive_losses == 2   # ...now it has been

        _loss(second, 3)
        reason = second.check_halt()
        assert reason and "consecutive losses reached 3" in reason

    def test_the_restored_streak_survives_the_first_cycle(self, tmp_path):
        """Restoration happens on the first cycle, not at construction.

        Constructing a run must not touch the network -- the balance is
        needed to compare the stored anchors against -- so the restore
        is deferred. This asserts the deferral still happens, and that
        the cycle is where it lands.
        """
        state = tmp_path / "risk.json"
        first = _run(state)
        _loss(first, 1)
        _loss(first, 2)

        second = ap.AutopilotRun(
            mode="demo", risk_state_path=state, max_consecutive_losses=3
        )
        assert second._consecutive_losses == 0
        assert second._risk_state_restored is False

        second._balance = lambda: 100.0
        second.symbol_allowed = lambda s, m: (False, "quiet")
        second.cycle()

        assert second._risk_state_restored is True
        assert second._consecutive_losses == 2

    def test_a_restart_after_a_win_does_not_resurrect_the_streak(self, tmp_path):
        """The mirror image. If only losses were persisted, a restart
        after a win would bring back the two losses the win had
        already cleared -- and halt a run that had just recovered."""
        state = tmp_path / "risk.json"

        first = _run(state)
        _loss(first, 1)
        _loss(first, 2)
        first.note_close(net=1.0, balance=100.0, trade_id="win")

        second = _run(state)
        second._restore_risk_state(balance=100.0)
        assert second._consecutive_losses == 0
        assert second.check_halt() is None

    def test_the_day_baseline_survives_a_restart(self, tmp_path):
        """The daily drawdown stop measured from a post-restart balance
        before, which is the 4.9%-down-looking-flat bug this store was
        written to fix on the GUI side."""
        state = tmp_path / "risk.json"

        first = _run(state)
        first.note_close(net=-9.0, balance=100.0, trade_id="a")
        assert first.check_halt(balance=91.0) is None  # 9% < the 10% cap

        # Down 9% at the moment of the restart...
        second = _run(state)
        second._balance = lambda: 91.0
        second._restore_risk_state(balance=91.0)
        assert second._day_start_balance == 100.0

        # ...then one more small loss crosses the cap. Before the fix
        # the baseline would have been re-set to 91.0 here, reporting
        # 1.6% down and letting the run carry straight on.
        second.note_close(net=-1.5, balance=89.5, trade_id="b")
        reason = second.check_halt(balance=89.5)
        assert reason and "daily drawdown" in reason


# -------------------------------------------------------------------
# Day boundaries
# -------------------------------------------------------------------


class TestDayBoundaries:
    def test_yesterdays_streak_is_not_restored_today(self, tmp_path):
        """Carrying yesterday's streak into today would manufacture a
        halt out of nothing -- two losses before midnight would block
        the first trade after it."""
        state = tmp_path / "risk.json"
        state.write_text(
            json.dumps(
                {
                    "day": "20200101",
                    "peak_equity": None,
                    "daily_start_equity": 100.0,
                    "consecutive_losses": 2,
                }
            ),
            encoding="utf-8",
        )

        run = _run(state)
        run._restore_risk_state(balance=100.0)
        assert run._consecutive_losses == 0
        assert run.check_halt() is None

    def test_the_day_roll_persists_the_reset(self, tmp_path):
        """_roll_day must WRITE the reset, not merely compute it. If it
        only cleared memory, the file would still hold yesterday's
        streak and the next restart would restore it."""
        state = tmp_path / "risk.json"
        run = _run(state)
        run._restore_risk_state(balance=100.0)
        _loss(run, 1)
        _loss(run, 2)
        assert json.loads(state.read_text(encoding="utf-8"))[
            "consecutive_losses"
        ] == 2

        run._day = "20200101"          # pretend yesterday
        run._roll_day()                # crosses into today

        stored = json.loads(state.read_text(encoding="utf-8"))
        assert stored["consecutive_losses"] == 0
        assert stored["daily_start_equity"] is None
        assert stored["day"] == run._day

    def test_the_first_roll_does_not_overwrite_the_saved_streak(
        self, tmp_path
    ):
        """The regression this whole feature could have shipped with.

        `_roll_day()` fires on a process's FIRST call too, because
        `_day` starts as "". If it persisted that reset, a restarting
        run would write zeros over its own saved anchors before
        `_restore_risk_state` ever read them -- and the persistence
        would be a no-op that looked like it worked.

        Every test in this file constructs runs through `_run()`, which
        calls `_roll_day()`. So if this ever regresses, the
        restart-does-not-disarm tests fail together, loudly.
        """
        state = tmp_path / "risk.json"
        first = _run(state)
        first._restore_risk_state(balance=100.0)
        _loss(first, 1)
        _loss(first, 2)
        on_disk = json.loads(state.read_text(encoding="utf-8"))
        assert on_disk["consecutive_losses"] == 2

        # A brand-new process. Its first _roll_day() must be a no-op on
        # disk.
        second = _run(state)
        assert json.loads(state.read_text(encoding="utf-8"))[
            "consecutive_losses"
        ] == 2, "the restart deleted its own saved streak"

        second._restore_risk_state(balance=100.0)
        assert second._consecutive_losses == 2


# -------------------------------------------------------------------
# Fail-safe reads
# -------------------------------------------------------------------


class TestUnusableState:
    def test_a_missing_file_is_the_first_boot_case(self, tmp_path):
        """`restore()` anchors at the live balance when there is no
        usable history -- the same first-boot rule `RiskGate` follows.

        Anchoring at boot is stricter than the behaviour it replaces.
        Before persistence existed, `_day_start_balance` stayed None
        until the FIRST CLOSE of the day and was then set to whatever
        the balance happened to be -- so a run that lost money before
        its first close re-based the day's drawdown on the post-loss
        balance and reported a smaller loss than actually happened.
        """
        run = _run(tmp_path / "absent.json")
        # True, not False: the store WAS consulted and answered "no
        # history", which is the first-boot answer. False is reserved
        # for "no store configured" and "the store raised".
        assert run._restore_risk_state(balance=100.0) is True
        assert run._consecutive_losses == 0
        assert run._day_start_balance == 100.0
        assert run.check_halt() is None

    def test_a_corrupt_file_reads_as_no_history_rather_than_crashing(
        self, tmp_path
    ):
        """A trading session must not die because a JSON file is
        damaged. Losing the history is bad; losing the run is worse."""
        state = tmp_path / "risk.json"
        state.write_text("{not json at all", encoding="utf-8")

        run = _run(state)
        assert run._restore_risk_state(balance=100.0) is True
        assert run._consecutive_losses == 0
        assert run.check_halt() is None

    def test_a_nonsense_streak_is_ignored_not_trusted(self, tmp_path):
        """A stored value that fails validation is dropped per field.
        Trusting it would either disarm the stop (-1) or halt a run that
        never lost (a huge int). The negative anchor is dropped too, so
        the baseline falls back to the live balance rather than a
        non-positive number that would make the drawdown check
        uncomputable."""
        state = tmp_path / "risk.json"
        state.write_text(
            json.dumps(
                {
                    "day": ap.datetime.now(ap.timezone.utc).strftime("%Y%m%d"),
                    "daily_start_equity": -5.0,
                    "consecutive_losses": "many",
                }
            ),
            encoding="utf-8",
        )

        run = _run(state)
        run._restore_risk_state(balance=100.0)

        assert run._consecutive_losses == 0
        assert run._day_start_balance == 100.0
        assert run.check_halt() is None

    def test_a_stored_anchor_below_the_live_balance_is_raised(
        self, tmp_path
    ):
        """A stale file must not shrink a real drawdown into 'no
        drawdown'. The anchor is raised to the live balance."""
        state = tmp_path / "risk.json"
        state.write_text(
            json.dumps(
                {
                    "day": ap.datetime.now(ap.timezone.utc).strftime("%Y%m%d"),
                    "daily_start_equity": 80.0,
                    "consecutive_losses": 1,
                }
            ),
            encoding="utf-8",
        )

        run = _run(state)
        run._restore_risk_state(balance=100.0)

        assert run._day_start_balance == 100.0
        assert run.check_halt(balance=91.0) is None   # 9% from the raised base
        assert run.check_halt(balance=85.0)           # 15% -- over the cap

    def test_restoration_cannot_lower_a_streak_this_process_already_counted(
        self, tmp_path
    ):
        """max(), not assignment. A run that has already counted two
        losses in this process must not be walked back to zero by a
        stale file."""
        state = tmp_path / "risk.json"
        state.write_text(
            json.dumps(
                {
                    "day": ap.datetime.now(ap.timezone.utc).strftime("%Y%m%d"),
                    "daily_start_equity": 100.0,
                    "consecutive_losses": 0,
                }
            ),
            encoding="utf-8",
        )

        run = _run(state)
        _loss(run, 1)
        _loss(run, 2)
        run._restore_risk_state(balance=100.0)

        assert run._consecutive_losses == 2


# -------------------------------------------------------------------
# Opt-in, and not clobbering the GUI's file
# -------------------------------------------------------------------


class TestOptIn:
    def test_no_path_means_no_file_and_no_write(self, tmp_path, monkeypatch):
        """Persistence is per instance. A backtest or a test must never
        inherit a previous run's streak off disk."""
        run = ap.AutopilotRun(mode="demo")
        run._roll_day()
        _loss(run, 1)

        assert run._risk_state_path is None
        assert run._persist_risk_state() is False
        assert run._restore_risk_state(balance=100.0) is False

    def test_nothing_is_written_anywhere_by_default(self, tmp_path, monkeypatch):
        before = set(tmp_path.iterdir())
        run = ap.AutopilotRun(mode="demo")
        run._balance = lambda: 100.0
        run._roll_day()
        run.symbol_allowed = lambda s, m: (False, "quiet")
        for n in range(5):
            _loss(run, n)

        run.cycle()
        assert set(tmp_path.iterdir()) == before

    def test_the_autopilot_never_writes_the_gui_risk_state_file(self, tmp_path):
        """`risk_state_store.RISK_STATE_PATH` is RiskGate's file, and
        `record()` persists `peak_equity` alongside the two fields the
        autopilot has.

        The autopilot has no peak-equity concept, so writing the shared
        file would store `"peak_equity": null`, which `load()` then
        drops -- silently deleting the GUI's high-water mark and
        re-introducing the re-base bug that store was written to fix.

        So the autopilot uses its own file. This asserts it.
        """
        from execution import risk_state_store

        gui = tmp_path / "gui_risk.json"
        gui.write_text(
            json.dumps(
                {
                    "day": ap.datetime.now(ap.timezone.utc).strftime("%Y%m%d"),
                    "peak_equity": 140.0,
                    "daily_start_equity": 120.0,
                    "consecutive_losses": 0,
                }
            ),
            encoding="utf-8",
        )

        run = _run(tmp_path / "autopilot_risk.json")
        _loss(run, 1)

        assert run._risk_state_path != risk_state_store.RISK_STATE_PATH
        after = json.loads(gui.read_text(encoding="utf-8"))
        assert after["peak_equity"] == 140.0
        assert after["daily_start_equity"] == 120.0

    def test_the_default_path_is_its_own_file(self):
        assert ap.AUTOPILOT_RISK_STATE_PATH.name == "autopilot_risk_state.json"

        from execution import risk_state_store

        assert ap.AUTOPILOT_RISK_STATE_PATH != risk_state_store.RISK_STATE_PATH

    def test_persistence_is_on_by_default_from_the_cli(self):
        """`--no-persist-risk` exists, so the safe behaviour must be the
        default. A flag defaulting to the unsafe direction is how the
        2026-10-12 double-close shipped."""
        parser_actions = {
            action.dest: action
            for action in ap._build_parser()._actions
        }
        assert "--no-persist-risk" in {
            option
            for action in parser_actions.values()
            for option in action.option_strings
        }
        assert parser_actions["no_persist_risk"].default is False


# -------------------------------------------------------------------
# A failing write must never stop a trade
# -------------------------------------------------------------------


class TestWriteFailure:
    def test_a_failed_write_does_not_stop_the_run(self, tmp_path, monkeypatch):
        """Losing the file degrades to first-boot anchors. It must never
        raise into the close path, because that path decides whether a
        position is recorded at all."""
        from execution import risk_state_store

        def _boom(*args, **kwargs):
            raise OSError("disk full")

        monkeypatch.setattr(risk_state_store, "save", _boom)

        run = _run(tmp_path / "risk.json")
        _loss(run, 1)

        assert run._consecutive_losses == 1
        assert run._persist_risk_state() is False
        assert run.check_halt() is None

    def test_the_state_is_still_correct_in_memory_after_a_failed_write(
        self, tmp_path, monkeypatch
    ):
        """A persistence failure must not corrupt the running counter.
        The stop has to keep working even while the disk disagrees."""
        from execution import risk_state_store

        monkeypatch.setattr(
            risk_state_store, "save",
            lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")),
        )

        run = _run(tmp_path / "risk.json")
        for n in range(3):
            _loss(run, n)

        assert "consecutive losses reached 3" in (run.check_halt() or "")


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-v"]))