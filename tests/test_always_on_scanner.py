"""Rotation scanner contract: rotation order, dormancy, liveness rows.

The liveness rows exist because a healthy-but-quiet scanner is
indistinguishable from a dead timer — the 2026-09-26 debugging session
proved that gap costs real diagnosis time.
"""
import json

import app.services.always_on_scanner as scanner
from app.services.always_on_scanner import (
    DORMANT_SYMBOLS,
    _pairs,
    _liveness,
)


def _ledger_rows():
    rows = []
    path = scanner._ledger_path()
    if path.exists():
        rows = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    return rows


def setup_function(_):
    scanner.reset_for_tests()


def teardown_function(_):
    scanner.reset_for_tests()


def test_max_age_rebuild_skips_one_tick(monkeypatch):
    scanner._services = object()
    scanner._services_built_at = 0.0  # ancient
    rebuilt = []
    monkeypatch.setattr(
        scanner, "_rebuild_services", lambda why: rebuilt.append(why)
    )
    fake_paper = type(
        "P", (), {"automation_enabled": staticmethod(lambda: True)}
    )
    monkeypatch.setattr(scanner, "paper_trading_service", fake_paper)
    assert scanner.scan_once() == {"skipped": "services_rebuild"}
    assert rebuilt == ["max_age"]


def _available():
    """The symbol set the rotation draws from."""
    from app.services.symbol_service import symbol_service

    return tuple(symbol_service.available())


def test_pairs_exclude_dormant_symbols(monkeypatch):
    """Every available symbol trades unless it is explicitly dormant.

    Policy change 2026-10-02: DORMANT_SYMBOLS is now EMPTY by default
    (the operator asked for every symbol to trade, and SOL/DOGE are the
    strongest legs), so the invariant under test is the EXCLUSION rule,
    not a hardcoded two-symbol count. AEGIS_DORMANT_SYMBOLS restores
    the old behaviour.

    2026-10-10: the operator focus gate (XRP-only until the funding
    goal is met) sits DOWNSTREAM of dormancy and would narrow this
    test's rotation to one symbol. The invariant under test here is
    the dormancy rule across the full roster, so the focus gate is
    opened for this test; the gate itself is pinned by
    test_focus_gate_* below.
    """
    monkeypatch.setattr(scanner, "FOCUS_SYMBOLS", frozenset())
    pairs = _pairs()
    symbols = {s for s, _ in pairs}
    assert symbols.isdisjoint(DORMANT_SYMBOLS)
    assert symbols, "rotation produced no pairs at all"
    # Every mode is represented across the rotation.
    assert {m for _, m in pairs} == {"SCALP", "SWING"}
    # Nothing available was silently dropped except the dormant set.
    assert symbols.issuperset(
        {s for s in _available() if s.upper() not in DORMANT_SYMBOLS}
    )


def test_dormant_env_override_restores_the_old_rotation(monkeypatch):
    monkeypatch.setenv("AEGIS_DORMANT_SYMBOLS", "SOLUSD,DOGEUSD")
    monkeypatch.setattr(scanner, "FOCUS_SYMBOLS", frozenset())
    import importlib

    importlib.reload(scanner)
    monkeypatch.setattr(scanner, "FOCUS_SYMBOLS", frozenset())
    try:
        symbols = {s for s, _ in scanner._pairs()}
        assert symbols.isdisjoint({"SOLUSD", "DOGEUSD"})
        # Derived from the roster, not hardcoded. This test used to
        # assert {"BTCUSD", "ETHUSD"} literally, which was correct only
        # while those were the registered symbols -- adding XRPUSD and
        # PAXGUSD (2026-10-03, Delta lists exactly six live perpetuals)
        # made the literal wrong while the BEHAVIOITURE stayed right.
        # The point of the test is that dormancy removes exactly the
        # dormant set and nothing else, so it should be stated that way.
        available = {s.upper() for s in _available()}
        assert symbols == (available - {"SOLUSD", "DOGEUSD"})
    finally:
        monkeypatch.delenv("AEGIS_DORMANT_SYMBOLS", raising=False)
        importlib.reload(scanner)


# -------------------------------------------------------------
# Operator focus gate (2026-10-10: "stop rest other symbols and
# currently only focus on xrp to complete our funding goal")
# -------------------------------------------------------------


def test_focus_gate_defaults_to_xrp_only():
    """The default rotation visits XRPUSD and nothing else.

    The order is explicit: other symbols are stopped until the
    funding goal is met. A default that still scanned six pairs would
    quietly ignore it.
    """
    symbols = {s for s, _ in _pairs()}
    assert symbols == {"XRPUSD"}, symbols


def test_focus_gate_open_rotation_restores_every_active_symbol(
    monkeypatch,
):
    """Empty AEGIS_FOCUS_SYMBOLS disables the gate (documented escape
    hatch): the rotation returns to the full active set."""
    monkeypatch.setattr(scanner, "FOCUS_SYMBOLS", frozenset())
    symbols = {s for s, _ in _pairs()}
    available = {s.upper() for s in _available()}
    assert symbols == available - set(DORMANT_SYMBOLS)


def test_focus_gate_never_yields_an_empty_rotation():
    """A focused symbol the service does not list must not stop the
    scanner: the focus set itself is the last-resort rotation."""
    monkey_focus = frozenset({"NOTALISTEDUSD"})
    original = scanner.FOCUS_SYMBOLS
    scanner.FOCUS_SYMBOLS = monkey_focus
    try:
        symbols = {s for s, _ in _pairs()}
        assert symbols, "focus gate produced an empty rotation"
    finally:
        scanner.FOCUS_SYMBOLS = original


def test_liveness_fires_once_per_hour_not_per_tick():
    before = sum(
        1 for r in _ledger_rows() if r.get("event") == "LIVENESS"
    )
    _liveness({})
    _liveness({})
    live = [r for r in _ledger_rows() if r.get("event") == "LIVENESS"]
    assert len(live) - before == 1
    row = live[-1]
    assert row["interval_s"] == scanner.INTERVAL_SECONDS
    # One pair per active symbol (opposite-mode rotation), not
    # symbol x mode. The count follows the active set rather than a
    # fixed two-symbol assumption (policy change 2026-10-02).
    assert row["pairs"] == len(_pairs())
    assert row["pairs"] >= 1


def test_pairs_assign_opposite_modes(monkeypatch):
    # Focus gate off: this test is about the mode-assignment rule
    # across the full rotation (see test_focus_gate_* for the gate).
    monkeypatch.setattr(scanner, "FOCUS_SYMBOLS", frozenset())
    pairs = _pairs()
    modes = {s: m for s, m in pairs}
    assert modes["BTCUSD"] != modes["ETHUSD"]
    assert set(modes.values()) == {"SCALP", "SWING"}


def test_liveness_refires_after_window(monkeypatch):
    before = sum(
        1 for r in _ledger_rows() if r.get("event") == "LIVENESS"
    )
    _liveness({})
    # Push the window back beyond the hour.
    monkeypatch.setattr(scanner, "_last_liveness_at", 0)
    _liveness({})
    live = [r for r in _ledger_rows() if r.get("event") == "LIVENESS"]
    assert len(live) - before == 2


def test_the_ledger_is_quarantined_out_of_production():
    """A test run must not be able to write the live rotation journal.

    `_ledger_path()` used to recompute itself from core.paths.DATA_DIR
    on every call, so nothing could redirect it: every scanner test
    appended its own LIVENESS / NETWORK_OUTAGE fixtures to the
    PRODUCTION ledger, and a torn line left by one run made three
    tests in this file fail on the next read. The path is a module
    attribute now and tests/conftest.py redirects it. This pins that
    the redirect is in force, so a refactor that reintroduces the
    recompute fails HERE instead of in live data.
    """
    from core.paths import DATA_DIR

    production = DATA_DIR / "paper_trading" / "rotation_log.jsonl"
    ledger = scanner._ledger_path()
    assert ledger != production, f"test writes the LIVE ledger: {ledger}"
    assert production not in ledger.parents, f"still under live data: {ledger}"


def test_scan_analyzes_fresh_bar_at_any_timer_phase(monkeypatch):
    """Phase-lock regression (2026-09-29).

    The old end%60<=10 wall-clock gate phase-locked against the 30s
    timer: each symbol's ticks landed on one fixed second-of-minute
    forever, and when that phase fell outside the window the pair
    skipped EVERY tick (18+ min of zero analyzed rows while LIVENESS
    showed the timer alive). A tick landing at :55 — which the old
    gate skipped for the whole process life — must analyze a fresh
    bar, and the next tick on the same bar must dedupe.
    """
    import time as _time

    ticks = {"n": 0}

    class _FakePaper:
        @staticmethod
        def automation_enabled():
            return True

        @staticmethod
        def update_price(symbol, price):
            return None

        @staticmethod
        def automation_tick(payload):
            return None

    class _Candles:
        @staticmethod
        def history(symbol, tf, start, end):
            # Newest complete 1m bar: window [1000000040, 1000000100)
            # — the bar whose close landed at second 40, mid-minute.
            # Wall-clock-fresh so the stale-data guard passes: the
            # dedupe test keys on _last_bar_analyzed, not on age.
            return [{"time": int(_time.time()) - 5, "open": 1, "high": 1,
                     "low": 1, "close": 1, "volume": 1}]

    class _Ticker:
        @staticmethod
        def price(symbol):
            return 100.0

    class _Bal:
        balance = 10000.0

    class _Portfolio:
        @staticmethod
        def build():
            return _Bal()

    class _Positions:
        @staticmethod
        def build():
            return []

        @staticmethod
        def for_symbol(positions, symbol):
            return None

    class _FakeTerminal:
        market = type("M", (), {"candles": _Candles})()
        ticker = _Ticker
        portfolio = _Portfolio
        positions = _Positions

    analyzed = []

    def fake_analyze(*a, **k):
        ticks["n"] += 1
        analyzed.append(a)
        return {"decision": {"trade_candidate": {}, "reasons": [],
                             "timestamp": 1},
                "analysis": {"symbol": "BTCUSD",
                             "indicators": {"atr14": 1}}}

    monkeypatch.setattr(scanner, "paper_trading_service", _FakePaper)
    monkeypatch.setattr(scanner, "_services", _FakeTerminal())
    monkeypatch.setattr(scanner, "_services_built_at", _time.time())
    # Timer phase :55 of the minute — the OLD gate skipped this
    # second-of-minute on every tick forever.
    monkeypatch.setattr(scanner.time, "time", lambda: 1_000_000_055)
    monkeypatch.setattr(
        scanner, "validate_decision_payload", lambda d: None
    )
    monkeypatch.setattr(scanner._analysis, "analyze", fake_analyze)

    first = scanner.scan_once()
    assert "skipped" not in first, first
    assert ticks["n"] == 1
    visited = [first]

    # Walk the whole rotation once. Each tick must advance to a
    # different pair, and every one of them analyzes (the point of the
    # regression: no pair is phase-skipped). The cycle length follows
    # the active symbol count, which is 4 since 2026-10-02 — so this
    # is written against len(_pairs()) rather than a hardcoded 2.
    cycle = len(_pairs())
    for _ in range(cycle - 1):
        visited.append(scanner.scan_once())
    assert ticks["n"] == cycle, "a rotated pair skipped its bar"

    # Back to the FIRST pair on the same bar: deduped, no re-analysis.
    again = scanner.scan_once()
    assert again == {"symbol": visited[0]["symbol"],
                     "mode": visited[0]["mode"],
                     "skipped": "bar_seen"}
    assert ticks["n"] == cycle, "bar was re-analyzed on the same candle"


def test_scan_feeds_engine_price_for_scanned_symbol(monkeypatch):
    """SL/TP exits evaluate per SCANNED symbol (2026-09-27 tracker bug).

    engine.update_price ran only for the GUI's current symbol, so a
    PAPER_SYSTEM position on a non-selected symbol never hit its
    stop/target — it stayed open forever and the efficiency/phase
    trackers never saw a close. The scanner must feed the engine the
    scanned symbol's own live price each tick (never a cross-symbol
    price — BTCUSD 84000 fed to an ETHUSD short is an instant fake
    stop-out).

    The rotation is faked to the two symbols the fixture ticker knows,
    so the focus gate is opened here — the invariant under test is the
    per-symbol price feed, not which symbols rotate.
    """
    import time as _time

    monkeypatch.setattr(scanner, "FOCUS_SYMBOLS", frozenset())
    calls = []

    class _FakePaper:
        @staticmethod
        def automation_enabled():
            return True

        @staticmethod
        def update_price(symbol, price):
            calls.append((symbol, price))

        @staticmethod
        def automation_tick(payload):
            return None

    class _Candles:
        @staticmethod
        def history(symbol, tf, start, end):
            # Fresh bar (now-anchored): the stale-data guard must not
            # reject the fixture's candles.
            return [{"time": int(_time.time()) - 5, "open": 1, "high": 1,
                     "low": 1, "close": 1, "volume": 1}]

    class _Ticker:
        @staticmethod
        def price(symbol):
            return {"BTCUSD": 84000.0, "ETHUSD": 3000.0}[symbol]

    class _Bal:
        balance = 10000.0

    class _Portfolio:
        @staticmethod
        def build():
            return _Bal()

    class _Positions:
        @staticmethod
        def build():
            return []

        @staticmethod
        def for_symbol(positions, symbol):
            return None

    class _FakeTerminal:
        market = type("M", (), {"candles": _Candles})()
        ticker = _Ticker
        portfolio = _Portfolio
        positions = _Positions

    monkeypatch.setattr(scanner, "paper_trading_service", _FakePaper)
    monkeypatch.setattr(scanner, "_services", _FakeTerminal())
    monkeypatch.setattr(
        scanner, "_services_built_at", _time.time()
    )
    # Freeze time inside the bar-close window (end % 60 <= 10).
    monkeypatch.setattr(scanner.time, "time", lambda: 1_000_000_025)
    monkeypatch.setattr(
        scanner,
        "validate_decision_payload",
        lambda decision: None,
    )
    # Skip the real analysis; the price feed is what we are pinning.
    monkeypatch.setattr(
        scanner._analysis,
        "analyze",
        lambda *a, **k: {"decision": {"trade_candidate": {},
                                      "reasons": [],
                                      "timestamp": 1},
                         "analysis": {"symbol": "BTCUSD",
                                      "indicators": {"atr14": 1}}},
    )

    res = scanner.scan_once()
    print("SCAN_RESULT:", res)

    assert any(
        s == "BTCUSD" and p == 84000.0 for s, p in calls
    ), calls
    assert all(p == 84000.0 for s, p in calls), calls  # no cross-feed


# ---------------------------------------------------------------
# Network-health guard (2026-09-30, after the DNS outage): backoff
# during failures, stale-data rejection, OUTAGE/RECOVERED ledger rows.
# ---------------------------------------------------------------


def _fake_env(candles_time, fail=False):
    """Wire the scanner to fake services: fresh candles at candles_time,
    exchange calls raising when fail=True."""

    class _Boom(Exception):
        pass

    class _Candles:
        @staticmethod
        def history(symbol, tf, start, end):
            if fail:
                raise _Boom("name resolution failed")
            return [{"time": candles_time, "open": 1, "high": 1,
                     "low": 1, "close": 1, "volume": 1}]

    class _Market:
        candles = _Candles()

    class _Ticker:
        @staticmethod
        def price(symbol):
            return 100.0

    class _Bal:
        balance = 10000.0

    class _Portfolio:
        @staticmethod
        def build():
            return _Bal()

    class _Positions:
        @staticmethod
        def build():
            return []

        @staticmethod
        def for_symbol(positions, symbol):
            return None

    class _Terminal:
        market = _Market()
        ticker = _Ticker()
        portfolio = _Portfolio()
        positions = _Positions()

    return _Terminal()


def _stub_analysis(monkeypatch):
    """Skip real indicator work; the guard tests pin the network layers."""
    monkeypatch.setattr(
        scanner._analysis,
        "timeframe_summary",
        lambda *a, **k: {},
    )


def _stub_valid_decision(monkeypatch):
    """A WAIT decision passing validate_decision_payload (full contract):
    the recovery tick flows through validation into the ledger."""
    from app.services.decision_contract import REQUIRED_DECISION_KEYS

    def _fake_analyze(*a, **k):
        # Mapping-typed fields need {} — the contract validates types,
        # not contents (None passes only for optional/unknown fields).
        mapping_keys = (
            "lifecycle", "prediction", "narrative", "score_breakdown",
            "market_pulse", "market_bias", "market_state", "risk",
            "analysis", "position_status", "position_message",
            "holding_confidence", "position", "trade_quality",
            "trade_grade", "verdict", "trade_management", "targets",
            "partial_exit", "entry_quality", "exit_signal",
            "signal_history", "strategy", "side",
        )
        decision = {
            key: ({}
                  if key in mapping_keys or key in REQUIRED_DECISION_KEYS
                  else None)
            for key in REQUIRED_DECISION_KEYS
        }
        decision.update(
            {
                "confidence": 40,
                "position_size": 0,
                "reasons": [],
                "analysis": {},
                "targets": [],
                "partial_exit": {"enabled": False, "targets": []},
                "trade_management": {"status": "OPEN"},
                "signal_history": [],
                "position": {},
                "leverage": 1,
                # lifecycle's stage/message are explicitly required by
                # the contract validator (validate_decision_payload).
                "lifecycle": {"stage": "NO_POSITION", "message": "test"},
            }
        )
        return {
            "decision": decision,
            "analysis": {"symbol": "BTCUSD", "indicators": {"atr14": 1}},
        }

    monkeypatch.setattr(scanner._analysis, "analyze", _fake_analyze)


def test_every_tick_hands_the_collector_the_non_focus_allowlist(monkeypatch):
    """Wiring, not policy: a scan tick must hand the live-allowlisted
    non-focus symbols to the feed collector on EVERY cycle.

    The rotation is FOCUS_SYMBOLS-filtered (default XRPUSD), so DOGEUSD is
    never the tick's `symbol`. A collector called with `[symbol]` is a
    collector that never names it -- what shipped on 2026-10-16, leaving
    DOGEUSD on the hourly-backfill cadence the collector was built for.
    """
    import time as _time

    from app.services.always_on_scanner import (
        _live_allowlisted_non_focus_symbols,
    )

    calls = []

    class _RecordingCollector:
        @staticmethod
        def refresh(symbols, **kwargs):
            calls.append((tuple(symbols), kwargs))
            return {}

    monkeypatch.setattr(
        scanner.paper_trading_service, "automation_enabled",
        staticmethod(lambda: True),
    )
    monkeypatch.setattr(scanner, "_feed_collector", _RecordingCollector())
    monkeypatch.setattr(scanner, "_pairs", lambda: [("XRPUSD", "SWING")])
    # Old candles so the tick stops at the staleness guard: the refresh call
    # happens BEFORE the candle read, so the test never reaches the analysis
    # path and needs no indicator stubs.
    scanner._services = _fake_env(candles_time=int(_time.time()) - 600)
    scanner._services_built_at = _time.time()

    scanner.scan_once()

    assert len(calls) == 1, calls
    passed, kwargs = calls[0]
    assert kwargs.get("max_age_seconds") == 300.0, kwargs
    assert passed.count("XRPUSD") == 1, passed
    for symbol in sorted(_live_allowlisted_non_focus_symbols()):
        assert symbol in passed, (
            f"a scan tick did not hand {symbol} to the feed collector; its "
            "archive would only advance on the hourly backfill"
        )


def test_stale_candles_are_rejected(monkeypatch):
    """A mid-outage cache serving pre-outage bars must not be analyzed:
    deciding on minutes-old prices books phantom rows."""
    import time as _time

    monkeypatch.setattr(
        scanner.paper_trading_service, "automation_enabled",
        staticmethod(lambda: True),
    )
    scanner._services = _fake_env(candles_time=int(_time.time()) - 600)
    scanner._services_built_at = _time.time()
    res = scanner.scan_once()
    assert res.get("skipped") == "stale_candles"
    assert res["age_seconds"] > 180


def test_network_failure_backs_off_then_recovers(monkeypatch):
    """Failure #1 rebuilds + logs NETWORK_OUTAGE; the immediate next tick
    is skipped by backoff (no new failure); recovery clears the state
    and logs NETWORK_RECOVERED once."""
    import time as _time

    monkeypatch.setattr(
        scanner.paper_trading_service, "automation_enabled",
        staticmethod(lambda: True),
    )
    scanner._services = _fake_env(int(_time.time()) - 5, fail=True)
    scanner._services_built_at = _time.time()
    _stub_analysis(monkeypatch)
    _stub_valid_decision(monkeypatch)

    first = scanner.scan_once()
    assert "error" in first
    assert scanner._consecutive_failures == 1

    # Backoff: the next tick must not even attempt the network.
    second = scanner.scan_once()
    assert second.get("skipped") == "network_backoff"
    assert scanner._consecutive_failures == 1

    # Simulate the backoff elapsing, network healed.
    scanner._last_failure_at = _time.time() - 999
    scanner._services = _fake_env(int(_time.time()) - 5, fail=False)
    ok = scanner.scan_once()
    assert "error" not in ok
    assert scanner._consecutive_failures == 0
    assert scanner._outage_started_at is None

    rows = _ledger_rows()
    events = [r.get("event") for r in rows]
    assert "NETWORK_OUTAGE" in events
    assert "NETWORK_RECOVERED" in events
