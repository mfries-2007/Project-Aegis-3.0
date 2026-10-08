"""The measured fee tier must actually REACH the places that spend it.

WHAT THIS PINS
--------------
Four separate wirings, each of which can be silently absent:

  1. ``realised_over_modelled`` from every journal leg aggregates into
     ONE tier, and the terminal analytics panel shows the drift.
  2. That tier sets ``fee_discount()`` so ``AEGIS_FEE_DISCOUNT`` no
     longer has to be typed in by hand.
  3. The measured maker/taker mix sets the maker-entry fill probability.
  4. Paper, demo and live all record the exchange's charged commission
     through ONE writer, in one shape, with an explicit provenance.

WHY EACH ONE NEEDS A TEST
-------------------------
Every one of these can be deleted without raising. An aggregate nobody
reads is a number nobody has. A measured tier that does not reach
``fee_rate()`` is a measurement that changes nothing. A maker share
that does not reach the fill probability is an assumption that looks
like a measurement because it is printed. And a journal written by three
paths in three shapes is three journals, not one -- which is how the
same fee gets measured three different ways.

The provenance test is the sharp one: a paper fill's commission is
COMPUTED from config/instruments, so its ratio to the model is 1.0 by
construction. Folded into the tier it can only reproduce the
assumption. So paper rows must be recorded and clearly labelled, and
must NOT get a vote -- see learning/realised_fee_tier.py.
"""

import json

import pytest

from config import fx
from config.instruments import fee_discount, fee_discount_source, fee_rate
from execution import realised_fees
from learning import realised_fee_tier

MODELLED = 0.00059  # Delta list taker: 0.05% + 18% GST

# Fixtures are built by the REAL writer (realised_fees.summarise), not
# hand-rolled. A hand-built leg that quietly omits a field the writer
# emits is how "the shapes match" becomes a test that proves nothing --
# and it drifts the moment the writer gains a field.
#
# Notional is held at $190: comfortably inside learning/journal_hygiene's
# non-fixture band, so these rows are not silently discarded as
# scaffolding. Commission is stated in USD so no FX is needed and the
# rate lands exactly on MODELLED * ratio.
NOTIONAL = 190.0


def _leg(rate_ratio, role="taker", fills=2):
    per_fill_notional = NOTIONAL / fills
    fill_rows = [
        {
            "id": f"f{i}",
            "side": "buy",
            "role": role,
            "price": per_fill_notional,
            "size": 1.0,
            "commission": per_fill_notional * MODELLED * rate_ratio,
            "commission_currency": "USD",
        }
        for i in range(fills)
    ]
    return realised_fees.summarise(fill_rows, "BTCUSD", 1.0, "entry")


def _row(rate_ratio, provenance="exchange", role="taker"):
    return {
        "time": "2026-10-04T00:00:00+00:00",
        "symbol": "BTCUSD",
        "leg": "entry",
        "provenance": provenance,
        "legs": {"entry": _leg(rate_ratio, role)},
    }


def _journal(tmp_path, monkeypatch, rows):
    """Point the aggregator at a throwaway journal of `rows`."""
    path = tmp_path / "fills.jsonl"
    path.write_text(
        "\n".join(json.dumps(r) for r in rows), encoding="utf-8"
    )
    monkeypatch.setattr(
        realised_fee_tier, "COMPLETED_TRADES_PATH", tmp_path / "t.jsonl"
    )
    monkeypatch.setattr(realised_fee_tier, "REALISED_FEES_PATH", path)
    return path


# 20 legs x 2 fills clears both floors (MIN_LEGS_FOR_TIER=10,
# MIN_FILLS_FOR_TIER=30).
def _enough(rows=20, **kw):
    return [_row(0.60, **kw) for _ in range(rows)]


class TestOneRunningTier:
    """Item 1: realised_over_modelled aggregated, and shown."""

    def test_taker_legs_aggregate_to_one_discount(self, tmp_path, monkeypatch):
        _journal(tmp_path, monkeypatch, _enough())
        tier = realised_fee_tier.effective_fee_tier()
        assert tier["measured"] is True
        assert tier["taker"]["ratio"] == pytest.approx(0.60)
        assert tier["taker"]["implied_discount"] == pytest.approx(0.40)

    def test_drift_rows_are_per_leg_and_in_bps(self, tmp_path, monkeypatch):
        _journal(tmp_path, monkeypatch, _enough(rows=3))
        rows = realised_fee_tier.drift_rows()
        assert len(rows) == 3
        for row in rows:
            assert row["realised_bps"] == pytest.approx(MODELLED * 0.60 * 1e4)
            # drift is realised MINUS modelled: the money the model missed
            assert row["drift_bps"] == pytest.approx(
                (MODELLED * 0.60 - MODELLED) * 1e4
            )
            assert row["drift_bps"] < 0, "a discount must show as negative drift"

    def test_mixed_ratio_is_reported_but_never_as_a_tier(
        self, tmp_path, monkeypatch
    ):
        """A maker leg folded into the taker tier would report part
        discount and part maker rebate, moving every time the maker
        lever is used more or less with no change to the account."""
        rows = _enough(rows=10) + [
            _row(0.10, role="maker") for _ in range(10)
        ]
        _journal(tmp_path, monkeypatch, rows)
        tier = realised_fee_tier.effective_fee_tier()
        assert tier["taker"]["ratio"] == pytest.approx(0.60)
        assert tier["maker"]["ratio"] == pytest.approx(0.10)
        assert tier["ratio_all"] == pytest.approx(0.35)
        assert tier["ratio_all"] != tier["taker"]["ratio"]

    def test_terminal_panel_reports_the_drift(self, tmp_path, monkeypatch):
        # 20 legs x 2 fills clears BOTH floors (10 legs / 30 fills).
        _journal(tmp_path, monkeypatch, _enough(rows=20))
        from app.services.phase_analytics_service import _realised_fee_report

        report = _realised_fee_report()
        assert "error" not in report, report.get("error")
        assert report["tier"]["measured"] is True
        assert len(report["drift"]) == 20
        assert report["configured_source"] in ("measured", "env", "list")


class TestTierIsNotTypedByHand:
    """Item 2: the measured value sets the tier; the env var is optional."""

    def test_measured_discount_reaches_fee_rate(self, tmp_path, monkeypatch):
        monkeypatch.delenv("AEGIS_FEE_DISCOUNT", raising=False)
        _journal(tmp_path, monkeypatch, _enough())
        assert fee_discount_source() == "measured"
        assert fee_discount() == pytest.approx(0.40)
        # And it actually moves the number money is priced at.
        assert fee_rate("BTCUSD", "taker") == pytest.approx(MODELLED * 0.60)

    def test_explicit_env_still_wins(self, tmp_path, monkeypatch):
        """An operator override must never be silently overruled by the
        journal -- a sweep or a temporary assumption depends on it."""
        _journal(tmp_path, monkeypatch, _enough())
        monkeypatch.setenv("AEGIS_FEE_DISCOUNT", "0.10")
        assert fee_discount_source() == "env"
        assert fee_discount() == pytest.approx(0.10)

    def test_without_fills_the_tier_stays_at_list(self, tmp_path, monkeypatch):
        monkeypatch.delenv("AEGIS_FEE_DISCOUNT", raising=False)
        _journal(tmp_path, monkeypatch, [])
        assert fee_discount_source() == "list"
        assert fee_discount() == 0.0
        assert fee_rate("BTCUSD", "taker") == pytest.approx(MODELLED)

    def test_unmeasured_is_none_not_zero(self, tmp_path, monkeypatch):
        """0.0 means 'measured: no discount'. Returning it for 'no data'
        would let a dead measurement pass as a free tier."""
        _journal(tmp_path, monkeypatch, [])
        assert realised_fee_tier.measured_discount() is None


class TestFillProbabilityIsMeasured:
    """Item 3: the maker/taker mix decides the maker-entry probability."""

    def test_share_drives_the_probability(self, tmp_path, monkeypatch):
        rows = _enough(rows=10) + [_row(0.10, role="maker") for _ in range(10)]
        _journal(tmp_path, monkeypatch, rows)
        share = realised_fee_tier.maker_share()
        assert share["sufficient"] is True
        assert share["share"] == pytest.approx(0.5)
        assert realised_fee_tier.measured_fill_probability() == pytest.approx(0.5)

    def test_unsufficient_sample_is_none_not_zero(self, tmp_path, monkeypatch):
        """Returning 0.0 would be indistinguishable from a measurement of
        'no rest ever fills', which is also today's default."""
        _journal(tmp_path, monkeypatch, [_row(0.10, role="maker")])
        assert realised_fee_tier.measured_fill_probability() is None
        assert realised_fee_tier.maker_share()["sufficient"] is False

    def test_decision_engine_falls_back_to_the_measured_value(
        self, tmp_path, monkeypatch
    ):
        from decision import decision_engine

        _journal(tmp_path, monkeypatch,
                 _enough(rows=10) + [_row(0.10, role="maker") for _ in range(10)])
        monkeypatch.delenv("AEGIS_MAKER_FILL_PROBABILITY", raising=False)
        assert decision_engine._maker_fill_probability() == pytest.approx(0.5)

    def test_env_still_overrides_the_measurement(
        self, tmp_path, monkeypatch
    ):
        from decision import decision_engine

        _journal(tmp_path, monkeypatch, _enough(rows=10))
        monkeypatch.setenv("AEGIS_MAKER_FILL_PROBABILITY", "0.25")
        assert decision_engine._maker_fill_probability() == pytest.approx(0.25)


class TestOneWriterThreePaths:
    """Item 4: one writer, one shape, honest provenance."""

    def test_paper_path_stamps_its_provenance(self, tmp_path, monkeypatch):
        """Paper has no exchange to charge it, so its rows must be
        labelled -- not left null, which is indistinguishable from a
        caller who forgot to stamp them."""
        from app.services.execution_safety_service import (
            PAPER_PROVENANCE,
            execution_safety_service,
        )

        monkeypatch.setenv("AEGIS_INR_PER_USD", "83.0")
        journal = tmp_path / "j.jsonl"
        monkeypatch.setattr(
            realised_fees, "MEASUREMENT_JOURNAL_PATH", journal
        )
        execution_safety_service.realised_fee_capture(
            symbol="BTCUSD", size=0.001, price=60000.0,
            commission=1.78, role="taker", leg="entry", lot_size=0.001,
        )
        row = json.loads(journal.read_text(encoding="utf-8").strip())
        assert row["provenance"] == PAPER_PROVENANCE == "paper_engine"

    def test_paper_rows_never_calibrate_the_tier(self, tmp_path, monkeypatch):
        """Their ratio to the model is 1.0 by construction, so admitting
        them could only reproduce the assumption."""
        _journal(tmp_path, monkeypatch,
                 [_row(0.60, provenance="paper_engine") for _ in range(20)])
        assert realised_fee_tier.effective_fee_tier()["measured"] is False
        assert realised_fee_tier.measured_discount() is None

    def test_exchange_rows_do_calibrate(self, tmp_path, monkeypatch):
        _journal(tmp_path, monkeypatch, _enough(rows=20))
        assert realised_fee_tier.effective_fee_tier()["measured"] is True

    def test_all_paths_agree_on_the_row_shape(self, tmp_path, monkeypatch):
        """Same keys regardless of who wrote it, so one aggregator can
        read all of them."""
        from app.services.execution_safety_service import (
            execution_safety_service,
        )

        monkeypatch.setenv("AEGIS_INR_PER_USD", "83.0")
        journal = tmp_path / "j.jsonl"
        monkeypatch.setattr(
            realised_fees, "MEASUREMENT_JOURNAL_PATH", journal
        )
        execution_safety_service.realised_fee_capture(
            symbol="BTCUSD", size=0.001, price=60000.0,
            commission=1.78, role="taker", leg="entry", lot_size=0.001,
        )
        paper = json.loads(journal.read_text(encoding="utf-8").strip())
        live = _row(0.60)
        # Same KEYS, including provenance -- the values differ by design
        # (that is the whole point of the stamp); the SHAPE must not, or
        # one aggregator cannot read all three paths.
        assert set(paper) == set(live)
        assert set(paper["legs"]) == set(live["legs"])
        assert set(paper["legs"]["entry"]) == set(live["legs"]["entry"])
        assert paper["provenance"] != live["provenance"]

    def test_live_path_is_the_only_one_allowed_to_calibrate(self):
        """The invariant, stated where a change to it would be seen."""
        import pathlib
        import subprocess
        import sys

        from execution import order_manager

        root = pathlib.Path(order_manager.__file__).resolve().parent.parent
        result = subprocess.run(
            [sys.executable, "-c",
             "import pathlib;"
             "t=pathlib.Path(%r).read_text(encoding='utf-8');"
             "assert 'provenance=\"exchange\"' in t, 'live path lost its stamp'"
             % str(pathlib.Path(order_manager.__file__).resolve())],
            capture_output=True, text=True, cwd=str(root),
        )
        assert result.returncode == 0, result.stderr


class TestFxIsNeutral:
    """The FX primitives moved so a display panel need not import the
    execution layer. Both old and new import paths must work."""

    def test_execution_still_reexports_them(self):
        assert realised_fees.FX_ENV == fx.FX_ENV
        assert realised_fees.inr_per_usd is fx.inr_per_usd

    def test_env_name_is_unchanged(self):
        assert fx.FX_ENV == "AEGIS_INR_PER_USD"

    def test_unset_is_none_not_zero(self, monkeypatch):
        monkeypatch.delenv(fx.FX_ENV, raising=False)
        assert fx.inr_per_usd() is None
        assert realised_fees.inr_per_usd() is None

    def test_junk_and_non_positive_are_none(self, monkeypatch):
        for bad in ("", "   ", "abc", "0", "-5"):
            monkeypatch.setenv(fx.FX_ENV, bad)
            assert fx.inr_per_usd() is None, bad

    def test_valid_rate_is_returned(self, monkeypatch):
        monkeypatch.setenv(fx.FX_ENV, "83.25")
        assert fx.inr_per_usd() == pytest.approx(83.25)

    def test_reads_environment_every_call(self, monkeypatch):
        """A cached rate would need a restart to correct."""
        monkeypatch.setenv(fx.FX_ENV, "80")
        assert fx.inr_per_usd() == pytest.approx(80)
        monkeypatch.setenv(fx.FX_ENV, "90")
        assert fx.inr_per_usd() == pytest.approx(90)

    def test_module_has_no_project_imports(self):
        """It must stay cheap enough for a UI refresh and safe enough
        for the execution layer to depend on without a cycle."""
        import pathlib

        text = pathlib.Path(fx.__file__).read_text(encoding="utf-8")
        for forbidden in ("from config", "import config", "from core",
                         "from execution", "from learning"):
            assert forbidden not in text, forbidden