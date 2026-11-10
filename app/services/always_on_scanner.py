"""Always-on rotation scanner (docs/DATA_ACCRUAL_PLAN.md lever 2).

Problem it fixes: the automation tick only ever saw the GUI-selected
symbol and trade mode, so in always-on mode accrual depended on whatever
the operator happened to leave on screen. This scanner rotates through
every symbol x trade_mode pair on a background timer and drives the SAME
automation tick the GUI path uses — the automation's own gates (cap,
mode arming, kill switch, open-position lock) stay the single owners of
what actually trades.

Thread model: the timer lives on the Qt main thread (started from the
application), so scans never overlap the GUI's own refresh — same
thread, serialized by the event loop. A scan is skipped while the
previous one is still flagged busy.

Fail-open everywhere: a failed pair is logged and skipped; the rotation
continues. Ledger rows are written only for execution-ready candidates
and errors (the full firehose would be megabytes per day).
"""

import os
import time
import traceback

from app.services.analysis_service import AnalysisService
from config import analysis_timeframe
from config.strategy_config import get_min_confidence
from core.paths import DATA_DIR as _DATA_DIR
from strategy.registry import base_strategy_name

# The default decision_engine falls back to when a strategy has no
# configured floor (decision/trade_candidate.py). Duplicated as a named
# constant rather than a literal so the scanner and the gate can be seen
# to agree, and so a change to one is obviously a change to both.
DEFAULT_CONFIDENCE_FLOOR = 70


def _candidate_floor(symbol, strategy_name):
    """The confidence floor the candidate layer will actually apply.

    Mirrors decision_engine's resolution exactly: translate the per-symbol
    strategy label to its shared base name, look up the configured floor,
    fall back to the layer default. Falls back to the default rather than
    raising: a rejection log must never be the thing that crashes a tick.
    """
    if not strategy_name:
        return DEFAULT_CONFIDENCE_FLOOR
    try:
        return get_min_confidence(
            symbol, base_strategy_name(str(strategy_name))
        )
    except Exception:  # noqa: BLE001 - diagnostics must not block a tick
        return DEFAULT_CONFIDENCE_FLOOR
from app.services.decision_contract import validate_decision_payload
from app.services.paper_trading_service import paper_trading_service
from decision.automation_payload import automation_decision

INTERVAL_SECONDS = 30

# Demand-driven feed collection for non-focus symbols the loop may trade.
# The scanner rotates over FOCUS_SYMBOLS only; the collector fetches bars for
# live-allowlisted non-focus symbols (e.g. DOGEUSD under the 2026-10-15
# roster) at the cadence the entry guard demands, so they are not stale for
# ~55 of every 60 min like they were before feed_collection.py existed.
#
# This is wired into the scan loop below: refresh() is called on EVERY cycle
# with _feed_refresh_symbols(pairs) -- the rotation PLUS the live-allowlisted
# symbols the focus gate keeps out of it -- and the guard's budget, READ from
# execution.feed_health.DEFAULT_MAX_STALE_SECONDS. The Phase 12 rule bans
# `app/**` from importing the execution layer, and this is its one sanctioned
# exemption: the import is narrowed in tests/test_execution_safety.py to that
# module alone. It is policy -- the number and the reason it must not be
# raised -- not order placement, and restating 300 s here is the drift the
# feed tests forbid. (market_data/feed_collection.py takes the budget as an
# argument instead: it sits BELOW the guard and must not reach up to it.)
# The collector decides which of those symbols to fetch from their archive
# age. Passing the rotation ALONE was the
# 2026-10-16 wiring bug: the focus gate hides DOGEUSD from the rotation, so
# refresh([symbol]) never named it, and its archive stayed on the hourly
# backfill cadence that this collector exists to replace.

from execution.feed_health import DEFAULT_MAX_STALE_SECONDS
from market_data.feed_collection import FeedCollector

_feed_collector = FeedCollector()
ROTATION_MODES = ("SCALP", "SWING")
# Opposite-mode assignment (operator request, 2026-09-26): when both
# active symbols hold paper positions simultaneously, they must be in
# OPPOSITE modes — ETH on SWING means BTC is on SCALP and vice versa.
# Each symbol keeps its own open position in its assigned mode while
# the rotation tick still visits both; the assignment is stable for
# the process's life (swapping it would orphan open positions' mode
# semantics) and alternates across restarts by index parity.
OPPOSITE_MODES = {"BTCUSD": 0, "ETHUSD": 1}
# Symbols held out of the rotation until the operator re-enables them:
# BTC/ETH carry the paper-accrual load first (the 2026-09-26 operator
# decision); SOL/DOGE stay fully wired — config, instruments, launchers,
# evidence plumbing all work — just not scanned yet.
DORMANT_SYMBOLS = frozenset(
    s.strip().upper()
    for s in os.environ.get("AEGIS_DORMANT_SYMBOLS", "").split(",")
    if s.strip()
)

# 2026-10-02: SOLUSD and DOGEUSD were parked here on 2026-09-27 ("prove
# BTC+ETH profitable first"). That premise has since inverted — the two
# parked symbols are the best legs on the board (SOL scalp +9.41,
# DOGE swing +3.00 vs BTC/ETH swing also positive but far smaller), and
# at a $1-4 account they are among the only instruments whose lot size
# is even reachable. The operator asked for EVERY symbol to trade, so
# the dormancy list is now EMPTY BY DEFAULT and lives in the
# environment.
#
# Set AEGIS_DORMANT_SYMBOLS=SOLUSD,DOGEUSD to restore the old
# behaviour without editing code.
DORMANT_SYMBOLS = frozenset(
    s.strip().upper()
    for s in os.environ.get("AEGIS_DORMANT_SYMBOLS", "").split(",")
    if s.strip()
)

LEDGER_PATH_STEM = "rotation_log"

# Operator focus (2026-10-10 order: "stop rest other symbols and
# currently only focus on xrp to complete our funding goal").
#
# The rotation visits ONLY these symbols. The full roster stays wired
# (config, instruments, launchers, evidence plumbing all work) — the
# focus narrows what the scanner ACTS on, nothing is uninstalled, and
# clearing the variable restores the full rotation without a code
# change.
#
# The funding goal ($20 principal) is blocked by entry starvation on
# XRP, not by a lack of symbols: spreading a $0.96 balance across six
# pairs produces six starved funnels instead of one funded one.
FOCUS_SYMBOLS = frozenset(
    s.strip().upper()
    for s in os.environ.get("AEGIS_FOCUS_SYMBOLS", "XRPUSD").split(",")
    if s.strip()
)

# The ledger's on-disk location, resolved ONCE at import into a module
# attribute so the test session can redirect it (tests/conftest.py).
# Recomputed from core.paths.DATA_DIR inside _ledger_path() it could not
# be redirected, and that is how a test run appended LIVENESS /
# NETWORK_OUTAGE rows into the PRODUCTION journal -- the 2026-10-02
# corruption, and the same defect risk.risk_engine.AUDIT_DIR had (see
# the conftest docstring). This file is the record of what the live
# rotation actually did; a test must not be able to write to it.
LEDGER_PATH = _DATA_DIR / "paper_trading" / f"{LEDGER_PATH_STEM}.jsonl"

_analysis = AnalysisService()
_services = None
_services_built_at = 0.0
# Consecutive network-layer failures; any success resets. Every
# failure rebuilds the bundle immediately (fresh connection pool for
# the next tick) — the 2026-09-26/27 case was 220 straight DNS
# failures inside ONE long-lived process while fresh processes
# resolved fine. The counter also holds the maintenance rebuild back
# while the network is down (no pointless hourly churn mid-outage).
_consecutive_failures = 0
# Maintenance ceiling: even without errors, an hours-old bundle is
# rebuilt so connection rot can never silently accumulate.
_SERVICES_MAX_AGE = 3600.0
# NETWORK-HEALTH GUARD (2026-09-30, after the DNS outage): a failing
# network used to cost a rebuild + full analysis attempt every 30s tick
# for the whole outage (the 2026-09-26 case: 220 straight DNS failures,
# each one a wasted candle fetch + exception + log write). Now the
# failure count buys exponential backoff (cap 10 min) and the outage is
# VISIBLE: OUTAGE rows in the ledger while down, one RECOVERED row when
# the first success lands, so "why did accrual stop 19:00-21:00" is
# answerable from the ledger alone.
_BACKOFF_MAX = 600.0  # 30s * 2^n capped: 30,60,120,240,480,600,600...
# Analysis refuses data older than this: during an outage the candle
# service can return its last cached window, and deciding on stale
# prices would book phantom rows against prices that no longer exist.
# The staleness budget now follows the analysis resolution
# (config/analysis_timeframe.py). This is what it reduces to at 1m, kept
# as a named value because tools/live_trade.py mirrors it.
_DATA_MAX_AGE = analysis_timeframe.max_age_seconds("1m")
# Per-pair bar dedupe: the last analyzed 1m bar time per
# (symbol, mode). Replaces the wall-clock bar-close gate — see the
# comment at the fetch site in scan_once for why wall-clock gating
# cannot work against a fixed-interval timer.
_last_bar_analyzed: dict = {}
_index = 0
_busy = False
_last_liveness_at = 0
_pairs_cache = None
_pairs_cache_at = 0.0
# Network-health guard state (see _BACKOFF_MAX above).
_outage_started_at: float | None = None
_outage_failures = 0
_last_failure_at = 0.0  # owned by the guard; the rebuild must NOT clear it


def _pairs():
    """Symbol x mode pairs; symbol list re-resolved at most hourly."""
    global _pairs_cache, _pairs_cache_at
    now = time.time()
    if _pairs_cache is None or now - _pairs_cache_at > 3600:
        try:
            from app.services.symbol_service import symbol_service

            symbols = tuple(symbol_service.available())
        except Exception:
            symbols = ("BTCUSD", "ETHUSD")
        if not symbols:
            symbols = ("BTCUSD", "ETHUSD")
        active = tuple(
            s for s in symbols if s.upper() not in DORMANT_SYMBOLS
        ) or symbols or ("BTCUSD", "ETHUSD")
        # Operator focus gate (2026-10-10): only the focused symbols
        # are visited. Empty FOCUS_SYMBOLS (AEGIS_FOCUS_SYMBOLS="")
        # disables the gate and restores the full active rotation.
        if FOCUS_SYMBOLS:
            focused = tuple(
                s for s in active if s.upper() in FOCUS_SYMBOLS
            )
            # A focused symbol missing from the available list would
            # silently stop the scanner entirely; keep the focused
            # subset, but never return an empty rotation when the
            # operator named a symbol the service does not list.
            active = focused or tuple(FOCUS_SYMBOLS)
        # Opposite modes across symbols: symbol i gets ROTATION_MODES
        #[(i + parity) % 2]; with two active symbols that is exactly
        # one on SCALP and one on SWING. The parity seed alternates
        # the assignment across process restarts so neither symbol is
        # permanently stuck with one mode.
        # MODE PIN (operator order 2026-10-27 -- all three frozen
        # cells side by side). Every focused cell is a SWING cell; the
        # daily parity below would flip each symbol to SCALP every other
        # day, scoring a frozen SWING config through the engine's SCALP
        # branch. AEGIS_ROTATION_MODE pins every pair to that mode;
        # unset or unknown = the parity behaviour, byte for byte.
        _pin = (os.environ.get("AEGIS_ROTATION_MODE") or "").strip().upper()
        if _pin in ROTATION_MODES:
            _pairs_cache = [(s, _pin) for s in active]
        else:
            parity = int(now // 86400) % 2
            _pairs_cache = [
                (s, ROTATION_MODES[(OPPOSITE_MODES.get(s.upper(), i) + parity) % 2])
                for i, s in enumerate(active)
            ]
        _pairs_cache_at = now
    return _pairs_cache


def _live_allowlisted_non_focus_symbols() -> frozenset[str]:
    """The order path's allowlist minus the symbols this loop already visits.

    The scanner rotates over FOCUS_SYMBOLS (default XRPUSD) while the order
    path authorises more than that (XRPUSD and DOGEUSD under the 2026-10-15
    roster). A symbol that is allowlisted but NOT focus-scanned has no
    continuously-running caller advancing its archive: it was tradeable for
    roughly the five minutes after each hourly backfill and refused on
    staleness for the other fifty-five.

    Derived at call time rather than restated as a list: a symbol added to
    LIVE_SYMBOL_ALLOWLIST is collected from the next cycle with no second
    edit in this file. The import is local and fail-soft because a policy
    that cannot be read must not stop a scan tick.
    """
    try:
        from config.exec_policy import LIVE_SYMBOL_ALLOWLIST
    except Exception:  # noqa: BLE001 - never break a tick over the policy
        return frozenset()
    return frozenset(
        str(symbol).strip().upper() for symbol in LIVE_SYMBOL_ALLOWLIST
    ) - frozenset(FOCUS_SYMBOLS)


def _feed_refresh_symbols(pairs) -> tuple[str, ...]:
    """What a cycle hands the feed collector: every symbol the rotation may
    decide on this cycle, plus the live-allowlisted symbols the focus gate
    keeps out of the rotation -- the ones with no other caller.

    The collector, not this list, decides who is actually stale; the order
    here is only so the report reads in the rotation's own order.
    """
    rotation = [str(symbol) for symbol, _mode in pairs]
    extra = sorted(_live_allowlisted_non_focus_symbols())
    return tuple(dict.fromkeys([*rotation, *extra]))


def _ledger_path():
    # Read the module attribute (never a recomputed path) so the test
    # session's redirect in tests/conftest.py takes effect. This is
    # the whole fix for the 2026-10-02 production-ledger corruption.
    return LEDGER_PATH


def _log(row):
    try:
        from core.jsonl_append import append_jsonl

        append_jsonl(row, _ledger_path())
    except Exception:
        pass


def _liveness(row):
    """Hourly liveness row in the rotation ledger.

    Quiet ticks are healthy (no candidate, no error) — but silence is
    indistinguishable from a dead timer, which cost a debugging session
    on 2026-09-26. Every ~3600 s one tick appends a LIVENESS row so
    "is the scanner running?" is always answerable from the ledger.
    """
    now = int(time.time())
    global _last_liveness_at
    if now - _last_liveness_at >= 3600:
        _last_liveness_at = now
        _log(
            {
                "ts": now,
                "event": "LIVENESS",
                "index": _index,
                "pairs": len(_pairs()),
                "interval_s": INTERVAL_SECONDS,
            }
        )


def _rebuild_services(why: str) -> None:
    """Drop the scanner's long-lived service bundle.

    The bundle's HTTP connections live for the app's whole life; when
    they wedge (DNS/socket rot inside one process — 2026-09-26/27: 220
    consecutive fetch failures while fresh processes resolved fine),
    every tick dies until the app restarts. Rebuilding the bundle gives
    the scanner a fresh connection pool; the next tick repopulates the
    candle cache from the API. Cheap: once per hour at worst.
    """
    global _services, _services_built_at
    try:
        _services = None
        _services_built_at = 0.0
        _log({"event": "SERVICES_REBUILD", "why": why,
              "ts": int(time.time())})
    except Exception:  # noqa: BLE001 - logging must never kill the tick
        pass


def scan_once(services=None):
    """Analyze the next rotation pair and drive the automation tick.

    Returns a short dict describing what happened (for tests/logs):
    {"symbol", "mode", "ready", "side", "strategy"} or {"error": ...}.
    """
    global _index, _busy, _consecutive_failures, _services_built_at
    global _outage_started_at, _outage_failures, _services, _last_failure_at

    # Watchdog heartbeat (2026-10-02). Written in a finally so a FAILING
    # tick still beats - otherwise the watchdog cannot tell "hung" from
    # "crashing every 30 s", and the most alarming state looks like a
    # healthy silence.
    _tick_started = time.perf_counter()
    try:
        return _scan_once_inner(services)
    finally:
        try:
            from core.watchdog import write_heartbeat

            write_heartbeat(
                last_tick_seconds=time.perf_counter() - _tick_started,
                extra={
                    "consecutive_failures": _consecutive_failures,
                    "in_outage": _outage_started_at is not None,
                },
            )
        except Exception:  # noqa: BLE001 - never kill a tick over a heartbeat
            pass


def _scan_once_inner(services=None):
    """The original scan_once body, split out so scan_once can wrap it
    in the watchdog heartbeat. The `global` declarations live HERE, with
    the code that assigns them - leaving them in the wrapper made every
    module-level counter a local of _scan_once_inner and raised
    UnboundLocalError on the first read."""
    global _index, _busy, _consecutive_failures, _services_built_at
    global _outage_started_at, _outage_failures, _services, _last_failure_at
    if _busy:
        return {"skipped": "busy"}
    if not paper_trading_service.automation_enabled():
        return {"skipped": "automation_disabled"}
    # Backoff gate: during an outage every tick fails at the first
    # network call. Skipping whole ticks (exponentially more of them)
    # stops the failure storm from burning CPU and log bytes while the
    # network is down — the watch-dogged app stays alive for the
    # recovery tick either way.
    if _consecutive_failures:
        backoff = min(
            _BACKOFF_MAX, INTERVAL_SECONDS * (2 ** min(_consecutive_failures, 6))
        )
        if _outage_started_at is None:
            _outage_started_at = time.time()
        if time.time() - _last_failure_at < backoff:
            return {"skipped": "network_backoff"}
    # Paper accrual is mode-independent BY DESIGN: the operator's
    # ANALYSIS/PAPER/DEMO dropdown owns what the GUI reads and where
    # manual orders go — not whether background paper rows accrue.
    # Gating on the shared mode made viewing DEMO kill accrual
    # (2026-09-26 bug). The kill switch overrides everything,
    # including paper accrual.
    try:
        from app.services.execution_safety_service import (
            execution_safety_service,
        )

        if execution_safety_service.is_engaged():
            return {"skipped": "kill_switch"}
    except Exception:  # noqa: BLE001 - fail open to the tick
        pass

    _busy = True
    try:
        pairs = _pairs()
        symbol, mode = pairs[_index % len(pairs)]
        _index += 1

        terminal = services
        if terminal is None:
            # One shared service bundle for the scanner's whole life: a
            # fresh TerminalStateService per tick re-created the candle
            # cache and hammered the exchange API (90s x 3 resolutions).
            # The bundle is not immortal though: when its connections
            # wedge, _rebuild_services() drops it (see _REBUILD_AFTER).
            if _services is None:
                from app.services.terminal_state_service import (
                    TerminalStateService,
                )

                _services = TerminalStateService()
                _services_built_at = time.time()
            elif (
                time.time() - _services_built_at > _SERVICES_MAX_AGE
                and not _consecutive_failures
            ):
                # Maintenance rebuild: drop an hours-old bundle before
                # its connections rot, not after. Skip this tick; the
                # next one starts on a fresh bundle.
                _rebuild_services("max_age")
                return {"skipped": "services_rebuild"}
            terminal = _services

        # DEMAND-DRIVEN FEED COLLECTION (2026-10-16): refresh the collector
        # for the symbols this cycle may decide on, at the cadence the guard
        # demands. This is what keeps live-allowlisted non-focus symbols like
        # DOGEUSD from being stale ~55 of every 60 min (the 2026-10-15 bug).
        # The roster handed over is the rotation PLUS the non-focus
        # allowlisted symbols: the rotation alone never names DOGEUSD, because
        # the focus gate keeps it out (the 2026-10-16 wiring bug).
        _feed_collector.refresh(
            _feed_refresh_symbols(pairs),
            max_age_seconds=DEFAULT_MAX_STALE_SECONDS,
        )

        end = int(time.time())
        # ANALYSIS RESOLUTION (2026-11-04). This was hardcoded to 1m, which
        # is a strategy decision made by accident: XRPUSD SWING measures
        # 61.36% and -$0.96 net over 20 days on 1m bars, 86.67% and +$0.30
        # on 15m. The bar the analysis runs on is now a per-symbol/mode
        # setting (config/analysis_timeframe.py), and both the window and
        # the staleness budget are derived from it rather than assumed.
        timeframe = analysis_timeframe.resolve(symbol, mode)
        start = end - analysis_timeframe.window_minutes(timeframe) * 60
        candles_1m = terminal.market.candles.history(
            symbol, timeframe, start, end
        )
        if not candles_1m:
            return {"symbol": symbol, "mode": mode, "skipped": "no_candles"}
        # Stale-data rejection (network-health guard): mid-outage the
        # candle cache can serve the pre-outage window; analyzing it
        # would book decisions against prices minutes dead. The newest
        # bar must be younger than the resolution's staleness budget.
        newest_bar_age = end - int(candles_1m[-1].get("time") or 0)
        # Three bars, not 180 seconds: three completed 15m bars is 45
        # minutes of legitimate age, and a fixed 180s budget would reject
        # every 15m (and coarser) series as stale.
        if newest_bar_age > analysis_timeframe.max_age_seconds(timeframe):
            return {
                "symbol": symbol,
                "mode": mode,
                "skipped": "stale_candles",
                "age_seconds": newest_bar_age,
            }
        # BAR DEDUPE, not a wall-clock gate (2026-09-29 phase-lock fix):
        # the previous end%60<=10 window phase-locked against the 30s
        # timer — each symbol's ticks landed on a fixed second-of-minute
        # forever, and when that phase fell outside the window the pair
        # skipped EVERY tick (proven: 18+ min of zero analyzed rows
        # while LIVENESS rows showed the timer alive). Dedupe on the
        # DATA instead: analyze a pair when its newest COMPLETE 1m bar
        # (history() drops the forming bucket — the 2026-09-29 ordering
        # fix) has not been analyzed yet. Whichever tick lands after the
        # bar roll does the work, exactly once, at any timer phase —
        # the backtest's bar-close evaluation model, without the lock.
        bar_time = int(candles_1m[-1].get("time") or 0)
        key = (symbol, mode)
        if bar_time and bar_time == _last_bar_analyzed.get(key):
            return {
                "symbol": symbol,
                "mode": mode,
                "skipped": "bar_seen",
            }
        # Confirmation context follows the analysis bar: 1m confirms on
        # 5m/15m, 15m confirms on 1h/4h. Missing context is not fatal --
        # the decision engines treat an absent higher timeframe as no
        # evidence, and refusing the whole pair would silently delete the
        # book whenever one coarser series happens to be unbackfilled.
        higher = {}
        for higher_tf in analysis_timeframe.higher_timeframes_for(timeframe):
            rows = terminal.market.candles.history(
                symbol, higher_tf, start, end
            )
            higher[higher_tf] = (
                _analysis.timeframe_summary(rows, higher_tf, symbol)
                if rows
                else None
            )
        price = terminal.ticker.price(symbol)
        portfolio = terminal.portfolio.build()
        positions = terminal.positions.build()

        # ACTIVE WALLET (capital allocation rail, 2026-10-07).
        # The autopilot is unsupervised, so it must not size against the
        # whole account. ENFORCEMENT LIVES IN analysis_service.analyze()
        # (the executor seam both this call site and
        # terminal_state_service reach), so the RAW balance is passed in
        # and the approved slice is applied exactly once inside analyze().
        # What is computed here is for the log only -- a second application
        # would compound a fraction (0.25 -> 0.0625).
        #
        # The operator-set amount (data/active_wallet.json) is what the
        # engine sizes against. The GUI writes an absolute amount; the
        # effective_balance() call below is for the log line only -- the
        # actual enforcement happens inside analyze() regardless of what
        # this variable holds.
        from app.services.active_wallet_service import active_wallet_service

        trading_balance = active_wallet_service.effective_balance(
            portfolio.balance
        )
        _log(
            {
                "ts": int(time.time()),
                "event": "ACTIVE_WALLET",
                "symbol": symbol,
                "mode": mode,
                "total_balance": portfolio.balance,
                "active_balance": trading_balance,
            }
        )

        result = _analysis.analyze(
            candles_1m,
            balance=portfolio.balance,
            # The decision engines want THIS symbol's position (one
            # dict or None), not the cross-symbol panel list.
            position=terminal.positions.for_symbol(positions, symbol),
            timeframe=timeframe,
            symbol=symbol,
            higher_timeframes=higher,
            trade_mode=mode,
        )
        decision = result["decision"]
        validate_decision_payload(decision)
        analysis = result["analysis"]

        trade_candidate = decision.get("trade_candidate")
        payload = automation_decision(
            analysis, decision, trade_candidate or {}, price
        )
        # Feed THIS symbol's live price to the paper engine so its
        # stop/target exits evaluate for every rotation symbol, not
        # just the GUI's current one (2026-09-27 bug: update_price ran
        # only for the selected symbol, so a PAPER_SYSTEM position on a
        # non-selected symbol never hit SL/TP — it stayed open forever
        # and the efficiency/phase trackers never saw a close).
        try:
            paper_trading_service.update_price(symbol, price)
        except (RuntimeError, ValueError):
            pass
        paper_trading_service.automation_tick(payload)
        # Mark only AFTER the tick was delivered: a failed analysis
        # leaves the bar unmarked so the next timer tick (30 s later)
        # retries it instead of silently dropping that bar forever.
        _last_bar_analyzed[key] = bar_time

        ready = bool(payload.get("execution_ready"))
        if ready:
            _log(
                {
                    "ts": decision.get("timestamp") or int(time.time()),
                    "symbol": symbol,
                    "mode": mode,
                    "side": payload.get("side"),
                    "strategy": payload.get("strategy"),
                    "confidence": payload.get("confidence"),
                }
            )
        else:
            # Healthy-but-rejected ticks were previously silent, which
            # made "why is the system not trading?" unanswerable from
            # the ledger (2026-09-27). One compact row per rejection:
            # the strongest blocker, not the whole reasons list.
            reasons = decision.get("reasons") or []
            # The actual blocking gate, not just the candidate label:
            # without this the ledger shows "why: Bullish Break Of
            # Structure" for ticks that were really rejected by the
            # accrual floor / confirmation stamps / validity (the
            # 2026-09-28 morning-check blind spot).
            conf = int(payload.get("confidence") or 0)
            stamp = payload.get("confirmations") or {}
            blockers = []
            # The threshold MUST be the one decision_engine actually
            # applied. This block used a hardcoded 65 while the real
            # floors are 70-75 per strategy (62-65 for the reversion
            # ports), so the ledger UNDER-REPORTED confidence rejections:
            # a candidate scoring 68 was rejected by the 70 floor and
            # logged without a `conf<` marker at all, which is precisely
            # the "why is the system not trading" blind spot this row
            # exists to close. Resolved from the same call the engine
            # makes, with the base-name translation it applies.
            floor = _candidate_floor(symbol, payload.get("strategy"))
            if conf < floor:
                blockers.append(f"conf<{floor}")
            # Global admission gate (decision.automation_payload, the
            # backtest engine's own D11 gate mirrored onto this seam):
            # a candidate can clear its STRATEGY floor and still be
            # refused below AEGIS_MIN_ENTRY_CONFIDENCE. Without this
            # marker the row reads only not_valid and the ledger
            # cannot say which of the two refused it.
            if payload.get("low_confidence_refused"):
                blockers.append(
                    "admission<"
                    f"{int(payload.get('min_entry_confidence') or 0)}"
                )
            if not payload.get("valid"):
                blockers.append("not_valid")
            if not stamp.get("trigger"):
                blockers.append("no_trigger_stamp")
            if not payload.get("side"):
                blockers.append("no_side")
            why = (
                "+".join(blockers) or str(reasons[0])[:120]
            ) if blockers else str(reasons[0])[:120]
            _log(
                {
                    "ts": int(time.time()),
                    "event": "REJECT",
                    "symbol": symbol,
                    "mode": mode,
                    "confidence": payload.get("confidence"),
                    "why": why if blockers else (str(reasons[0])[:120] if reasons else "no_candidate"),
                }
            )
        _consecutive_failures = 0
        if _outage_started_at is not None:
            _log(
                {
                    "ts": int(time.time()),
                    "event": "NETWORK_RECOVERED",
                    "outage_seconds": int(time.time() - _outage_started_at),
                    "failed_ticks": _outage_failures,
                }
            )
            _outage_started_at = None
            _outage_failures = 0
        return {
            "symbol": symbol,
            "mode": mode,
            "ready": ready,
            "side": payload.get("side"),
            "strategy": payload.get("strategy"),        }
    except Exception as error:
        _consecutive_failures += 1
        if _outage_started_at is None:
            _outage_started_at = time.time()
        _outage_failures += 1
        _last_failure_at = time.time()
        # One OUTAGE row at the start; the per-tick error + trace rows
        # only continue while backoff lets ticks through (so a 2-hour
        # outage costs a handful of rows, not 240 error dumps).
        if _outage_failures == 1:
            _log(
                {
                    "ts": int(time.time()),
                    "event": "NETWORK_OUTAGE",
                    "error": repr(error)[:200],
                }
            )
        _log(
            {
                "ts": int(time.time()),
                "error": repr(error),
                "trace": traceback.format_exc(limit=3),
            }
        )
        # A network-layer failure means this bundle's connections are
        # suspect: rebuild immediately so the next tick gets a fresh
        # pool instead of compounding the same rot (220 consecutive
        # DNS failures 2026-09-26→27 were all one dead bundle).
        _rebuild_services(repr(error)[:120])
        return {"error": repr(error)}
    finally:
        _busy = False
        _liveness({})


def reset_for_tests():
    global _index, _busy, _pairs_cache, _pairs_cache_at
    global _last_liveness_at
    global _services, _services_built_at, _consecutive_failures
    global _outage_started_at, _outage_failures, _last_failure_at
    _index = 0
    _busy = False
    _last_liveness_at = 0
    _last_bar_analyzed.clear()
    _pairs_cache = None
    _pairs_cache_at = 0.0
    _services = None
    _services_built_at = 0.0
    _outage_started_at = None
    _outage_failures = 0
    _last_failure_at = 0.0
    _consecutive_failures = 0
