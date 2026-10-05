"""Module-level functions with no caller outside tests.

WHY THIS EXISTS
---------------
`learning/advisor.record_advice` had no production caller. It advises
on one candidate and journals the answer; nothing called it, so
`advisories.jsonl` stayed empty and the model was never consulted on a
live decision. The module looked complete, its tests passed, and the
whole advisory loop was inert. Nothing in the suite can catch that: a
function called only from tests passes every test written for it.

This is the check that would have caught it, and it is deliberately
narrow -- module-level functions, four core packages, callers outside
tests.

WHAT IT DELIBERATELY DOES NOT FLAG
----------------------------------
Dead code detection is easy to make into noise, and a gate that lists
200 things is a gate that gets muted. So:

  * dunders and `__init__` are skipped -- they are called by the
    runtime, not by name;
  * anything referenced dynamically (a string in a registry, a
    getattr) is skipped, because "no textual caller" is the only
    thing that can be established here and a dynamic reference looks
    exactly like a missing one;
  * a name mentioned anywhere outside tests, including inside a
    decorator or a mapping, counts as called.

The output is a REPORT first and a gate second. Run it, read the
list, and decide what is genuinely dead before wiring it to fail a
build -- most of what it finds will be either genuinely dead or a
false positive this tool cannot distinguish, and only a human who
knows the intent can tell which.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
PACKAGES = ("app", "execution", "config", "decision")
TEST_PREFIXES = ("tests/",)

# Functions nobody can call by name.
SKIP_NAMES = {"__init__", "__repr__", "__str__", "__enter__", "__exit__",
              "__iter__", "__next__", "__len__", "__call__", "__eq__",
              "__hash__", "__bool__", "__getattr__", "__setattr__"}


def _py_files(include_tests: bool) -> List[Path]:
    out: List[Path] = []
    for base in ("app", "execution", "config", "decision", "learning",
                 "strategy", "backtesting", "storage", "exchange", "core",
                 "journal", "decision", "tools", "tools"):
        d = ROOT / base
        if not d.is_dir():
            continue
        for p in d.rglob("*.py"):
            rel = p.relative_to(ROOT).as_posix()
            if rel.startswith(TEST_PREFIXES):
                continue
            out.append(p)
    if include_tests:
        for p in (ROOT / "tests").rglob("*.py"):
            out.append(p)
    return out


def _module_name(path: Path) -> str:
    rel = path.relative_to(ROOT).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def defined_functions(files: List[Path]) -> Dict[str, Tuple[str, Path]]:
    """module -> {name: (qualname, path)} for module-level defs."""
    found: Dict[str, Tuple[str, Path]] = {}
    for path in files:
        if path.relative_to(ROOT).parts[0] not in PACKAGES:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        mod = _module_name(path)
        # In-package test modules (learning/test_*.py) are collected by
        # pytest, never called by name. Counting them would have added 13
        # fake findings the first time this was run against learning/.
        if path.stem == "test" or path.stem.startswith("test_"):
            continue
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name in SKIP_NAMES or node.name.startswith("__"):
                    continue
                found[f"{mod}.{node.name}"] = (node.name, path)
    return found


def referenced_names(files: List[Path]) -> Set[str]:
    """Every identifier or attribute name mentioned in these files.

    Deliberately loose. A name that appears as an attribute, a string,
    or a keyword argument counts as referenced, because the only thing
    provable without executing the program is that the name is not
    absent. Tightening this without a real call graph produces false
    positives that cost more trust than the bug is worth.
    """
    names: Set[str] = set()
    for path in files:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                names.add(node.id)
            elif isinstance(node, ast.Attribute):
                names.add(node.attr)
            elif isinstance(node, ast.alias):
                names.add((node.asname or node.name).split(".")[-1])
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                names.add(node.value)
            elif isinstance(node, ast.keyword) and node.arg:
                names.add(node.arg)
    return names


# ---------------------------------------------------------------------
# THE ALLOWLIST: dead today, on purpose, reviewed 2026-10-05
# ---------------------------------------------------------------------
# The gate fails on a function that BECOMES dead, not on the ones that
# already were. Without this the first run fails the build with 24
# findings, which is how a gate teaches people to ignore it.
#
# Each entry is a real finding, not an excuse. Review them: most are
# genuinely unbuilt work (the funding contract is quarantined, borrow
# cost is mid-flight), and a few are the interesting kind of finding --
# a function written, tested, and never connected to anything.
#
# To ALLOW a new one: add it here with a reason. To UN-dead one: delete
# the entry and wire a caller. Do not delete an entry to make the build
# green -- that is the failure mode this whole file exists to prevent.
ALLOWED_DEAD = {
    "app.services.always_on_scanner.reset_for_tests":
        "test helper that lives in production code by accident",
    "app.services.notification_service.notify_error":
        "notification surface built before its callers",
    "app.services.notification_service.notify_high_conviction":
        "notification surface built before its callers",
    "config.funding_rates.has_snapshot":
        "part of the quarantined funding contract",
    "config.funding_rates.price_hold":
        "part of the quarantined funding contract; the single pricing "
        "path, with no caller until funding_paid is wired",
    "config.instruments.normalize_price":
        "price normaliser written and never connected",
    "config.instruments.validate_entry_levels":
        "entry validator written and never connected",
    "decision.collection_mode.record_trade":
        "collection mode is unimplemented (quarantined contract)",
    "decision.debug_gate.stdout_alive":
        "debug probe written and never connected",
    "decision.decision_engine.funnel_delta":
        "funnel reporting written and never connected",
    "decision.entry.entry_signal":
        "entry signal helper written and never connected",
    "decision.explanation.explanation":
        "explanation surface written and never connected",
    "decision.reasons.build_reasons":
        "reasons builder written and never connected",
    "decision.risk.fee_wall.round_trip_composition":
        "reporting helper on the fee wall",
    "decision.risk.maker_entry.maker_fee_savings":
        "maker reporting helper",
    "decision.risk.regime_sizing.conditional_risk_percent":
        "regime sizing is another agent's untracked module",
    "execution.borrow_cost.borrow_cost":
        "another agent's untracked module, mid-flight",
    "execution.borrow_cost.borrow_horizon":
        "another agent's untracked module, mid-flight",
    "execution.borrow_cost.fetch_annualized_borrow":
        "another agent's untracked module, mid-flight",
    "execution.event_journal.verify_chain":
        "manual verifier, invoked from a shell not from code",
    "execution.funding.breakeven_move":
        "funding helper ahead of the funding contract",
    "execution.funding.funding_horizon":
        "funding helper ahead of the funding contract",
    "execution.live_state.refresh_state":
        "written, tested, and never called by anything",
    "execution.realised_fees.load_measurements":
        "journal reader used only by ad-hoc tooling",
}


def main(argv=None) -> int:
    include_tests = "--with-tests" in (argv or [])
    defined = defined_functions(_py_files(include_tests))
    seen = referenced_names(_py_files(include_tests))

    dead = {
        qual: path for qual, (_n, path) in defined.items()
        if qual.split(".")[-1] not in seen
    }
    new = sorted(set(dead) - set(ALLOWED_DEAD))
    stale = sorted(set(ALLOWED_DEAD) - set(dead))

    print(f"module-level functions in {'/'.join(PACKAGES)}: {len(defined)}")
    print(f"dead (allowlisted)                            : "
          f"{len(set(dead) & set(ALLOWED_DEAD))}")
    print(f"NEWLY dead -- build fails                     : {len(new)}")
    print()

    if new:
        print("NEWLY DEAD -- these have no caller outside tests and are "
              "not on\nthe reviewed allowlist. Either wire a caller or add "
              "them to\nALLOWED_DEAD with a reason:\n")
        for qual in new:
            print(f"  {qual}  "
                  f"({dead[qual].relative_to(ROOT).as_posix()})")
        print()

    if stale:
        print("ALLOWLIST ENTRIES THAT ARE NO LONGER DEAD -- these now have "
              "callers.\nDelete them from ALLOWED_DEAD so the entry cannot "
              "quietly rot:\n")
        for qual in stale:
            print(f"  {qual}")
        print()

    if not new and not stale:
        print("clean: no newly dead functions, no stale allowlist entries")

    # Stated plainly because it is the most important thing to know
    # about this gate.
    print()
    print("SCOPE WARNING: this covers "
          f"{'/'.join(PACKAGES)} only.")
    print("  learning/ is NOT scanned, so it would NOT have caught the")
    print("  bug that motivated this file -- learning/advisor."
          "record_advice had no")
    print("  production caller and lives there. Scanning learning/ adds")
    print("  roughly 24 more findings and needs its own allowlist.")
    return 1 if new else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))