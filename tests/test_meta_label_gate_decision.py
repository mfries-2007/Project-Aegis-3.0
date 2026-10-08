"""
The meta-label gate must carry an EXPLICIT, TEST-ENFORCED verdict.

Why this test exists: `learning/meta_labeling.py` documents a NO-SHIP
decision and its docstring claims "if anyone wires META_THRESHOLD into the
live path, the test below fails". At the time of writing no such test
existed — the claim was prose. That is precisely the round8 failure mode:
a decision recorded as a comment, not as a constraint, so "unwired because
nobody decided" is indistinguishable from "unwired because it was judged
and rejected".

These tests make the decision a constraint. They FAIL LOUDLY when someone
wires the meta-label gate into a live execution path without first
reversing the decision deliberately.
"""

import ast
import pathlib

from learning import meta_labeling


def test_ship_decision_is_explicit_not_implied():
    """An unwired component must state a verdict, not leave one implied."""
    status = meta_labeling.meta_ship_status()

    assert status["decision"] in ("research_only", "ship_behind_flag"), (
        f"unrecognised META_SHIP_DECISION: {status['decision']!r}"
    )
    assert isinstance(status["shipped"], bool)
    # The reason must be populated. An empty reason means a decision with
    # no reasoning, which is a decision nobody actually made.
    assert len(status["reason"]) > 40, "ship decision carries no reasoning"


def test_current_verdict_is_no_ship_and_that_is_consistent():
    """Today the answer is NO-SHIP, and shipped=False must agree with it."""
    status = meta_labeling.meta_ship_status()

    assert status["decision"] == "research_only"
    assert status["shipped"] is False

    # The improvement is real but lands below zero. Both facts matter, so
    # both are asserted: a future edit that claims a win while the net R
    # is still negative would be the exact misreading to guard against.
    assert status["net_r_after"] > status["net_r_before"], (
        "the reported improvement must actually be an improvement"
    )
    assert status["net_r_after"] < 0.0, (
        "net R is no longer negative — the recorded verdict and its "
        "justification are stale and MUST be re-derived, not silently "
        "kept"
    )


def test_meta_threshold_is_not_wired_into_any_live_execution_path():
    """META_THRESHOLD must not appear in the LIVE decision or execution path.

    Research and reporting code may read it freely — that is the point of
    a research-only component. What is forbidden is a live path importing
    or referencing it, because the recorded verdict is NO-SHIP.

    Scanned by PARSING rather than by grep so a string mention, a comment
    or a docstring cannot produce a false pass or a false failure.
    """
    root = pathlib.Path(__file__).resolve().parent.parent

    live_packages = ("decision", "execution", "backtesting")
    offenders = []

    for package in live_packages:
        directory = root / package
        if not directory.is_dir():
            continue
        for path in directory.rglob("*.py"):
            if "test" in path.name.lower():
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (OSError, SyntaxError):
                continue

            for node in ast.walk(tree):
                # An import of the module at all is the strongest signal.
                if isinstance(node, ast.ImportFrom):
                    names = {alias.name for alias in node.names}
                    if names & {"meta_labeling", "meta_label_status"}:
                        offenders.append(f"{path}: imports {sorted(names)}")
                # A reference to the threshold constant by name.
                elif isinstance(node, ast.Name):
                    if node.id in ("META_THRESHOLD", "META_SHIP_DECISION"):
                        offenders.append(f"{path}: references {node.id}")
                elif isinstance(node, ast.Attribute):
                    if node.attr in ("META_THRESHOLD", "META_SHIP_DECISION"):
                        offenders.append(
                            f"{path}: references {node.attr} at line "
                            f"{node.lineno}"
                        )

    assert not offenders, (
        "META_THRESHOLD / META_SHIP_DECISION reached a LIVE path, but the "
        "recorded verdict is NO-SHIP (research_only). Wiring it requires "
        "deliberately setting META_SHIP_DECISION='ship_behind_flag' and "
        "re-running the walk-forward on the regenerated corpus:\n  "
        + "\n  ".join(offenders)
    )


def test_reversing_the_decision_requires_editing_the_constant():
    """The ship path must be a deliberate edit, not a runtime toggle.

    A 'shipped' flag read from config would let the decision be flipped by
    a settings change, which is the omission this module exists to prevent.
    """
    assert meta_labeling.META_SHIP_DECISION == "research_only"

    status = meta_labeling.meta_ship_status()
    assert status["shipped"] is False
    # take_rate and net R are carried so a report cannot print the
    # improvement without also printing that it is still negative.
    assert status["take_rate"] < 0.20, (
        "take rate moved substantially — re-derive the threshold"
    )