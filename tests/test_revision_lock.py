"""The revision lock, driven the way a launcher would drive it.

`tests/revision_guard.py` already proves this idea for pytest. These
cover the part that had none: a `tools/*.py` audit run straight from
the command line, which the session hooks cannot reach.

Every test here is written so that it FAILS if the lock stops
detecting an edit. A lock that reports "STABLE" no matter what is worse
than no lock, because it converts a race into a false measurement.
"""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from core import revision_lock as rl


def _mini_root(tmp_path):
    """A tiny tree with the same shape the real one has."""
    for name in ("core", "decision", "tools", "tests"):
        (tmp_path / name).mkdir()
    (tmp_path / "core" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "decision" / "engine.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "tools" / "audit.py").write_text("print('hi')\n", encoding="utf-8")
    (tmp_path / "tests" / "test_a.py").write_text("", encoding="utf-8")
    return tmp_path


class TestFingerprint:
    def test_it_covers_every_source_directory(self, tmp_path):
        root = _mini_root(tmp_path)
        prints = rl.fingerprint(root)
        assert set(prints) == {
            "core/__init__.py",
            "decision/engine.py",
            "tools/audit.py",
            "tests/test_a.py",
        }, "a source directory was skipped, so an edit there is invisible"

    def test_a_non_python_file_is_not_part_of_the_revision(self, tmp_path):
        """Source defines the revision. Data and caches do not: backtests
        and scans write there constantly, and counting them would make
        every run look like a concurrent edit."""
        root = _mini_root(tmp_path)
        (root / "tools" / "notes.md").write_text("doc\n", encoding="utf-8")
        (root / "decision" / "__pycache__").mkdir()
        (root / "decision" / "__pycache__" / "x.pyc").write_bytes(b"\x00")
        prints = rl.fingerprint(root)
        assert "tools/notes.md" not in prints
        assert not any("__pycache__" in k for k in prints)

    def test_data_writes_never_move_the_revision(self, tmp_path):
        root = _mini_root(tmp_path)
        before = rl.fingerprint(root)
        data = root / "data"
        data.mkdir()
        (data / "candles.json").write_text("[1,2,3]", encoding="utf-8")
        assert rl.fingerprint(root) == before


class TestDiff:
    def test_an_unchanged_tree_has_no_diff(self, tmp_path):
        root = _mini_root(tmp_path)
        prints = rl.fingerprint(root)
        assert rl.diff(prints, rl.fingerprint(root)) == []

    def test_a_modified_file_is_caught(self, tmp_path):
        root = _mini_root(tmp_path)
        before = rl.fingerprint(root)
        target = root / "decision" / "engine.py"
        target.write_text("x = 2\n" * 40, encoding="utf-8")  # differs in size
        assert rl.diff(before, rl.fingerprint(root)) == [
            "decision/engine.py"
        ]

    def test_an_added_and_a_removed_file_are_both_caught(self, tmp_path):
        root = _mini_root(tmp_path)
        before = rl.fingerprint(root)
        (root / "tools" / "new.py").write_text("", encoding="utf-8")
        (root / "tests" / "test_a.py").unlink()
        assert rl.diff(before, rl.fingerprint(root)) == [
            "tests/test_a.py", "tools/new.py",
        ]


class TestLock:
    def test_a_quiet_run_is_reported_stable(self, tmp_path):
        root = _mini_root(tmp_path)
        with rl.revision_lock("audit", root=root) as lock:
            pass
        verdict = lock.verdict()
        assert verdict["spans_revisions"] is False
        assert verdict["changed_files"] == []
        assert "STABLE" in "\n".join(lock.report())

    def test_an_edit_during_the_run_is_caught(self, tmp_path):
        """THE point of the module. Without this the audit's numbers
        describe two different trees and neither."""
        root = _mini_root(tmp_path)
        with rl.revision_lock("audit", root=root) as lock:
            (root / "decision" / "engine.py").write_text(
                "y = 99\n" * 50, encoding="utf-8"
            )
        verdict = lock.verdict()
        assert verdict["spans_revisions"] is True, (
            "an edit during the run went unreported; this output is now "
            "being passed off as evidence about one revision"
        )
        assert "decision/engine.py" in verdict["changed_files"]

    def test_a_same_size_edit_is_still_caught(self, tmp_path):
        """mtime_ns is what catches this. A size-only fingerprint would
        call it stable, and it is the likeliest shape of a real edit.

        The write happens INSIDE the lock's window, which is the only
        place a concurrent edit can occur."""
        root = _mini_root(tmp_path)
        target = root / "decision" / "engine.py"
        original = "x = 1\n"
        same_size = "z = 3\n"
        assert len(original) == len(same_size), (
            "fixture no longer holds size constant; this test would then "
            "be passing for the wrong reason"
        )
        with rl.revision_lock("audit", root=root) as lock:
            target.write_text(same_size, encoding="utf-8")
        assert lock.verdict()["spans_revisions"] is True, (
            "an edit that preserved file size went undetected"
        )

    def test_an_edit_before_the_lock_started_is_not_blamed_on_it(self, tmp_path):
        """The inverse, and the reason the window is bounded: work that
        landed before the run is part of the revision the run tested,
        not a race it has to excuse."""
        root = _mini_root(tmp_path)
        (root / "decision" / "engine.py").write_text(
            "already here\n" * 9, encoding="utf-8"
        )
        with rl.revision_lock("audit", root=root) as lock:
            pass
        assert lock.verdict()["spans_revisions"] is False

    def test_finish_is_idempotent(self, tmp_path):
        """`finish()` runs in `__exit__` AND again from `report()`; a
        second fingerprint would re-read the tree and could report a
        different revision than the one the run used."""
        root = _mini_root(tmp_path)
        lock = rl.revision_lock("audit", root=root)
        lock.start()
        first = lock.finish()
        (root / "decision" / "engine.py").write_text("w = 4\n" * 9,
                                                     encoding="utf-8")
        assert lock.finish() == first, (
            "finish() re-read the tree, so the verdict describes edits "
            "made after the run rather than during it"
        )

    def test_the_block_records_its_verdict_before_returning(self, tmp_path):
        """`__exit__` must finish the lock, not leave it to a later lazy
        call.

        This is the difference that a mutation exposed: with finish()
        deferred, `verdict()` re-reads the tree LATER and reports edits
        made after the run as if they happened during it -- blaming a
        run for work that came after it. So the assertion is about the
        verdict being sealed at exit, which is observable only through
        an edit made afterwards.
        """
        root = _mini_root(tmp_path)
        with rl.revision_lock("audit", root=root) as lock:
            pass
        # An edit that lands AFTER the run must not be reported as one
        # that happened during it.
        (root / "decision" / "engine.py").write_text(
            "later = 1\n" * 11, encoding="utf-8"
        )
        assert lock.verdict()["spans_revisions"] is False, (
            "the lock was still open when verdict() was read, so it "
            "re-read the tree and attributed a post-run edit to the run"
        )

    def test_it_never_suppresses_the_callers_exception(self, tmp_path):
        """A lock that swallowed the crash would hide the most
        important thing the command can report."""
        root = _mini_root(tmp_path)
        with pytest.raises(RuntimeError):
            with rl.revision_lock("audit", root=root):
                raise RuntimeError("the audit blew up")

    def test_the_verdict_survives_sys_exit(self, tmp_path):
        """A launcher ends in sys.exit, so a `with` block never gets to
        report. The object form is the escape hatch."""
        root = _mini_root(tmp_path)
        lock = rl.revision_lock("audit", root=root)
        lock.start()
        (root / "tools" / "audit.py").write_text("print('v2')\n",
                                                 encoding="utf-8")
        assert lock.verdict()["spans_revisions"] is True


class TestRepoRoot:
    def test_it_finds_the_project_root_from_this_file(self):
        root = rl.repo_root()
        assert (root / "core").is_dir()
        assert (root / "tests").is_dir()
        assert (root / "core" / "revision_lock.py").is_file()

    def test_it_works_from_a_nested_directory(self):
        root = rl.repo_root(rl.Path(rl.__file__).parent / "sub" / "deeper")
        assert (root / "core").is_dir()


class TestDecorator:
    def test_the_tools_exit_code_is_returned_untouched(self, tmp_path):
        """The lock annotates output. If it ever decided an exit code it
        could mask a failing audit, which is the exact failure mode
        this project keeps hitting."""
        @rl.runs_under_lock("audit")
        def failing():
            print("ran")
            return 3

        assert failing() == 3

    def test_the_verdict_is_printed_even_when_the_body_raises(
        self, tmp_path, capsys
    ):
        @rl.runs_under_lock("audit")
        def boom():
            raise ValueError("nope")

        with pytest.raises(ValueError):
            boom()
        assert "REVISION INTEGRITY" in capsys.readouterr().out


class TestInARealSubprocess:
    def test_a_launcher_outside_pytest_gets_the_verdict(self, tmp_path):
        """The gap this module exists to close: revision_guard's hooks
        fire on a pytest session, so a tools/ script run directly gets
        nothing. Here a real script, in a real process, edits a file
        mid-run and is caught."""
        root = _mini_root(tmp_path)
        (root / "core" / "revision_lock.py").write_text(
            rl.Path(rl.__file__).read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        (root / "tools" / "audit.py").write_text(textwrap.dedent("""
            import pathlib, sys
            sys.path.insert(0, ".")
            from core.revision_lock import revision_lock

            def main():
                lock = revision_lock("audit")
                lock.start()
                pathlib.Path("decision/engine.py").write_text(
                    "moved = 1\\n" * 30, encoding="utf-8"
                )
                for line in lock.report():
                    print(line)
                return 0

            sys.exit(main())
        """).lstrip(), encoding="utf-8")

        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "tools/audit.py"],
            cwd=str(root), capture_output=True, text=True, timeout=120,
            env=env,
        )
        assert proc.returncode == 0, proc.stderr
        assert "REVISION INTEGRITY" in proc.stdout
        assert "CHANGED during the run" in proc.stdout, (
            "a real subprocess edited a file mid-run and the lock called "
            "it stable"
        )
        assert "decision/engine.py" in proc.stdout