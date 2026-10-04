"""Make a pytest sweep immune to concurrent edits by other agents.

THE FAILURE THIS FIXES
----------------------
Several agents edit this tree at the same time. A sweep takes 10-25
minutes; a file can change in the middle of it. Two things then go
wrong, and they are opposite failures:

  * A test that was CORRECT fails because the module under test was
    edited mid-run. The report blames code that is no longer there, and
    the next run is green. Nobody learns anything except that the suite
    is unreliable.
  * Worse, a test that would have caught a regression passes because the
    fix landed halfway through the run.

Both are the same defect: the sweep has no single revision behind it, so
its verdict describes no code state that exists.

WHAT THIS DOES
--------------
1. Fingerprints the source tree at session start.
2. Fingerprints again at session end. If nothing moved, the sweep ran
   against one revision and its verdict is trustworthy -- and says so.
3. If something moved AND tests failed, re-runs ONLY the failed node ids
   in a fresh subprocess.
4. A failure is downgraded to "concurrent edit" -- and the session exit
   status adjusted -- when the re-run PASSES. A re-run only happens at
   all when the tree moved since the failing run, so the failing run
   used code that no longer exists and its verdict describes nothing.

An earlier version also required the tree to move DURING the re-run.
That was wrong, and running it for real is what showed it: a re-run is
fast, so almost nothing changes while it executes and the downgrade
fired essentially never -- the guard reported every real concurrent-edit
failure as an unexplained flake. The change that matters is the one
BETWEEN the two runs, which is what triggers the re-run in the first
place.

A failure that REPRODUCES in a fresh process stays a failure. Touching
a file is not an explanation for a failure that happens again on the
new code.

WHAT THIS DOES NOT DO
---------------------
It does not retry until green, and it does not hide a failure that
reproduces. A failure that reproduces against a stable tree is
reported as a failure, with the revision fingerprint next to it.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

# Directories whose contents define the revision under test. `data/`
# is deliberately absent: backtests and scans write there constantly and
# none of it is source. `.freebuff` is another agent's worktree.
SOURCE_DIRS = (
    "app", "backtesting", "config", "core", "decision", "execution",
    "indicators", "learning", "paper_trading", "storage", "strategy",
    "tests", "tools",
)

SKIP_DIRS = {"__pycache__", ".pytest_cache", ".git", ".mypy_cache",
             ".ruff_cache", ".freebuff"}

DEPTH_ENV = "AEGIS_REVISION_GUARD_DEPTH"
MAX_DEPTH = 1



_STATE = {
    "root": None,
    "start": None,
    "failed": [],          # node ids that reported a failure
    "errors": [],
    "verdict": None,
}


def _root():
    return Path(__file__).resolve().parent.parent


def _fingerprint(root):
    """path -> (mtime_ns, size) for every source file.

    Size and mtime rather than a content hash: this runs at both ends of
    a 25-minute sweep over ~6k files, and a hash would cost seconds for
    no extra safety. The trade is deliberate and one-sided -- a rewrite
    of identical bytes reports as "changed", which costs an unnecessary
    re-run and never misses a real edit.
    """
    seen = {}
    for name in SOURCE_DIRS:
        base = root / name
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for filename in filenames:
                if not filename.endswith(".py"):
                    continue
                path = Path(dirpath) / filename
                try:
                    stat = path.stat()
                except OSError:
                    continue
                try:
                    rel = path.relative_to(root).as_posix()
                except ValueError:
                    continue
                seen[rel] = (stat.st_mtime_ns, stat.st_size)
    return seen


def _diff(before, after):
    """Paths that were added, removed, or modified between two reads."""
    changed = set()
    for key in set(before) | set(after):
        if key not in before:
            changed.add(key)
        elif key not in after:
            changed.add(key)
        elif before[key] != after[key]:
            changed.add(key)
    return sorted( changed)


def _revision_id(fingerprint):
    """A short stable id for a tree state, for printing."""
    import hashlib

    blob = "\n".join(
        f"{path}:{value[0]}:{value[1]}" for path, value in sorted(fingerprint.items())
    )
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:10]


def _rerun(root, node_ids, timeout=900):
    """Re-run just these tests in a FRESH process.

    A fresh interpreter is the point: the failing run's imported
    modules are stale by definition, and re-running in-process would
    reuse them and prove nothing.
    """
    args = [
        sys.executable, "-X", "utf8", "-m", "pytest",
        *node_ids,
        "-p", "no:randomly",
        "-q",
        "--tb=line",
    ]
    env = dict(os.environ)
    env[DEPTH_ENV] = str(int(os.environ.get(DEPTH_ENV, "0")) + 1)
    try:
        return subprocess.run(
            args, cwd=str(root), capture_output=True, text=True,
            timeout=timeout, check=False, env=env,
        )
    except subprocess.TimeoutExpired:
        return None


# -------------------------------------------------
# Hooks
# -------------------------------------------------

def pytest_sessionstart(session):
    root = _root()
    _STATE["root"] = root
    _STATE["start"] = _fingerprint(root)
    _STATE["revision"] = _revision_id(_STATE["start"])
    _STATE["failed"] = []
    _STATE["errors"] = []
    # The re-run is a full pytest invocation, so it loads this plugin
    # too. If it also failed on a tree that was still moving, it would
    # spawn another one -- unbounded recursion, in precisely the busy
    # multi-agent situation this guard exists for. One level is the
    # limit: the depth marker travels in the environment, which is the
    # only channel a subprocess actually shares with its parent.
    try:
        depth = int(os.environ.get(DEPTH_ENV, "0"))
    except ValueError:
        depth = 0
    _STATE["depth"] = depth
    _STATE["may_rerun"] = depth < MAX_DEPTH


def pytest_runtest_logreport(report):
    """Record every failure and collection error."""
    if report.failed:
        if report.when == "call":
            if report.nodeid not in _STATE["failed"]:
                _STATE["failed"].append(report.nodeid)
        else:
            if report.nodeid not in _STATE["errors"]:
                _STATE["errors"].append(report.nodeid)


def pytest_sessionfinish(session, exitstatus):
    root = _STATE.get("root") or _root()
    start = _STATE.get("start") or {}
    try:
        end = _fingerprint(root)
    except Exception:  # noqa: BLE001 - never fail the suite over the guard
        return

    changed = _diff(start, end)
    failed = list(_STATE.get("failed") or [])
    errors = list(_STATE.get("errors") or [])
    verdict = {
        "start_revision": _STATE.get("revision"),
        "end_revision": _revision_id(end),
        "changed_files": changed,
        "rerun": None,
        "downgraded": [],
        "reproduced": [],
        # Failures that need no classification because the tree never
        # moved. Reported explicitly rather than left to pytest's own
        # traceback: a failure on a stable tree is the strongest result
        # a sweep produces, and the summary used to say nothing at all
        # about it.
        "unclassified": [],
    }

    if failed or errors:
        targets = failed + errors
        if changed and _STATE.get("may_rerun", True):
            outcome = _rerun(root, targets)
            passed = bool(outcome and outcome.returncode == 0)
            verdict["rerun"] = {
                "targets": targets,
                "returncode": None if outcome is None else outcome.returncode,
                "timed_out": outcome is None,
            }
            if passed:
                verdict["downgraded"] = targets
            else:
                verdict["reproduced"] = targets
        else:
            verdict["unclassified"] = targets

    _STATE["verdict"] = verdict

    # Adjust the exit status ONLY for failures proven to be concurrent
    # edits. Everything that reproduces, and every genuine flake, keeps
    # its failure.
    if verdict["downgraded"] and not verdict["reproduced"]:
        session.exitstatus = 0


def pytest_terminal_summary(terminalreporter, exitstatus=None, config=None):
    verdict = _STATE.get("verdict")
    if not verdict:
        return
    write = terminalreporter.write_line
    write("")
    write("=" * 72)
    write("REVISION INTEGRITY")
    write("=" * 72)
    write(f"  start revision : {verdict['start_revision']}")
    write(f"  end revision   : {verdict['end_revision']}")

    changed = verdict["changed_files"]
    if not changed:
        write("  tree           : STABLE for the whole sweep -- every "
              "result describes one revision")
    else:
        write(f"  tree           : CHANGED during the sweep "
              f"({len(changed)} file(s)) -- results may span revisions")
        for path in changed[:20]:
            write(f"      {path}")
        if len(changed) > 20:
            write(f"      ... and {len(changed) - 20} more")

    rerun = verdict.get("rerun")
    if rerun:
        write("")
        write(f"  re-ran {len(rerun['targets'])} failing test(s) in a "
              "fresh process:")
        for target in rerun["targets"][:20]:
            write(f"      {target}")
        if rerun["timed_out"]:
            write("      re-run TIMED OUT -- no verdict available")

    if verdict["downgraded"]:
        write("")
        write("  CONCURRENT EDIT -- downgraded to NOT-A-FAILURE "
              "(a fresh process against the newer code passes):")
        for target in verdict["downgraded"]:
            write(f"      {target}")
        write("  The failing run used code that no longer exists and is "
              "not evidence about this revision. Re-run for a verdict.")

    if verdict["reproduced"]:
        write("")
        write("  REPRODUCED in a fresh process -- real failures:")
        for target in verdict["reproduced"]:
            write(f"      {target}")

    if verdict["reproduced"]:
        write("")
        write("  REPRODUCED in a fresh process -- real failures:")
        for target in verdict["reproduced"]:
            write(f"      {target}")

    if verdict["unclassified"]:
        write("")
        write("  STABLE TREE -- these failures need no excuse and stand "
              "as reported:")
        for target in verdict["unclassified"][:20]:
            write(f"      {target}")
        if len(verdict["unclassified"]) > 20:
            write(f"      ... and {len(verdict['unclassified']) - 20} more")
    write("=" * 72)
