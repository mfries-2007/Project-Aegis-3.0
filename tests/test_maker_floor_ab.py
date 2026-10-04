"""
The measurement tools must measure something.

This file exists because the first version of tools/maker_floor_ab.py
reported a confident, well-formatted table of pure noise: it built its
own `2.2 x ATR` candidates, which are almost always wider than every
fee floor, and then asked ``clears_fee_wall`` about the SAME fill
probability that had set the floor. The comparison reduced to
``(p/0.25)/p <= 0.25`` -- true by construction -- so "admitted" equalled
"total" at every p and the tool announced that the maker floor changed
nothing.

Every test below is aimed at one way that failure could come back:

* a floor that provably CAN move the admitted set;
* a measurement whose verdict is not equal to its total;
* a replay that yields real candidates, not an empty list;
* ``--json`` that emits parseable JSON on stdout.

The last one is not hypothetical: it was broken until this file was
written. The human report and the JSON were both printed to stdout, so
the first ``[`` in the stream belonged to a band line like
``[0.1888%, 0.3304%) -> 12`` and ``--json > file`` wrote unparseable
garbage.
"""

from __future__ import annotations

import json

import pytest

from tools.maker_candidate_replay import band_histogram
from tools.maker_floor_ab import (
    TP_DISTANCE_FLOOR,
    honors_structural,
    main,
    measure,
    render,
    share_columns,
)


def _candidate(stop_frac, price=100.0, tp_frac=0.02, strategy="FVG",
               side="BUY"):
    """A synthetic candidate shaped exactly like a replayed one."""
    return {
        "bar": 100,
        "time": "2026-10-01T00:00:00+00:00",
        "price": price,
        "strategy": strategy,
        "valid": True,
        "side": side,
        "confidence": 80,
        "structural_sl": price * (1.0 - stop_frac),
        "structural_tp": price * (1.0 + tp_frac),
        "rest_level": None,
        "stop_frac": stop_frac,
        "tp_frac": tp_frac,
    }


class TestTheFloorActuallyMovesTheAdmittedSet:
    """
    The core regression. If these fail, the tool is back to reporting
    a constant, which is what the broken version did at every p.
    """

    def test_a_maker_floor_admits_geometry_a_taker_floor_refuses(self):
        candidate = _candidate(0.0035)   # 0.35%: between 0.3304 and 0.4720
        assert honors_structural(candidate, "BTCUSD", 1.0) is True
        assert honors_structural(candidate, "BTCUSD", 0.0) is False

    def test_admitted_is_not_equal_to_total(self):
        # The exact signature of the old bug: admitted == total at
        # every p means the floor was never consulted.
        candidates = [
            _candidate(0.0030),   # below every floor
            _candidate(0.0035),   # maker-only
            _candidate(0.0040),   # maker-only
            _candidate(0.0050),   # taker and maker
            _candidate(0.0060),   # taker and maker
        ]
        at_taker = sum(
            1 for c in candidates if honors_structural(c, "BTCUSD", 0.0))
        at_maker = sum(
            1 for c in candidates if honors_structural(c, "BTCUSD", 1.0))
        assert at_taker == 2
        assert at_maker == 4
        assert at_maker != len(candidates)

    def test_honored_is_monotonic_in_p(self):
        # Lowering the floor can only ever admit more.
        candidates = [
            _candidate(frac) for frac in (0.0031, 0.0034, 0.0037, 0.0040,
                                          0.0044, 0.0048, 0.0060)
        ]
        counts = [
            sum(1 for c in candidates if honors_structural(c, "BTCUSD", p))
            for p in (0.0, 0.5, 0.7, 1.0)
        ]
        assert counts == sorted(counts)

    def test_a_stop_below_the_naive_two_maker_floor_is_still_refused(self):
        # 0.1888% prices the exit as maker. Even p=1.0 must refuse it,
        # because 0.1888% < the true maker-entry floor of 0.3304%.
        candidate = _candidate(0.0015)
        assert honors_structural(candidate, "BTCUSD", 1.0) is False


class TestSeamFidelity:
    """The engine's TP-distance floor must be honoured, or the tool
    reports trades decision_engine.py:531 would never take."""

    def test_tp_below_the_distance_floor_is_refused_even_on_a_maker_floor(self):
        candidate = _candidate(0.0040, tp_frac=TP_DISTANCE_FLOOR - 0.001)
        assert honors_structural(candidate, "BTCUSD", 1.0) is False

    def test_tp_exactly_at_the_distance_floor_is_honored(self):
        candidate = _candidate(0.0040, tp_frac=TP_DISTANCE_FLOOR)
        assert honors_structural(candidate, "BTCUSD", 1.0) is True

    def test_zero_stop_distance_is_refused_not_divided_by(self):
        candidate = _candidate(0.0040)
        candidate["structural_sl"] = candidate["price"]
        assert honors_structural(candidate, "BTCUSD", 1.0) is False


class TestShareColumns:
    def test_columns_bracket_the_schedule(self):
        # share_taker > share_maker always: the entry leg can be cheaper,
        # never dearer, than taker.
        shares = share_columns(_candidate(0.0040), "BTCUSD")
        assert shares["share_taker"] > shares["share_maker"]

    def test_required_fill_p_is_reported_and_matches_the_distance(self):
        # Use the EXACT floor built at p=0.70, not the rounded 0.3729%
        # literal: inverting the rounded value returns 0.69986, and a
        # loose tolerance here would hide a genuinely wrong inverse.
        from decision.risk.fee_wall import min_stop_fraction

        floor = min_stop_fraction(
            entry_leg="rest", maker_fill_probability=0.70)
        shares = share_columns(_candidate(floor), "BTCUSD")
        assert shares["required_fill_p"] == pytest.approx(0.70, rel=1e-9)

    def test_unpayable_geometry_reports_none_not_zero(self):
        shares = share_columns(_candidate(0.0015), "BTCUSD")
        assert shares["required_fill_p"] is None

    def test_zero_distance_yields_no_columns(self):
        candidate = _candidate(0.0040)
        candidate["structural_sl"] = candidate["price"]
        assert share_columns(candidate, "BTCUSD") == {}


class TestBandHistogram:
    def test_partitions_the_population_without_loss(self):
        candidates = [_candidate(f) for f in (
            0.0010, 0.0020, 0.0030, 0.0035, 0.0040, 0.0050, 0.0100)]
        bands = band_histogram(candidates)
        assert sum(count for _, _, count in bands) == len(candidates)

    def test_brackets_the_three_floors_this_project_argues_about(self):
        # 2x maker (0.1888), maker entry (0.3304), taker (0.4720).
        candidates = [_candidate(0.0035)]
        bands = band_histogram(candidates)
        assert bands[2][2] == 1  # [0.3304%, 0.4720%)

    def test_narrowest_bucket_is_not_hidden(self):
        # A candidate below every floor must be counted, not dropped --
        # hiding it would overstate what any floor admits.
        bands = band_histogram([_candidate(0.0010)])
        assert bands[0][2] == 1

    def test_empty_population(self):
        assert all(count == 0 for _, _, count in band_histogram([]))


class TestJsonOutputIsParseable:
    """The regression that shipped broken."""

    def test_stdout_is_pure_json(self, capsys, monkeypatch):
        monkeypatch.setattr(
            "tools.maker_floor_ab.measure",
            lambda *a, **k: {
                "symbol": "BTCUSD", "trade_mode": "SWING",
                "bars_evaluated": 10, "candidates": 2,
                "bands": band_histogram([_candidate(0.0035)]),
                "rows": [{
                    "p": 0.0, "floor": 0.00472, "floor_pct": 0.472,
                    "honored": 0, "unsavable": 0,
                    "required_fill_p_max": None, "rows": [],
                    "extra_vs_taker_floor": 0, "extra_unsavable": 0,
                }, {
                    "p": 1.0, "floor": 0.003304, "floor_pct": 0.3304,
                    "honored": 1, "unsavable": 0,
                    "required_fill_p_max": 0.7, "rows": [],
                    "extra_vs_taker_floor": 1, "extra_unsavable": 0,
                }],
            },
        )
        main(["--json", "--symbols", "BTCUSD"])
        captured = capsys.readouterr()
        # No slicing, no offset search: the whole of stdout must parse.
        blocks = json.loads(captured.out)
        assert len(blocks) == 1
        assert blocks[0]["rows"][-1]["honored"] == 1

    def test_the_human_summary_goes_to_stderr(self, capsys, monkeypatch):
        monkeypatch.setattr(
            "tools.maker_floor_ab.measure",
            lambda *a, **k: {
                "symbol": "BTCUSD", "trade_mode": "SWING",
                "bars_evaluated": 10, "candidates": 2,
                "bands": band_histogram([_candidate(0.0035)]),
                "rows": [{
                    "p": 0.0, "floor": 0.00472, "floor_pct": 0.472,
                    "honored": 0, "unsavable": 0,
                    "required_fill_p_max": None, "rows": [],
                    "extra_vs_taker_floor": 0, "extra_unsavable": 0,
                }, {
                    "p": 1.0, "floor": 0.003304, "floor_pct": 0.3304,
                    "honored": 1, "unsavable": 0,
                    "required_fill_p_max": 0.7, "rows": [],
                    "extra_vs_taker_floor": 1, "extra_unsavable": 0,
                }],
            },
        )
        main(["--json", "--symbols", "BTCUSD"])
        captured = capsys.readouterr()
        assert "VERDICT" in captured.err
        assert "VERDICT" not in captured.out

    def test_no_candidates_still_emits_valid_json(self, capsys, monkeypatch):
        monkeypatch.setattr(
            "tools.maker_floor_ab.measure", lambda *a, **k: None)
        main(["--json", "--symbols", "BTCUSD"])
        assert json.loads(capsys.readouterr().out) == []


class TestRender:
    def _block(self):
        return {
            "symbol": "BTCUSD", "trade_mode": "SWING",
            "bars_evaluated": 10, "candidates": 3,
            "bands": band_histogram([_candidate(0.0035)]),
            "rows": [{
                "p": 0.0, "floor": 0.00472, "floor_pct": 0.472,
                "honored": 0, "unsavable": 0,
                "required_fill_p_max": None, "rows": [],
                "extra_vs_taker_floor": 0, "extra_unsavable": 0,
            }, {
                "p": 1.0, "floor": 0.003304, "floor_pct": 0.3304,
                "honored": 1, "unsavable": 0,
                "required_fill_p_max": 0.7, "rows": [],
                "extra_vs_taker_floor": 1, "extra_unsavable": 0,
            }],
        }

    def test_prints_the_floor_and_the_demand(self):
        text = render(self._block())
        assert "0.3304%" in text
        assert "70.00%" in text

    def test_does_not_claim_the_taker_column_means_anything(self):
        # The old header printed "+taker", a column that is
        # tautologically zero. It must not come back.
        text = render(self._block())
        assert "+taker" not in text
        assert "need_fill_p" in text


class TestReplayProducesRealCandidates:
    """Guards the population itself. An empty replay would make the
    whole A/B report 'nothing to measure', which reads as a finding
    rather than a failure to run."""

    def test_a_symbol_with_a_populated_roster_yields_candidates(self):
        pytest.importorskip("tools.maker_candidate_replay")
        from tools.maker_candidate_replay import replay

        result = replay(
            symbol="DOGEUSD", timeframe="5m", bars=400, stride=8,
            trade_mode="SWING",
        )
        assert result["bars_evaluated"] > 0
        assert len(result["candidates"]) > 0, (
            "replay produced no candidates -- the measurement would "
            "report 'nothing to measure' and be indistinguishable from "
            "a real null result"
        )

    def test_candidate_geometry_is_physically_coherent(self):
        from tools.maker_candidate_replay import replay

        result = replay(
            symbol="DOGEUSD", timeframe="5m", bars=400, stride=8,
            trade_mode="SWING",
        )
        for candidate in result["candidates"]:
            assert candidate["stop_frac"] > 0
            assert candidate["structural_sl"] > 0
            assert candidate["price"] > 0
            assert candidate["tp_frac"] > 0