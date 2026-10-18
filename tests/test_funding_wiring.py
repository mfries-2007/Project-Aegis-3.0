"""Funding must be priced, and must never be priced as zero by accident.

`execution/funding.py` already had the arithmetic and already refused to
invent a rate. What was missing was anything that FEEDS it: it was
imported by nothing but its own test, so the third cost -- the only one
with a sign that flips by side -- was absent from every PnL figure the
engine produced.

These tests pin the two halves of that wiring:

1. `config/funding_rates.py` is a cache, and a cache of measurements
   has exactly one dangerous failure mode -- serving 0.0 for "absent".
   That turns every unknown into a confident "funding was free", so the
   None/0 distinction is tested from every direction.

2. The engine's arithmetic, including the sign: a positive rate makes
   longs PAY and shorts RECEIVE, so subtracting unconditionally would be
   wrong on the sign as well as the size.
"""

import json
from datetime import datetime
from unittest import mock

import pytest

from config import funding_rates
from execution import funding


def _iso_offset(aware):
    """The UTC offset of an aware datetime as ``+HH:MM``/``-HH:MM``."""
    total = int(aware.utcoffset().total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return f"{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"


@pytest.fixture
def snapshot(tmp_path, monkeypatch):

    # Point the cache at a path that does NOT exist yet, before any
    # _write. A funding read before the first _write -- e.g. the
    # "without a snapshot" baseline in
    # test_journal_pnl_is_untouched_by_funding -- would otherwise read
    # the REAL data/execution/funding_rates.json on disk and price a
    # hold the test meant to leave unpriceable. An absent path makes
    # _load() return {} and every lookup (None, None): the clean-room
    # default this fixture promises.
    absent = tmp_path / "funding_rates.json"
    monkeypatch.setattr(funding_rates, "FUNDING_RATES_PATH", absent)
    funding_rates.reset_cache()
    def _write(rates):
        path = tmp_path / "funding_rates.json"
        path.write_text(
            json.dumps({"fetched_at": "2026-10-04T00:00:00+00:00",
                        "rates": rates}),
            encoding="utf-8",
        )
        funding_rates.reset_cache()
        return path
    yield _write
    funding_rates.reset_cache()


class TestUnknownIsNeverZero:
    def test_no_snapshot_is_none_not_zero(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            funding_rates, "FUNDING_RATES_PATH", tmp_path / "absent.json"
        )
        funding_rates.reset_cache()
        assert funding_rates.funding_for("BTCUSD") == (None, None)
        assert funding_rates.has_snapshot("BTCUSD") is False
        funding_rates.reset_cache()

    def test_symbol_absent_from_a_present_snapshot_is_none(self, snapshot):
        snapshot({"BTCUSD": {"annualized_pct": 10.95, "interval_hours": 8}})
        assert funding_rates.funding_for("ETHUSD") == (None, None)

    def test_rate_present_but_interval_missing_is_unpriceable(
        self, snapshot
    ):
        """The interval scales every cost linearly, so a rate without one
        cannot be turned into money."""
        snapshot({"BTCUSD": {"annualized_pct": 10.95}})
        pct, interval = funding_rates.funding_for("BTCUSD")
        assert pct == 10.95
        assert interval is None
        assert funding_rates.has_snapshot("BTCUSD") is False

    def test_unpriceable_reaches_the_cost_function_as_unknown(
        self, snapshot
    ):
        snapshot({"BTCUSD": {"annualized_pct": 10.95}})
        pct, interval = funding_rates.funding_for("BTCUSD")
        result = funding.funding_cost(
            "BUY", pct, interval, 0.0, 172800.0, notional_usd=60.0,
        )
        assert result["paid"] is None
        assert result["reason"]

    def test_junk_rate_is_none_not_zero(self, snapshot):
        snapshot({"BTCUSD": {"annualized_pct": "not-a-number",
                             "interval_hours": 8}})
        assert funding_rates.funding_for("BTCUSD")[0] is None

    def test_undocumented_interval_is_rejected(self, snapshot):
        """3h divides 24 evenly but Delta does not settle every 3h."""
        snapshot({"BTCUSD": {"annualized_pct": 10.95, "interval_hours": 3}})
        assert funding_rates.funding_for("BTCUSD")[1] is None


class TestEnvOverride:
    def test_interval_env_fills_a_missing_one(self, snapshot, monkeypatch):
        snapshot({"BTCUSD": {"annualized_pct": 10.95}})
        monkeypatch.setenv("AEGIS_FUNDING_INTERVAL_HOURS", "4")
        funding_rates.reset_cache()
        assert funding_rates.funding_for("BTCUSD")[1] == 4

    def test_env_does_not_override_a_stored_interval(
        self, snapshot, monkeypatch
    ):
        snapshot({"BTCUSD": {"annualized_pct": 10.95, "interval_hours": 8}})
        monkeypatch.setenv("AEGIS_FUNDING_INTERVAL_HOURS", "1")
        funding_rates.reset_cache()
        assert funding_rates.funding_for("BTCUSD")[1] == 8

    def test_bad_env_interval_is_rejected(self, snapshot, monkeypatch):
        snapshot({"BTCUSD": {"annualized_pct": 10.95}})
        monkeypatch.setenv("AEGIS_FUNDING_INTERVAL_HOURS", "7")

    def test_funding_state_names_the_operator_action_when_intervals_missing(
        self, snapshot, monkeypatch,
    ):
        """Rates measured, intervals not: the reason must BE the action
        (env override or a hand edit), not a shrug. With the override
        set, there is nothing left to ask for and the reason is None."""
        snapshot({"BTCUSD": {"annualized_pct": 10.95}})
        monkeypatch.delenv("AEGIS_FUNDING_INTERVAL_HOURS", raising=False)
        from config.funding_rates import funding_state, reset_cache

        reset_cache()
        state = funding_state()
        assert state["rates_measured"] is True
        assert state["intervals_known"] is False
        assert state["intervals_missing"] == 1
        assert "AEGIS_FUNDING_INTERVAL_HOURS" in state["reason"]

        monkeypatch.setenv("AEGIS_FUNDING_INTERVAL_HOURS", "8")
        assert funding_state()["reason"] is None

    def test_iso_local_now_carries_exactly_one_offset(self):
        """The stamp must parse back to the same instant AND carry its
        offset exactly once. The aware-isoformat + appended-offset
        double-stamp produced '+05:30+05:30', which no parser accepts
        and which silently un-prices every hold built on it."""
        from config.funding_rates import _as_epoch, iso_local_now

        stamp = iso_local_now()
        assert _as_epoch(stamp) is not None
        parsed = datetime.fromisoformat(stamp)
        assert parsed.utcoffset() is not None
        # The offset must appear exactly once. The old aware-isoformat
        # plus appended-offset double-stamp produced '+05:30+05:30';
        # counting colons in the tail cannot see that, but counting the
        # offset string itself can.
        assert stamp.count(_iso_offset(parsed)) == 1


class TestHoldSpanReachesTheLogger:
    """The journal is the corpus's input. open_trade stamps the open
    edge and close_trade the close one; if the logger dropped either,
    every downstream consumer (funding pricing, the trainer's
    holding-minutes histogram, purge-overlaps) silently went blind
    while the trades table still looked fine."""

    def test_a_closed_trade_carries_both_edges_and_the_derived_span(
        self, tmp_path
    ):
        from storage.trade_logger import TradeLogger

        # The write path is rewired per-instance, so nothing touches
        # the real completed_trades.jsonl.
        logger = TradeLogger()
        journal = tmp_path / "trades.jsonl"
        logger.manager.trade_file = journal

        record = logger.save(
            {
                "signal_id": "TEST-SPAN-1",
                "state": "CLOSED",
                "symbol": "BTCUSD",
                "side": "BUY",
                "entry": 100.0,
                "exit": 110.0,
                "opened_at": "2026-10-05T10:00:00+05:30",
                "closed_at": "2026-10-05T11:30:00+05:30",
            }
        )
        assert record is not None
        assert record["opened_at"] == "2026-10-05T10:00:00+05:30"
        assert record["closed_at"] == "2026-10-05T11:30:00+05:30"
        assert record["duration_seconds"] == pytest.approx(5400.0)
        assert record["holding_minutes"] == pytest.approx(90.0)
        on_disk = json.loads(journal.read_text(encoding="utf-8").splitlines()[-1])
        assert on_disk["opened_at"] == record["opened_at"]
        assert on_disk["holding_minutes"] == pytest.approx(90.0)

    def test_a_legacy_row_gets_no_span_rather_than_a_fabricated_one(
        self, tmp_path
    ):
        from storage.trade_logger import TradeLogger

        logger = TradeLogger()
        journal = tmp_path / "trades.jsonl"
        logger.manager.trade_file = journal

        record = logger.save(
            {
                "signal_id": "TEST-SPAN-2",
                "state": "CLOSED",
                "symbol": "BTCUSD",
                "side": "BUY",
                "entry": 100.0,
                "exit": 110.0,
                "time": "2026-09-01T10:00:00+05:30",
            }
        )
        assert record is not None
        # No opened_at -> no span. Inventing one from `time` (which for
        # legacy rows is a close stamp) would fabricate a hold period.
        assert "opened_at" not in record
        assert "holding_minutes" not in record
        assert "duration_seconds" not in record


class TestRefreshRefusesToWriteNothing:
    def test_empty_fetch_is_an_error_not_an_empty_file(
        self, tmp_path, monkeypatch
    ):
        """An empty snapshot is worse than no snapshot: it reads as
        'measured, and free' for every symbol at once."""
        monkeypatch.setattr(
            funding, "fetch_annualized_funding", lambda market=None: {},
        )
        target = tmp_path / "out.json"
        with pytest.raises(RuntimeError):
            funding_rates.refresh(path=target)
        assert not target.exists()

    def test_refresh_writes_what_it_fetched(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            funding, "fetch_annualized_funding",
            lambda market=None: {"BTCUSD": 10.95},
        )
        target = funding_rates.refresh(path=tmp_path / "out.json")
        payload = json.loads(target.read_text(encoding="utf-8"))
        assert payload["rates"]["BTCUSD"]["annualized_pct"] == 10.95
        # The interval is NOT guessed on the way in.
        assert payload["rates"]["BTCUSD"]["interval_hours"] is None
        assert payload["fetched_at"]


class TestCacheIsNotStale:
    def test_rewriting_the_snapshot_is_picked_up(self, snapshot):
        snapshot({"BTCUSD": {"annualized_pct": 10.95, "interval_hours": 8}})
        assert funding_rates.funding_for("BTCUSD")[0] == 10.95
        snapshot({"BTCUSD": {"annualized_pct": 99.0, "interval_hours": 8}})
        assert funding_rates.funding_for("BTCUSD")[0] == 99.0


class TestEngineActuallySubtractsFunding:
    """Drives the REAL engine function that owns the arithmetic.

    Two earlier versions of this class were vacuous, in different ways,
    and both are worth recording so the third is not casually reverted to
    either of them:

    1. The first re-implemented the engine's own arithmetic inside the
       test body. Deleting `net_pnl = net_pnl - funding_paid` from
       backtest_engine.py left it entirely green -- it was checking its
       own arithmetic against itself.
    2. The second drove the real `run()`, but through a fake analysis
       that returns side="WAIT" and valid=False, so it opens ZERO
       positions. `report["trade_summaries"]` came back empty and every
       `for trade in trades:` assertion body never executed. Still green
       under the mutation. A loop over an empty list proves nothing, and
       a comment saying "this may be empty" is not a test.

    This version calls `BacktestEngine._complete_trade` -- the exact
    method that computes net PnL, subtracts funding and builds the trade
    record -- with a real position dict. No arithmetic is duplicated
    here: the expected numbers are derived from the INDEPENDENT
    closed-form (annualized% / 100 / intervals_per_year * crossings *
    notional), and the assertion is that the engine's `pnl` equals
    gross minus fees minus that funding. Delete the subtraction and the
    engine's own output no longer matches, so the test goes red.
    """

    # 1_700_000_000 is not on an 8h settlement boundary, so a 24h hold
    # from it crosses exactly 3 settlements.
    OPENED_AT = 1_700_000_000
    ENTRY = 100.0
    QUANTITY = 1.0
    NOTIONAL = 100.0
    RATE_PCT = 10.95
    INTERVAL = 8

    @classmethod
    def _expected_usd(cls, crossings=3, sign=1.0):
        """Closed form, derived from funding.py's own definitions but
        written out longhand so the engine is not being compared to
        itself: 10.95%/yr over 1095 eight-hour intervals is exactly
        1.0e-4 per interval."""
        per_interval = (cls.RATE_PCT / 100.0) / (365.0 * 24.0 / cls.INTERVAL)
        return sign * per_interval * crossings * cls.NOTIONAL

    def _engine(self):
        from backtesting.backtest_engine import BacktestEngine

        # analysis is never touched by _complete_trade; the cost model
        # is pinned so the fee is whatever config says, not a default
        # this test could drift from.
        return BacktestEngine(analysis_service=None)

    def _position(self, side="BUY", opened_at=None):
        return {
            "signal_id": "sig-funding-1",
            "symbol": "BTCUSD",
            "strategy": "FUNDING_PROBE",
            "side": side,
            "entry": self.ENTRY,
            "stop_loss": self.ENTRY * 0.99,
            "take_profit": self.ENTRY * 1.01,
            "lots": 10,
            "lot_size": 0.1,
            "quantity": self.QUANTITY,
            "opened_at": self.OPENED_AT if opened_at is None else opened_at,
            "confidence": 0.9,
            "timeframe": "5m",
            "mode": "SCALP",
        }

    def _close(self, side="BUY", exit_price=110.0, hold_seconds=86_400):
        position = self._position(side)
        candle = {"time": self.OPENED_AT + hold_seconds}
        exit_data = {"exit": exit_price, "reason": "TEST_FORCED"}
        return self._engine()._complete_trade(
            position, candle, exit_data, balance_before=1000.0,
        )

    def _fees_of(self, record):
        return record["entry_fee"] + record["exit_fee"]

    @staticmethod
    def _config_fee_rate():
        """The fee rate read from config, not off the engine.

        Hardcoding it here would break every time the tier work moves a
        number; reading it off the record would make the absolute
        assertion below circular. config is the independent source.
        """
        from config.instruments import fee_rate

        return fee_rate("BTCUSD", "taker")

    def _fees_expected(self, exit_price):
        """Two fills at DIFFERENT prices -- fees are proportional to
        price, so an entry at 100 and an exit at 110 do not cost the
        same as an exit at 90."""
        return (
            self.ENTRY * self.QUANTITY * self._config_fee_rate()
            + exit_price * self.QUANTITY * self._config_fee_rate()
        )

    # -------------------------------------------------
    # The mutation-sensitive assertions
    # -------------------------------------------------

    def test_long_pnl_is_reduced_by_the_funding_it_paid(
        self, snapshot
    ):
        """10.95%/yr, 8h interval, 24h hold, $100 notional, 3 crossings.

        Funding is exactly 0.03 USD here -- 3 cents on a trade that made
        10 dollars gross. Small, but it is 0.3% of the net, and it is
        exactly the kind of number that gets rounded away and then
        wondered about.
        """
        snapshot(
            {"BTCUSD": {
                "annualized_pct": self.RATE_PCT,
                "interval_hours": self.INTERVAL,
            }}
        )
        record = self._close("BUY")

        assert record["funding_paid"] == pytest.approx(0.03)
        assert record["total_fees"] == pytest.approx(
            self._fees_expected(110.0)
        )
        assert record["pnl"] == pytest.approx(
            record["gross_pnl"] - self._fees_of(record) - 0.03
        )
        # Absolute, closed form, no reference to the engine's own fields:
        # $10.00 gross, two BTCUSD taker fills, 3 cents of funding.
        assert record["gross_pnl"] == pytest.approx(10.0)
        assert record["pnl"] == pytest.approx(
            10.0 - self._fees_expected(110.0) - 0.03
        )
        assert record["balance_after"] == pytest.approx(
            1000.0 + record["pnl"]
        )

    def test_short_pnl_is_INCREASED_by_the_funding_it_received(
        self, snapshot
    ):
        """The sign is the whole point.

        At a positive rate longs pay and shorts RECEIVE, so funding is a
        credit here and net PnL must be BETTER than gross-minus-fees.
        An engine that subtracted `abs(funding)` would produce a number
        that is the right SIZE and the wrong MONEY, and no assertion
        about magnitude would catch it.
        """
        snapshot(
            {"BTCUSD": {
                "annualized_pct": self.RATE_PCT,
                "interval_hours": self.INTERVAL,
            }}
        )
        record = self._close("SELL", exit_price=90.0)

        assert record["funding_paid"] == pytest.approx(-0.03)
        assert record["funding_paid"] < 0, "a short at a positive rate receives"
        assert record["pnl"] == pytest.approx(
            record["gross_pnl"] - self._fees_of(record) + 0.03
        )
        # Short entry 100 -> exit 90 on 1 unit is $10.00 gross, credited
        # 3 cents of funding.
        assert record["pnl"] == pytest.approx(
            10.0 - self._fees_expected(90.0) + 0.03
        )
        assert record["pnl"] > record["gross_pnl"] - self._fees_of(record)

    def test_negative_rate_reverses_which_side_pays(
        self, snapshot
    ):
        """Rate sign drives side, not the other way round."""
        snapshot(
            {"BTCUSD": {
                "annualized_pct": -self.RATE_PCT,
                "interval_hours": self.INTERVAL,
            }}
        )
        long_record = self._close("BUY")
        short_record = self._close("SELL")

        assert long_record["funding_paid"] == pytest.approx(-0.03)
        assert short_record["funding_paid"] == pytest.approx(0.03)
        assert long_record["pnl"] > self._fees_of(long_record) * -1
        assert long_record["pnl"] > (
            long_record["gross_pnl"] - self._fees_of(long_record)
        )
        assert short_record["pnl"] < (
            short_record["gross_pnl"] - self._fees_of(short_record)
        )

    def test_hold_inside_one_interval_pays_a_MEASURED_zero(
        self, snapshot
    ):
        """No crossing is a real zero, and it is distinguishable from the
        unknown below only by being a float with crossings behind it."""
        snapshot(
            {"BTCUSD": {
                "annualized_pct": self.RATE_PCT,
                "interval_hours": self.INTERVAL,
            }}
        )
        record = self._close("BUY", hold_seconds=3_600)
        assert record["funding_paid"] == pytest.approx(0.0)
        assert record["funding_paid"] is not None
        assert record["pnl"] == pytest.approx(
            record["gross_pnl"] - self._fees_of(record)
        )

    # -------------------------------------------------
    # The None/0 boundary, from the engine's side
    # -------------------------------------------------

    def test_unmeasured_funding_is_not_subtracted_and_is_labelled(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(
            funding_rates, "FUNDING_RATES_PATH", tmp_path / "absent.json"
        )
        funding_rates.reset_cache()
        try:
            record = self._close("BUY")
        finally:
            funding_rates.reset_cache()

        assert record["funding_paid"] is None
        assert "EXCLUDES" in record["funding_reason"]
        # No silent subtraction of a zero we never measured.
        assert record["pnl"] == pytest.approx(
            record["gross_pnl"] - self._fees_of(record)
        )

    def test_rate_without_interval_is_still_unmeasured(
        self, snapshot
    ):
        """A rate with no interval cannot be scaled into money, so the
        engine must not treat the bare percentage as priceable."""
        snapshot({"BTCUSD": {"annualized_pct": self.RATE_PCT}})
        record = self._close("BUY")
        assert record["funding_paid"] is None
        assert record["funding_interval_hours"] is None
        assert record["pnl"] == pytest.approx(
            record["gross_pnl"] - self._fees_of(record)
        )

    def test_every_trade_record_carries_the_audit_fields(
        self, snapshot
    ):
        snapshot(
            {"BTCUSD": {
                "annualized_pct": self.RATE_PCT,
                "interval_hours": self.INTERVAL,
            }}
        )
        record = self._close("BUY")
        assert record["funding_interval_hours"] == self.INTERVAL
        assert record["funding_reason"] is None
        # A measured number needs no excuse attached to it.
        assert record["opened_at"] == self.OPENED_AT
        assert record["closed_at"] == self.OPENED_AT + 86_400
        assert record["duration_seconds"] == 86_400

    def test_open_trade_carries_no_funding_yet(
        self, snapshot
    ):
        """The position object itself must not accumulate a funding
        charge: funding is priced at the boundary, where the close time
        is known. A field that got written at open would have to be
        corrected later, and a correction is a bug waiting to happen."""
        snapshot(
            {"BTCUSD": {
                "annualized_pct": self.RATE_PCT,
                "interval_hours": self.INTERVAL,
            }}
        )
        position = self._position("BUY")
        self._engine()._complete_trade(
            position, {"time": self.OPENED_AT + 86_400},
            {"exit": 110.0, "reason": "X"}, balance_before=1000.0,
        )
        assert "funding_paid" not in position


class TestJournalPathReportsFundingAdditively:
    """The live/journal half of the wiring.

    The backtest engine SUBTRACTS funding from `pnl` because a backtest
    is forward-looking. A journal row is history, and history is not
    rewritten: `pnl` stays exactly what it always was and funding is
    reported beside it. That asymmetry is the design, so it gets its
    own tests -- the risk is not that it is wrong, it is that a later
    "just fold it in for consistency with the engine" edit silently
    changes every already-written number in the corpus.
    """

    def _hold(self, side="BUY", symbol="BTCUSD", hours=24):
        from datetime import datetime, timedelta, timezone

        opened = datetime(2026, 10, 4, 0, 0, tzinfo=timezone.utc)
        closed = opened + timedelta(hours=hours)
        return opened.isoformat(), closed.isoformat()

    def test_journal_pnl_is_untouched_by_funding(self, snapshot):
        """The load-bearing assertion. `pnl` must be byte-identical with
        a funding snapshot present and with none."""
        from storage.size_math import compute_correction

        opened, closed = self._hold()
        without = compute_correction(
            "BUY", 100.0, 110.0, symbol="BTCUSD", quantity=1.0,
            opened_at=opened, closed_at=closed,
        )
        snapshot({"BTCUSD": {"annualized_pct": 10.95, "interval_hours": 8}})
        with_snapshot = compute_correction(
            "BUY", 100.0, 110.0, symbol="BTCUSD", quantity=1.0,
            opened_at=opened, closed_at=closed,
        )
        assert with_snapshot["pnl"] == without["pnl"]
        assert with_snapshot["fees"] == without["fees"]
        assert without["funding_paid"] is None
        assert without["pnl_after_funding"] is None
        assert with_snapshot["funding_paid"] == pytest.approx(0.03)
        assert with_snapshot["pnl_after_funding"] == pytest.approx(
            without["pnl"] - 0.03
        )

    def test_short_journal_row_earns_the_funding(self, snapshot):
        from storage.size_math import compute_correction

        snapshot({"BTCUSD": {"annualized_pct": 10.95, "interval_hours": 8}})
        opened, closed = self._hold()
        row = compute_correction(
            "SELL", 100.0, 90.0, symbol="BTCUSD", quantity=1.0,
            opened_at=opened, closed_at=closed,
        )
        assert row["funding_paid"] == pytest.approx(-0.03)
        assert row["pnl_after_funding"] == pytest.approx(
            row["pnl"] + 0.03
        )

    def test_missing_hold_span_is_unpriceable_not_free(
        self, snapshot
    ):
        """`opened_at` defaults to None because no caller had one for
        years. Rendering that as zero crossings would be a fabrication:
        a 1-minute hold and an unknown hold would then look identical,
        and they mean opposite things."""
        from storage.size_math import compute_correction

        snapshot({"BTCUSD": {"annualized_pct": 10.95, "interval_hours": 8}})
        row = compute_correction("BUY", 100.0, 110.0, quantity=1.0)
        assert row["funding_paid"] is None
        assert "opened_at" in row["funding_reason"]
        assert row["pnl_after_funding"] is None

    def test_unparseable_timestamp_is_unpriceable(self, snapshot):
        from storage.size_math import compute_correction

        snapshot({"BTCUSD": {"annualized_pct": 10.95, "interval_hours": 8}})
        row = compute_correction(
            "BUY", 100.0, 110.0, quantity=1.0,
            opened_at="not-a-timestamp", closed_at="also-not",
        )
        assert row["funding_paid"] is None
        assert "unparseable" in row["funding_reason"]

    def test_naive_iso_timestamps_are_localised_not_assumed_utc(
        self, snapshot
    ):
        """A naive stamp is local wall-clock. The settlement grid is UTC.

        Treating a naive stamp as UTC would shift every boundary by up
        to a full interval -- here that is +05:30, which is 5h30m: not
        a whole number of 8h settlements, so the crossing count comes
        out wrong for most hold lengths rather than consistently wrong
        in an obvious way. The conversion has to actually happen.

        Written to hold on any machine: the explicit-offset case is the
        assertion, and the difference case is skipped where the machine
        genuinely runs UTC (where the bug would be invisible anyway).
        """
        from datetime import datetime

        from config.funding_rates import _as_epoch

        naive = "2026-10-04T09:15:00"
        parsed = datetime.fromisoformat(naive)
        local_offset = parsed.astimezone().utcoffset()

        explicit = (
            naive + _iso_offset(parsed.astimezone())
        )
        assert _as_epoch(naive) == pytest.approx(_as_epoch(explicit))
        assert _as_epoch(naive) == pytest.approx(
            parsed.astimezone().timestamp()
        )

        if local_offset is None or local_offset.total_seconds() == 0:
            pytest.skip("machine is UTC; naive==UTC here by definition")
        assert _as_epoch(naive) != pytest.approx(
            _as_epoch(naive + "+00:00")
        ), "a naive stamp was read as UTC rather than localised"

    def test_journal_hold_is_priced_from_the_localised_span(
        self, snapshot
    ):
        """The timezone decision has to reach the cost, not stop at the
        parser. A 30h hold crosses 3 settlements at an 8h interval when
        the grid is right; the naive-vs-UTC confusion is worth a whole
        settlement somewhere in the day, so pin the count indirectly
        through the money."""
        from storage.size_math import compute_correction

        snapshot({"BTCUSD": {"annualized_pct": 10.95, "interval_hours": 8}})
        row = compute_correction(
            "BUY", 100.0, 110.0, quantity=1.0,
            opened_at="2026-10-04T00:00:00+00:00",
            closed_at="2026-10-05T06:00:00+00:00",
        )
        # 30h at an 8h interval = 3 settlements, whatever the timezone,
        # because both endpoints are tz-aware.
        assert row["funding_paid"] == pytest.approx(0.03)

    def test_sub_interval_hold_is_a_measured_zero(self, snapshot):
        from storage.size_math import compute_correction

        snapshot({"BTCUSD": {"annualized_pct": 10.95, "interval_hours": 8}})
        opened, closed = self._hold(hours=1)
        row = compute_correction(
            "BUY", 100.0, 110.0, quantity=1.0,
            opened_at=opened, closed_at=closed,
        )
        assert row["funding_paid"] == pytest.approx(0.0)
        assert row["pnl_after_funding"] == pytest.approx(row["pnl"])

    def test_epoch_and_iso_agree(self, snapshot):
        """Backtests pass floats, the journal passes ISO strings. Both
        must price the same hold identically, or the engine and the
        journal will quietly disagree about the same trade."""
        from storage.size_math import compute_correction

        snapshot({"BTCUSD": {"annualized_pct": 10.95, "interval_hours": 8}})
        opened, closed = self._hold()
        iso_row = compute_correction(
            "BUY", 100.0, 110.0, quantity=1.0,
            opened_at=opened, closed_at=closed,
        )
        from config.funding_rates import _as_epoch

        epoch_row = compute_correction(
            "BUY", 100.0, 110.0, quantity=1.0,
            opened_at=_as_epoch(opened), closed_at=_as_epoch(closed),
        )
        assert epoch_row["funding_paid"] == iso_row["funding_paid"]

    def test_demo_record_carries_the_funding_fields(self, snapshot):
        """Shape check on the writer, not on the math.

        Reads the file as TEXT rather than importing it. Importing
        `execution.demo_recorder` executes a module-level
        `DemoTradeRecorder()`, which reads state from disk -- so a test
        about the shape of a dict would be coupled to the recorder's
        constructor and to whatever the state file happens to say. It
        also makes this test fail for unrelated reasons whenever
        anything else in that module is mid-edit.
        """
        from pathlib import Path as _Path

        source = (_Path(__file__).resolve().parent.parent
                  / "execution" / "demo_recorder.py").read_text(
                      encoding="utf-8")
        for field in (
            '"funding_paid"',
            '"funding_reason"',
            '"pnl_after_funding"',
        ):
            assert field in source, (
                f"{field} missing from the demo close record; funding "
                "priced but never written is not wired"
            )
        assert "opened_at=state.get" in source, (
            "the demo recorder is the only live writer that knows the "
            "hold span; without it funding is unpriceable on every "
            "automated close"
        )

    def test_unrecognised_side_is_unpriceable_not_free(self, snapshot):
        """The remaining route to `paid=None` inside `funding_cost`.

        A mutation that turned every None from the shared pricing path
        into 0.0 stayed green until this existed. The other None-returns
        are already blocked upstream (no rate, no interval, no hold span
        all short-circuit before `funding_cost` is ever called), which
        is precisely why this one needed its own test -- it is the only
        way the None/0 confusion can reach a real journal row.
        """
        from storage.size_math import compute_correction

        snapshot({"BTCUSD": {"annualized_pct": 10.95, "interval_hours": 8}})
        opened, closed = self._hold()
        row = compute_correction(
            "FLAT", 100.0, 110.0, symbol="BTCUSD", quantity=1.0,
            opened_at=opened, closed_at=closed,
        )
        assert row["funding_paid"] is None, (
            "an unrecognised side means the sign is unknowable, which is "
            "the opposite of knowing it to be zero"
        )
        assert row["pnl_after_funding"] is None
        assert row["funding_reason"]

    def test_engine_unrecognised_side_is_unpriceable_not_free(
        self, snapshot
    ):
        from backtesting.backtest_engine import BacktestEngine

        snapshot({"BTCUSD": {"annualized_pct": 10.95, "interval_hours": 8}})
        position = {
            "signal_id": "sig-side-1",
            "symbol": "BTCUSD",
            "strategy": "FUNDING_PROBE",
            "side": "SIDEWAYS",
            "entry": 100.0,
            "stop_loss": 99.0,
            "take_profit": 101.0,
            "lots": 10,
            "lot_size": 0.1,
            "quantity": 1.0,
            "opened_at": 1_700_000_000,
            "confidence": 0.9,
            "timeframe": "5m",
            "mode": "SCALP",
        }
        record = BacktestEngine(
            analysis_service=None
        )._complete_trade(
            position, {"time": 1_700_086_400},
            {"exit": 110.0, "reason": "X"}, balance_before=1000.0,
        )
        assert record["funding_paid"] is None
        fees = record["entry_fee"] + record["exit_fee"]
        assert record["pnl"] == pytest.approx(
            record["gross_pnl"] - fees
        )


class TestFundingSurvivesIntoTheExport:
    """The artefact, not the arithmetic.

    It is possible for the engine to compute funding correctly and the
    export still not to carry it: `run_export.build_export` reduces a
    result to a compact dict, and anything it drops is invisible to
    every downstream consumer -- the audit tool, the validation
    scorecard, a human reading the JSON. `trade_summaries` happens to
    be passed through whole, so this is a REGRESSION guard rather than
    a fix for a current break, and it is worth pinning: the day someone
    starts trimming the trade ledger down to a whitelist of "the fields
    we summarise", funding is exactly what gets trimmed, because nothing
    downstream reads it yet.

    This drives the real `save_run_export` and reads the real JSON back.
    """

    def _trade(self, side="BUY"):
        from backtesting.backtest_engine import BacktestEngine

        record = BacktestEngine(analysis_service=None)._complete_trade(
            {
                "signal_id": "sig-export-1",
                "symbol": "BTCUSD",
                "strategy": "EXPORT_PROBE",
                "side": side,
                "entry": 100.0,
                "stop_loss": 99.0,
                "take_profit": 101.0,
                "lots": 10,
                "lot_size": 0.001,
                "quantity": 0.01,
                "opened_at": 1_700_000_000,
                "confidence": 0.9,
                "timeframe": "5m",
                "mode": "SCALP",
            },
            {"time": 1_700_086_400},
            {"exit": 110.0, "reason": "TEST_FORCED"},
            balance_before=1000.0,
        )
        # The export's own ledger schema, not the engine's record keys.
        return {
            key: record[key]
            for key in (
                "signal_id", "symbol", "side", "entry", "exit",
                "quantity", "lots", "lot_size", "pnl", "gross_pnl",
                "entry_fee", "exit_fee", "total_fees", "r_multiple",
                "opened_at", "closed_at",
                "funding_paid", "funding_reason", "funding_interval_hours",
            )
        }

    def _export(self, tmp_path, trades):
        from backtesting.run_export import build_export, save_run_export

        result = {
            "result": {"symbol": "BTCUSD", "total_candles": 100},
            "report": {
                "symbol": "BTCUSD",
                "mode": "SCALP",
                "net_pnl": 0.1,
                "total_trades": len(trades),
                "long_trades": len(trades),
                # run_export's hollow-export guard refuses a summary
                # that claims trades but carries no win_rate, which is
                # correct: a real run always computes one.
                "win_rate": 100.0,
                "wins": len(trades),
                "losses": 0,
                "trade_summaries": trades,
            },
        }
        path = save_run_export(
            result, destination=tmp_path / "BTCUSD_SCALP_latest.json",
        )
        import json

        return json.loads(path.read_text(encoding="utf-8"))

    def test_written_export_carries_funding_on_every_trade(
        self, snapshot, tmp_path
    ):
        snapshot({"BTCUSD": {"annualized_pct": 10.95, "interval_hours": 8}})
        export = self._export(tmp_path, [self._trade("BUY"), self._trade("SELL")])
        ledger = export["trade_summaries"]
        assert len(ledger) == 2
        for trade in ledger:
            assert "funding_paid" in trade, (
                "the engine priced this cost and the export dropped it, so "
                "the only place anyone could have checked it is a file "
                "that does not mention it"
            )
            assert trade["funding_paid"] is not None
            assert trade["funding_interval_hours"] == 8

    def test_exported_pnl_is_already_net_of_funding(self, snapshot, tmp_path):
        """A reader must not have to subtract it again. If the export
        carried both a funding-inclusive `pnl` AND a raw one under a
        different name, the audit tool and the scorecard would each pick
        one and quietly disagree."""
        snapshot({"BTCUSD": {"annualized_pct": 10.95, "interval_hours": 8}})
        trade = self._trade("BUY")
        export = self._export(tmp_path, [trade])
        written = export["trade_summaries"][0]
        assert written["pnl"] == pytest.approx(trade["pnl"])
        assert written["gross_pnl"] - written["total_fees"] - (
            written["funding_paid"]
        ) == pytest.approx(written["pnl"])

    def test_export_marks_an_unpriced_run_rather_than_looking_clean(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(
            funding_rates, "FUNDING_RATES_PATH", tmp_path / "absent.json"
        )
        funding_rates.reset_cache()
        try:
            export = self._export(tmp_path, [self._trade("BUY")])
        finally:
            funding_rates.reset_cache()
        trade = export["trade_summaries"][0]
        assert trade["funding_paid"] is None
        assert "EXCLUDES" in trade["funding_reason"]
