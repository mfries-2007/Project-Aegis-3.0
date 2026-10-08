"""
Acceptance tests for `learning/ab_strategy_harness.py` (item [4] of
docs/IMPLEMENTATION_PLAN_2026_10_04.md).

The plan's single most important criterion is the FIRST test here: two
IDENTICAL configs must produce ZERO difference. If they do not, the differ
is measuring something other than the config and every other verdict it
produces is meaningless. That check comes before every behaviour test for
that reason.
"""

import pytest

from learning.ab_strategy_harness import (
    diff_ledgers, summarise, verdict,
)


def trade(**overrides):
    base = {
        "symbol": "BTCUSD", "side": "BUY", "strategy": "FVG",
        "entry": 100.0, "exit": 101.0, "quantity": 0.01,
        "pnl": 0.01, "net_pnl": 0.005, "bars": 12,
    }
    base.update(overrides)
    return base


class TestIdenticalConfigsProduceZeroDifference:
    """THE test that makes every other verdict meaningful."""

    def test_identical_ledgers_are_identical(self):
        ledger = [trade(), trade(entry=99.0), trade(side="SELL")]
        diff = diff_ledgers(ledger, list(ledger))
        assert diff["identical"] is True
        assert diff["differing"] == []
        assert diff["only_in_left"] == []
        assert diff["only_in_right"] == []

    def test_empty_ledgers_are_identical(self):
        assert diff_ledgers([], [])["identical"] is True

    def test_identical_configs_produce_identical_verdict(self):
        ledger = [trade(net_pnl=0.01), trade(net_pnl=-0.02)]
        result = verdict(ledger, list(ledger))
        assert result["verdict"] == "FAIL", (
            "two identical configs must NOT produce a PASS — that would "
            "mean the harness rewards a difference that does not exist"
        )
        assert result["delta_net_r"] == 0.0

    def test_reordering_is_a_difference(self):
        # Trade ORDER is part of the ledger. Reordering is not a rounding
        # artefact; it means the two runs interleaved differently.
        left = [trade(side="BUY"), trade(side="SELL")]
        right = [trade(side="SELL"), trade(side="BUY")]
        assert diff_ledgers(left, right)["identical"] is False


class TestLedgerDiff:
    def test_quantity_difference_is_caught(self):
        # THE case a P&L-only diff would miss: same trades, different size
        # — which is exactly what the regime-sizing model changes.
        diff = diff_ledgers([trade(quantity=0.01)], [trade(quantity=0.005)])
        assert diff["identical"] is False
        assert diff["differing"][0]["fields"] == ["quantity"]

    def test_shorter_ledger_reports_the_extra_trades(self):
        diff = diff_ledgers([trade(), trade(entry=99.0)], [trade()])
        assert diff["only_in_left"]
        assert not diff["only_in_right"]
        assert diff["identical"] is False

    def test_only_the_changed_fields_are_reported(self):
        diff = diff_ledgers([trade(net_pnl=0.005)], [trade(net_pnl=0.006)])
        assert diff["differing"][0]["fields"] == ["net_pnl"]
        assert "net_pnl" in diff["differing"][0]["left"]

    def test_float_noise_below_tolerance_is_not_a_difference(self):
        left = [trade(pnl=0.0123456789)]
        right = [trade(pnl=0.0123456790)]   # differs at the 1e-17 level
        assert diff_ledgers(left, right)["identical"] is True


class TestVerdictHasNoThirdOutcome:
    def test_only_pass_or_fail_is_possible(self):
        ledger = [trade(net_pnl=0.01)]
        assert verdict(ledger, list(ledger))["verdict"] in ("PASS", "FAIL")

    def test_better_config_passes(self):
        base = [trade(net_pnl=0.01), trade(net_pnl=-0.005)]
        cand = [trade(net_pnl=0.02), trade(net_pnl=-0.005)]
        result = verdict(base, cand)
        assert result["verdict"] == "PASS"
        assert result["delta_net_r"] > 0

    def test_worse_config_fails(self):
        assert verdict([trade(net_pnl=0.01)],
                       [trade(net_pnl=-0.01)])["verdict"] == "FAIL"

    def test_margin_is_pre_registered_and_honoured(self):
        base = [trade(net_pnl=0.0)]
        cand = [trade(net_pnl=0.0001)]
        # The default margin is 0.0, so a 0.0001 improvement passes...
        assert verdict(base, cand)["verdict"] == "PASS"
        # ...but the same data fails a larger pre-registered margin.
        assert verdict(base, cand, margin_r=0.01)["verdict"] == "FAIL"


class TestRiskAdjustedCompanion:
    def test_more_net_r_with_worse_profit_factor_is_reported(self):
        # The trap this exists to catch: a config that wins net R purely by
        # taking more risk.
        base = [trade(net_pnl=0.10), trade(net_pnl=-0.01)]
        # candidate wins net R (0.30 > 0.09) by taking a much larger
        # losing trade — its profit factor must be far worse.
        cand = [trade(net_pnl=0.50), trade(net_pnl=-0.20)]
        result = verdict(base, cand)
        assert result["delta_net_r"] > 0, "net R should favour the candidate"
        assert result["profit_factor_not_worse"] is False
        assert result["verdict"] == "FAIL"
        assert any("profit factor" in r for r in result["reasons"])

    def test_no_losses_reports_uncomparable_not_infinite(self):
        clean = [trade(net_pnl=0.10), trade(net_pnl=0.05)]
        assert summarise(clean, "x")["profit_factor"] is None

    def test_different_trade_counts_flag_entry_selection(self):
        result = verdict([trade(net_pnl=0.01)],
                         [trade(net_pnl=0.01), trade(net_pnl=0.01)])
        assert any("trade COUNTS differ" in r for r in result["reasons"]), (
            "a different trade count must be reported as an "
            "entry-selection difference, not a sizing improvement"
        )

    def test_summary_carries_both_measures(self):
        out = summarise([trade(net_pnl=0.03)], "x")
        assert "net_r" in out and "profit_factor" in out
        assert out["net_r"] == pytest.approx(0.03)
        assert out["net_r_per_trade"] == pytest.approx(0.03)


class TestEmptyLedgers:
    def test_two_empty_ledgers_produce_no_claim_of_improvement(self):
        result = verdict([], [])
        assert result["verdict"] == "FAIL"
        assert result["delta_net_r"] == 0.0
        assert any("does not beat" in r for r in result["reasons"])