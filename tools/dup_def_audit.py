"""
Find duplicate function/class definitions inside one module.

    python tools/dup_def_audit.py
    python tools/dup_def_audit.py --json
    python tools/dup_def_audit.py --dir learning

WHY THIS EXISTS
---------------
Python does not warn about redefining a function. The second `def`
silently wins, and the first one becomes unreachable code that still
reads as if it were live. Every linter this repo does not run would
catch it; nothing here does.

It is not hypothetical and it is not a one-off. `learning/model_trainer.py`
defines `matrix(frame, mappings=None)` twice -- line 208 and line 1108.
The first is dead. It has been found, fixed, and reintroduced twice,
each time passing the full suite, because a shadowed function is not a
crash: it is a function that quietly computes something else.

THE RULE, AND WHAT IS DELIBERATELY NOT FLAGGED
-----------------------------------------------
An UNCONDITIONAL redefinition in the same scope is a defect: the first
definition can never run. That is a hard error.

A redefinition inside a conditional branch is NOT:

    if sys.version_info >= (3, 11):
        def parse(x): ...
    else:
        def parse(x): ...

Both bodies are reachable, one per platform, and this is a normal
pattern. Those are reported at most as informational, and only when the
two sit in the SAME body -- which would genuinely shadow.

`@overload` declarations are also legitimate: typing requires several
definitions with one implementation, and the last one is the real one.

EXIT CODES
----------
0 = no unconditional shadowing anywhere.
1 = at least one module redefines a name in the same scope. Real defect.
2 = the directory could not be read.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SHADOWED = "shadowed"
CONDITIONAL = "conditional"

SKIP_DIRS = {
    "__pycache__", ".git", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "build", "dist", ".venv", "venv", ".freebuff", ".probe",
    # Vendored interpreters checked into the tree. Measured 2026-10-04:
    # .kronos_env holds 5,151 .py files and Python/ holds 1,110, against
    # 805 real source files. Parsing the vendors took the scan from
    # seconds to over seven minutes, and a check nobody runs is not a
    # check.
    ".kronos_env", "Python", "site-packages", "data", "reports", "logs",
    "node_modules",
}


def _is_vendor_dir(name):
    """Any remaining interpreter/package directory, by shape.

    An explicit list rots the moment somebody drops another env here,
    which is exactly how .kronos_env and Python/ got missed the first
    time. These names are not project source in any project.
    """
    lowered = name.lower()
    return (
        lowered.endswith("_env")
        or lowered.endswith("-env")
        or lowered in {"env", "virtualenv"}
        or lowered.startswith("python3")
        or lowered.endswith(".dist-info")
    )

DEF_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

# Bodies that make a definition conditional. A def inside one of these
# may legitimately share a name with a sibling in another branch.
CONDITIONAL_BODIES = (ast.If, ast.Try, ast.While, ast.For, ast.AsyncFor,
                      ast.With, ast.AsyncWith, ast.Match)


def _decorator_names(node):
    names = []
    for decorator in getattr(node, "decorator_list", []) or []:
        target = decorator
        if isinstance(target, ast.Call):
            target = target.func
        parts = []
        while isinstance(target, ast.Attribute):
            parts.append(target.attr)
            target = target.value
        if isinstance(target, ast.Name):
            parts.append(target.id)
        if parts:
            names.append(".".join(reversed(parts)))
    return names


def _is_overload(node):
    return any(
        name.split(".")[-1] == "overload" for name in _decorator_names(node)
    )


def _defs_in(body):
    """Names defined DIRECTLY in this body, with their line numbers."""
    found = {}
    for child in body:
        if isinstance(child, DEF_NODES) and not _is_overload(child):
            found.setdefault(child.name, []).append(child.lineno)
    return found


def _duplicates_in_body(body, path, scope, conditional, out):
    names = _defs_in(body)
    for name, lines in names.items():
        if len(lines) < 2:
            continue
        entry = {
            "path": path,
            "name": name,
            "scope": scope,
            "lines": sorted(lines),
            "winner": max(lines),
            "dead": sorted(lines)[:-1],
        }
        if conditional:
            entry["severity"] = CONDITIONAL
            out.append(entry)
        else:
            entry["severity"] = SHADOWED
            entry["why"] = (
                f"{name}() is defined {len(lines)} times in the same "
                f"scope; the first {len(lines) - 1} can never run "
                f"(line {max(lines)} wins)"
            )
            out.append(entry)


def audit_file(path, root):
    rel = path.relative_to(root).as_posix()
    try:
        # utf-8-sig, NOT utf-8: two tools/ scripts carry a UTF-8 BOM,
        # and reading them as utf-8 leaves a leading U+FEFF that
        # ast.parse() rejects. The result was that both files were
        # reported as <unparseable> and skipped -- the audit silently
        # excluding files from the very check it performs.
        tree = ast.parse(
            path.read_text(encoding="utf-8-sig"), filename=str(path)
        )
    except (OSError, SyntaxError, UnicodeDecodeError) as error:
        return [{"path": rel, "name": "<unparseable>", "scope": "module",
                 "severity": "parse_error",
                 "why": f"{type(error).__name__}: {error}"}]

    out = []
    # Module body: unconditional. This is the case that bit us twice.
    _duplicates_in_body(tree.body, rel, "<module>", False, out)

    # Nested bodies.
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        # `isinstance(body, list)` matters: ast.Lambda also has a
        # `.body`, and it is a single expression node, not a list of
        # statements. Iterating it raises TypeError.
        if not isinstance(body, list) or isinstance(node, ast.Module):
            continue
        scope = getattr(node, "name", type(node).__name__)
        conditional = isinstance(node, CONDITIONAL_BODIES)
        _duplicates_in_body(body, rel, scope, conditional, out)
    return out


def audit_directory(root=None):
    target = Path(root) if root else Path(__file__).resolve().parent.parent
    findings = []
    files = 0
    for dirpath, dirnames, filenames in __import__("os").walk(target):
        dirnames[:] = [
            d for d in dirnames
            if d not in SKIP_DIRS and not _is_vendor_dir(d)
        ]
        for filename in sorted(filenames):
            if not filename.endswith(".py"):
                continue
            path = Path(dirpath) / filename
            try:
                path.relative_to(target)
            except ValueError:
                continue
            files += 1
            findings.extend(audit_file(path, target))
    shadowed = [f for f in findings if f["severity"] == SHADOWED]
    conditional = [f for f in findings if f["severity"] == CONDITIONAL]
    errors = [f for f in findings if f["severity"] == "parse_error"]
    return {
        "root": str(target),
        "files_scanned": files,
        "shadowed": shadowed,
        "conditional": conditional,
        "parse_errors": errors,
        "clean": not shadowed and not errors,
    }


def render(result):
    lines = [f"root    {result['root']}",
             f"scanned {result['files_scanned']} .py files",
             ""]

    shadowed = result["shadowed"]
    lines.append(f"SHADOWED ({len(shadowed)}) -- a redefinition in the "
                 "same scope; the earlier one can never run:")
    if not shadowed:
        lines.append("  (none)")
    for row in shadowed:
        lines.append(f"  {row['path']}  {row['name']}()  lines {row['lines']}")
        lines.append(f"      winner: line {row['winner']}; "
                     f"dead: {row['dead']}")
    lines.append("")

    errors = result["parse_errors"]
    if errors:
        lines.append(f"UNPARSEABLE ({len(errors)}) -- not checked:")
        for row in errors:
            lines.append(f"  {row['path']}: {row['why']}")
        lines.append("")

    conditional = result["conditional"]
    lines.append(f"conditional re-definitions ({len(conditional)}) -- "
                 "informational; usually a version/feature branch:")
    if not conditional:
        lines.append("  (none)")
    for row in conditional:
        lines.append(f"  {row['path']}  {row['name']}()  "
                     f"scope {row['scope']}  lines {row['lines']}")
    return "\n".join(lines)


def main(argv=None):
    from core.revision_lock import revision_lock

    lock = revision_lock("dup_def_audit")
    lock.start()
    parser = argparse.ArgumentParser(
        description="Report function/class definitions that shadow an "
                    "earlier definition in the same scope.",
    )
    parser.add_argument("--dir", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = args.dir or Path(__file__).resolve().parent.parent
    try:
        result = audit_directory(root)
    except OSError as error:
        print(f"dup_def_audit: {error}")
        return 2

    if args.json:
        # --json must stay parseable by whatever consumes it, so the
        # verdict rides INSIDE the document rather than after it.
        result = dict(result)
        result["revision"] = lock.finish()
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(render(result))
        # A scan of a tree that moved mid-run is a scan of no
        # particular tree. Say so rather than letting CI read it as one.
        for line in lock.report():
            print(line)
    return 0 if result["clean"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
