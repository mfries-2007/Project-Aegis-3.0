"""
Audit which source files this checkout has that git does not.

    python tools/source_tracking_audit.py
    python tools/source_tracking_audit.py --json
    python tools/source_tracking_audit.py --dir .

WHY THIS EXISTS
---------------
A file on disk that git does not have is invisible to every other
person and to CI. It runs here, passes its tests here, and is simply
absent on a clone -- where the module importing it raises ImportError.

That is not hypothetical in this repo RIGHT NOW. Three untracked
packages are imported by files git DOES have:

    strategy/registry.py, strategy/rosters.py   ->  strategy.xrp
    strategy/strategy_engine.py                  ->  learning.advisor
    execution/realised_fees.py, phase_analytics_service.py -> config.fx

`strategy/xrp/` is the sharp one: XRPUSD is in the demo autopilot's
symbol list, so a clone constructs `StrategyEngine("XRPUSD")` and dies
on an import of a file that was never committed.

THE INVERSION THIS CATCHES
--------------------------
The instinct is to worry that CI has not taken effect because
`.github/` is uncommitted. Checked on 2026-10-04, that is backwards:

  * `.github/workflows/tests.yml` IS tracked (`git ls-files` lists it,
    `git status` shows ` M` -- modified in place).
  * `core/engine_lock.py`, `core/code_fingerprint.py`,
    `core/source_lock.py` and `core/syntax_verify.py` are ALL tracked.
    The locking convention does not rest on an uncommitted file.

The real problem is the mirror image. CI is committed and will run --
on a clone that is missing a third of the source the suite exercises
locally. A green pipeline that cannot reproduce the tree it is testing
is worse than no pipeline, because it converts an invisible gap into a
false assurance.

WHY A TOOL AND NOT JUST A TEST
------------------------------
Because the fix is `git add`, and only the operator can decide when it
is safe to commit -- several agents are editing this tree concurrently,
and a blanket `git add -A` would sweep half-finished work into history.
So this REPORTS and names the exact paths, and exits nonzero while the
gap is real. It is deliberately not wired to auto-commit anything.

SEVERITY
--------
MISSING_FROM_CLONE  a TRACKED file imports this, so a clone breaks.
                    This is a defect. Drives exit 1.
UNTRACKED           exists, unimported by tracked code: a standalone
                    tool, a test, or debris. Reported, not fatal --
                    committing it is a judgement call, not a repair.

There is deliberately no IGNORED severity. An earlier version had one,
and it was dead: `git ls-files --others --exclude-standard` already
excludes ignored paths, so no code path could ever emit it. A severity
nothing produces is a promise the tool does not keep, and it invites
somebody to "handle" the case that never arrives.

EXIT CODES
----------
0 = every source file the runtime needs is in git.
1 = at least one is not (see MISSING_FROM_CLONE).
2 = the directory could not be read, or git is unavailable.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

MISSING = "missing_from_clone"
UNTRACKED = "untracked"

SOURCE_SUFFIXES = (".py",)

# `from a.b import c` / `from a.b.c import d` / `import a.b` / `import a.b as x`
_IMPORT_RE = re.compile(
    r"^\s*(?:from\s+([A-Za-z_][\w.]*)\s+import\s+(.+)|import\s+([A-Za-z_][\w.]*))",
    re.MULTILINE,
)

# Files that legitimately live outside the package tree and are tracked
# or ignored already; nothing special is done for them, they just fall
# out naturally by suffix.

SKIP_DIRS = {
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "build", "dist", ".venv", "venv", "node_modules", ".freebuff",
    ".probe",
}


def _git(args, cwd):
    try:
        out = subprocess.run(
            ["git", *args], cwd=str(cwd), capture_output=True,
            text=True, timeout=120, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout


def tracked_files(root):
    """Every path git has, as repo-relative posix strings."""
    out = _git(["ls-files"], root)
    if out is None:
        raise RuntimeError("git ls-files failed; is this a git repo?")
    return {line.strip() for line in out.splitlines() if line.strip()}


def untracked_files(root):
    """Files on disk that git does not have and is not ignoring.

    `--exclude-standard` is what honours .gitignore. Deliberately NOT
    `--ignored`: a path git is ignoring on purpose is not a gap, and
    listing it as one would train somebody to delete ignore rules that
    are load-bearing (/data/exports/, /data/learning/, the lock files).
    """
    out = _git(["ls-files", "--others", "--exclude-standard"], root)
    if out is None:
        raise RuntimeError("git ls-files --others failed")
    return {line.strip() for line in out.splitlines() if line.strip()}


def _module_name(rel_path, root):
    """`strategy/xrp/roster.py` -> `strategy.xrp.roster`, or None."""
    parts = Path(rel_path).with_suffix("").parts
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _is_submodule(root, parent, child):
    """Is `child` a real module under `parent` on disk?

    `from config.instruments import TAKER_FEE_WITH_GST` names a
    CONSTANT, not a module -- `config/instruments/TAKER_FEE_WITH_GST.py`
    does not exist, so only `config.instruments` is required. Checking
    the filesystem is what separates the two, and guessing would make
    every constant import look like a missing package.
    """
    base = root.joinpath(*parent.split("."))
    return (base / f"{child}.py").is_file() or (base / child / "__init__.py").is_file()


def _imported_names(raw):
    """The names in a `from x import a, b as c, (d)` clause."""
    cleaned = raw.replace("(", " ").replace(")", " ").replace(",", " ")
    out = []
    for token in cleaned.split():
        if token == "as":
            # `b as c` names b; c is a local alias, not a module.
            continue
        if token in ("*",):
            continue
        if not token.isidentifier():
            continue
        out.append(token)
    return out


def imported_modules(root, tracked):
    """Modules that TRACKED files REQUIRE to exist. Scoped to tracked
    files only: an untracked file importing an untracked file is a
    self-contained island that breaks as a unit and is reported on its
    own.

    Two shapes, and conflating them was the first version's bug:

      import a.b        -> requires a.b
      from a.b import c -> requires a.b, and a.b.c ONLY IF c is a real
                           submodule on disk

    Deriving the requirement from the statement's exact dotted name --
    rather than expanding to every parent prefix -- is what stops
    `from config.instruments import X` from marking every other file in
    config/ as imported.
    """
    required = set()
    for rel in sorted(tracked):
        if not rel.endswith(SOURCE_SUFFIXES):
            continue
        path = root / rel
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for match in _IMPORT_RE.finditer(text):
            from_module, names, plain_module = match.groups()
            if from_module:
                required.add(from_module)
                for name in _imported_names(names or ""):
                    if _is_submodule(root, from_module, name):
                        required.add(f"{from_module}.{name}")
            elif plain_module:
                required.add(plain_module)
    return required


def classify(root):
    tracked = tracked_files(root)
    # `--exclude-standard` already applies .gitignore, so ignored paths
    # never appear here. An earlier version also fetched `ignored_files()`
    # and filtered again -- unreachable, since mutating that filter
    # changed no output at all. Ignoring is honoured by the git call
    # itself; a second pass is a comment pretending to be a check.
    untracked = untracked_files(root)
    imported = imported_modules(root, tracked)

    rows = []
    for rel in sorted(untracked):
        suffix = Path(rel).suffix
        if suffix not in SOURCE_SUFFIXES:
            continue
        module = _module_name(rel, root)
        # A tracked file requiring this module is what turns
        # "untracked" into "breaks a clone".
        blockers = [module] if module in imported else []
        row = {
            "path": rel,
            "module": module,
            "severity": MISSING if blockers else UNTRACKED,
            "imported_by_module": blockers,
        }
        if blockers:
            row["why"] = (
                "a tracked file imports "
                f"{blockers[0]}; a clone raises ImportError on {module}"
            )
        rows.append(row)

    for row in rows:
        if row["severity"] == MISSING:
            row["imported_by_files"] = sorted(
                _find_importers(root, tracked, row["module"])
            )

    return {
        "root": str(root),
        "tracked_count": len(tracked),
        "missing_from_clone": [r for r in rows if r["severity"] == MISSING],
        "untracked": [r for r in rows if r["severity"] == UNTRACKED],
        "clean": not any(r["severity"] == MISSING for r in rows),
    }


def _find_importers(root, tracked, module):
    """Tracked files whose text imports `module` or anything under it."""
    pattern = re.compile(
        r"^\s*(?:from\s+(" + re.escape(module) + r"(?:\.\w+)*)"
        r"|import\s+(" + re.escape(module) + r"(?:\.\w+)*))",
        re.MULTILINE,
    )
    found = []
    for rel in sorted(tracked):
        if not rel.endswith(SOURCE_SUFFIXES):
            continue
        try:
            text = (root / rel).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if pattern.search(text):
            found.append(rel)
    return found


def render(result):
    lines = []
    lines.append(f"root    {result['root']}")
    lines.append(f"tracked {result['tracked_count']} files")
    lines.append("")

    missing = result["missing_from_clone"]
    lines.append(
        f"MISSING FROM CLONE ({len(missing)}) -- a tracked file imports "
        "these, so `git clone` breaks:"
    )
    if not missing:
        lines.append("  (none)")
    for row in missing:
        lines.append(f"  {row['path']}")
        lines.append(f"      {row.get('why', '')}")
        for importer in row.get("imported_by_files", [])[:6]:
            lines.append(f"      imported by: {importer}")
    lines.append("")

    other = result["untracked"]
    lines.append(
        f"UNTRACKED, NOT IMPORTED ({len(other)}) -- standalone tools, "
        "tests or debris. Committing these is a judgement call:"
    )
    if not other:
        lines.append("  (none)")
    for row in other:
        lines.append(f"  {row['path']}")
    lines.append("")
    lines.append(
        "FIX: `git add <paths>` and commit. Do NOT `git add -A` -- other "
        "agents are editing this tree and a blanket add sweeps their "
        "half-finished work into history."
    )
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Report source files this checkout has that git does not.",
    )
    parser.add_argument("--dir", default=".", help="repository root")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.dir).resolve()
    if not root.is_dir():
        print(f"source_tracking_audit: not a directory: {root}")
        return 2
    try:
        result = classify(root)
    except RuntimeError as error:
        print(f"source_tracking_audit: {error}")
        return 2

    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(render(result))
    return 0 if result["clean"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
