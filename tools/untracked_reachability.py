"""Which untracked .py files are reachable from tracked code?

THE FAILURE THIS PREVENTS
-------------------------
On 2026-10-05 `strategy/strategy_engine.py` (tracked) imported
`learning/advisor.py` (untracked). The import sat behind a try/except,
so locally it degraded to silently inert, all 500 tracked test files
still passed, and CI failed on a fresh checkout with a module that
nobody had in their tree. The `a4fbb63` fix was to track the file.

That is the whole failure class, and it is not visible from a file
count. Fifty untracked tools are harmless clutter; ONE untracked module
that tracked code imports is a broken build waiting for someone who
does not have the file. So this tool reports REACHABILITY, not totals.

WHAT "REACHABLE" MEANS HERE
--------------------------
A tracked file names the untracked module in an import statement or a
`from X import Y` / `import X`. That is a syntactic edge, found without
executing anything, so it runs in a clean environment with no deps
installed -- which is exactly the situation CI is in when it breaks.

What it deliberately does NOT do is follow the graph transitively from
the safety-gate entry points the way `check_ci_imports.py` does. This
is a strictly weaker, syntactic question, and a weaker question that
always answers is worth more than a stronger one that needs numpy.

THE CATEGORIES, AND WHAT TO DO WITH EACH
----------------------------------------
  REACHABLE FROM TRACKED CODE  track it now. A fresh checkout is
                              broken without it.
  IMPORTED ONLY BY UNTRACKED   inert until someone imports it; safe to
                              leave, but note who owns it.
  NOT IMPORTED ANYWHERE        a standalone script. Genuinely
                              disposable clutter.

Usage
-----
    python -X utf8 tools/untracked_reachability.py
    python -X utf8 tools/untracked_reachability.py --exit-code

`--exit-code` returns 1 when anything is reachable from tracked code, so
it can be wired into the safety-gate job. It is off by default because
today it reports findings that are other agents' in-flight work, and a
gate that is red on the day it lands teaches people to ignore it.
"""

from __future__ import annotations

import argparse
import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Directories whose .py files are build artefacts or scratch output.
# Listing them would bury the real findings.
IGNORED_DIRS = {
    ".git", ".freebuff", "__pycache__", ".probe", "node_modules",
    ".venv", "venv", "build", "dist",
}


def _run_git(*args):
    return subprocess.run(
        ("git",) + args,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def tracked_files():
    return {
        line.strip()
        for line in _run_git("ls-files").splitlines()
        if line.strip().endswith(".py")
    }


def untracked_files():
    output = _run_git(
        "status", "--porcelain", "--untracked-files=all"
    )
    found = set()
    for line in output.splitlines():
        if not line.startswith("?? "):
            continue
        path = line[3:].strip().strip('"')
        if not path.endswith(".py"):
            continue
        if any(part in IGNORED_DIRS for part in Path(path).parts):
            continue
        found.add(path)
    return found


def module_names(path):
    """The ONE importable name for a file, i.e. `a/b/c.py` -> `a.b.c`.

    Exactly one, not every dotted prefix. `tests/test_thing.py` is
    imported as `tests.test_thing`; its prefix `tests` names the
    PACKAGE, which every test that does `import tests` also names.
    Indexing the prefixes made every untracked test file look reachable
    from the one file that imports the package -- a tool that reports
    49 of 49 reachable is a tool nobody reads.
    """
    parts = list(Path(path).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts:
        return set()
    return {".".join(parts)}


def imported_modules(path):
    """Every module name this file imports, syntactically.

    No execution, no import of the file itself: a CI failure caused by a
    missing module cannot be diagnosed by importing the very thing that
    is missing.
    """
    try:
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return set()
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative import: cannot name an absolute path
                continue
            if node.module:
                names.add(node.module)
                # `from pkg import sub` imports pkg.sub just as much as
                # it imports pkg. Dropping the imported names missed a
                # real class of edges -- every `from learning import
                # advisor` style import -- which is precisely the shape
                # the original learning/advisor.py break took.
                for alias in node.names:
                    if alias.name != "*":
                        names.add(f"{node.module}.{alias.name}")
    return names


def build_edges(files, root=ROOT):
    """path -> set of modules it imports."""
    return {path: imported_modules(Path(root) / path) for path in files}


def classify(tracked, untracked, root=ROOT):
    """Group untracked files by who imports them.

    Paths are normalised against `root` first: module names are derived
    from the REPO-RELATIVE path, so an absolute path would silently
    produce a dotted name nobody imports and every finding would vanish.
    """

    def relative(path):
        try:
            return Path(path).resolve().relative_to(
                Path(root).resolve()
            ).as_posix()
        except ValueError:
            return Path(path).as_posix()

    tracked = {relative(path) for path in tracked}
    untracked = {relative(path) for path in untracked}

    targets = {}
    for path in untracked:
        for name in module_names(path):
            targets.setdefault(name, []).append(path)

    edges = build_edges(tracked, root)

    from_tracked = {}
    for importer, names in edges.items():
        for name in names:
            for path in targets.get(name, ()):
                from_tracked.setdefault(path, set()).add(importer)

    untracked_edges = build_edges(untracked, root)
    from_untracked = {}
    for importer, names in untracked_edges.items():
        for name in names:
            for path in targets.get(name, ()):
                from_untracked.setdefault(path, set()).add(importer)

    rows = []
    for path in sorted(untracked):
        tracked_importers = sorted(from_tracked.get(path, ()))
        if tracked_importers:
            category = "REACHABLE FROM TRACKED CODE"
            action = "track it now -- a fresh checkout is broken without it"
        elif from_untracked.get(path):
            category = "IMPORTED ONLY BY UNTRACKED CODE"
            action = "inert until someone imports it"
        else:
            category = "NOT IMPORTED ANYWHERE"
            action = "standalone script; disposable clutter"
        rows.append(
            {
                "path": path,
                "category": category,
                "action": action,
                "tracked_importers": tracked_importers,
            }
        )
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--exit-code",
        action="store_true",
        help="return 1 if anything is reachable from tracked code",
    )
    args = parser.parse_args(argv)

    rows = classify(tracked_files(), untracked_files())

    buckets = {}
    for row in rows:
        buckets.setdefault(row["category"], []).append(row)

    print("=" * 74)
    print("UNTRACKED .py FILES — reachability from tracked code")
    print("=" * 74)
    print(f"untracked .py files (excluding {', '.join(sorted(IGNORED_DIRS))})"
          f": {len(rows)}")
    print()
    for category in (
        "REACHABLE FROM TRACKED CODE",
        "IMPORTED ONLY BY UNTRACKED CODE",
        "NOT IMPORTED ANYWHERE",
    ):
        entries = buckets.get(category, [])
        print(f"{category}: {len(entries)}")
        for row in entries:
            print(f"  {row['path']}")
            if row["tracked_importers"]:
                shown = ", ".join(row["tracked_importers"][:4])
                more = len(row["tracked_importers"]) - 4
                suffix = f" (+{more} more)" if more > 0 else ""
                print(f"      imported by: {shown}{suffix}")
        print()

    reachable = buckets.get("REACHABLE FROM TRACKED CODE", [])
    if reachable:
        print(
            f"{len(reachable)} file(s) are imported by TRACKED code. On a "
            "fresh\ncheckout those imports raise ModuleNotFoundError and CI "
            "fails. Track them."
        )
    else:
        print(
            "No untracked .py file is imported by tracked code, so a fresh\n"
            "checkout collects cleanly. The rest is clutter, not breakage."
        )

    if args.exit_code and reachable:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())