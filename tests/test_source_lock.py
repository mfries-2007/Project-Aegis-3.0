"""Behavioural tests for the concurrent-agent write-lock convention.

The lock's whole value is that a SECOND holder is refused. Everything
else -- the pid payload, the hashing, the CLI -- is bookkeeping in
service of that, so the tests below drive the real filesystem rather
than a mock: a lock that only works against a stubbed `exists()` is
exactly the kind of lock that fails on the day it matters.
"""

import json
import os
import subprocess
import sys

import pytest

from core import source_lock
from core.source_lock import (
    SourceBusy,
    acquire,
    active_locks,
    clear_stale,
    edit_lock,
    held,
    held_by_us,
    holder,
    lock_path,
    release,
)


@pytest.fixture(autouse=True)
def isolated_locks(tmp_path, monkeypatch):
    """Point LOCK_DIR at tmp_path so tests never touch the real locks."""
    monkeypatch.setattr(source_lock, "LOCK_DIR", tmp_path / "locks")
    yield


@pytest.fixture
def other_agent():
    """A genuinely live process that is NOT us.

    Simulating "another agent" with our own pid does not work: acquire()
    treats our own pid as re-entrant by design, so the test would prove
    nothing. This starts a real sleeping process so the exclusion is
    exercised against a live foreign holder, which is the whole point.
    """
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
    )
    try:
        yield proc.pid
    finally:
        proc.kill()
        proc.wait(timeout=10)


def _fake_lock(path, pid):
    """Write a lock file as if `pid` had claimed it."""
    lock = lock_path(path)
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(
        json.dumps({"pid": pid, "host": "elsewhere",
                    "path": path, "acquired_iso": "2026-10-04 00:00:00"}),
        encoding="utf-8",
    )
    return lock


class TestExclusion:
    """The one property that matters."""

    def test_second_holder_is_refused(self, other_agent):
        """A live foreign holder must block us."""
        target = "decision/decision_engine.py"
        _fake_lock(target, other_agent)
        with pytest.raises(SourceBusy):
            acquire(target)

    def test_lock_actually_blocks_the_other_agent(self, other_agent):
        """The mirror image: THEY hold it, so WE are the interloper."""
        _fake_lock("indicators/numpy_engine.py", other_agent)
        assert held("indicators/numpy_engine.py")
        with pytest.raises(SourceBusy):
            with edit_lock("indicators/numpy_engine.py"):
                pass

    def test_busy_message_names_the_file_and_the_holder(self, other_agent):
        target = "indicators/numpy_engine.py"
        _fake_lock(target, other_agent)
        with pytest.raises(SourceBusy) as caught:
            acquire(target)
        message = str(caught.value)
        assert "numpy_engine.py" in message
        assert str(other_agent) in message

    def test_different_files_do_not_block_each_other(self):
        """Serialising all editing would defeat multi-agent work."""
        with edit_lock("decision/decision_engine.py"):
            with edit_lock("indicators/numpy_engine.py"):
                assert held("decision/decision_engine.py")
                assert held("indicators/numpy_engine.py")

    def test_the_lock_survives_the_block(self):
        with edit_lock("config/instruments.py"):
            assert lock_path("config/instruments.py").exists()
        assert not lock_path("config/instruments.py").exists()


class TestStaleRecovery:
    """A crashed agent must not block the next one."""

    def test_dead_holder_is_taken_over(self):
        target = "decision/decision_engine.py"
        # A pid the OS cannot have: large enough to be provably absent.
        _fake_lock(target, 2 ** 31 - 1)
        acquire(target)  # must NOT raise
        assert held_by_us(target)
        release(target)

    def test_dead_holder_is_actually_replaced_not_just_allowed(self):
        target = "indicators/numpy_engine.py"
        lock = _fake_lock(target, 2 ** 31 - 1)
        acquire(target)
        try:
            assert json.loads(lock.read_text(encoding="utf-8"))["pid"] \
                == os.getpid()
        finally:
            release(target)

    def test_unparseable_holder_is_treated_as_ALIVE(self):
        """A truncated lock must not silently evict a live agent.

        This is the asymmetry inherited from core.engine_lock: unknown
        reads as alive, so the worst case is waiting rather than two
        agents editing at once.
        """
        target = "decision/decision_engine.py"
        lock = lock_path(target)
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text("{ this is not json", encoding="utf-8")
        with pytest.raises(SourceBusy):
            acquire(target)
        assert lock.exists(), "an unknown holder must not be evicted"


class TestReentrancy:
    def test_same_process_can_reacquire(self):
        target = "config/instruments.py"
        with edit_lock(target):
            acquire(target)  # nested, must not deadlock
            acquire(target)
        assert not held(target)

    def test_release_is_safe_when_we_hold_nothing(self):
        assert release("nothing/claimed.py") is False

    def test_release_refuses_to_drop_someone_elses_lock(self):
        target = "decision/decision_engine.py"
        _fake_lock(target, 2 ** 31 - 1)
        try:
            # Not ours; release must not delete a live agent's claim.
            assert release(target) is False
            assert lock_path(target).exists()
        finally:
            lock_path(target).unlink(missing_ok=True)


class TestPathNormalisation:
    def test_windows_and_posix_spellings_are_one_lock(self):
        """Otherwise two agents can hold 'the same file' at once."""
        a = lock_path("decision/decision_engine.py")
        b = lock_path("decision\\decision_engine.py")
        assert a == b

    def test_different_files_are_different_locks(self):
        assert lock_path("decision/decision_engine.py") != lock_path(
            "indicators/numpy_engine.py"
        )

    def test_lock_stays_inside_the_lock_directory(self):
        """A traversal path must not escape and write elsewhere."""
        resolved = lock_path("../../etc/passwd").resolve()
        root = source_lock.LOCK_DIR.resolve()
        assert resolved.parent == root, "lock escaped the lock directory"


class TestInspection:
    def test_holder_reports_the_path_and_liveness(self):
        target = "decision/decision_engine.py"
        with edit_lock(target):
            info = holder(target)
        assert info["path"] == "decision/decision_engine.py"
        assert info["alive"] is True
        assert info["pid"] == os.getpid()

    def test_holder_is_none_when_free(self):
        assert holder("free/file.py") is None

    def test_active_locks_lists_what_is_held(self):
        with edit_lock("decision/decision_engine.py"):
            paths = [entry.get("path") for entry in active_locks()]
        assert "decision/decision_engine.py" in paths

    def test_stale_locks_are_separated_from_live_ones(self):
        _fake_lock("dead/file.py", 2 ** 31 - 1)
        with edit_lock("decision/decision_engine.py"):
            stale = source_lock.stale_locks()
            assert [e.get("path") for e in stale] == ["dead/file.py"]

    def test_clear_stale_removes_only_dead_ones(self):
        dead = _fake_lock("dead/file.py", 2 ** 31 - 1)
        with edit_lock("decision/decision_engine.py"):
            cleared = clear_stale()
            assert cleared == ["dead/file.py"]
            assert not dead.exists()
            assert lock_path("decision/decision_engine.py").exists()


class TestContextManagerReleasesOnError:
    def test_exception_still_releases(self):
        """An edit that raised left the file in SOME state; the next
        agent must be able to look at it."""
        target = "decision/decision_engine.py"
        with pytest.raises(RuntimeError):
            with edit_lock(target):
                raise RuntimeError("edit failed midway")
        assert not held(target)


class TestCommandLine:
    """The CLI surface, because it is what a stuck agent reaches for."""

    def test_status_reports_no_locks_when_free(self, capsys):
        from core.source_lock import _main

        assert _main(["status"]) == 0
        assert "none held" in capsys.readouterr().out

    def test_status_names_a_held_file(self, capsys):
        from core.source_lock import _main

        with edit_lock("decision/decision_engine.py"):
            assert _main(["status"]) == 0
        out = capsys.readouterr().out
        assert "decision/decision_engine.py" in out

    def test_verify_runs_the_syntax_gate(self, capsys):
        from core.source_lock import _main

        assert _main(["verify"]) == 0
        assert "parse clean" in capsys.readouterr().out

    def test_there_is_no_take_subcommand(self):
        """A `take` that exits immediately would be a silent no-op.

        The command would claim the file, go stale on exit, and be taken
        over by the next agent -- teaching that locks do nothing.
        """
        from core.source_lock import _main

        with pytest.raises(SystemExit):
            _main(["take", "decision/decision_engine.py"])
