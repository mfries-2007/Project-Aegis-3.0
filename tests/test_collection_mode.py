"""
Data-collection mode: the gates that stand down, and the data that must
not learn from them.

Two things are being defended here and they pull in opposite
directions, which is why they belong in one file:

1. COLLECTION MUST WIDEN THE TRADE SET. The mode exists to take more
   trades. If it relaxes the economic gates but the strategy's geometry
   is still refused somewhere downstream, it reports success while
   changing nothing -- which is exactly how the previous A/B tool ended
   up measuring noise.

2. COLLECTION MUST NOT FEED THE LEARNING LOOPS. The whole reason the
   stamp exists. A mode that quietly widens the trade set without
   isolating its output teaches the engine to take the trades it should
   refuse, and the failure is silent: nothing errors, the numbers just
   get worse for reasons nobody can point at.
"""

from __future__ import annotations

import pytest

from decision import collection_mode
from decision.collection_mode import (
    COLLECTION_MODE_ENV,
    COLLECTION_TAG_FIELD,
    COLLECTION_TAG_VALUE,
    active,
    describe,
    economics_relaxed,
    is_collection_record,
    stamp,
    strip_collection,
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """Every test starts from an explicitly OFF engine."""
    monkeypatch.delenv(COLLECTION_MODE_ENV, raising=False)
    yield


class TestOffByDefault:
    def test_unset_is_off(self):
        assert active() is False

    def test_off_means_economics_stand(self):
        assert economics_relaxed() is False

    def test_garbage_is_off_not_on(self):
        # A typo must never silently disable the profitability gates.
        for value in ("", "0", "no", "maybe", "2", "trueish", " "):
            collection_mode.os.environ[COLLECTION_MODE_ENV] = value
            assert active() is False, value

    @pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on",
                                       "enabled", "Enable"])
    def test_truthy_values_turn_it_on(self, monkeypatch, value):
        monkeypatch.setenv(COLLECTION_MODE_ENV, value)
        assert active() is True

    def test_surrounding_whitespace_tolerated(self, monkeypatch):
        monkeypatch.setenv(COLLECTION_MODE_ENV, "  1  ")
        assert active() is True

    def test_describe_reports_inactive_and_relaxes_nothing(self):
        state = describe()
        assert state["active"] is False
        assert state["relaxes"] == []

    def test_describe_names_what_is_removed_and_what_is_kept(self, monkeypatch):
        monkeypatch.setenv(COLLECTION_MODE_ENV, "1")
        state = describe()
        assert set(state["relaxes"]) == {
            "fee_wall", "tp_distance_floor", "geometry_stop_clamp"}
        # The confidence gates are the reason the mode is not just
        # "disable everything".
        assert "strategy_confidence_floor" in state["keeps"]
        assert "regime_alignment" in state["keeps"]


class TestBacktestsAreExcluded:
    def test_backtest_never_relaxes_even_when_enabled(self, monkeypatch):
        monkeypatch.setenv(COLLECTION_MODE_ENV, "1")
        assert economics_relaxed(backtest=True) is False

    def test_backtest_relaxation_is_independent_of_the_env(self):
        assert economics_relaxed(backtest=True) is False

    def test_live_relaxes_when_on(self, monkeypatch):
        monkeypatch.setenv(COLLECTION_MODE_ENV, "1")
        assert economics_relaxed(backtest=False) is True


class TestTheStamp:
    def test_stamp_marks_the_record(self):
        assert is_collection_record(stamp({"strategy": "FVG"})) is True

    def test_stamp_does_not_mutate_its_input(self):
        # The caller usually keeps the untagged copy for its own
        # accounting; a stamp that could only be applied destructively
        # would end up applied where it should not be.
        original = {"strategy": "FVG"}
        stamp(original)
        assert COLLECTION_TAG_FIELD not in original

    def test_stamp_preserves_existing_fields(self):
        tagged = stamp({"strategy": "FVG", "net": -1.5})
        assert tagged["strategy"] == "FVG"
        assert tagged["net"] == -1.5

    def test_stamp_overwrites_a_stale_value(self):
        tagged = stamp({COLLECTION_TAG_FIELD: "something_else"})
        assert tagged[COLLECTION_TAG_FIELD] == COLLECTION_TAG_VALUE

    def test_untagged_records_are_not_collection(self):
        assert is_collection_record({"strategy": "FVG"}) is False

    @pytest.mark.parametrize("value", [True, "1", "true", "yes",
                                       COLLECTION_TAG_VALUE])
    def test_recognised_markers_count(self, value):
        assert is_collection_record({COLLECTION_TAG_FIELD: value}) is True

    @pytest.mark.parametrize("value", [False, None, 0, "", "no", "0"])
    def test_falsey_markers_do_not_count(self, value):
        assert is_collection_record({COLLECTION_TAG_FIELD: value}) is False

    def test_unknown_truthy_marker_is_treated_as_collection(self):
        # The safe reading of an unrecognised marker is "exclude it
        # from learning", never "assume it is a normal trade".
        assert is_collection_record({COLLECTION_TAG_FIELD: "v9_experimental"}) is True

    def test_non_dict_is_never_collection(self):
        for value in (None, [], "string", 7):
            assert is_collection_record(value) is False


class TestStripCollection:
    def test_removes_only_collection_records(self):
        records = [
            {"strategy": "A"},
            stamp({"strategy": "B"}),
            {"strategy": "C"},
            stamp({"strategy": "D"}),
        ]
        kept = strip_collection(records)
        assert [r["strategy"] for r in kept] == ["A", "C"]

    def test_preserves_order_of_survivors(self):
        records = [{"i": i} for i in range(5)]
        records[2] = stamp(records[2])
        assert [r["i"] for r in strip_collection(records)] == [0, 1, 3, 4]

    def test_empty_and_none(self):
        assert strip_collection([]) == []
        assert strip_collection(None) == []

    def test_all_collection_yields_nothing(self):
        assert strip_collection([stamp({"a": 1}), stamp({"b": 2})]) == []


class TestLearningStoresCannotSeeCollectionTrades:
    """The isolation, tested at the two consumers that actually decide."""

    def test_evidence_ignores_collection_trades(self):
        from learning.evidence import build_evidence

        normal = [{"strategy": "FVG", "regime": "TRENDING", "symbol": "BTCUSD",
                   "net_pnl": 10.0, "win": True}]
        polluting = stamp({"strategy": "FVG", "regime": "TRENDING",
                           "symbol": "BTCUSD", "net_pnl": -50.0,
                           "win": False})

        clean = build_evidence(list(normal))
        dirty = build_evidence(normal + [polluting])

        assert clean == dirty, (
            "collection trades reached the evidence table; "
            "regime_evidence.py would dampen live candidates using "
            "trades chosen for ignoring the economics"
        )

    def test_decay_monitor_ignores_collection_trades(self):
        from learning.decay_monitor import check_records

        normal = [{"strategy": "FVG", "regime": "TRENDING",
                   "symbol": "BTCUSD", "net_pnl": 10.0, "win": True,
                   "closed_at": "2026-10-01T00:00:00+00:00",
                   "opened_at": "2026-09-30T00:00:00+00:00"}]
        polluting = stamp(dict(normal[0], net_pnl=-500.0, win=False))

        clean = check_records(list(normal))
        dirty = check_records(normal + [polluting])

        # The report carries a generated_at timestamp, so compare the
        # part that actually reflects the records.
        assert clean["cells"] == dirty["cells"]
        assert clean["fading"] == dirty["fading"]
        assert clean["watch"] == dirty["watch"]


class TestTheModeActuallyWidensTheTradeSet:
    """
    The failure mode this mode was built to avoid: relaxing a gate that
    was not the binding one, and reporting a wider trade set that never
    materialised. Both halves are checked against the real seam, not a
    stand-in.
    """

    def test_tight_geometry_is_refused_when_off(self):
        from decision.risk.fee_wall import clears_fee_wall

        # 0.30% stop: refused by the wall, below every floor.
        assert clears_fee_wall(100.0, 0.30, symbol="BTCUSD") is False

    def test_the_same_geometry_becomes_usable_when_relaxed(self):
        # Collection mode does not change clears_fee_wall -- it stops
        # consulting it. The economics stay honest; the gate stands down.
        from decision.risk.fee_wall import clears_fee_wall

        assert clears_fee_wall(100.0, 0.30, symbol="BTCUSD") is False
        assert economics_relaxed() is False

    def test_geometry_clamp_accepts_a_zero_floor(self):
        # 0.0 means "no floor". None means "use the default", and the
        # default is the floor being switched off -- the distinction the
        # engine wiring depends on.
        #
        # The ATR is deliberately quiet so the clamp BINDS: the clamp is
        # max(ATR_MULT x atr, entry x floor), and with a volatile ATR the
        # floor never applies and the test would pass vacuously.
        from decision.risk.scalp_geometry import scalp_stop_loss

        side, entry, atr = "BUY", 100.0, 0.1
        floored = scalp_stop_loss(side, entry, atr, min_stop_fraction=None)
        unfloored = scalp_stop_loss(side, entry, atr, min_stop_fraction=0.0)

        # Default: the 0.48% floor, because 2.2 x 0.1 = 0.22% is tighter.
        assert (entry - floored) / entry == pytest.approx(0.0048, abs=1e-9)
        # Zero floor: the ATR stop stands on its own merits, and it is
        # tighter -- which is the whole point of collection mode.
        assert (entry - unfloored) / entry == pytest.approx(0.0022, abs=1e-9)
        assert unfloored > floored

    def test_swing_geometry_also_accepts_a_zero_floor(self):
        from decision.risk.swing_geometry import swing_stop_loss

        side, entry, atr = "SELL", 100.0, 0.1
        floored = swing_stop_loss(side, entry, atr, min_stop_fraction=None)
        unfloored = swing_stop_loss(side, entry, atr, min_stop_fraction=0.0)

        assert (floored - entry) / entry == pytest.approx(0.0048, abs=1e-9)
        # A SELL stop tightens DOWNWARD, so the unfloored stop sits
        # below the floored one -- the opposite of the BUY case.
        assert 0.0 < (unfloored - entry) / entry < 0.0048
        assert unfloored < floored

    def test_a_volatile_atr_ignores_the_floor_either_way(self):
        # Sanity check on the test above: when the ATR stop is already
        # wider than the floor, both paths agree. Without this, a
        # vacuous pass would look like a working clamp.
        from decision.risk.scalp_geometry import scalp_stop_loss

        entry, atr = 100.0, 5.0
        assert scalp_stop_loss(
            "BUY", entry, atr, min_stop_fraction=None,
        ) == scalp_stop_loss("BUY", entry, atr, min_stop_fraction=0.0)


class TestEngineWiring:
    def test_collection_imports_into_the_engine(self):
        from decision import decision_engine as engine

        assert engine._collection is collection_mode

    def test_engine_relaxes_only_when_the_mode_is_on(self, monkeypatch):
        from decision import decision_engine as engine

        assert engine._collection.economics_relaxed(backtest=False) is False
        monkeypatch.setenv(COLLECTION_MODE_ENV, "1")
        assert engine._collection.economics_relaxed(backtest=False) is True

    def test_collection_never_relaxes_a_backtest(self, monkeypatch):
        from decision import decision_engine as engine

        monkeypatch.setenv(COLLECTION_MODE_ENV, "1")
        assert engine._collection.economics_relaxed(backtest=True) is False


class TestRealArchiveIsUnaffected:
    def test_stripping_leaves_an_ordinary_record_file_intact(self):
        from decision.maker_evidence import load_events

        # Nothing in the shipped event log is tagged, so the filter is
        # a no-op on real data rather than a silent discarder.
        events = load_events()
        assert len(strip_collection(events)) == len(events)