"""One win-rate policy, and a test that fails when the tree disagrees.

Nine modules carried a win-rate target in seven spellings: 80, 75, 70 and
65, with nothing tying them together. Two of those were the SAME decision
written twice -- the validity gate and the approval bar -- which is how a
setup ends up "validated" and "not approved" at the same time with no way
to read which question was being answered.

`config/win_rate_policy.py` now defines each number once, by question, and
every consumer imports it. These tests are the enforcement half: a module
that starts carrying its own literal again fails here instead of drifting
quietly.
"""

import inspect
import re
from pathlib import Path

import pytest

from config.win_rate_policy import (
    EVIDENCE_DISPLAY_WIN_RATE,
    LEGACY_METRICS_WIN_RATE,
    PAPER_VALIDATION_WIN_RATE,
    POLICY_ORDER,
    VALIDATION_GATE_WIN_RATE,
)

ROOT = Path(__file__).resolve().parent.parent
SCANNED = (
    "config",
    "backtesting",
    "paper_trading",
    "tools",
    "decision",
    "execution",
    "app",
    "strategy",
    "learning",
    "core",
)
POLICY_FILE = "config/win_rate_policy.py"

# A binding is an assignment or an annotated default. A call site passing
# `target_win_rate=60.0` is a caller choosing a value for one test, not a
# second definition of the policy, so it is deliberately not matched.
BINDINGS = (
    re.compile(r"^\s*target_win_rate\s*:\s*(?:float|int)?\s*=\s*[0-9.]+"),
    re.compile(r"^\s*TARGET_WIN_RATE\s*=\s*[0-9.]+"),
    re.compile(r"^\s*P0_2_NOMINAL_WIN_RATE\s*=\s*[0-9.]+"),
)


class TestThePolicyItself:
    def test_the_targets_are_ordered_display_below_paper_below_gate(self):
        assert POLICY_ORDER == tuple(sorted(POLICY_ORDER))

    def test_the_gate_is_the_strictest_target(self):
        assert VALIDATION_GATE_WIN_RATE == max(POLICY_ORDER)

    def test_the_gate_is_80(self):
        """Named so a quiet re-tune of the live bar has to edit this too."""
        assert VALIDATION_GATE_WIN_RATE == 80.0


class TestEveryConsumerReadsThePolicy:
    def test_the_validity_gate_default(self):
        from backtesting.strategy_validator import ValidationThresholds

        assert (
            ValidationThresholds().target_win_rate
            == VALIDATION_GATE_WIN_RATE
        )

    def test_the_approval_bar_agrees_with_the_gate(self):
        """The disagreement P0-2 exists to remove: one predicate, one number."""
        from backtesting.validation_pipeline import P0_2_NOMINAL_WIN_RATE

        assert P0_2_NOMINAL_WIN_RATE == VALIDATION_GATE_WIN_RATE

    def test_the_paper_validation_report(self):
        from paper_trading.validation import TARGET_WIN_RATE

        assert TARGET_WIN_RATE == PAPER_VALIDATION_WIN_RATE

    def test_the_paper_metrics_legacy_default(self):
        from paper_trading import metrics

        default = inspect.signature(
            metrics.validation_status
        ).parameters["target_win_rate"].default
        assert default == LEGACY_METRICS_WIN_RATE

    def test_the_paper_engine_defaults(self):
        from paper_trading.engine import PaperTradingEngine

        for name in ("validation_status", "strategy_research",
                     "validation_report"):
            default = inspect.signature(
                getattr(PaperTradingEngine, name)
            ).parameters["target_win_rate"].default
            assert default == PAPER_VALIDATION_WIN_RATE, name

    def test_the_strategy_research_default(self):
        from paper_trading.strategy_research import evaluate_strategies

        default = inspect.signature(
            evaluate_strategies
        ).parameters["target_win_rate"].default
        assert default == PAPER_VALIDATION_WIN_RATE

    def test_the_learning_evidence_chain(self):
        from learning.evidence import TARGET_WIN_RATE as evidence_bar
        from learning.statistical_validation import (
            TARGET_WIN_RATE as fold_bar,
        )

        assert evidence_bar == VALIDATION_GATE_WIN_RATE
        assert fold_bar == PAPER_VALIDATION_WIN_RATE

    def test_the_display_band_tools(self):
        from tools.accrual_dashboard import TARGET_WIN_RATE as dashboard_bar
        from tools.target_geometry_sweep import TARGET_WIN_RATE as sweep_bar

        assert dashboard_bar == EVIDENCE_DISPLAY_WIN_RATE
        assert sweep_bar == EVIDENCE_DISPLAY_WIN_RATE

    def test_no_display_band_has_climbed_above_a_real_bar(self):
        assert EVIDENCE_DISPLAY_WIN_RATE < PAPER_VALIDATION_WIN_RATE
        assert PAPER_VALIDATION_WIN_RATE < VALIDATION_GATE_WIN_RATE


class TestNoModuleBindsItsOwnLiteral:
    def test_only_the_policy_module_holds_a_win_rate_literal(self):
        offenders = []
        held = []
        for folder in SCANNED:
            base = ROOT / folder
            if not base.is_dir():
                continue
            for path in base.rglob("*.py"):
                rel = path.relative_to(ROOT).as_posix()
                if rel == POLICY_FILE:
                    continue
                # rglob("*.py") also yields DIRECTORIES whose name
                # ends in .py -- decision/signal_scoring.py is one.
                # Opening one for read raises PermissionError on
                # Windows, which the OSError handler below would
                # mislabel as "held by another agent", permanently
                # skipping this guard. A non-file holds no literals.
                if not path.is_file():
                    continue
                try:
                    text = path.read_text(
                        encoding="utf-8", errors="replace"
                    )
                except OSError:
                    # Another agent is mid-write on this file and Windows
                    # denies the read. That is the normal state of a shared
                    # checkout, so it must not fail a guard -- but it must
                    # not pass silently either: the skip below names it.
                    held.append(rel)
                    continue
                for number, line in enumerate(text.splitlines(), 1):
                    if any(pattern.match(line) for pattern in BINDINGS):
                        offenders.append(f"{rel}:{number}: {line.strip()}")
        assert offenders == [], (
            "a win-rate target is defined outside config/win_rate_policy.py:\n"
            + "\n".join(offenders)
        )
        if held:
            pytest.skip(
                f"{len(held)} source file(s) held by another process and not "
                f"scanned: {', '.join(held)}"
            )
