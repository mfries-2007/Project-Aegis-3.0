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

An INVOCATION counts as reachable too: a tracked file that RUNS
`python -X utf8 tools/x.py` or `python -m pkg.mod` needs the target on
disk just as much as an import does, and a missing script fails as a
path error -- no ImportError is ever raised, so an import graph alone
would report "nothing reachable" over a build that is already broken.
Only files that can execute a command are scanned for these (workflows,
shell scripts, .py); a .md that mentions the same command is prose.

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
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Directories whose .py files are build artefacts or scratch output.
# Listing them would bury the real findings.
IGNORED_DIRS = {
    ".git", ".freebuff", "__pycache__", ".probe", "node_modules",
    ".venv", "venv", "build", "dist",
}

# Files whose suffix means they can EXECUTE a command; only these are
# scanned for invocations (invoked_targets). A .md that says "run
# python tools/x.py" is prose -- if prose counted, every doc mention
# would become an edge and the tool would cry wolf about files that no
# job ever runs.
INVOKING_SUFFIXES = {".py", ".yml", ".yaml", ".sh", ".bat", ".ps1"}
INVOKING_NAMES = {"makefile", "justfile"}


def _run_git(*args):
    return subprocess.run(
        ("git",) + args,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def tracked_files():
    """Tracked files that can NEED an untracked one.

    .py files for import edges, plus workflows and shell scripts for
    invocation edges: those files import nothing, they RUN things, and
    every CI gate is of that shape (`python -X utf8 tools/secret_scan.py`).
    """
    found = set()
    for line in _run_git("ls-files").splitlines():
        path = line.strip()
        if not path:
            continue
        candidate = Path(path)
        if (
            candidate.suffix.lower() in INVOKING_SUFFIXES
            or candidate.name.lower() in INVOKING_NAMES
        ):
            found.add(path)
    return found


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

    Non-.py files carry no import edges -- they are scanned for
    invocations instead (invoked_targets). Parsing them as Python would
    only spray SyntaxWarnings from text that is not source at all
    (tclConfig.sh alone has three such lines).

    utf-8-sig because three tracked files carry a UTF-8 BOM: ast.parse
    sees U+FEFF and refuses, so with a plain utf-8 read those files
    contributed no edges at all -- silently, since the SyntaxError is
    swallowed below.
    """
    if Path(path).suffix.lower() != ".py":
        return set()
    try:
        tree = ast.parse(Path(path).read_text(encoding="utf-8-sig"))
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


def module_to_path(module, root=ROOT):
    """`core.syntax_verify` -> `core/syntax_verify.py`, else None.

    None means the module is not a file in this tree (pytest, black),
    so `python -m pytest` is not an edge: an external tool cannot be
    untracked here.
    """
    root = Path(root)
    candidate = root.joinpath(*module.split("."))
    py_file = Path(str(candidate) + ".py")
    if py_file.is_file():
        return py_file.relative_to(root).as_posix()
    init_file = candidate / "__init__.py"
    if init_file.is_file():
        return init_file.relative_to(root).as_posix()
    return None


def invoked_targets(path, root=ROOT):
    """Every repo file this file RUNS as `python ... <x.py>` / `-m <mod>`.

    Returns repo-relative posix paths. The first bare token after a
    python launcher is the program; `-c` (inline source), an external
    `-m` module, a comment, or a suffix we do not scan yields nothing.
    Only edges that resolve to a real file in this tree are reported --
    a tool that guesses is a tool that cries wolf.
    """
    path = Path(path)
    if (
        path.suffix.lower() not in INVOKING_SUFFIXES
        and path.name.lower() not in INVOKING_NAMES
    ):
        return set()
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return set()

    found = set()
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        for match in re.finditer(r"\bpython[0-9.]*\b", stripped):
            tokens = stripped[match.end():].split()
            index = 0
            while index < len(tokens):
                token = tokens[index]
                if token == "-m":
                    if index + 1 < len(tokens):
                        target = module_to_path(tokens[index + 1], root)
                        if target:
                            found.add(target)
                    break
                if token == "-c":
                    break  # inline source; there is no file to be missing
                if token in {"-X", "-W"}:
                    index += 2  # these take a value: -X utf8, -W ignore
                    continue
                if token.startswith("-"):
                    index += 1  # valueless flag: -q, --no-header
                    continue
                if token.endswith(".py"):
                    if token.startswith("./"):
                        token = token[2:]
                    found.add(token)
                break  # first bare token is the program; its arguments
                # are arguments, not python invocations of their own
    return found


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

    # The invocation edge: a tracked file can NEED an untracked one by
    # running it, with no import statement anywhere. Every CI gate is
    # this shape (`python -X utf8 tools/secret_scan.py`), and a missing
    # script fails as a path error -- the import graph never sees it.
    invoked_by = {}
    for importer in sorted(tracked):
        for target in invoked_targets(Path(root) / importer, root):
            if target in untracked:
                invoked_by.setdefault(target, set()).add(importer)

    rows = []
    for path in sorted(untracked):
        tracked_importers = sorted(from_tracked.get(path, ()))
        tracked_invokers = sorted(invoked_by.get(path, ()))
        if tracked_importers or tracked_invokers:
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
                "tracked_invokers": tracked_invokers,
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
    print("UNTRACKED .py FILES — reachability from tracked code "
          "(imports + invocations)")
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
            if row["tracked_invokers"]:
                shown = ", ".join(row["tracked_invokers"][:4])
                more = len(row["tracked_invokers"]) - 4
                suffix = f" (+{more} more)" if more > 0 else ""
                print(f"      invoked by:  {shown}{suffix}")
        print()

    reachable = buckets.get("REACHABLE FROM TRACKED CODE", [])
    if reachable:
        print(
            f"{len(reachable)} file(s) are needed by TRACKED code -- "
            "imported or\ninvoked. On a fresh checkout imports raise "
            "ModuleNotFoundError\nand invocations die on a missing path; "
            "CI goes red either way.\nTrack them."
        )
    else:
        print(
            "No untracked .py file is imported or invoked by tracked\n"
            "code, so a fresh checkout collects cleanly. The rest is\n"
            "clutter, not breakage."
        )

    if args.exit_code and reachable:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
