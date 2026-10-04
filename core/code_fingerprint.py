"""Code fingerprint — which code actually produced this number?

The problem
-----------
`dataset_manifest` already records `code_revision` (git HEAD), and it is
not enough. HEAD names the last COMMIT, not the code that ran. A working
tree with fifty modified strategy, config and engine files produces the
same HEAD as a clean one, so two rounds run on materially different code
report an identical revision.

That is not hypothetical — it is exactly what happened. The 2026-10-02
BTC swing cell (n=41, PF 1.2124) was produced while MACD's retirement,
the SCALP suspension, the exit-cost-model refactor, the PerformanceRisk
fix and the FVG optimisation all landed inside its window. Its export
carried a valid-looking commit hash that could not distinguish it from a
round run a week earlier or an hour later. The verdict written against
it had to carry a "mixed-code baseline" caveat because the export could
not answer the question itself.

What this adds
--------------
Three facts a commit hash cannot give:

  revision    git HEAD (unchanged — still useful for naming a commit)
  dirty       whether the working tree differs from that commit
  source_hash a sha256 over the DECISION-RELEVANT source files, so two
              runs on different code get different fingerprints even
              when the commit is the same

`source_hash` covers the packages that decide a trade — config,
strategy, decision, backtesting, core, risk, exchange, market_data,
learning — and deliberately EXCLUDES tests, tools and docs, so editing a
test or a tool does not invalidate an otherwise identical backtest.
`__pycache__` is skipped: it is build output, not source.

Staleness is then DETECTABLE rather than suspected: two exports sharing a
commit but not a source_hash are not comparable, and the export carries
enough to say so without anyone re-deriving it.

Cost
----
Called once per export write, not per candle. The walk is ~0.9 s, cached
per PROCESS: a round's four legs run as separate processes anyway, so each
pays it once, and within one process the code cannot meaningfully change
underneath the export. The cache is deliberately NOT invalidated by an
mtime check — that check would cost most of the walk it is meant to
avoid, and a long-lived process that edits its own source mid-export is a
bug worth surfacing rather than papering over.

Usage
-----
    from core.code_fingerprint import code_fingerprint
    export["code_fingerprint"] = code_fingerprint()
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Packages whose contents can change what a backtest decides. A change
# here invalidates cross-run comparison; a change outside it does not.
DECISION_PACKAGES = (
    "config",
    "strategy",
    "decision",
    "backtesting",
    "core",
    "risk",
    "exchange",
    "market_data",
    "learning",
)

# Never hashed: test code (a new test is not a behaviour change), tools
# (analysis only), docs, and build artefacts.
EXCLUDED_PARTS = {"__pycache__", "tests", "tools", "docs", "output"}

CREATE_NO_WINDOW = 0x08000000

_CACHE = {}


def _git(*args) -> str | None:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=str(ROOT),
            check=True,
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        ).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


def _source_files():
    for package in DECISION_PACKAGES:
        base = ROOT / package
        if not base.is_dir():
            continue
        for path in base.rglob("*.py"):
            if EXCLUDED_PARTS & set(path.relative_to(ROOT).parts):
                continue
            yield path


def _dirty() -> bool | None:
    """True when tracked files differ from HEAD. None when unknowable."""
    status = _git("status", "--porcelain", "--untracked-files=no")
    if status is None:
        return None
    return bool(status.strip())


def source_hash() -> str | None:
    """sha256 over the decision-relevant sources, path-sorted.

    Sorted and length-delimited so a rename cannot collide with a content
    change, and so the hash is reproducible on another machine.
    """
    digest = hashlib.sha256()
    count = 0
    for path in sorted(_source_files(), key=lambda p: str(p).lower()):
        try:
            body = path.read_bytes()
        except OSError:
            continue
        relative = path.relative_to(ROOT).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(len(body)).encode("ascii"))
        digest.update(b"\0")
        digest.update(body)
        count += 1
    if not count:
        return None
    return f"{count}:{digest.hexdigest()[:32]}"


def code_fingerprint() -> dict:
    """The block stamped into every export.

    Cached per process: see the module docstring for why there is no
    mtime invalidation. `comparable_with` stays None here — it is filled
    by `compare_fingerprints` when two exports are actually compared,
    which is the only time the answer exists.
    """
    if "fingerprint" in _CACHE:
        return dict(_CACHE["fingerprint"])

    revision = _git("rev-parse", "HEAD")
    fingerprint = {
        "revision": revision,
        "revision_short": (revision or "")[:8] or None,
        "dirty": _dirty(),
        "source_hash": source_hash(),
        "packages": list(DECISION_PACKAGES),
        "comparable_with": None,  # filled by compare_fingerprints
    }
    short = fingerprint["source_hash"]
    fingerprint["fingerprint"] = (
        f"{fingerprint['revision_short']}"
        f"{'+dirty' if fingerprint['dirty'] else ''}"
        f"@{(short or 'unknown').split(':')[-1][:8]}"
    )
    _CACHE["fingerprint"] = dict(fingerprint)
    return fingerprint


def reset_cache():
    """Tests and long-lived tools that edit source call this."""
    _CACHE.clear()


def compare_fingerprints(a: dict | None, b: dict | None) -> str:
    """Verdict on whether two exports may be compared.

    Returns one of: "comparable", "stale-baseline" (same commit,
    different code), "different-commit", "unknown" (a fingerprint is
    missing — an export written before this existed, or outside a repo).
    """
    if not a or not b or not a.get("source_hash") or not b.get("source_hash"):
        return "unknown"
    if a.get("revision") != b.get("revision"):
        return "different-commit"
    if a.get("source_hash") == b.get("source_hash"):
        return "comparable"
    return "stale-baseline"


def describe(fingerprint: dict | None) -> str:
    """One line an operator can read in a verdict."""
    if not fingerprint:
        return "NO FINGERPRINT — export predates this check, treat as unknown"
    dirty = " DIRTY" if fingerprint.get("dirty") else ""
    return f"{fingerprint.get('fingerprint', '?')}{dirty}"