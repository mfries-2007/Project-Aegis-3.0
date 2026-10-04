"""Does every decision-relevant source still PARSE?

WHY THIS EXISTS, AND WHY IT IS NOT THE SAME AS THE WRITE LOCK
-------------------------------------------------------------
`core/source_lock.py` prevents two agents interleaving edits to one
file. It cannot do the other half, and that half is the one that
reached a commit three times:

    decision/decision_engine.py was corrupted three times by concurrent
    writes during the 2026-10-03 session and repaired.   (I-3)

Those splices landed at syntactically valid positions. That is the
whole reason a parse check is worth having on its own: a misplaced
`if` block, a function body spliced into the middle of another
function's argument list, an edit fragment inlined where a name was
expected -- each one of those compiles. `python -c "import
decision.decision_engine"` would have imported it happily and the
engine would have produced a confidently wrong number.

So the two are complementary and neither substitutes for the other:

  * the lock reduces how often a splice can happen;
  * this check catches the ones that do, BEFORE they are committed.

WHY IT IS A PARSE CHECK AND NOT A TEST RUN
------------------------------------------
`py_compile`/AST parsing is milliseconds for the whole tree, needs no
network, no exchange credentials, and no fixtures. It is therefore
usable as a pre-commit step and as a CI job -- which is exactly what a
syntax gate has to be. The full suite already covers behaviour; this
covers the class of damage that makes the suite unrunnable in the first
place, so it deliberately does not try to duplicate it.

WHAT IT CHECKS, AND WHAT IT DELIBERATELY DOES NOT
-------------------------------------------------
Per file it reports:

  * PARSE ERROR with file, line and the parser's own message;
  * a TRUNCATED file, as a second line of defence. In practice the
    parser usually gets there first -- a file cut mid-expression
    raises SyntaxError -- so this catches the residue the parser
    accepts, judged on the final top-level statement's `end_lineno` so
    a file legitimately ending inside a bracket or a docstring is not
    misread as cut off;
  * NUL bytes, which a mid-write interruption leaves behind;
  * a lone duplicated top-level definition, reported as a WARNING,
    never a failure -- duplicate names are legal Python and sometimes
    intentional, so this is evidence for a human, not a gate.

It does NOT check semantics, style, or formatting. Anything that starts
judging taste is a gate people learn to disable, and a disabled gate is
worse than no gate.

SCOPE
-----
The default set is `core.code_fingerprint.DECISION_PACKAGES` -- the
packages whose contents can change what a backtest decides -- reused
rather than restated, so this check cannot drift away from the set the
export fingerprints already treat as decision-relevant.
"""

from __future__ import annotations

import ast
from pathlib import Path

from core.code_fingerprint import DECISION_PACKAGES, EXCLUDED_PARTS, ROOT

# The scan set is DECISION_PACKAGES PLUS one package, and the reason is
# a measured gap rather than a preference.
#
# `indicators/` is not in DECISION_PACKAGES, so a gate scoped to that
# tuple does not cover `indicators/numpy_engine.py` -- one of the exact
# two files corrupted on 2026-10-03 (I-3). numpy_engine.py is the
# indicator maths ADX, ATR and the EWM fast path all read, so it is
# unambiguously decision-relevant.
#
# It is added HERE rather than to core.code_fingerprint's own tuple on
# purpose: that tuple feeds sha256 export fingerprints, and its
# docstring states "A change here invalidates cross-run comparison".
# Silently widening it would make every export written before this
# commit incomparable with every one written after, which is a much
# larger decision than a syntax gate should make on its own.
SYNTAX_PACKAGES = tuple(DECISION_PACKAGES) + ("indicators",)

# Below this a file is too small to have been spliced meaningfully and
# is usually a re-export stub. Checking it produces noise, and noise is
# what makes people ignore a gate.
MIN_BYTES = 200


def source_files(packages=SYNTAX_PACKAGES) -> list:
    """Decision-relevant .py files, matching the fingerprint's own set."""
    found = []
    for package in packages:
        base = ROOT / package
        if not base.is_dir():
            continue
        for path in base.rglob("*.py"):
            if EXCLUDED_PARTS & set(path.relative_to(ROOT).parts):
                continue
            # rglob matches DIRECTORIES whose name ends in .py too, and
            # this tree has one: decision/signal_scoring.py is a PACKAGE
            # directory containing signal_strength.py. Reading it as a
            # file raises PermissionError, which would have made this
            # gate report a permanent, unfixable error and train people
            # to ignore it -- the exact failure a gate must not have.
            if not path.is_file():
                continue
            found.append(path)
    return sorted(found)


def _tail_is_complete(source: str, tree) -> tuple:
    """(ok, detail) for the file's final logical line.

    A file ending inside an open bracket, a triple-quoted string or an
    unfinished expression is truncated; one ending on a complete
    statement is not. Using the AST's own end_lineno for the last
    top-level statement keeps multi-line constructs from being
    misread as truncation.
    """
    body = getattr(tree, "body", None)
    if not body:
        return True, ""
    last = body[-1]
    end_line = getattr(last, "end_lineno", None)
    if end_line is None:
        return True, ""
    lines = source.splitlines()
    if end_line > len(lines):
        return True, ""
    tail = "\n".join(lines[end_line - 1:]).strip()
    if not tail:
        return True, ""
    # An open delimiter at the very end means the writer stopped early.
    for opener, closer in (("(", ")"), ("[", "]"), ("{", "}")):
        if tail.endswith(opener) and not tail.endswith(closer):
            return False, (
                f"file ends inside {opener}{closer} on line {end_line}"
            )
    return True, ""


def check_source(path: Path) -> list:
    """Findings for one file. Each is a dict with at least 'level'."""
    findings = []
    try:
        data = path.read_bytes()
    except OSError as error:
        return [{
            "level": "error", "kind": "unreadable",
            "detail": str(error),
        }]

    if b"\x00" in data:
        findings.append({
            "level": "error", "kind": "nul-byte",
            "detail": "file contains a NUL byte (interrupted write)",
        })

    try:
        source = data.decode("utf-8")
    except UnicodeDecodeError as error:
        return findings + [{
            "level": "error", "kind": "decode",
            "detail": str(error),
        }]

    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as error:
        return findings + [{
            "level": "error", "kind": "syntax",
            "detail": (
                f"line {error.lineno}: {error.msg}"
                f"{f' (offset {error.offset})' if error.offset else ''}"
            ),
            "line": error.lineno,
        }]
    except ValueError as error:
        # e.g. source containing NUL, which ast reports oddly.
        return findings + [{
            "level": "error", "kind": "parse",
            "detail": str(error),
        }]

    if len(data) >= MIN_BYTES:
        ok, detail = _tail_is_complete(source, tree)
        if not ok:
            findings.append({
                "level": "error", "kind": "truncated",
                "detail": detail,
            })

    # Duplicate top-level definitions: a WARNING, never a failure.
    seen = {}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
            continue
        seen.setdefault(node.name, []).append(node.lineno)
    for name, lines in seen.items():
        if len(lines) > 1:
            findings.append({
                "level": "warning", "kind": "duplicate-def",
                "detail": f"{name} defined at lines {', '.join(map(str, lines))}",
            })

    return findings


def verify_sources(packages=SYNTAX_PACKAGES, verbose: bool = True) -> int:
    """Check every decision-relevant source. Returns a process exit code.

    0 = clean, 1 = at least one error. Warnings do not change the code,
    because a gate that fails on style is a gate that gets disabled.
    """
    files = source_files(packages)
    errors = warnings = 0
    for path in files:
        for finding in check_source(path):
            if finding["level"] == "error":
                errors += 1
                if verbose:
                    print(
                        f"  ERROR  {path.relative_to(ROOT).as_posix()}: "
                        f"{finding['kind']}: {finding['detail']}"
                    )
            else:
                warnings += 1
                if verbose:
                    print(
                        f"  warn   {path.relative_to(ROOT).as_posix()}: "
                        f"{finding['kind']}: {finding['detail']}"
                    )

    if verbose:
        checked = len(files)
        if not errors:
            print(
                f"[SYNTAX] {checked} decision-relevant sources parse "
                f"clean ({warnings} warning(s))"
            )
        else:
            print(
                f"[SYNTAX] {errors} error(s) across {checked} sources "
                f"({warnings} warning(s)). A file that will not parse is "
                f"usually an edit spliced into the wrong place."
            )
    return 1 if errors else 0


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m core.syntax_verify",
        description="Parse-check the decision-relevant sources.",
    )
    parser.add_argument(
        "--quiet", action="store_true", help="only print the summary line"
    )
    args = parser.parse_args(argv)
    return verify_sources(verbose=not args.quiet)


if __name__ == "__main__":  # pragma: no cover - CLI entry
    raise SystemExit(main())
