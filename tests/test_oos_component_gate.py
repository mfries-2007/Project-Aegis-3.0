"""Tests for tools/oos_component_gate.py — the out-of-sample component gate.

The harness exists because a confidence component can always be found to
"work" on the window you searched. So its contract is FAIL-CLOSED: under
almost any circumstance the answer is "no", and shipping requires positive
evidence on a window the component was not chosen on.

These tests pin that asymmetry deliberately. A gate that passes on thin
or ambiguous evidence is worse than no gate, because it manufactures
false confidence in exactly the place the project has already been
burned — a score that reorders nothing.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.confidence_calibration import _spearman  # noqa: E402
from tools.oos_component_gate import (  # noqa: E402
    MIN_OUTCOME_N,
    MIN_RHO,
    _evaluate,
    _verdict,
)


def _result(**overrides):
    base = {
        "component": "adx_strong",
        "n": 40,
        "paired_n": 40,
        "fire_rate": 0.25,
        "fire_rate_ok": True,
        "rho_total_only": 0.05,
        "rho_component_only": 0.10,
        "rho_combined": 0.45,
    }
    base.update(overrides)
    return base


def _rows(n=40):
    rows = []
    for i in range(n):
        rows.append(
            {
                "raw_score": 50 + (i % 10),
                "parts": {"adx_strong": 7 if i % 4 == 0 else 0},
                "realized_r": float(i % 7) - 3.0,
            }
        )
    return rows


class TestVerdictIsFailClosed:
    def test_strong_correlation_passes(self):
        ok, why = _verdict(_result())
        assert ok, why
        assert "PASS" in why

    def test_thin_sample_fails(self):
        ok, why = _verdict(_result(n=MIN_OUTCOME_N - 1, paired_n=10))
        assert not ok
        assert "INSUFFICIENT" in why

    def test_constant_component_fails_as_non_discriminating(self):
        ok, why = _verdict(_result(fire_rate=0.95, fire_rate_ok=False))
        assert not ok
        assert "NOT DISCRIMINATING" in why

    def test_weak_correlation_fails(self):
        ok, why = _verdict(_result(rho_combined=0.12))
        assert not ok
        assert "FAILS" in why

    def test_inverted_correlation_fails_and_says_so(self):
        ok, why = _verdict(_result(rho_combined=-0.55))
        assert not ok
        assert "anti-predicts" in why

    def test_missing_correlation_is_inconclusive_not_a_pass(self):
        ok, why = _verdict(_result(rho_combined=None))
        assert not ok
        assert "INCONCLUSIVE" in why

    def test_exactly_at_the_threshold_passes(self):
        ok, _ = _verdict(_result(rho_combined=MIN_RHO))
        assert ok

    def test_exactly_below_the_threshold_fails(self):
        ok, _ = _verdict(_result(rho_combined=MIN_RHO - 0.001))
        assert not ok


class TestSpearman:
    def test_perfect_positive_is_one(self):
        xs = list(range(20))
        ys = [v * 2.0 for v in xs]
        rho, n = _spearman(xs, ys)
        assert n == 20
        assert rho is not None and rho > 0.999

    def test_perfect_inverse_is_minus_one(self):
        xs = list(range(20))
        ys = [-float(v) for v in xs]
        rho, _ = _spearman(xs, ys)
        assert rho is not None and rho < -0.999

    def test_too_few_points_yields_none(self):
        rho, n = _spearman([1, 2, 3], [1.0, 2.0, 3.0])
        assert rho is None and n == 3

    def test_unresolved_outcomes_are_dropped_not_zeroed(self):
        xs = list(range(10))
        ys = [None] * 5 + [float(i) for i in range(5)]
        rho, n = _spearman(xs, ys)
        assert n == 5, "None outcomes must be excluded, not treated as 0"


class TestEvaluate:
    def test_combined_is_total_plus_component(self):
        rows = _rows()
        result = _evaluate(rows, "adx_strong")
        assert result["n"] == len(rows)
        assert result["component"] == "adx_strong"
        # The component fires on i % 4 == 0 -> exactly a quarter.
        assert abs(result["fire_rate"] - 0.25) < 0.01

    def test_missing_component_counts_as_zero_not_crash(self):
        result = _evaluate(_rows(), "no_such_component")
        assert result["fire_rate"] == 0.0
        assert result["rho_component_only"] is None

    def test_fire_rate_gate_is_reported(self):
        rows = _rows()
        for row in rows:
            row["parts"]["adx_strong"] = 7
        result = _evaluate(rows, "adx_strong")
        assert result["fire_rate"] == 1.0
        assert result["fire_rate_ok"] is False


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit("run with pytest")