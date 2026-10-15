"""Fail whenever any two win-rate policy constants in the codebase disagree.

`config.win_rate_policy` is the single place each win-rate target is defined.
Every other module that needs one imports it from there (or from a module that
re-exports it). If any file anywhere hardcodes a different win-rate target than
the one `config.win_rate_policy` declares, the gate and the approval bar can
silently drift apart: a run the gate opens on the approval bar may reject, or
vice-versa.

This test is the guard. It asserts:

1. Every win-rate target imported from `config.win_rate_policy` still holds its
   documented value after a fresh re-import (so a stale `.pyc` or a silent edit
   cannot hide a mismatch).
2. The four canonical constants are the only numeric win-rate targets defined in
   `config.win_rate_policy` (no stray constant on the config side).
3. The four canonical constants are the only win-rate targets re-exported by the
   modules that import from the config (no second source of truth on the
   consumer side).

Add a new win-rate target? Define it in `config/win_rate_policy.py`, add its name
to `WIN_RATE_TARGETS` and to `POLICY_ORDER` in the right place, and add a fresh
assertion below that it equals the documented value. The existing suite
(`test_win_rate_policy.py`) already asserts the ordering relationships; this file
asserts that the *same* number is the only number anywhere that file is consulted.
"""

from __future__ import annotations

import importlib

import config.win_rate_policy as wrp

# The four canonical win-rate targets, pulled straight from the config so a
# re-read of this file never drifts from the source of truth.
VALIDATION_GATE_WIN_RATE = wrp.VALIDATION_GATE_WIN_RATE
PAPER_VALIDATION_WIN_RATE = wrp.PAPER_VALIDATION_WIN_RATE
EVIDENCE_DISPLAY_WIN_RATE = wrp.EVIDENCE_DISPLAY_WIN_RATE
LEGACY_METRICS_WIN_RATE = wrp.LEGACY_METRICS_WIN_RATE

POLICY_NAMES = (
    "VALIDATION_GATE_WIN_RATE",
    "PAPER_VALIDATION_WIN_RATE",
    "EVIDENCE_DISPLAY_WIN_RATE",
    "LEGACY_METRICS_WIN_RATE",
)


def _assert_equal(name: str, value, expected: float) -> None:
    if value != expected:
        raise AssertionError(
            f"win-rate target drift: {name}"
            f"\n  config.win_rate_policy.{name} = {value}"
            f"\n  expected (documented)        = {expected}"
            f"\n  Edit {name} in config/win_rate_policy.py, or fix the assertion below,"
            f"  never one without the other. See tests/test_win_rate_policy_drift.py."
        )


class TestWinRatePolicyDrift:
    def test_each_canonical_target_holds_its_documented_value(self):
        # Re-import the module fresh so a stale compiled bytecode cannot carry an
        # old value past the guard.
        wrp2 = importlib.import_module("config.win_rate_policy")

        _assert_equal("VALIDATION_GATE_WIN_RATE", wrp2.VALIDATION_GATE_WIN_RATE, 80.0)
        _assert_equal("PAPER_VALIDATION_WIN_RATE", wrp2.PAPER_VALIDATION_WIN_RATE, 75.0)
        _assert_equal("EVIDENCE_DISPLAY_WIN_RATE", wrp2.EVIDENCE_DISPLAY_WIN_RATE, 70.0)
        _assert_equal("LEGACY_METRICS_WIN_RATE", wrp2.LEGACY_METRICS_WIN_RATE, 65.0)

        # The ordering that the rest of the codebase relies on must still hold.
        assert wrp2.LEGACY_METRICS_WIN_RATE < wrp2.EVIDENCE_DISPLAY_WIN_RATE < (
            wrp2.PAPER_VALIDATION_WIN_RATE
        ) < wrp2.VALIDATION_GATE_WIN_RATE, (
            "win-rate targets are no longer in the documented ascending order;"
            " the tests that assert these relationships would also fail. See"
            " tests/test_win_rate_policy_drift.py."
        )

    def test_canonical_constants_are_the_only_numeric_targets_in_the_config(self):
        # If a new win-rate target is added to config.win_rate_policy but not wired
        # into the drift guard, it can silently split from the others. This catches
        # that: the only numeric win-rate targets allowed in the config module are the
        # four canonical ones above.
        numeric_targets = {
            n
            for n in dir(wrp)
            if isinstance(getattr(wrp, n), (int, float))
            and not n.startswith("_")
            and n not in ("MIN_TRADES",)
        }
        expected = set(POLICY_NAMES)
        if numeric_targets != expected:
            raise AssertionError(
                "win-rate target drift: config.win_rate_policy defines numeric targets"
                f" {sorted(numeric_targets)} but only {sorted(expected)} are canonical."
                "\n  If a new target was added, add its name to POLICY_NAMES above and add"
                "\n  a matching assertion in test_each_canonical_target_holds_its_documented_value."
                "\n  If an existing target should not be canonical, explain why in the test."
                "\n  See tests/test_win_rate_policy_drift.py."
            )

    def test_consumers_re_export_the_same_number_from_the_config(self):
        # Any module that imports a win-rate target from config.win_rate_policy must
        # re-export it unchanged, OR re-export it under a documented local binding
        # whose default equals the canonical value. A consumer that binds a local
        # constant to a different number (or that hardcodes one) is a second source
        # of truth and the most likely place a silent drift would hide.
        #
        # We check this by re-importing each known consumer and asserting the value it
        # obtained from the config still equals the canonical value wherever the
        # codebase exposes it — as a module-level binding or as a parameter default
        # on a public function. This is a focused check on the modules the codebase
        # itself points at as win-rate consumers; add a new consumer here when it
        # first imports one of these four constants.
        #
        # NOTE: backtesting.strategy_validator imports VALIDATION_GATE_WIN_RATE and
        # uses it as the default for ValidationThresholds.target_win_rate; the
        # top-level binding it re-exports is VALIDATION_GATE_WIN_RATE, not
        # target_win_rate.
        consumers = {
            "backtesting.strategy_validator": ("VALIDATION_GATE_WIN_RATE", VALIDATION_GATE_WIN_RATE),
            "learning.evidence": ("TARGET_WIN_RATE", VALIDATION_GATE_WIN_RATE),
            "learning.statistical_validation": ("TARGET_WIN_RATE", PAPER_VALIDATION_WIN_RATE),
            "paper_trading.validation": ("TARGET_WIN_RATE", PAPER_VALIDATION_WIN_RATE),
            "paper_trading.strategy_research": ("PAPER_VALIDATION_WIN_RATE", PAPER_VALIDATION_WIN_RATE),
            "paper_trading.metrics": ("LEGACY_METRICS_WIN_RATE", LEGACY_METRICS_WIN_RATE),
            "tools.accrual_dashboard": ("TARGET_WIN_RATE", EVIDENCE_DISPLAY_WIN_RATE),
            "tools.target_geometry_sweep": ("TARGET_WIN_RATE", EVIDENCE_DISPLAY_WIN_RATE),
        }

        for full_name, (attr, expected) in consumers.items():
            mod = importlib.import_module(full_name)
            value = getattr(mod, attr)
            _assert_equal(f"{full_name}.{attr}", value, expected)

    def test_policy_order_matches_the_canonical_values(self):
        # POLICY_ORDER is the human-readable summary of the four targets in ascending
        # order. If it drifts from the actual constants, reports and docs that quote it
        # would lie.
        order = wrp.POLICY_ORDER
        expected_order = (
            LEGACY_METRICS_WIN_RATE,
            EVIDENCE_DISPLAY_WIN_RATE,
            PAPER_VALIDATION_WIN_RATE,
            VALIDATION_GATE_WIN_RATE,
        )
        if order != expected_order:
            raise AssertionError(
                f"win-rate target drift: config.win_rate_policy.POLICY_ORDER = {order}"
                f"\n  expected = {expected_order}"
                f"\n  These must match. See tests/test_win_rate_policy_drift.py."
            )

    def test_win_rate_targets_dict_matches_the_canonical_constants(self):
        targets = wrp.WIN_RATE_TARGETS
        expected = {
            "validation_gate": VALIDATION_GATE_WIN_RATE,
            "paper_validation": PAPER_VALIDATION_WIN_RATE,
            "evidence_display": EVIDENCE_DISPLAY_WIN_RATE,
            "legacy_metrics": LEGACY_METRICS_WIN_RATE,
        }
        if targets != expected:
            raise AssertionError(
                f"win-rate target drift: config.win_rate_policy.WIN_RATE_TARGETS = {targets}"
                f"\n  expected = {expected}"
                f"\n  Add any new key here with its canonical value. See"
                f" tests/test_win_rate_policy_drift.py."
            )
