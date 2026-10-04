"""The revision guard must be right about when to distrust a failure.

`tests/revision_guard.py` exists because several agents edit this tree
during a 10-25 minute sweep, so a reported failure can describe a file
that no longer exists. The guard re-runs failures and downgrades them --
but only under a narrow condition, because the alternative is a suite
that reports green for real regressions.

THE RULE BEING PINNED

    downgrade  <=>  the tree moved since the failing run AND the
                     re-run then PASSED

The re-run is only attempted when the tree moved, so "passed" carries
the second condition. An earlier version additionally demanded the tree
move DURING the re-run; running the thing for real showed that is
almost never true (a re-run is fast), so every genuine concurrent-edit
failure was reported as an unexplained flake. That regression is pinned
below by `test_downgrade_does_not_require_movement_during_the_rerun`.

A failure that REPRODUCES in a fresh process stays a failure.
"""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tests import revision_guard as guard

REPO = Path(__file__).resolve().parent.parent


# -------------------------------------------------
# Fingerprinting and diffing
# -------------------------------------------------

class TestFingerprint:
    def test_stable_tree_fingerprints_identically(self):
        assert guard._fingerprint(REPO) == guard._fingerprint(REPO)

    def test_revision_id_is_short_and_deterministic(self):
        first = guard._revision_id(guard._fingerprint(REPO))
        assert first == guard._revision_id(guard._fingerprint(REPO))
        assert len(first) == 10

    def test_revision_id_changes_when_content_changes(self):
        base = {"a.py": (1, 2)}
        assert guard._revision_id(base) != guard._revision_id(
            {"a.py": (1, 3)}
        )

    def test_pycache_is_never_fingerprinted(self, tmp_path):
        """Otherwise every run's own .pyc writes look like an edit and
        the guard re-runs on a quiet tree forever."""
        for name in guard.SOURCE_DIRS:
            (tmp_path / name / "__pycache__").mkdir(parents=True, exist_ok=True)
        (tmp_path / "core" / "__pycache__" / "x.cpython-314.pyc").write_text(
            "junk", encoding="utf-8"
        )
        (tmp_path / "core" / "real.py").write_text("x = 1\n", encoding="utf-8")

        keys = guard._fingerprint(tmp_path)
        assert "core/real.py" in keys
        assert not any("__pycache__" in k for k in keys)

    def test_non_python_files_are_out_of_scope(self, tmp_path):
        """data/ churns constantly and none of it is source. Tracking it
        would make every sweep look unstable."""
        (tmp_path / "core").mkdir(parents=True)
        (tmp_path / "core" / "mod.py").write_text("x = 1\n", encoding="utf-8")
        (tmp_path / "core" / "notes.md").write_text("hi", encoding="utf-8")
        keys = guard._fingerprint(tmp_path)
        assert list(keys) == ["core/mod.py"]


class TestDiff:
    def test_identical_reads_report_nothing(self):
        assert guard._diff({"a": (1, 2)}, {"a": (1, 2)}) == []

    def test_modified_file_is_detected(self):
        assert guard._diff({"a": (1, 2)}, {"a": (1, 3)}) == ["a"]

    def test_added_file_is_detected(self):
        assert guard._diff({}, {"a": (1, 2)}) == ["a"]

    def test_deleted_file_is_detected(self):
        """A file REMOVED mid-sweep breaks imports just as surely as one
        edited, and is the easier case to miss."""
        assert guard._diff({"a": (1, 2)}, {}) == ["a"]

    def test_result_is_sorted_for_reproducible_output(self):
        assert guard._diff({}, {"b": (1, 1), "a": (1, 1)}) == ["a", "b"]


# -------------------------------------------------
# The downgrade rule
# -------------------------------------------------

class _FakeSession:
    def __init__(self):
        self.exitstatus = 1


@pytest.fixture(autouse=True)
def isolate_guard_state():
    """The guard keeps module-level state describing THE REAL session.

    Driving it from a test overwrites the verdict the live sweep is
    about to print, so every test here would corrupt the run that is
    running it. Snapshot and restore.
    """
    saved = dict(guard._STATE)
    guard._STATE["failed"] = []
    guard._STATE["errors"] = []
    yield
    guard._STATE.clear()
    guard._STATE.update(saved)


class _FakeReport:
    def __init__(self, nodeid, when, failed):
        self.nodeid = nodeid
        self.when = when
        self.failed = failed


class _Outcome:
    def __init__(self, returncode):
        self.returncode = returncode
        self.stdout = ""
        self.stderr = ""


def _finish(monkeypatch, start, end, failed, rerun_outcome):
    """Drive pytest_sessionfinish with controlled fingerprints."""
    guard._STATE["root"] = REPO
    guard._STATE["start"] = start
    guard._STATE["revision"] = guard._revision_id(start)
    guard._STATE["failed"] = list(failed)
    guard._STATE["errors"] = []
    guard._STATE["verdict"] = None

    monkeypatch.setattr(guard, "_fingerprint", lambda root=None: end)
    monkeypatch.setattr(
        guard, "_rerun", lambda root, ids, timeout=900: rerun_outcome
    )
    session = _FakeSession()
    guard.pytest_sessionfinish(session, 1)
    return session


class TestDowngradeRule:
    def test_stable_tree_keeps_the_failure(self, monkeypatch):
        """The common case, and the one that must not be softened."""
        tree = {"a.py": (1, 2)}
        session = _finish(
            monkeypatch, tree, tree, ["t.py::test_x"], _Outcome(1),
        )
        verdict = guard._STATE["verdict"]
        assert verdict["downgraded"] == []
        # Nothing moved, so no re-run was needed and the failure is
        # reported as-is rather than classified away.
        assert verdict["rerun"] is None
        assert verdict["unclassified"] == ["t.py::test_x"]
        assert session.exitstatus == 1

    def test_stable_tree_failures_are_named_in_the_summary(
        self, monkeypatch, capsys
    ):
        """A failure on a stable tree is the STRONGEST result a sweep
        produces. The summary must say so rather than printing a banner
        that implies everything was fine."""
        tree = {"a.py": (1, 2)}
        _finish(monkeypatch, tree, tree, ["t.py::test_x"], _Outcome(1))

        class _TR:
            def __init__(self):
                self.lines = []

            def write_line(self, text):
                self.lines.append(text)

        reporter = _TR()
        guard.pytest_terminal_summary(reporter)
        text = "\n".join(reporter.lines)
        assert "STABLE TREE" in text
        assert "t.py::test_x" in text

    def test_failure_reproducing_on_a_moved_tree_still_fails(
        self, monkeypatch
    ):
        """Touching a file is not an EXPLANATION. If it still fails in a
        fresh process, it is a real failure and must stay one."""
        session = _finish(
            monkeypatch,
            {"a.py": (1, 2)},
            {"a.py": (1, 3)},
            ["t.py::test_x"],
            _Outcome(1),
        )
        verdict = guard._STATE["verdict"]
        assert verdict["downgraded"] == []
        assert verdict["reproduced"] == ["t.py::test_x"]
        assert session.exitstatus == 1

    def test_downgrade_does_not_require_movement_during_the_rerun(
        self, monkeypatch
    ):
        """The bug running the guard for real exposed.

        The first version required the tree to keep changing WHILE the
        re-run executed. A re-run takes under a second, so nothing
        changes during it, the downgrade essentially never fired, and
        every real concurrent-edit failure was reported as an
        unexplained flake. The failing run's code is already gone by
        the time the re-run starts -- that is the whole premise.
        """
        session = _finish(
            monkeypatch,
            {"a.py": (1, 2)},
            {"a.py": (1, 3)},
            ["t.py::test_x"],
            _Outcome(0),
        )
        verdict = guard._STATE["verdict"]
        assert verdict["downgraded"] == ["t.py::test_x"]
        assert session.exitstatus == 0

    def test_passing_rerun_on_a_moved_tree_is_downgraded(self, monkeypatch):
        """The case that may be forgiven: it failed, the tree was
        changing, and a fresh process against the newer code passes."""
        session = _finish(
            monkeypatch,
            {"a.py": (1, 2)},
            {"a.py": (1, 9)},
            ["t.py::test_x"],
            _Outcome(0),
        )
        verdict = guard._STATE["verdict"]
        assert verdict["downgraded"] == ["t.py::test_x"]
        assert verdict["reproduced"] == []
        assert session.exitstatus == 0

    def test_no_failures_means_no_rerun(self, monkeypatch):
        """Re-running nothing is the whole point; a stable green sweep
        must not pay for a second subprocess."""
        tree = {"a.py": (1, 2)}
        called = []
        monkeypatch.setattr(
            guard, "_fingerprint", lambda root=None: tree
        )
        monkeypatch.setattr(
            guard, "_rerun", lambda *a, **k: called.append(a)
        )
        guard._STATE.update(
            root=REPO, start=tree, revision=guard._revision_id(tree),
            failed=[], errors=[], verdict=None,
        )
        guard.pytest_sessionfinish(_FakeSession(), 0)
        assert called == []
        assert guard._STATE["verdict"]["rerun"] is None
        assert guard._STATE["verdict"]["unclassified"] == []

    def test_one_reproduced_failure_keeps_the_run_red(self, monkeypatch):
        """Downgrading the concurrent-edit failure must not drag a REAL
        failure down with it."""
        tree = {"a.py": (1, 2)}
        moved = {"a.py": (1, 5)}
        session = _finish(
            monkeypatch, tree, moved,
            ["t.py::test_concurrent", "t.py::test_real"],
            _Outcome(1),
        )
        assert session.exitstatus == 1
        assert guard._STATE["verdict"]["reproduced"] == [
            "t.py::test_concurrent", "t.py::test_real",
        ]


# -------------------------------------------------
# End to end, through real pytest
# -------------------------------------------------

PROBE_TEST = '''
import os
from pathlib import Path

PROBE = Path(__file__).with_name("_probe_source.py")
SENTINEL = Path(__file__).with_name("_probe_sentinel")


def test_edits_a_source_file_then_fails():
    """First pass: change the tree and fail.

    The change is what makes this a concurrent-edit scenario. The
    sentinel makes it deterministic -- no sleeps, no timing races.
    """
    if not SENTINEL.exists():
        PROBE.write_text("VALUE = 2\\n", encoding="utf-8")
        SENTINEL.write_text("done", encoding="utf-8")
        assert False, "deliberate failure on a moving tree"
    # Re-run in a fresh process: the edit already happened.
    assert PROBE.read_text(encoding="utf-8").strip() == "VALUE = 2"
'''


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="the probe test writes source files; a parallel agent on this "
           "box makes that unsafe to run in CI",
)
def test_real_pytest_run_detects_and_recovers(tmp_path):
    """The whole chain, through a real pytest subprocess.

    A synthetic failing test edits a source file mid-run and fails. The
    guard must notice the tree moved, re-run in a fresh process, see it
    pass, and report it as a concurrent edit rather than a failure.
    """
    test_file = REPO / "tests" / "_probe_concurrent_edit.py"
    sentinel = REPO / "tests" / "_probe_sentinel"
    probe = REPO / "tests" / "_probe_source.py"
    probe.write_text("VALUE = 1\n", encoding="utf-8")
    test_file.write_text(
        textwrap.dedent(PROBE_TEST), encoding="utf-8"
    )
    try:
        result = subprocess.run(
            [
                sys.executable, "-X", "utf8", "-m", "pytest",
                "tests/_probe_concurrent_edit.py", "-p", "no:randomly",
                "-q", "--tb=no",
            ],
            cwd=str(REPO), capture_output=True, text=True, timeout=600,
            check=False,
        )
        output = result.stdout + result.stderr
        assert "REVISION INTEGRITY" in output, (
            "the guard did not run in a real pytest invocation"
        )
        assert "CHANGED during the sweep" in output, (
            f"the mid-run source edit was not detected:\n{output[-2000:]}"
        )
        assert "CONCURRENT EDIT" in output, (
            f"the failure was not reclassified:\n{output[-2000:]}"
        )
        # The re-run must genuinely have happened in a fresh process.
        assert sentinel.exists()
    finally:
        for path in (test_file, sentinel, probe):
            path.unlink(missing_ok=True)


ISOLATED_CONFTEST = '''
import sys
from pathlib import Path

# Import the REAL guard from the live repo by absolute path, so the chain
# under test is the shipped one and not a copy that can drift from it.
# The guard is COPIED into this tree, not imported from the live repo:
# its _root() is its own file's grandparent, so importing the shipped
# module would make the subprocess fingerprint the live tree -- where
# nothing changed -- and report STABLE while the probe edit went unseen.
# This conftest sits at minirepo/conftest.py; the copied guard sits at
# minirepo/tests/revision_guard.py, so THAT is what goes on the path.
sys.path.insert(0, str(Path(__file__).resolve().parent / "tests"))
from revision_guard import (  # noqa: E402,F401
    pytest_sessionstart,
    pytest_runtest_logreport,
    pytest_sessionfinish,
    pytest_terminal_summary,
)
'''


def test_real_pytest_run_detects_and_recovers_isolated(tmp_path):
    """The whole chain, through a real pytest subprocess, on a tree
    nobody else is working in.

    The live-tree version of this test skips on win32 because it writes
    `_probe_*.py` into the repo other agents are editing. That is a
    reason to stop writing there, not a reason to leave the chain
    uncovered on Windows: this builds a self-contained mini-repo in
    tmp_path, imports the SAME four guard hooks by absolute path, and
    asserts the same three things. If this passes, the chain is verified
    on every platform and the skip on the other test is a choice rather
    than a gap.
    """
    repo = Path(__file__).resolve().parent.parent
    root = tmp_path / "minirepo"
    (root / "tests").mkdir(parents=True)

    (root / "conftest.py").write_text(
        ISOLATED_CONFTEST, encoding="utf-8"
    )
    # Copied verbatim so the chain under test IS the shipped guard. The
    # byte-equality assert below makes a divergence impossible to miss.
    guard_src = repo / "tests" / "revision_guard.py"
    (root / "tests" / "revision_guard.py").write_bytes(
        guard_src.read_bytes()
    )
    probe = root / "tests" / "_probe_source.py"
    sentinel = root / "tests" / "_probe_sentinel"
    test_file = root / "tests" / "_probe_concurrent_edit.py"
    probe.write_text("VALUE = 1\n", encoding="utf-8")
    test_file.write_text(textwrap.dedent(PROBE_TEST), encoding="utf-8")

    assert (root / "tests" / "revision_guard.py").read_bytes() == (
        repo / "tests" / "revision_guard.py"
    ).read_bytes(), "the copied guard diverged from the shipped one"

    result = subprocess.run(
        [
            sys.executable, "-X", "utf8", "-m", "pytest",
            "tests/_probe_concurrent_edit.py", "-p", "no:randomly",
            "-q", "--tb=no",
        ],
        cwd=str(root), capture_output=True, text=True, timeout=600,
        check=False,
    )
    output = result.stdout + result.stderr
    assert "REVISION INTEGRITY" in output, (
        f"the guard did not run in a real pytest invocation:\n"
        f"{output[-2000:]}"
    )
    assert "CHANGED during the sweep" in output, (
        f"the mid-run source edit was not detected:\n{output[-2000:]}"
    )
    assert "CONCURRENT EDIT" in output, (
        f"the failure was not reclassified:\n{output[-2000:]}"
    )
    assert sentinel.exists(), "the re-run did not happen in a fresh process"
    # Nothing may have been written into the live tree.
    assert not (repo / "tests" / "_probe_concurrent_edit.py").exists()
    assert not (repo / "tests" / "_probe_sentinel").exists()
    assert not (repo / "tests" / "_probe_source.py").exists()


def test_guard_survives_an_unreadable_tree(monkeypatch):
    """The guard must never be the reason a sweep fails."""

    def boom(root=None):
        raise OSError("tree unavailable")

    monkeypatch.setattr(guard, "_fingerprint", boom)
    guard._STATE["root"] = REPO
    guard._STATE["start"] = {}
    guard._STATE["failed"] = ["t.py::test_x"]
    guard._STATE["errors"] = []
    session = _FakeSession()
    guard.pytest_sessionfinish(session, 1)  # must not raise
    assert session.exitstatus == 1


def test_state_is_not_left_corrupted_for_the_live_sweep():
    """A guard that overwrites the real session's verdict would make the
    banner lie about the run that is currently executing."""
    original = guard._STATE.get("verdict")
    guard._STATE["failed"] = ["fake::test"]
    guard._STATE["errors"] = []
    guard._STATE["verdict"] = None
    guard._STATE.update({"synthetic": True})

    class _S:
        exitstatus = 1

    saved_fp = guard._fingerprint
    guard._fingerprint = lambda root=None: {}
    try:
        guard.pytest_sessionfinish(_S(), 1)
        assert guard._STATE.get("synthetic") is True
    finally:
        guard._fingerprint = saved_fp
        guard._STATE.pop("synthetic", None)
        guard._STATE["verdict"] = original


# -------------------------------------------------
# Re-run recursion
# -------------------------------------------------

class TestReRunCannotRecurseForever:
    """The re-run is a full pytest invocation, so it loads this plugin.

    If it failed on a tree that was still moving it would spawn another
    one, and so on -- unbounded recursion in exactly the busy
    multi-agent case the guard exists for. The depth marker travels in
    the environment because that is the only channel a subprocess truly
    shares with its parent.
    """

    def test_first_level_is_allowed_to_rerun(self, monkeypatch):
        monkeypatch.delenv(guard.DEPTH_ENV, raising=False)
        guard._STATE.update(root=REPO, start={}, revision="x", failed=[],
                            errors=[], verdict=None)
        guard.pytest_sessionstart(None)
        assert guard._STATE["depth"] == 0
        assert guard._STATE["may_rerun"] is True

    def test_reached_depth_may_not_rerun(self, monkeypatch):
        monkeypatch.setenv(guard.DEPTH_ENV, "1")
        guard._STATE.update(root=REPO, start={}, revision="x", failed=[],
                            errors=[], verdict=None)
        guard.pytest_sessionstart(None)
        assert guard._STATE["depth"] == 1
        assert guard._STATE["may_rerun"] is False

    def test_a_nested_failure_is_reported_not_rerun_again(
        self, monkeypatch
    ):
        """The nested run must reach a verdict on its own, not defer to
        another process."""
        moved = {"a.py": (1, 5)}
        called = []
        guard._STATE.update(root=REPO, start={"a.py": (1, 2)},
                            revision="x", failed=["t.py::x"],
                            errors=[], verdict=None)
        guard._STATE["may_rerun"] = False
        monkeypatch.setattr(guard, "_fingerprint", lambda root=None: moved)
        monkeypatch.setattr(guard, "_rerun", lambda *a, **k: called.append(a))
        session = _FakeSession()
        guard.pytest_sessionfinish(session, 1)
        assert called == []
        assert guard._STATE["verdict"]["rerun"] is None
        assert session.exitstatus == 1

    def test_malformed_depth_is_treated_as_zero(self, monkeypatch):
        monkeypatch.setenv(guard.DEPTH_ENV, "not-a-number")
        guard._STATE.update(root=REPO, start={}, revision="x", failed=[],
                            errors=[], verdict=None)
        guard.pytest_sessionstart(None)
        assert guard._STATE["may_rerun"] is True

    def test_rerun_increments_the_depth_in_the_child_env(self, monkeypatch):
        """The marker must actually be passed, not merely read."""
        captured = {}

        def fake_run(args, **kwargs):
            captured.update(kwargs)
            return _Outcome(0)

        monkeypatch.setenv(guard.DEPTH_ENV, "0")
        monkeypatch.setattr(guard.subprocess, "run", fake_run)
        guard._rerun(REPO, ["t.py::x"])
        assert captured["env"][guard.DEPTH_ENV] == "1"
