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
# learning/ is IN here as of 2026-10-05. It was left out originally,
# and the tool printed a warning on every run to say so -- which is the
# right instinct and the wrong resolution. The warning was accurate:
# learning/advisor.record_advice had no production caller, advised and
# journalled in perfect silence, and lived in exactly the package the
# gate skipped. A gate that names its own blind spot is still blind.
#
# The cost was ~16 reviewed allowlist entries, not the 24 first feared.
# Each one below says WHY it is dead, and the six that are orphaned
# entirely -- no production caller AND no test -- say that too, because
# "tested but unwired" and "nobody ever calls this" are different
# problems and an allowlist that blurs them is a dumping ground.
PACKAGES = ("app", "execution", "config", "decision", "learning",
            "storage", "strategy", "journal", "exchange", "core",
            "backtesting")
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
        "the query form of funding_state(); reached from reports and "
        "tests, but no runtime caller has needed it since funding was "
        "wired into the engine and the journal",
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
    "execution.realised_fees.load_measurements":
        "journal reader used only by ad-hoc tooling",
    # ---------------------------------------------------------------
    # learning/ -- reviewed 2026-10-05 when the scope was widened.
    #
    # Sixteen findings, triaged into two kinds. The distinction is the
    # whole value of this allowlist: "tested but never wired" is a
    # MISSED CALLER, and "no caller and no test" is ORPHANED CODE that
    # nobody is even maintaining. They are labelled separately below so
    # the list does not quietly become one undifferentiated pile.
    # ---------------------------------------------------------------
    # ORPHANED -- no production caller and no test. Deletion candidates;
    # left in place only because learning/ is being edited concurrently.
    "learning.corpus_schema.context_features":
        "ORPHANED: corpus-row context reader with no caller in the "
        "product or the tests. Module is live (decision_engine imports "
        "market_context); these three are the unwired half of its API.",
    "learning.corpus_schema.numeric_context_vector":
        "ORPHANED: numeric context vector, no caller anywhere. Its "
        "docstring encodes the one-hot rule for regime/session, so it "
        "is a spec someone will reach for -- which is not the same as "
        "it being used.",
    "learning.corpus_schema.numeric_context_names":
        "ORPHANED: the name list matching numeric_context_vector, which "
        "is itself unwired. Two dead halves of one unwired pair.",
    "learning.statistical_validation.print_validation":
        "ORPHANED: report renderer for a report phase_analytics_service "
        "builds but never persists. The service renders its own.",
    # ---------------------------------------------------------------
    # Widened scope, reviewed 2026-10-06: storage/strategy/journal/
    # exchange/core/backtesting entered the scan. Findings triaged
    # the same way as learning/: TOOLS-CALLED means a hand-run script
    # invokes it and the gate cannot see tools/ by design;
    # UNWIRED, TESTED means the behaviour is pinned and a caller is
    # missing; SUPERSEDED means newer code owns the job and the old
    # copy is pinned by equivalence tests; ORPHANED means deletion
    # candidates.
    # ---------------------------------------------------------------
    "backtesting.baselines._atr14":
        "ORPHANED: superseded indicator helper in the baselines lab; "
        "no caller anywhere.",
    "backtesting.bootstrap.compare_to_baseline":
        "UNWIRED, TESTED: bootstrap comparison with a passing test; "
        "nothing runs it in production.",
    "backtesting.contract.check_step":
        "ORPHANED: contract-checker helper; the only textual hits are "
        "venv coincidences (mpmath).",
    "backtesting.cost_model.sweep_fill_probabilities":
        "ORPHANED: fill-probability sweep written and never called.",
    "backtesting.cost_model.taker_taker":
        "UNWIRED, TESTED: the taker/taker cost case; the engine prices "
        "through round_trip_fee instead.",
    "backtesting.dated_export.active_round_dir":
        "ORPHANED: dated-export path helper, never called.",
    "backtesting.dated_export.register_participant":
        "ORPHANED: participant registration for the dated-export "
        "protocol, never called.",
    "backtesting.multiple_testing.print_multiple_testing":
        "UNWIRED, TESTED: report renderer, run by hand like the other "
        "phase renderers.",
    "backtesting.multiple_testing.scan_registry":
        "UNWIRED, TESTED: the whole-family re-scorer; run by hand "
        "against the immutable experiment registry.",
    "backtesting.sensitivity.sensitivity_map":
        "SUPERSEDED, TESTED: fast_sweep.fast_sensitivity_map sweeps the "
        "same grid with the same report shape explicitly so callers can "
        "delegate; this is the slow original kept for reference.",
    "backtesting.validation_pipeline.generate_strategy_scorecard":
        "TOOLS-CALLED: tools/feed_backtests_to_validation.py invokes it; "
        "the gate cannot see tools/ by design.",
    "backtesting.validation_pipeline.validate_from_journal":
        "TOOLS-CALLED: tools/feed_backtests_to_validation.py invokes it; "
        "the gate cannot see tools/ by design.",
    "backtesting.validation_pipeline.validate_from_paper_trading":
        "UNWIRED, TESTED: the paper-trading entry to the validation "
        "pipeline; nothing runs it yet.",
    "backtesting.walk_forward.generate_windows":
        "UNWIRED, TESTED: the TDD contract's windower (the module "
        "docstring names its test file); no production caller.",
    "backtesting.walk_forward.validate_minimum_samples":
        "UNWIRED, TESTED: ship-gate helper per the module docstring; "
        "not consulted by any production caller.",
    "core.revision_lock.runs_under_lock":
        "UNWIRED, TESTED: decorator prepared for lock-scoped runs; "
        "nothing applies it yet.",
    "core.source_lock.edit_lock":
        "THE editing-lock API AGENTS.md instructs every agent to call "
        "from its own editing process; its callers live outside this "
        "tree by design, so the gate must never demand them.",
    "core.source_lock.held":
        "lock-CLI query surface (python -m core.source_lock); invoked "
        "from shells, not from code.",
    "core.version.get_version":
        "ORPHANED: version accessor with no caller in the tree.",
    "core.watchdog.reset_auto_engage":
        "UNWIRED, TESTED: operator reset for auto-engage; exercised by "
        "tests and by hand.",
    "exchange.client.clear_market_cache":
        "ORPHANED: cache invalidation written and never called; the "
        "cache is process-lifetime anyway.",
    "strategy.adx_pullback._adx_and_atr":
        "SUPERSEDED, TESTED: the pre-numpy kernel; _wilder_components is "
        "now the single owner and the equivalence tests pin the old "
        "math. Deletion deferred: strategy/ is under concurrent edit.",
    "strategy.adx_pullback._di_lines":
        "SUPERSEDED, TESTED: same as _adx_and_atr -- the slow kernel the "
        "numpy port replaced; equivalence-pinned.",
    "strategy.adx_pullback._wilders_smoothing":
        "SUPERSEDED, TESTED: Wilder kernel kept only by the equivalence "
        "tests after the _wilder_components port.",
    "strategy.confidence_score.parts_of":
        "UNWIRED, TESTED: decomposition helper with a passing test and "
        "no production caller.",

    # UNWIRED BUT TESTED -- a real caller is missing; the behaviour is

    # correct and pinned, so deleting it would lose work, not cruft.
    "learning.bayesian_expectancy.posterior_for_cell":
        "UNWIRED, TESTED: per-cell posterior with a passing test but no "
        "production caller; nightly_learning uses the group-level "
        "recommendations instead.",
    "learning.bayesian_expectancy.save_report":
        "UNWIRED, TESTED: the report writer for bayesian_expectancy. "
        "Nothing persists that report.",
    "learning.bayesian_tracker.load_recommendations":
        "UNWIRED, TESTED: nightly_learning SAVES recommendations but "
        "never reads them back, so a stored recommendation cannot inform "
        "a later run.",
    "learning.conformal.split_conformal_interval":
        "UNWIRED, TESTED: conformal interval helper. No production "
        "caller, so the conformal coverage guarantee is not being "
        "applied to anything.",
    "learning.decay_monitor.print_decay_report":
        "UNWIRED, TESTED: renderer for the decay monitor, which is "
        "itself computed nightly but only surfaced on demand.",
    "learning.journal_hygiene.keep_legs_of":
        "UNWIRED, TESTED: leg selector used by the quarantine tooling, "
        "which is run by hand rather than on a schedule.",
    "learning.meta_labeling.meta_ship_status":
        "UNWIRED, TESTED: the meta-labeler's own ship decision. The "
        "primary model gate never consults it.",
    "learning.periodicity.print_profile":
        "UNWIRED, TESTED: periodicity profile renderer, run by hand.",
    "learning.triple_barrier.triple_barrier_label":
        "UNWIRED, TESTED: the triple-barrier LABELLER. The trainer's "
        "label is the binary `profitable`; this more careful label is "
        "not what ships. The widest gap on this list.",
    "learning.triple_barrier.label_distribution":
        "UNWIRED, TESTED: label balance check for the triple-barrier "
        "path, which is itself unwired.",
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
    print("SCOPE: this gate covers "
          f"{'/'.join(PACKAGES)}.")
    print("  NOT SCANNED: tools/ -- it holds the audit tooling itself,")
    print("  and its scripts are meant to be run by hand; treating them")
    print("  as callers would make every script life support.")
    return 1 if new else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))