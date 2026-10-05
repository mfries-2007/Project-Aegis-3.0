"""Trial accounting must tighten the gate, and must not break it.

Two claims are load-bearing here and both are easy to get wrong in the
direction that looks like rigour:

1. The correction has to actually REMOVE a group. A term that is
   computed, recorded, and never consulted is a comment with extra
   steps -- the exact failure `tools/dead_code_audit.py` exists to
   catch, in the one place nobody would think to look.
2. The model ship gate must stay advisory. Wiring a trial term into
   `gate_verdict` would stop models shipping on a criterion nobody has
   calibrated against the recorded baselines.
"""

import pytest

from learning import trial_accounting as ta


class TestBinomialTail:
    def test_matches_the_closed_form_on_a_coins_case(self):
        # P(X >= 7) for 10 fair coins is (C(10,7)+C(10,8)+C(10,9)+C(10,10))/1024
        # = (120 + 45 + 10 + 1) / 1024 = 0.171875
        assert ta.binomial_tail_at_least(7, 10, 0.5) == pytest.approx(
            176 / 1024
        )

    def test_boundaries(self):
        assert ta.binomial_tail_at_least(0, 10, 0.5) == 1.0
        assert ta.binomial_tail_at_least(11, 10, 0.5) == 0.0
        assert ta.binomial_tail_at_least(3, 0, 0.5) is None

    def test_tail_is_monotone_in_successes(self):
        """A bigger win count must never look less surprising."""
        tails = [
            ta.binomial_tail_at_least(k, 60, 0.5) for k in range(20, 51)
        ]
        assert tails == sorted(tails, reverse=True)


class TestBestOfN:
    def test_one_trial_is_the_plain_tail(self):
        single = ta.best_of_n_significance(7, 1, 10)
        assert single["significance"] == pytest.approx(176 / 1024)

    def test_looking_at_more_groups_makes_a_result_less_impressive(self):
        """The whole point. The same 70% group, examined once, is
        borderline; examined forty times, it is the expected maximum of
        noise."""
        one = ta.best_of_n_significance(7, 1, 10)["significance"]
        forty = ta.best_of_n_significance(7, 40, 10)["significance"]
        assert forty > one

    def test_a_real_edge_still_survives_many_trials(self):
        """A correction that rejects everything is not a correction, it
        is a veto. 45/50 wins by coin chance is ~1e-11 per draw, so even
        the best of a thousand groups is significant."""
        result = ta.best_of_n_significance(45, 1000, 50)
        assert result["significant"] is True
        assert result["significance"] < ta.SIGNIFICANCE_BAR

    def test_zero_trials_refuses_to_claim_a_correction(self):
        result = ta.best_of_n_significance(7, 0, 10)
        assert result["significance"] is None
        assert result["significant"] is False
        assert result["reason"]


class TestExpectedBestWinRate:
    def test_rises_with_the_number_of_groups(self):
        few = ta.expected_best_win_rate(2, 200)
        many = ta.expected_best_win_rate(500, 200)
        assert few < many

    def test_needs_at_least_two_groups_to_mean_anything(self):
        assert ta.expected_best_win_rate(1, 200) is None

    def test_agrees_with_the_normal_quantile(self):
        """Cross-check the hand-rolled erfinv against the stdlib, which
        has no erfinv but does have NormalDist. 1e-6 is far tighter
        than a win rate is ever reported."""
        import statistics

        for quantile in (0.01, 0.05, 0.25, 0.75, 0.95, 0.99):
            assert ta._norm_inv_cdf(quantile) == pytest.approx(
                statistics.NormalDist().inv_cdf(quantile), abs=1e-6
            )

    def test_rejects_probabilities_off_the_open_unit_interval(self):
        for bad in (0.0, 1.0, -0.1, 1.4):
            with pytest.raises(ValueError):
                ta._norm_inv_cdf(bad)


class TestDescribeNeverFabricatesADeflatedSharpe:
    def test_deflated_sharpe_is_none_with_a_reason(self):
        block = ta.describe(63, wins=30, observations=50)
        assert block["deflated_sharpe"] is None
        assert "no trial Sharpe set is recorded" in (
            block["deflated_sharpe_reason"]
        )
        assert "sensitivity.py" in block["deflated_sharpe_reason"], (
            "the reason must point at where a trial set IS recorded, so a "
            "reader can tell 'not collected' from 'not possible'"
        )


# 40 wins in 60 trades (66.7%). Chosen deliberately: it is BORDERLINE.
# On its own, P(>= 40 heads in 60 coin flips) = 0.0067, which clears the
# 0.05 bar. As the best of 61 such groups it does not. A group that is
# significant either way would make this test vacuous in one direction
# or the other, and the whole point is the flip.
WINS_PER_GROUP = 40
PER_GROUP = 60
PEERS = 60


class TestTheEvidenceGateActuallyUsesIt:
    """A recorded-but-unconsulted term is a comment with extra steps."""

    def _records(self, group_names, per_group):
        """One record per trade; every group has the same borderline
        profile, so the ONLY thing that separates the callers below is
        how many groups the reader also looked at."""
        return [
            {
                "trade_id": f"{name}-{index}",
                "source": "DEMO",
                "strategy": name,
                "regime": "TREND",
                "symbol": "BTCUSD",
                "side": "BUY",
                # index % 3 == 0 loses -> 20 losses, 40 wins.
                "pnl": 1.0 if index % 3 else -1.0,
            }
            for name in group_names
            for index in range(per_group)
        ]

    def test_trials_is_the_number_of_groups_examined(self):
        from learning.evidence import build_evidence

        records = self._records(["A", "B", "C"], PER_GROUP)
        evidence = build_evidence(records, minimum_trades=10,
                                  target_win_rate=0.0)
        assert evidence["trials"] == 3
        for group in evidence["groups"].values():
            assert group["trials"] == 3

    def test_the_same_group_is_rejected_once_it_is_one_of_many(self):
        """The load-bearing assertion, and the one a mutation would
        break: a group that validates on its own stops validating once
        enough sibling groups are in the table, with NOTHING else about
        the group changed."""
        from learning.evidence import build_evidence

        # One group, 60 trades, 40 wins, positive expectancy.
        alone = self._records(["SOLO"], PER_GROUP)
        solo_evidence = build_evidence(alone, minimum_trades=10,
                                       target_win_rate=0.0)
        solo = solo_evidence["groups"]["SOLO|TREND|BTCUSD"]
        assert solo["wins"] == WINS_PER_GROUP
        # metrics["win_rate"] is rounded to 2dp by evidence.py.
        assert solo["win_rate"] == pytest.approx(
            100 * WINS_PER_GROUP / PER_GROUP, abs=0.01
        )
        assert solo["expectancy"] > 0
        assert solo["validated"] is True, (
            "precondition: alone, this group must clear every gate"
        )

        # The identical group, plus 60 identical siblings the reader
        # also looked at.
        crowded = self._records(
            [f"PEER{index}" for index in range(PEERS)] + ["SOLO"], PER_GROUP
        )
        crowded_evidence = build_evidence(
            crowded, minimum_trades=10, target_win_rate=0.0
        )
        solo_crowded = crowded_evidence["groups"]["SOLO|TREND|BTCUSD"]

        assert solo_crowded["win_rate"] == pytest.approx(solo["win_rate"])
        assert solo_crowded["expectancy"] == pytest.approx(
            solo["expectancy"]
        )
        assert crowded_evidence["trials"] == PEERS + 1
        assert solo_crowded["validated"] is False, (
            "the group is byte-identical and still passes the win rate "
            "and expectancy gates; if it is still validated, the trial "
            "term is computed and thrown away"
        )
        assert solo_crowded["best_of_n_significance"] is not None
        assert solo_crowded["best_of_n_significance"] > (
            solo["best_of_n_significance"]
        ), (
            "the same win count must look strictly less impressive once "
            "61 groups were examined"
        )
        assert solo_crowded["trials_survived"] is False


class TestTheModelGateStaysAdvisory:
    def test_trial_block_is_recorded_and_non_blocking(self):
        from learning.model_trainer import trial_accounting_for

        block = trial_accounting_for({"folds_evaluated": 4})
        assert block["blocking"] is False
        assert block["trials"] > 0
        assert block["feature_candidates"] > 0
        assert "LOWER BOUND" in block["not_counted"]

    def test_gate_verdict_signature_and_result_are_unchanged(self):
        """If adding trial accounting ever changes the ship decision,
        every recorded baseline silently moves. Pin the tuple and pin
        a verdict that must not move."""
        from learning.model_trainer import gate_verdict

        passing = {
            "oos_auc": 0.62,
            "ev_at_cutoff": 1.5,
            "samples_at_cutoff": 120,
            "folds_evaluated": 4,
        }
        ship, reasons = gate_verdict(passing)
        assert ship is True
        assert reasons == []
        assert isinstance(reasons, list)

        failing = dict(passing, oos_auc=0.51)
        ship_fail, reasons_fail = gate_verdict(failing)
        assert ship_fail is False
        assert reasons_fail

    def test_no_trial_term_leaks_into_the_ship_reasons(self):
        from learning.model_trainer import (
            gate_verdict,
            trial_accounting_for,
        )

        report = {
            "oos_auc": 0.62,
            "ev_at_cutoff": 1.5,
            "samples_at_cutoff": 120,
            "folds_evaluated": 4,
        }
        trial_accounting_for(report)
        _ship, reasons = gate_verdict(report)
        joined = " ".join(reasons).lower()
        for word in ("trial", "deflat", "multiple"):
            assert word not in joined, (
                "trial accounting is advisory; putting it in ship_reasons "
                "makes it blocking by the back door"
            )