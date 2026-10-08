"""
Acceptance tests for `learning/maker_fill_audit.py` (item [1] of
docs/IMPLEMENTATION_PLAN_2026_10_04.md).

The plan's key requirement: "a test that a deliberately miscalibrated set
of probabilities is DETECTED — i.e. the audit CAN fail, so a passing run
means something." That is the most important test in this file. An audit
that cannot fail is decoration.
"""

import pytest

from learning.maker_fill_audit import (
    audit_rows, bin_index, bins_from_pairs, calibration_verdict,
    wilson_interval,
)


class TestWilson:
    def test_bounds_are_inside_zero_one(self):
        low, high = wilson_interval(1, 3)
        assert 0.0 <= low <= high <= 1.0

    def test_zero_total_returns_none(self):
        assert wilson_interval(0, 0) is None

    def test_small_n_interval_is_wide(self):
        # The whole reason intervals are reported: a 5/6 bin must not
        # read as a confident 83%.
        low, high = wilson_interval(5, 6)
        assert (high - low) > 0.3, (
            "a 6-sample bin must carry a wide interval, otherwise the "
            "audit reports confident nonsense at small n"
        )

    def test_large_n_interval_is_narrow(self):
        low, high = wilson_interval(500, 1000)
        assert (high - low) < 0.1


class TestBinning:
    def test_probabilities_land_in_expected_bins(self):
        assert bin_index(0.0) == 0
        assert bin_index(0.19) == 0
        assert bin_index(0.25) == 1
        assert bin_index(0.9) == 5
        assert bin_index(1.0) == 5

    def test_out_of_range_returns_none(self):
        assert bin_index(-0.1) is None
        assert bin_index(1.5) is None
        assert bin_index("abc") is None
        assert bin_index(None) is None

    def test_mean_assumed_is_reported_per_bin(self):
        bins = bins_from_pairs([(0.1, True), (0.15, False)])
        assert len(bins) == 1
        assert bins[0]["n"] == 2
        assert bins[0]["mean_assumed"] == pytest.approx(0.125)


class TestTheAuditCanFail:
    """The plan's central requirement, in four parts."""

    def test_inverted_probabilities_are_detected(self):
        # Deliberately MISCALIBRATED: assumed probability RISES across
        # three bins while the realised rate FALLS.
        #
        # Three bins, not two — with only two there is no trend to be
        # non-monotonic across, and the audit would (correctly) report a
        # clean rising trend. That is a property of the data, not a hole
        # in the audit, and it is why the middle bin exists here.
        pairs = []
        for _ in range(60):
            pairs.append((0.10, True))    # lowest assumed, highest realised
            pairs.append((0.55, True))    # mid assumed, mid realised
            pairs.append((0.90, False))   # highest assumed, lowest realised
        verdict = calibration_verdict(bins_from_pairs(pairs))
        assert verdict["verdict"] is False
        assert verdict["monotonic"] is False, (
            "rising assumed probability with a FALLING realised rate is the "
            "inversion this audit exists to catch"
        )
        assert "does NOT increase" in verdict["reason"]

    def test_flat_probabilities_are_detected(self):
        # Perfectly calibrated but uninformative: every bin at 50%.
        pairs = [(0.1, i % 2 == 0) for i in range(80)]
        pairs += [(0.9, i % 2 == 0) for i in range(80)]
        verdict = calibration_verdict(bins_from_pairs(pairs))
        assert verdict["verdict"] is False, (
            "a flat 50% fill rate carries no information about whether "
            "the assumed probability is right"
        )

    def test_too_few_bins_is_refused_not_guessed(self):
        verdict = calibration_verdict(bins_from_pairs([(0.1, True)] * 5))
        assert verdict["verdict"] is False
        assert verdict["monotonic"] is None
        assert "cannot be established" in verdict["reason"]

    def test_small_bins_excluded_from_the_verdict(self):
        # One huge low bin, one tiny high bin. The tiny one must not be
        # allowed to swing the verdict on its own.
        pairs = [(0.1, False)] * 100
        pairs += [(0.9, True)] * 3
        bins = bins_from_pairs(pairs)
        assert len([b for b in bins if b["usable_for_verdict"]]) == 1
        assert calibration_verdict(bins)["verdict"] is False


class TestGenuineCalibrationPasses:
    def test_a_truly_calibrated_model_is_reported_as_such(self):
        # Without this, "the audit can fail" could be satisfied by an audit
        # that always fails. Calibrated data MUST produce a pass.
        pairs = []
        pairs += [(0.10, i % 10 == 0) for i in range(200)]   # ~10%
        pairs += [(0.28, i % 10 < 3) for i in range(200)]    # ~30%
        pairs += [(0.55, i % 10 < 7) for i in range(200)]    # ~70%
        pairs += [(0.85, i % 10 < 9) for i in range(200)]    # ~90%

        verdict = calibration_verdict(bins_from_pairs(pairs))
        assert verdict["verdict"] is True, verdict["reason"]
        assert verdict["monotonic"] is True


class TestAuditRows:
    def _row(self, outcome="target", entry=100.0, target=101.0, stop=99.0):
        return {
            "symbol": "BTCUSD", "side": "BUY", "entry": entry,
            "target": target, "stop": stop, "outcome": outcome,
        }

    def test_unresolved_outcomes_are_excluded(self):
        rows = [self._row(outcome="open"), self._row(outcome="target")]
        assert audit_rows(rows, symbol="BTCUSD")["n_pairs"] == 1

    def test_unusable_rows_are_counted_not_hidden(self):
        broken = {"symbol": "BTCUSD", "side": "BUY", "outcome": "target"}
        report = audit_rows([broken], symbol="BTCUSD")
        assert report["n_pairs"] == 0
        assert report["skipped"] >= 1, (
            "rows dropped for missing geometry must be REPORTED, or a "
            "corpus yielding 0 usable rows looks like a corpus yielding 0"
        )

    def test_tp_fraction_is_used_when_target_absent(self):
        row = {"symbol": "BTCUSD", "side": "BUY", "entry": 100.0,
               "stop": 99.0, "tp_fraction": 0.01, "outcome": "target"}
        assert audit_rows([row], symbol="BTCUSD")["n_pairs"] == 1

    def test_report_states_what_it_does_not_measure(self):
        # A maker-fill audit that could be misread as "we measured real
        # fills" would be the most dangerous possible misreading.
        report = audit_rows([self._row()], symbol="BTCUSD")
        assert report["measures"] == "model_calibration"
        assert "real fills" in report["not_a_measure_of"]

    def test_symbol_filter_is_applied(self):
        other = self._row()
        other["symbol"] = "ETHUSD"
        assert audit_rows([self._row(), other], symbol="BTCUSD")["n_pairs"] == 1


class TestNoOutcomeLeakageIntoPrediction:
    def test_outcome_only_affects_the_realised_side(self):
        # The same geometry with opposite outcomes must produce the SAME
        # assumed probability. If it did not, the prediction would be
        # reading the answer.
        won = {"symbol": "B", "side": "BUY", "entry": 100.0,
               "target": 101.0, "stop": 99.0, "outcome": "target"}
        lost = dict(won, outcome="stop")

        won_bin = next(
            b for b in audit_rows([won], symbol="B")["bins"] if b["n"]
        )
        lost_bin = next(
            b for b in audit_rows([lost], symbol="B")["bins"] if b["n"]
        )
        assert won_bin["mean_assumed"] == pytest.approx(
            lost_bin["mean_assumed"]
        ), "the assumed probability must not depend on the outcome"
        assert won_bin["realised_rate"] == 1.0
        assert lost_bin["realised_rate"] == 0.0