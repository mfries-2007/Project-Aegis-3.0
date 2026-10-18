"""The funding ladder: ordered rungs, and the arithmetic behind them.

`data/funding_goal.json` stopped being one number ("collect $20") and
became an ordered ladder: each rung has a price, a cumulative total and
the account multiple it requires. Two things must hold or the ladder is
decoration rather than a plan:

1. the arithmetic in the file must be true -- the multiples and the
   required monthly growth must follow from the prices and the start
   equity, not be asserted alongside them; and
2. the ladder must survive the GUI. The toolbar's "Funding goal" dialog
   rewrites the target and label in the same file, so a `set_goal` that
   rebuilt the dict from scratch would delete every rung the first time
   anyone touched the target.
"""

import json

import pytest

from app.services.funding_goal_service import FundingGoalService

LADDER = "data/funding_goal.json"


def _shipped_goal():
    with open(LADDER, encoding="utf-8") as handle:
        return json.load(handle)


class TestShippedLadder:
    def test_rungs_are_ordered_by_cumulative_cost(self):
        rungs = _shipped_goal()["rungs"]
        assert len(rungs) >= 2
        cumulatives = [r["cumulative"] for r in rungs]
        assert cumulatives == sorted(cumulatives)
        assert [r["n"] for r in rungs] == list(range(1, len(rungs) + 1))

    def test_each_cumulative_is_the_sum_of_the_costs_so_far(self):
        total = 0.0
        for rung in _shipped_goal()["rungs"]:
            total += rung["cost"]
            assert rung["cumulative"] == pytest.approx(total, abs=0.01)

    def test_every_rung_is_priced(self):
        for rung in _shipped_goal()["rungs"]:
            assert rung["cost"] > 0
            assert rung.get("item")
            # A DIY alternative is a lower price for the same rung, never
            # a higher one -- it is an option, not a surcharge.
            if "diy_cost" in rung:
                assert 0 < rung["diy_cost"] < rung["cost"]

    def test_the_account_multiple_follows_from_the_prices(self):
        goal = _shipped_goal()
        start = goal["start_equity"]
        for rung in goal["rungs"]:
            assert rung["multiple_of_start_equity"] == pytest.approx(
                rung["cumulative"] / start, rel=0.01
            )

    def test_the_required_monthly_growth_is_the_real_compounding_rate(self):
        """The headline number of the whole exercise.

        Required growth to the deadline is not a claim about the market:
        it is (cumulative / start_equity) ** (1 / months) - 1, and if the
        file ever states something friendlier than that, this fails.
        """
        goal = _shipped_goal()
        months = goal["plan"]["months_to_deadline"]
        for rung in goal["rungs"]:
            expected = (
                (rung["cumulative"] / goal["start_equity"])
                ** (1.0 / months)
                - 1.0
            ) * 100.0
            assert rung["monthly_pct_required"] == pytest.approx(
                expected, abs=0.1
            )

    def test_the_goal_still_loads_as_a_goal(self):
        """The rung ladder must not break the one-number contract the
        toolbar and the panel still read."""
        goal = FundingGoalService(LADDER).goal()
        assert goal is not None
        assert goal["target"] > 0
        assert goal["label"]
        assert goal["target"] <= goal["rungs"][-1]["cumulative"]

    def test_the_unfunded_verdict_is_recorded(self):
        plan = _shipped_goal()["plan"]
        assert plan["verdict_if_unfunded"] == "NOT ACHIEVABLE"
        assert "deposit" in plan["achievable_shape"].lower()


@pytest.fixture
def ladder(tmp_path):
    path = tmp_path / "funding_goal.json"
    path.write_text(
        json.dumps(
            {
                "target": 10.0,
                "label": "Test ladder",
                "rungs": [
                    {"n": 1, "item": "first", "cost": 10.0, "cumulative": 10.0},
                    {"n": 2, "item": "second", "cost": 5.0, "cumulative": 15.0},
                    {"n": 3, "item": "broken"},
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


class TestRungProgress:
    def test_an_empty_wallet_is_on_the_first_rung(self, ladder):
        rung = FundingGoalService(ladder).next_rung(0.40)
        assert rung["n"] == 1
        assert rung["progress_percentage"] == pytest.approx(4.0)

    def test_cover_is_measured_on_the_cumulative_not_the_price(self, ladder):
        """Paying for rung 2 starts from the balance rung 1 already left."""
        service = FundingGoalService(ladder)
        assert service.next_rung(10.0)["n"] == 2
        assert service.next_rung(14.99)["n"] == 2
        assert service.next_rung(15.0) is None

    def test_a_malformed_rung_is_skipped_not_fatal(self, ladder):
        rungs = FundingGoalService(ladder).rungs()
        assert [r["n"] for r in rungs] == [1, 2]

    def test_no_ladder_means_no_next_rung(self, tmp_path):
        path = tmp_path / "empty.json"
        path.write_text('{"target": 20.0, "label": "flat"}', encoding="utf-8")
        service = FundingGoalService(path)
        assert service.rungs() == []
        assert service.next_rung(0.0) is None

    def test_a_nonsense_collected_value_does_not_raise(self, ladder):
        assert FundingGoalService(ladder).next_rung(None) is None

    def test_progress_carries_the_next_rung(self, ladder):
        progress = FundingGoalService(ladder).progress(12.0)
        # 12 collected against a 10 target would be 120%: the panel caps it.
        assert progress["percentage"] == 100.0
        assert progress["remaining"] == 0.0
        assert progress["next_rung"]["n"] == 2
        assert progress["next_rung"]["progress_percentage"] == (
            pytest.approx(80.0)
        )


class TestTheToolbarCannotDeleteTheLadder:
    def test_set_goal_keeps_the_rungs(self, ladder):
        service = FundingGoalService(ladder)
        service.set_goal(25.0, "New label")
        assert service.goal()["target"] == 25.0
        assert [r["n"] for r in service.rungs()] == [1, 2]

    def test_set_goal_keeps_them_on_disk(self, ladder):
        FundingGoalService(ladder).set_goal(25.0, "New label")
        assert len(_read(ladder)["rungs"]) == 3

    def test_set_goal_still_creates_a_goal_from_nothing(self, tmp_path):
        service = FundingGoalService(tmp_path / "none.json")
        service.set_goal(20.0)
        assert service.goal()["label"] == "Funding goal"
        assert service.rungs() == []

    def test_a_zero_target_is_still_refused(self, ladder):
        with pytest.raises(ValueError):
            FundingGoalService(ladder).set_goal(0)


def _read(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


class TestPanelLine:
    def test_the_next_rung_line_names_the_item_and_the_price(self):
        from app.widgets.terminal.funding_goal import FundingGoalWidget

        text = FundingGoalWidget._rung_text(
            {
                "n": 2,
                "item": "8GB DDR3L",
                "cost": 22.0,
                "cumulative": 42.0,
                "progress_percentage": 47.6,
            }
        )
        assert "NEXT 2" in text
        assert "8GB DDR3L" in text
        assert "$22.00" in text
        assert "47.6%" in text

    def test_a_hand_edited_rung_does_not_take_the_panel_down(self):
        from app.widgets.terminal.funding_goal import FundingGoalWidget

        assert FundingGoalWidget._rung_text({"n": 3, "item": "unpriced"}) == (
            "NEXT 3: unpriced"
        )
        assert FundingGoalWidget._rung_text(None) == ""
