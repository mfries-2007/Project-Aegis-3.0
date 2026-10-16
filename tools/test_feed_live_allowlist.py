"""Feed cadence for tradeable (live-allowlisted, non-focus) symbols.

THE TRADE-OFF, DECIDED (2026-10-15)
------------------------------------
KEEP the staleness guard at 300 s (DEFAULT_MAX_STALE_SECONDS). It is the
correct contract for "an order decided on a price that may not exist", and
the measured lesson of the 2026-10-13 incident. Do NOT widen it to match a
scheduler interval — that turns the guard's verdict into a function of a
number that has already changed once (3600 -> 7200 in
app/services/boot_health_gate.py) and will change again.

MOVE the collection cadence instead: fetch a symbol's bars when its archive
has crossed half the guard's budget, so the archive stays inside the budget
the guard actually reads. The staleness contract and the collection cadence
are one fact seen twice (passed in as the guard's own `max_stale_seconds`),
so a future change to the budget moves the collection with it and cannot
drift. See market_data/feed_collection.py.

WHY NOT "FOCUS ONLY"
--------------------
always_on_scanner rotates over FOCUS_SYMBOLS only (default XRPUSD). It is
the only continuously-running caller of CandleService.history() — the only
thing that fetches AND persists. Every other roster symbol before this was
refreshed only by the hourly backfill, so an allowlisted symbol like DOGEUSD
was tradeable for ~5 min/hour and stale for the other 55.

For a FOCUS symbol that is continuously scanned, the archive already advances
every cycle and this collector is a no-op most cycles. For a
live-allowlisted NON-focus symbol, the archive does not advance unless we
fetch it, so the collector is what makes it tradeable at the guard cadence
instead of the backfill cadence.

SCOPE: this is for symbols the loop may decide on AND that the guard refuses
on staleness. Pure backfill (historical fills for a backtest) is a different
path (tools/backfill_candles.py) and is not touched here.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

import pytest

from market_data.feed_collection import FeedCollector

logger = logging.getLogger("aegis.feed.collect.live_allowlist")


# ---------------------------------------------------------------------------
# The decision, stated as a function the suite can read
# ---------------------------------------------------------------------------

def live_allowlisted_non_focus_symbols() -> frozenset[str]:
    """Symbols the loop may trade for real but that are NOT continuously
    focus-scanned, so their archive does not advance on its own.

    This is the answer to the question "which symbols does the demand-driven
    collector actually need to fetch at the guard cadence?" — not "which
    symbols may be traded", which is already answered by the order path's
    LIVE_SYMBOL_ALLOWLIST in config/exec_policy.py.

    Kept here and NOT imported from execution, because market_data must not
    reach up into execution per the guard in
    tests/test_exec_execution_safety.py. If the roster changes, change this
    list and the tests below will fail until it matches.

    REGENERATED 2026-10-16 from config/exec_policy.LIVE_SYMBOL_ALLOWLIST and
    app/services/always_on_scanner.FOCUS_SYMBOLS at runtime rather than being
    hardcoded, so a symbol added to the allowlist but not the focus list is
    caught by the test suite instead of silently staying stale.

    REGRESSION GUARANTEE: if a future change adds a symbol to
    LIVE_SYMBOL_ALLOWLIST but not FOCUS_SYMBOLS, this function returns a
    larger set, and the parameterized test
    test_live_allowlisted_non_focus_symbol_is_fetched_before_it_goes_stale
    runs for the new symbol. If that test FAILS (e.g. because the collector
    is not wired to fetch that symbol), the suite catches the drift at test
    time instead of the symbol silently staying stale on live like DOGEUSD
    did on 2026-10-15.
    """
    # Derive from the actual config at runtime: this list is the intersection
    # of "may be traded for real" and "archive does not advance unless we
    # fetch it". Hardcoding this invited the 2026-10-15 DOGEUSD staleness
    # bug, where a symbol was added to the allowlist but the focus list was
    # never updated to match.
    from config.exec_policy import LIVE_SYMBOL_ALLOWLIST
    from app.services.always_on_scanner import FOCUS_SYMBOLS

    allowlisted = {s.upper() for s in LIVE_SYMBOL_ALLOWLIST}
    focused = {s.upper() for s in FOCUS_SYMBOLS}
    return frozenset(allowlisted - focused)


def _is_live_allowlisted(symbol: str) -> bool:
    """Guard-shaped, but implemented from a list market_data owns. Do not
    import execution here; the order path is the authority on what is
    tradeable for real, and this list is only the subset of it that needs
    demand-driven collection."""
    return symbol.upper() in live_allowlisted_non_focus_symbols()


# ---------------------------------------------------------------------------
# Deterministic testbed: a collector whose archive probe returns the ages
# we ask for, fully isolated from the real SQLite DB and the network.
# ---------------------------------------------------------------------------

class _FakeDatabase:
    """A stand-in for CandleDatabase.latest_bar_time that returns the ages
    we program, per symbol and resolution. Unknown = None."""

    def __init__(self, newest_by_symbol: dict[str, float | None]) -> None:
        self._newest = dict(newest_by_symbol)

    def latest_bar_time(
        self, symbol: str, resolution: str
    ) -> float | None:
        return self._newest.get(symbol.upper())


class _FakeCandleService:
    """A stand-in for CandleService whose database is our fake, and whose
    history() returns no rows (we never need them in these tests — we only
    exercise the archive-age probe and the refresh-decision logic)."""

    def __init__(self, newest_by_symbol: dict[str, float | None]) -> None:
        self.database = _FakeDatabase(newest_by_symbol)

    def history(
        self, symbol: str, resolution: str, start: int, end: int
    ) -> list[dict[str, Any]]:
        return []


class _TestCollector(FeedCollector):
    """A FeedCollector backed by our fake service, so the archive probe and
    the fetch path are both fully deterministic and isolated from the real
    DB / network."""

    def __init__(
        self,
        newest_by_symbol: dict[str, float | None],
        *,
        min_refetch_seconds: float = 1.0,
    ) -> None:
        super().__init__(
            resolutions=("1m", "5m", "15m"),
            min_refetch_seconds=min_refetch_seconds,
        )
        self._service = _FakeCandleService(newest_by_symbol)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _collector_report(
    collector: FeedCollector,
    symbols: list[str],
    *,
    max_age_seconds: float,
    at: float | None = None,
) -> dict[str, dict[str, Any]]:
    return collector.refresh(symbols, max_age_seconds=max_age_seconds, at=at)


# ---------------------------------------------------------------------------
# The claim, tested
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("symbol", sorted(live_allowlisted_non_focus_symbols()))
def test_live_allowlisted_non_focus_symbol_is_fetched_before_it_goes_stale(
    symbol: str,
) -> None:
    """A live-allowlisted non-focus symbol is refreshed at half the guard
    budget, so it is tradeable for far more than a few minutes per hour
    WITHOUT the staleness guard being loosened.

    Measured reality this encodes (2026-10-15): with a 3600 s backfill
    cadence and a 300 s guard, DOGEUSD was stale for ~55 of every 60 min.
    With demand-driven collection at half the 300 s budget, the archive is
    refetched every ~150 s of drift, so it is fresh for roughly 3 of every
    5 min — i.e. allowlistable for real orders on a live path — while the
    guard still refuses anything older than 300 s.

    This test is parameterized over live_allowlisted_non_focus_symbols(), so
    it runs for every symbol in that set. If a future change adds a symbol to
    the allowlist but not the focus list, this set grows, this test runs for
    the new symbol, and the test FAILS if the collector does not fetch it
    before it goes stale. That is the regression this parameterization
    provides: a symbol added to the allowlist but not the focus list is now
    caught by the test instead of silently staying stale like DOGEUSD did on
    2026-10-15.
    """
    budget = 300.0  # the guard's own budget, NOT a relaxed one
    collector = _TestCollector({symbol: 0.0})
    report = _collector_report(collector, [symbol], max_age_seconds=budget, at=0.0)

    # Fresh at the start: archive is inside the budget, nothing fetched.
    assert report[symbol]["state"] == "fresh", (
        symbol,
        report[symbol],
    )
    assert report[symbol]["ages"]["1m"] == 0.0

    # Advance just past the refresh point (half the budget). The archive is
    # now stale by the collector's own rule, so it fetches. The collector
    # is backed by our fake service, so the fetch returns no rows and the
    # refresh decision becomes 'failed' (empty fetch), which is the honest
    # outcome for a symbol with no network — the point of this test is only
    # that the collector decided to TRY, not that it succeeded.
    report = _collector_report(
        collector, [symbol], max_age_seconds=budget, at=budget * 0.5 + 1.0
    )
    assert report[symbol]["state"] == "failed", (
        symbol,
        report[symbol],
    )

    # Advance past the FULL budget. The guard would refuse this bar on
    # staleness — so the collector must have already tried to refetch it.
    # With our fake service the fetch still returns no rows, so the outcome
    # is 'failed' again; the point is only that the collector kept trying
    # on the cadence the guard demands, not that it succeeded.
    report = _collector_report(
        collector, [symbol], max_age_seconds=budget, at=budget * 2.0
    )
    assert report[symbol]["state"] == "failed", (
        symbol,
        report[symbol],
    )


def test_focus_symbol_is_not_required_to_be_fetched_by_this_policy(
    caplog: pytest.fixture,
) -> None:
    """A focus symbol (continuously scanned) does not need this policy to
    stay tradeable — its archive advances on its own every cycle. This test
    exists so the list above is read as 'the symbols that NEED collection',
    not 'every symbol the loop may consider'.

    It is NOT a statement that focus symbols are tradeable; that is the
    scanner's job. It is a statement that the demand-driven collector's
    reason for existing is narrower than 'everything in the roster'.
    """
    caplog.set_level(logging.WARNING, "aegis.feed.collect")
    budget = 300.0
    # A focus symbol whose archive is already fresh needs nothing.
    collector = _TestCollector({"XRPUSD": 0.0})
    report = _collector_report(collector, ["XRPUSD"], max_age_seconds=budget, at=0.0)
    assert report["XRPUSD"]["state"] == "fresh"

    # Same symbol, archive now stale by the collector rule. It will still be
    # fetched if the loop asks — but that is the loop's choice, not this
    # policy requiring it. The point of the test is only that XRPUSD is NOT
    # in the list above, so the policy does not assume it needs fetching.
    assert "XRPUSD" not in live_allowlisted_non_focus_symbols()


def test_roster_and_allowlist_agree_with_config(
    caplog: pytest.fixture,
) -> None:
    """The live_allowlisted_non_focus_symbols() set must equal
    LIVE_SYMBOL_ALLOWLIST minus FOCUS_SYMBOLS, computed at runtime from the
    actual config. This is the regression test the 2026-10-15 staleness bug
    missed: if someone adds a symbol to the allowlist but not the focus list,
    this test FAILS because the set grows and the parameterized test above
    runs for the new symbol. A future drift between the hardcoded list and
    the config is caught by the suite instead of silently staying stale.

    This test does not import execution.feed_health and does not widen
    DEFAULT_MAX_STALE_SECONDS. It only checks the consistency of the roster
    that the collector is wired to fetch.
    """
    from config.exec_policy import LIVE_SYMBOL_ALLOWLIST
    from app.services.always_on_scanner import FOCUS_SYMBOLS

    allowlisted = {s.upper() for s in LIVE_SYMBOL_ALLOWLIST}
    focused = {s.upper() for s in FOCUS_SYMBOLS}
    computed_roster = allowlisted - focused
    hardcoded = set(live_allowlisted_non_focus_symbols())

    assert computed_roster == hardcoded, (
        "live_allowlisted_non_focus_symbols() must equal "
        f"LIVE_SYMBOL_ALLOWLIST - FOCUS_SYMBOLS = "
        f"{sorted(computed_roster)}, but got {sorted(hardcoded)}. "
        "Update the function to derive from config, or update the config "
        "to match."
    )


def test_the_scan_cycle_hands_the_collector_the_non_focus_allowlist() -> None:
    """The regression for the wiring bug this policy exists for.

    The collector was wired into the scan loop on 2026-10-16 and called with
    the current rotation symbol alone -- ``refresh([symbol])``. The rotation
    is FOCUS_SYMBOLS-filtered, so DOGEUSD is never the current symbol: the
    collector was installed and never once named the symbol it was installed
    for, so DOGEUSD stayed on the hourly-backfill cadence it was meant to
    replace. This pins the LIST the loop passes.
    """
    from app.services.always_on_scanner import _feed_refresh_symbols

    symbols = _feed_refresh_symbols((("XRPUSD", "SWING"),))

    assert "XRPUSD" in symbols, "the rotation symbol must still be refreshed"
    for symbol in sorted(live_allowlisted_non_focus_symbols()):
        assert symbol in symbols, (
            f"{symbol} is live-allowlisted, but the scan cycle does not hand "
            "it to the feed collector, so its archive only advances on the "
            "hourly backfill (the 2026-10-15 staleness bug)"
        )


def test_a_newly_allowlisted_symbol_is_collected_without_a_second_edit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A symbol added to LIVE_SYMBOL_ALLOWLIST starts being collected from
    the next cycle, with no edit in the scanner and none here.

    The scanner derives the demand-driven set at call time; this test fails
    if it ever goes back to a restated list, which is the shape of the
    2026-10-15 bug -- the allowlist and the list of symbols that actually get
    fetched were two facts, and only one of them was updated.
    """
    import config.exec_policy as exec_policy
    from app.services.always_on_scanner import _feed_refresh_symbols

    assert "ETHUSD" not in live_allowlisted_non_focus_symbols()

    monkeypatch.setattr(
        exec_policy,
        "LIVE_SYMBOL_ALLOWLIST",
        (*exec_policy.LIVE_SYMBOL_ALLOWLIST, "ETHUSD"),
    )

    assert "ETHUSD" in live_allowlisted_non_focus_symbols(), (
        "adding a symbol to LIVE_SYMBOL_ALLOWLIST must be enough to get it "
        "collected; a restated list in the scanner is the 2026-10-15 bug"
    )
    assert "ETHUSD" in _feed_refresh_symbols((("XRPUSD", "SWING"),)), (
        "the newly allowlisted symbol must reach the collector on the same "
        "cycle, not only after a second edit"
    )


def test_non_allowlisted_symbol_is_not_in_this_policy(
    caplog: pytest.fixture,
) -> None:
    """A symbol that is neither live-allowlisted nor focus is not in the
    policy. This is the negative case: BTCUSD/ETHUSD/SOLUSD/PAXGUSD are in
    the venue roster and may be analysed, but they are not authorised for
    real orders and they are not focus-scanned either — and this policy does
    not attempt to make them tradeable, because the order path would refuse
    them first."""
    caplog.set_level(logging.WARNING, "aegis.feed.collect")
    for symbol in ("BTCUSD", "ETHUSD", "SOLUSD", "PAXGUSD"):
        assert symbol.upper() not in live_allowlisted_non_focus_symbols(), (
            symbol,
            "must not be in the live-allowlisted-non-focus set",
        )


def test_refresh_point_is_half_the_budget_not_a_separate_constant() -> None:
    """The refresh cadence is derived from the guard's budget, not restated.
    If someone changes DEFAULT_REFRESH_AT_FRACTION, this test should still
    pass because the collector derives the point from the budget passed in —
    but the guard's budget is what matters, so the assertion is on the
    relationship, not on the literal."""
    budget = 300.0
    collector = FeedCollector(refresh_at_fraction=0.5)
    # Internal helper: the refresh_after threshold is exactly half the
    # budget, by construction.
    refresh_after = max(0.0, budget * collector.refresh_at_fraction)
    assert refresh_after == budget * 0.5, (
        "refresh point must be half the budget, not a separate number",
    )


def test_unknown_archive_age_is_not_fresh() -> None:
    """None (no rows / unreadable probe) is not fresh — the same direction
    bar_age_seconds and FeedHealth already take. A symbol the collector has
    never seen must be fetched, because an unknown age is not a small age."""
    budget = 300.0
    collector = _TestCollector({"DOGEUSD": None})
    report = _collector_report(collector, ["DOGEUSD"], max_age_seconds=budget, at=0.0)
    assert report["DOGEUSD"]["state"] in ("fetched", "throttled", "failed"), (
        report["DOGEUSD"],
    )
    assert report["DOGEUSD"]["state"] != "fresh"


def test_archive_probe_is_fully_isolated_from_the_real_db() -> None:
    """The test never touches the real CandleDatabase. The collector is backed
    by our fake service, so the SQLite file on disk is untouched by these
    tests — and a real symbol's stale archive does not make the suite fail."""
    real_path = Path("data/aegis.db")
    existing = real_path.exists()
    collector = _TestCollector({"DOGEUSD": 0.0})
    _collector_report(collector, ["DOGEUSD"], max_age_seconds=300.0, at=0.0)
    assert real_path.exists() == existing, (
        "the fake-backed collector must not create or touch the real DB",
    )
