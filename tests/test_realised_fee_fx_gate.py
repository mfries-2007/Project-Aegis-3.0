"""FX gate and paper-fill quarantine, pinned as tests.

Two properties, both of which have already been got wrong once in
this repo:

1. A PAPER-shaped fill must never move the configured fee tier. Paper
   commissions are derived from config/instruments, so their ratio to
   the model is 1.0 by construction and averaging them in can only
   reproduce the assumption. This is the bug that produced the
   "22.89x measured tier" -- base-unit sizes read as contracts, plus
   fixture legs, plus no provenance stamp. It is now gated twice
   (provenance, then fixture shape) and this test is the gate's
   regression.

2. With AEGIS_INR_PER_USD unset, the panel must say "cannot measure
   tier -- set AEGIS_INR_PER_USD" and NOT "no fees measured". Those
   are different faults with different fixes, and conflating them
   sends the operator hunting for fills that were never missing.
"""

import os

import pytest

from config.instruments import fee_discount, fee_discount_source
from execution import realised_fees
from learning import realised_fee_tier


@pytest.fixture(autouse=True)
def _clean_fee_env(monkeypatch):
    monkeypatch.delenv("AEGIS_FEE_DISCOUNT", raising=False)
    monkeypatch.delenv("AEGIS_INR_PER_USD", raising=False)


def _exchange_fill(commission, price=95000.0, size=1.0, role="taker"):
    """A venue-priced fill: size in CONTRACTS, commission in USD."""
    return {
        "id": "f1",
        "side": "buy",
        "role": role,
        "price": price,
        "size": size,
        "commission": commission,
        "commission_currency": "USD",
    }


class TestPaperFillsCannotSetTheTier:
    """Property 1: the model must not calibrate itself."""

    def test_paper_engine_rows_are_excluded_entirely(self, tmp_path):
        journal = tmp_path / "fills.jsonl"
        # Exactly the shape that broke it: base-unit size (0.001 BTC)
        # where contracts were expected, no provenance stamp.
        record = {
            "time": "2026-10-04T00:00:00+00:00",
            "symbol": "BTCUSD",
            "leg": "entry",
            "provenance": "paper_engine",
            "legs": {
                "entry": {
                    "leg": "entry",
                    "realised_rate": 0.0129,
                    "modelled_rate": 0.00059,
                    "realised_over_modelled": 21.8,
                    "notional_total_usd": 0.95,
                    "commission_total": 0.0129,
                    "fills": [{"id": "p1", "role": "taker"}],
                    "reason": None,
                }
            },
        }
        journal.write_text(__import__("json").dumps(record), encoding="utf-8")

        records = realised_fee_tier.collect_records(
            trades_path=tmp_path / "absent.jsonl", fills_path=journal
        )
        assert records == [], (
            "a paper_engine row reached the tier aggregator -- its "
            "commission came from config/instruments, so its ratio to "
            "the model is 1.0 by construction and can only reproduce "
            "the assumption"
        )

    def test_unstamped_rows_are_excluded_too(self, tmp_path):
        """Rows written before provenance existed are unverifiable."""
        journal = tmp_path / "fills.jsonl"
        record = {
            "time": "2026-10-04T00:00:00+00:00",
            "symbol": "ETHUSD",
            "leg": "entry",
            "legs": {
                "entry": {
                    "leg": "entry",
                    "realised_rate": 0.0005,
                    "modelled_rate": 0.00059,
                    "notional_total_usd": 340.0,
                    "fills": [{"id": "u1", "role": "taker"}],
                    "reason": None,
                }
            },
        }
        journal.write_text(__import__("json").dumps(record), encoding="utf-8")
        records = realised_fee_tier.collect_records(
            trades_path=tmp_path / "absent.jsonl", fills_path=journal
        )
        assert records == [], (
            "a row with no provenance field was trusted; we cannot prove "
            "where its commission came from, and an unverifiable number "
            "must not calibrate a cost model"
        )

    def test_measured_discount_stays_none_without_exchange_fills(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(
            realised_fee_tier, "COMPLETED_TRADES_PATH", tmp_path / "t.jsonl"
        )
        monkeypatch.setattr(
            realised_fee_tier, "REALISED_FEES_PATH", tmp_path / "f.jsonl"
        )
        assert realised_fee_tier.measured_discount() is None
        assert fee_discount() == 0.0
        assert fee_discount_source() == "list"


class TestExchangeFillsDoSetTheTier:
    """The positive case, so the gate cannot be satisfied by refusing
    everything. A gate that rejects all input passes forever."""

    def test_enough_exchange_fills_produce_a_measured_discount(
        self, tmp_path, monkeypatch
    ):
        import json

        journal = tmp_path / "fills.jsonl"
        lines = []
        # 20 legs x 2 fills = 40 fills, clearing both floors (10 legs /
        # 30 fills). Notional $190 sits inside the $1-$500 non-fixture
        # band, and the commission is 60% of the modelled taker rate,
        # so an implied 40% discount is the expected answer.
        modelled = 0.00059
        for i in range(20):
            fills = [
                {
                    "id": f"{i}-{j}",
                    "side": "buy",
                    "role": "taker",
                    "price": 95000.0,
                    "size": 1.0,
                    "realised_rate": modelled * 0.60,
                }
                for j in range(2)
            ]
            lines.append(
                json.dumps(
                    {
                        "time": f"2026-10-04T00:{i:02d}:00+00:00",
                        "symbol": "BTCUSD",
                        "leg": "entry",
                        "provenance": "exchange",
                        "legs": {
                            "entry": {
                                "leg": "entry",
                                "realised_rate": modelled * 0.60,
                                "modelled_rate": modelled,
                                "realised_over_modelled": 0.60,
                                "notional_total_usd": 190.0,
                                "commission_total": 190.0 * modelled * 0.60,
                                "fills": fills,
                                "reason": None,
                            }
                        },
                    }
                )
            )
        journal.write_text("\n".join(lines), encoding="utf-8")

        monkeypatch.setattr(
            realised_fee_tier, "COMPLETED_TRADES_PATH", tmp_path / "t.jsonl"
        )
        monkeypatch.setattr(
            realised_fee_tier, "REALISED_FEES_PATH", journal
        )
        tier = realised_fee_tier.effective_fee_tier()
        assert tier["measured"] is True, (
            f"40 exchange-priced legs were not accepted: {tier['reasons']}"
        )
        discount = realised_fee_tier.measured_discount()
        assert discount is not None
        assert 0.35 < discount < 0.45, f"implied discount {discount}"


class TestFxGate:
    """Property 2: unknown FX is a named fault, not a silent zero."""

    def test_unset_fx_yields_none_not_zero(self, monkeypatch):
        monkeypatch.delenv("AEGIS_INR_PER_USD", raising=False)
        assert realised_fees.inr_per_usd() is None

    def test_inr_commission_without_fx_reports_fx_missing(self, monkeypatch):
        monkeypatch.delenv("AEGIS_INR_PER_USD", raising=False)
        row = {
            "id": "x",
            "price": 95000.0,
            "size": 1.0,
            "commission": 54.9,
            "commission_currency": "INR",
        }
        out = realised_fees.realised_rate_for_row(row, 0.001)
        assert out["realised_rate"] is None
        assert out["reason"] == f"fx_missing:{realised_fees.FX_ENV}"

    def test_inr_commission_with_fx_produces_a_rate(self, monkeypatch):
        fx = 86.0
        monkeypatch.setenv("AEGIS_INR_PER_USD", str(fx))
        # 1 BTCUSD contract at 95,000 USD is $95 notional. Charging the
        # modelled taker rate on it means 0.00059 * 95 * 86 = 4.82 INR.
        # Get this wrong and the unit trap closes back in.
        notional_usd = 95000.0 * 1.0 * 0.001
        row = {
            "id": "x",
            "price": 95000.0,
            "size": 1.0,
            "commission": 0.00059 * notional_usd * fx,
            "commission_currency": "INR",
        }
        out = realised_fees.realised_rate_for_row(row, 0.001)
        assert out["realised_rate"] == pytest.approx(0.00059, rel=1e-9)
        assert out["reason"] is None

    def test_junk_fx_is_treated_as_absent(self, monkeypatch):
        for junk in ("", "abc", "0", "-5"):
            monkeypatch.setenv("AEGIS_INR_PER_USD", junk)
            assert realised_fees.inr_per_usd() is None, junk


class TestPhase16PanelNamesTheMissingVariable:
    """The report and the rendered row, not the helper."""

    @pytest.fixture()
    def _panel(self, monkeypatch):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        QApplication.instance() or QApplication([])
        from app.widgets.terminal.analytics_panel import AnalyticsPanel

        return AnalyticsPanel()

    def test_unset_fx_says_cannot_measure_tier(self, _panel, monkeypatch):
        from app.services.phase_analytics_service import build_phase_report

        monkeypatch.delenv("AEGIS_INR_PER_USD", raising=False)
        report = build_phase_report(16)
        assert report["fx_rate"] is None
        html = _panel._render_phase16(report)
        assert "NOT SET" in html
        assert "cannot measure tier" in html
        assert "AEGIS_INR_PER_USD" in html
        assert "no fees measured" not in html.lower()

    def test_set_fx_shows_the_rate_and_drops_the_warning(self, _panel, monkeypatch):
        from app.services.phase_analytics_service import build_phase_report

        monkeypatch.setenv("AEGIS_INR_PER_USD", "86.5")
        report = build_phase_report(16)
        assert report["fx_rate"] == pytest.approx(86.5)
        html = _panel._render_phase16(report)
        assert "86.5" in html
        assert "NOT SET" not in html
