"""Tests for core/engine_lock.py.

The lock's one dangerous behaviour is evicting a LIVE engine: if the
pid probe wrongly reports "dead", a running round gets its lock
deleted and a second engine starts beside it -- the exact incident
this module exists to prevent. So the probe is pinned hard, including
the Windows path, because `os.kill(pid, 0)` terminates on Windows and
`ctypes` is easy to get subtly wrong.
"""

import inspect
import json
import multiprocessing
import os
import socket
import subprocess
import sys
import time

import pytest

from backtesting import backtest_runner
from core import engine_lock
from core.engine_lock import EngineBusy


@pytest.fixture
def lock_path(tmp_path, monkeypatch):
    """Redirect the lock to a temp file and restore the real one."""
    path = tmp_path / "backtest_engine.lock"
    monkeypatch.setattr(engine_lock, "LOCK_PATH", path)
    return path


def _alive_sleep(seconds):
    time.sleep(seconds)


def _hold_then_release(path):
    """Module level: Windows spawn re-imports and cannot pickle a
    local closure."""
    engine_lock.LOCK_PATH = engine_lock.Path(path)
    engine_lock.acquire()
    time.sleep(0.8)
    engine_lock.release()


def _hold_until_released(path, acquired_event, release_event):
    """Holds the lock until told to let go.

    A fixed sleep is NOT enough here: under full-suite load a spawned
    interpreter can take seconds to import the project, so a sleep-
    then-release holder lets the contender arrive after the lock is
    already free and both processes legitimately "win". The events
    make the ordering deterministic instead of timing-dependent.
    """
    engine_lock.LOCK_PATH = engine_lock.Path(path)
    engine_lock.acquire()
    acquired_event.set()
    release_event.wait(timeout=30)
    engine_lock.release()


def _contend_for_lock(path, acquired_event, queue):
    """Tries to take the lock while the holder definitely still has it."""
    # Wait until the holder really owns it, so this can never become a
    # sequential run that trivially passes.
    assert acquired_event.wait(timeout=30), "holder never acquired"
    engine_lock.LOCK_PATH = engine_lock.Path(path)
    try:
        engine_lock.acquire()
    except EngineBusy:
        queue.put("busy")
        return
    queue.put("won")
    engine_lock.release()


class TestPidProbe:
    def test_own_pid_is_alive(self):
        assert engine_lock.pid_alive(os.getpid()) is True

    def test_our_own_pid_is_never_reported_dead(self):
        # The single worst possible bug in this module. Asserted on
        # every platform, on every run.
        for _ in range(5):
            assert engine_lock.pid_alive(os.getpid()) is True

    @pytest.mark.parametrize("bad", [0, -1, None, ""])
    def test_junk_pids_are_dead(self, bad):
        assert engine_lock.pid_alive(bad) is False

    @pytest.mark.parametrize("bad", ["not-a-pid", {}, [], object()])
    def test_unparseable_pid_is_treated_as_alive(self, bad):
        """Deliberate fail-safe, pinned on purpose.

        A pid we cannot parse is NOT provably dead, and this module's
        whole job is to avoid evicting a live engine. So an
        unparseable pid answers "alive" and the caller waits. If this
        ever flips to False, a corrupt lock file silently evicts a
        running round -- which is the bug the lock was written for.
        """
        assert engine_lock.pid_alive(bad) is True

    @pytest.mark.parametrize("gone", [2 ** 31 - 1, 4194304, "99999999999999999999"])
    def test_parseable_but_nonexistent_pid_is_dead(self, gone):
        """Distinct from the case above: this one really is not a
        running process, so it must not block a round forever."""
        assert engine_lock.pid_alive(gone) is False

    def test_never_raises(self):
        for value in (None, "", 0, -1, {}, [], "x", 1.5, object()):
            assert isinstance(engine_lock.pid_alive(value), bool)

    def test_pid_that_never_existed_is_dead(self):
        # A pid just past the Windows max, and one just past a typical
        # Linux pid_max. Both must report dead without raising.
        for candidate in (2 ** 31 - 1, 4194304):
            assert engine_lock.pid_alive(candidate) is False

    def test_live_child_is_alive(self):
        proc = multiprocessing.Process(target=_alive_sleep, args=(5.0,))
        proc.start()
        try:
            time.sleep(0.6)
            assert engine_lock.pid_alive(proc.pid) is True
        finally:
            proc.terminate()
            proc.join(timeout=5)

    def test_dead_child_is_dead(self):
        proc = multiprocessing.Process(target=_alive_sleep, args=(0.01,))
        proc.start()
        proc.join(timeout=5)
        # Do NOT assert on `not proc.is_alive()` alone: the OS can
        # reap lazily and leave a zombie, which on POSIX still answers
        # to signal 0. The contract we actually rely on downstream is
        # "a lock whose holder cannot answer is recoverable", so skip
        # rather than assert a platform-specific race.
        if not proc.is_alive():
            assert engine_lock.pid_alive(proc.pid) is False

    def test_probe_never_raises(self, monkeypatch):
        monkeypatch.setattr(engine_lock.os, "name", "nt")
        monkeypatch.setattr(
            engine_lock, "_pid_alive_windows",
            lambda pid: (_ for _ in ()).throw(OSError("boom")))
        # Unknown must mean ALIVE, never dead: a broken probe that
        # says "dead" would evict a running engine.
        assert engine_lock.pid_alive(12345) is True


class TestAcquireRelease:
    def test_first_acquire_succeeds(self, lock_path):
        assert engine_lock.acquire() is True
        assert lock_path.exists()
        engine_lock.release()

    def test_second_acquire_raises(self, lock_path):
        assert engine_lock.acquire() is True
        try:
            with pytest.raises(EngineBusy) as exc:
                engine_lock.acquire()
            assert str(os.getpid()) in str(exc.value)
        finally:
            engine_lock.release()

    def test_release_removes_file(self, lock_path):
        engine_lock.acquire()
        assert lock_path.exists()
        assert engine_lock.release() is True
        assert not lock_path.exists()

    def test_release_is_idempotent(self, lock_path):
        engine_lock.acquire()
        assert engine_lock.release() is True
        assert engine_lock.release() is False

    def test_release_by_non_owner_refuses(self, lock_path):
        """A process that does not hold the lock must not delete it."""
        lock_path.write_text(
            json.dumps({"pid": os.getpid() + 1, "host": "elsewhere"}),
            encoding="utf-8")
        before = lock_path.read_text(encoding="utf-8")
        assert engine_lock.release() is False
        assert lock_path.read_text(encoding="utf-8") == before

    def test_lock_records_pid_and_host(self, lock_path):
        engine_lock.acquire()
        try:
            payload = json.loads(lock_path.read_text(encoding="utf-8"))
            assert payload["pid"] == os.getpid()
            assert payload["host"]
            assert payload["acquired"] > 0
        finally:
            engine_lock.release()


class TestStaleTakeover:
    def test_dead_holder_is_taken_over(self, lock_path):
        """The crash case: the engine died, its lock file survived."""
        lock_path.write_text(
            json.dumps({"pid": 2 ** 31 - 1, "host": os.uname().nodename
                        if hasattr(os, "uname") else engine_lock.socket.gethostname()}),
            encoding="utf-8")
        assert engine_lock.acquire() is True
        assert json.loads(lock_path.read_text(encoding="utf-8"))["pid"] == os.getpid()
        engine_lock.release()

    def test_live_holder_is_never_taken_over(self, lock_path):
        """Same file, but the pid is us: must block, not evict."""
        lock_path.write_text(
            json.dumps({"pid": os.getpid(), "host": engine_lock.socket.gethostname()}),
            encoding="utf-8")
        with pytest.raises(EngineBusy):
            engine_lock.acquire()
        assert json.loads(lock_path.read_text(encoding="utf-8"))["pid"] == os.getpid()

    def test_other_host_holder_is_left_alone(self, lock_path):
        """A pid from another machine says nothing about this one."""
        lock_path.write_text(
            json.dumps({"pid": 2 ** 31 - 1, "host": "some-other-box"}),
            encoding="utf-8")
        with pytest.raises(EngineBusy):
            engine_lock.acquire()

    def test_garbage_lock_is_not_treated_as_stale(self, lock_path):
        lock_path.write_text("not json at all", encoding="utf-8")
        with pytest.raises(EngineBusy):
            engine_lock.acquire()
        assert lock_path.read_text(encoding="utf-8") == "not json at all"

    def test_truncated_lock_does_not_crash(self, lock_path):
        lock_path.write_text('{"pid": ', encoding="utf-8")
        with pytest.raises(EngineBusy):
            engine_lock.acquire()

    def test_stale_takeover_then_new_holder_can_relock(self, lock_path):
        lock_path.write_text(
            json.dumps({"pid": 2 ** 31 - 1,
                        "host": engine_lock.socket.gethostname()}),
            encoding="utf-8")
        assert engine_lock.acquire() is True
        engine_lock.release()
        assert engine_lock.acquire() is True
        engine_lock.release()


class TestWait:
    def test_wait_false_raises_immediately(self, lock_path):
        engine_lock.acquire()
        started = time.monotonic()
        try:
            with pytest.raises(EngineBusy):
                engine_lock.acquire(wait=False)
            assert time.monotonic() - started < 1.0
        finally:
            engine_lock.release()

    def test_wait_times_out(self, lock_path):
        engine_lock.acquire()
        started = time.monotonic()
        try:
            with pytest.raises(EngineBusy) as exc:
                engine_lock.acquire(wait=True, timeout=0.3, poll=0.05)
            assert "timed out" in str(exc.value)
            assert 0.25 <= time.monotonic() - started < 3.0
        finally:
            engine_lock.release()

    def test_wait_succeeds_once_holder_exits(self, lock_path):
        holder = multiprocessing.Process(target=_hold_then_release, args=(str(lock_path),))
        holder.start()
        try:
            time.sleep(0.5)
            assert engine_lock.acquire(wait=True, timeout=10.0, poll=0.1) is True
        finally:
            engine_lock.release()
            holder.join(timeout=5)

    def test_wait_times_out_with_a_live_holder(self, lock_path):
        """Waiting must actually wait, and must say who it waits for."""
        engine_lock.acquire()
        try:
            with pytest.raises(EngineBusy) as exc:
                engine_lock.acquire(wait=True, timeout=0.4, poll=0.05)
            assert str(os.getpid()) in str(exc.value)
        finally:
            engine_lock.release()


class TestContextManager:
    def test_yields_true_when_free(self, lock_path):
        with engine_lock.engine_lock() as taken:
            assert taken is True
            assert lock_path.exists()
        assert not lock_path.exists()

    def test_yields_false_when_busy_and_does_not_raise(self, lock_path):
        """The round must survive a busy machine by reporting, not dying."""
        engine_lock.acquire()
        try:
            with engine_lock.engine_lock() as taken:
                assert taken is False
                # And the live holder's lock is intact afterwards.
                assert json.loads(lock_path.read_text(encoding="utf-8"))["pid"] == os.getpid()
        finally:
            engine_lock.release()

    def test_lock_released_even_when_body_raises(self, lock_path):
        with pytest.raises(ValueError):
            with engine_lock.engine_lock() as taken:
                assert taken is True
                raise ValueError("leg blew up")
        assert not lock_path.exists()


class TestHolder:
    def test_holder_none_when_free(self, lock_path):
        assert engine_lock.holder() is None

    def test_holder_reports_alive_flag(self, lock_path):
        engine_lock.acquire()
        try:
            info = engine_lock.holder()
            assert info["pid"] == os.getpid()
            assert info["alive"] is True
        finally:
            engine_lock.release()


class TestMutualExclusionAcrossProcesses:
    """The actual guarantee: two live processes, exactly one winner."""

    def test_contender_is_refused_while_holder_has_it(self, lock_path):
        ctx = multiprocessing.get_context("spawn")
        acquired = ctx.Event()
        release = ctx.Event()
        queue = ctx.Queue()

        holder = ctx.Process(
            target=_hold_until_released, args=(str(lock_path), acquired, release))
        holder.start()
        try:
            contender = ctx.Process(
                target=_contend_for_lock, args=(str(lock_path), acquired, queue))
            contender.start()
            contender.join(timeout=60)
            outcome = queue.get(timeout=30)
            assert outcome == "busy", (
                "the second engine was allowed to run while the first "
                "still held the lock -- this is the 2026-10-03 incident")
        finally:
            release.set()
            holder.join(timeout=30)
            contender.join(timeout=30)

    def test_lock_is_reusable_after_the_holder_exits(self, lock_path):
        """The crash case must not wedge the next round."""
        ctx = multiprocessing.get_context("spawn")
        acquired = ctx.Event()
        release = ctx.Event()
        holder = ctx.Process(
            target=_hold_until_released, args=(str(lock_path), acquired, release))
        holder.start()
        try:
            assert acquired.wait(timeout=30)
        finally:
            release.set()
            holder.join(timeout=30)
        # Holder is gone but its lock file is on disk. Either we take it
        # over as stale, or the process never exited. Both must not
        # raise EngineBusy.
        assert engine_lock.acquire() is True
        assert json.loads(lock_path.read_text(encoding="utf-8"))["pid"] == os.getpid()
        engine_lock.release()


class TestMachineGuard:
    """The guard the engine itself takes, on every entry point.

    2026-10-03: only `tools/run_round_legs.py` took the lock, so a
    round started any other way walked straight past it -- which is
    the double round this module exists to stop. A lock only guards the
    paths that take it, and `BacktestRunner.run` is the one path every
    engine goes through.

    Nesting is resolved by RECOGNISING our own pid, not by making
    acquire() re-entrant. A re-entrant acquire() was tried and reverted:
    the depth counter is process-global, leaks between tests, and a
    stale depth silently hands the whole session the machine. Failing
    a second acquire() is the safe direction to fail.
    """

    def test_acquire_still_refuses_itself(self, lock_path):
        # Pinned on purpose: the non-re-entrant contract is what makes
        # a leak above detectable instead of invisible.
        engine_lock.acquire()
        try:
            with pytest.raises(EngineBusy):
                engine_lock.acquire()
        finally:
            engine_lock.release()

    def test_held_by_us_recognises_our_own_lock(self, lock_path):
        assert engine_lock.held_by_us() is False
        engine_lock.acquire()
        try:
            assert engine_lock.held_by_us() is True
        finally:
            engine_lock.release()
        assert engine_lock.held_by_us() is False

    def test_guard_is_a_passthrough_when_we_already_hold_it(self, lock_path):
        with engine_lock.engine_lock() as taken:
            assert taken is True
            with engine_lock.machine_guard():
                # Still held, and still ours: the guard must neither
                # raise against our own pid nor release on the way out.
                assert engine_lock.held_by_us() is True
            assert lock_path.exists()
        assert not lock_path.exists()

    def test_guard_refuses_while_another_engine_holds_it(
        self, lock_path, monkeypatch
    ):
        monkeypatch.setattr(engine_lock, "_under_pytest", lambda: False)
        # A lock file naming a pid that is provably alive and is NOT us
        # is hard to fake from inside the process, so use a live child.
        code = (
            "import time,sys;"
            "from pathlib import Path;"
            "import json,os;"
            "Path(sys.argv[1]).write_text(json.dumps("
            "{'pid': os.getpid(), 'host': __import__('socket').gethostname()}),"
            "encoding='utf-8');"
            "print(os.getpid(), flush=True);"
            "time.sleep(20)"
        )
        holder = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-c", code, str(lock_path)],
            stdout=subprocess.PIPE, text=True,
        )
        try:
            holder_pid = int(holder.stdout.readline().strip())
            deadline = time.monotonic() + 15
            while not lock_path.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            assert lock_path.exists(), "child never wrote the lock"
            with pytest.raises(EngineBusy):
                with engine_lock.machine_guard():
                    pass
            # And it must not evict the live holder on its way out.
            assert json.loads(lock_path.read_text(encoding="utf-8"))["pid"] == holder_pid
            assert engine_lock.pid_alive(holder_pid) is True
        finally:
            holder.kill()
            holder.wait(timeout=15)

    def test_exempt_under_pytest(self, lock_path, monkeypatch):
        monkeypatch.setattr(engine_lock, "_under_pytest", lambda: True)
        with engine_lock.machine_guard() as taken:
            assert taken is True
            assert not lock_path.exists()

    def test_under_pytest_is_true_here(self):
        # If this ever goes false the gating sweep starts fighting a
        # real round for the machine lock, and the round is the one
        # that stalls.
        assert engine_lock._under_pytest() is True

    def test_backtest_runner_run_takes_the_guard(self):
        source = inspect.getsource(backtest_runner.BacktestRunner.run)
        assert "machine_guard()" in source, (
            "BacktestRunner.run is the one path every engine goes "
            "through; without the guard the lock is bypassable again"
        )
