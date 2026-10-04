"""Prove a long-running command's output describes ONE revision.

`tests/revision_guard.py` solves this for pytest, but only for pytest:
it hooks the session, so a `tools/*.py` audit or a backtest launcher run
straight from the command line gets none of it. On a tree where several
agents edit at once that is the difference between a measurement and a
number about a race -- and this project has already been wrong about
exactly that.

The usage is a context manager, so a launcher adopts it without
restructuring:

    with revision_lock("latency_audit") as lock:
        ...
        result = run_something()
    if lock.verdict()["spans_revisions"]:
        print("this output is not evidence about one revision")

Nothing here raises on a moving tree. A lock that turned a concurrent
edit into a traceback would be indistinguishable from the bug it
exists to catch: the caller would stop reporting the real result. The
lock's only job is to add a fact to the output.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


# Directories whose contents define the revision under test. `data/` is
# deliberately absent: backtests and scans write there constantly and
# none of it is source. `.freebuff` is another agent's worktree.
SOURCE_DIRS = (
    "app", "backtesting", "config", "core", "decision", "execution",
    "indicators", "learning", "paper_trading", "storage", "strategy",
    "tests", "tools",
)

SKIP_DIRS = {"__pycache__", ".pytest_cache", ".git", ".mypy_cache",
             ".ruff_cache", ".freebuff"}


def repo_root(start=None):
    """The project root: the directory holding `core/`."""
    base = Path(start) if start else Path(__file__).resolve().parent
    base = Path(base).resolve()
    for candidate in [base, *base.parents]:
        if (candidate / "core").is_dir() and (candidate / "tests").is_dir():
            return candidate
    return base


def fingerprint(root, source_dirs=None):
    """path -> (mtime_ns, size) for every source file under `root`.

    Size and mtime rather than a content hash: this may run at both
    ends of a sweep over ~6k files, and a hash would cost seconds for
    no extra safety. The trade is deliberate and one-sided -- a
    rewrite of identical bytes reports as "changed", which costs an
    unnecessary re-run and never misses a real edit.
    """
    root = Path(root)
    seen = {}
    for name in (source_dirs or SOURCE_DIRS):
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
                    rel = path.relative_to(root).as_posix()
                except (OSError, ValueError):
                    continue
                seen[rel] = (stat.st_mtime_ns, stat.st_size)
    return seen


def diff(before, after):
    """Paths added, removed, or modified between two reads."""
    changed = set()
    for key in set(before) | set(after):
        if key not in before or key not in after:
            changed.add(key)
        elif before[key] != after[key]:
            changed.add(key)
    return sorted(changed)


def revision_id(prints):
    """A short stable id for a tree state, for printing."""
    blob = "\n".join(
        f"{path}:{value[0]}:{value[1]}"
        for path, value in sorted(prints.items())
    )
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:10]


class revision_lock:
    """Context manager recording the revision a command ran against.

    Usable as a plain object too (`lock = revision_lock("audit")`),
    because a launcher that ends in `sys.exit` never returns from a
    `with` block and would lose the verdict. `finish()` is idempotent
    so both spellings work.
    """

    def __init__(self, label="command", root=None, source_dirs=None):
        self.label = label
        self.root = Path(root) if root else repo_root()
        self.source_dirs = source_dirs
        self._start = None
        self._verdict = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        # Never suppress the caller's exception. A crash is the most
        # important thing this command can report.
        self.finish()
        return False

    def start(self):
        try:
            self._start = fingerprint(self.root, self.source_dirs)
        except Exception:  # noqa: BLE001 - a lock must never break a run
            self._start = {}
        self._verdict = None
        return self

    def finish(self):
        """Compute (once) and return the verdict."""
        if self._verdict is not None:
            return self._verdict
        try:
            end = fingerprint(self.root, self.source_dirs)
        except Exception:  # noqa: BLE001
            end = dict(self._start or {})
        changed = diff(self._start or {}, end)
        self._verdict = {
            "label": self.label,
            "start_revision": revision_id(self._start or {}),
            "end_revision": revision_id(end),
            "changed_files": changed,
            # True means: this output may describe more than one
            # revision, so treat it as evidence about none of them.
            "spans_revisions": bool(changed),
        }
        return self._verdict

    def verdict(self):
        return self._verdict or self.finish()

    def report(self):
        """The verdict as lines a launcher can print verbatim."""
        verdict = self.verdict()
        changed = verdict["changed_files"]
        lines = [
            f"REVISION INTEGRITY ({verdict['label']})",
            f"  start revision : {verdict['start_revision']}",
            f"  end revision   : {verdict['end_revision']}",
        ]
        if not changed:
            lines.append("  tree           : STABLE -- this output "
                         "describes one revision")
        else:
            lines.append(f"  tree           : CHANGED during the run "
                         f"({len(changed)} file(s)) -- this output may "
                         f"describe more than one revision")
            for path in changed[:20]:
                lines.append(f"      {path}")
            if len(changed) > 20:
                lines.append(f"      ... and {len(changed) - 20} more")
        return lines


def runs_under_lock(label="command"):
    """Decorate a `main()` so it prints the verdict on every exit path.

    For launchers that call sys.exit, where a `with` block cannot
    report. The tool's own exit code is returned untouched: this
    annotates output, it never decides one.
    """
    import functools
    import sys

    def decorate(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            lock = revision_lock(label)
            lock.start()
            try:
                return func(*args, **kwargs)
            finally:
                for line in lock.report():
                    print(line)
                sys.stdout.flush()

        return wrapper

    return decorate