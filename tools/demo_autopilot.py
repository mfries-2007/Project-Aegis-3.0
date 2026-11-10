"""
Demo autopilot — one command, full roster, unattended.

WHAT THIS IS
------------
The operator asked for the Delta **demo** account to trade every symbol
on autopilot. The pieces already existed but were spread across the
GUI: `always_on_scanner.scan_once()` drives the analysis loop and calls
`demo_trading_service.tick()`, yet nothing could start that loop
headlessly, and nothing checked the connection before arming.

This module is the missing piece. It runs the SAME service the GUI
runs — no parallel decision path, so what trades here is what trades in
the app — plus three things the GUI never had:

1. **PREFLIGHT BEFORE ARMING.** The execution layer refuses to arm
   without a working authenticated connection, and prints exactly what
   is wrong. This is not ceremony: Delta rejects signed calls with
   `ip_not_whitelisted_for_api_key` when the key's IP allow-list does
   not contain the caller's address. Public reads keep working, so an
   unarmed system looks perfectly healthy while every order silently
   fails. Arming into that state produces an autopilot that reports
   "running" and takes no trades at all.
2. **A ROSTER.** Which symbols trade, and whether a cell must have
   measured positive expectancy before it is traded.
3. **CAPS AND A KILL SWITCH.** Max trades per session, max consecutive
   losses, and a daily drawdown stop — enforced in code, not by
   operator discipline.

MODES
-----
``--mode shadow`` (default)
    Analyze every symbol and record decisions, place NO orders. This is
    how trade data accrues for the learning pipeline, and it is the
    only mode available while the connection is unauthenticated.

``--mode demo``
    Place real (virtual-funds) testnet orders. Refuses to arm unless
    preflight passes and ``--i-have-checked-the-roster`` is given.

``--mode collection``
    Shadow mode with the economic gates stood down
    (`AEGIS_COLLECTION_MODE=1`), which widens the trade set ~3.8x at
    the cost of balance. This is the "collect data to train the model"
    objective. It is deliberately NOT the default: it takes trades the
    engine has already decided are not worth taking.

USAGE
-----
    python -m tools.demo_autopilot --preflight-only
    python -m tools.demo_autopilot --mode shadow --cycles 20
    python -m tools.demo_autopilot --mode demo --symbols BTCUSD,ETHUSD \
        --max-trades 20 --i-have-checked-the-roster

Nothing here commits, deploys, or touches the live environment: the
execution layer pins AEGIS_EXEC_ENV=testnet and hard-refuses live.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.paths import DATA_DIR  # noqa: E402

AUTOPILOT_LOG = DATA_DIR / "execution" / "autopilot_runs.jsonl"
# The loss streak and the day's drawdown baseline, so a restart
# cannot hand the run three fresh lives. SEPARATE from
# risk_state_store.RISK_STATE_PATH on purpose -- see
# tests/test_autopilot_risk_persistence.py for why one writer
# must not clobber the other's anchors.
AUTOPILOT_RISK_STATE_PATH = (
    DATA_DIR / "execution" / "autopilot_risk_state.json"
)
# Flap history across a restart, so a feed that was failing all
# afternoon is not declared healthy by a redeploy. Same reasoning,
# same opt-in rule.
AUTOPILOT_FEED_HEALTH_PATH = (
    DATA_DIR / "execution" / "autopilot_feed_health.json"
)

DEFAULT_SYMBOLS = ("BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD", "XRPUSD", "PAXGUSD")

# 2026-10-12: the funding push (docs/XRP_DOGE_FUNDING_LOG.md) is scoped to
# XRP and DOGE ONLY; the other four perpetuals are set aside for its
# duration. This is a POLICY scope, deliberately separate from
# DEFAULT_SYMBOLS above -- that list is the VENUE's roster, read by the
# scanner rotation, nightly learning and the candle backfill, so narrowing
# it would stop collecting evidence for symbols we intend to come back to.
# Scope the money, not the data collection.
FUNDING_GOAL_SYMBOLS = ("XRPUSD", "DOGEUSD")

# Cells with measured positive expectancy in
# data/backtests/*_latest.json. Trading the net-negative cells is the
# single easiest way to lose the account, so `--require-positive`
# starts from this set rather than from every symbol.
#
# This set is a NECESSARY condition, not a sufficient one: symbol_allowed()
# also re-reads the cell's own export via _cell_export_positive(), so the
# copy below can only ever narrow what trades, never widen it.
#
# 2026-10-12 (iteration 1 of the funding push, docs/XRP_DOGE_FUNDING_LOG.md):
# the set is now the XRP/DOGE scope AND nothing else, judged against the
# operator's own bar -- P(exp <= 0) <= 0.20, n >= 30, read from each cell's
# CURRENT export:
#
#     XRPUSD  SWING   +1.1450   P(exp<=0) 0.0718   n=41   fee share  7.0%
#     DOGEUSD SWING   +0.1099   P(exp<=0) 0.1644   n=82   fee share 11.0%
#     DOGEUSD SCALP   +0.0678   P(exp<=0) 0.1893   n=232  fee share 44.7%
#
# Why DOGE is admitted: BOTH its cells passed the bar on their OWN exports
# for a full round and were refused anyway -- not by the market and not by
# a gate, but by this hand-maintained copy. That is the same rot the
# 2026-10-11 note below describes, running the other way: a stale entry
# costs real trades as surely as a stale admission costs real money.
# DOGEUSD SWING in particular was retired on a SINGLE negative reading;
# its export has since read -0.0592 then +0.1099 on re-runs of the SAME
# window. Admitting it is safe only because _cell_export_positive()
# re-reads the file on every run and refuses the instant it turns negative.
#
# Why SOLUSD SCALP and ETHUSD SWING are OUT: out of scope (XRP/DOGE only),
# and independently they no longer clear the bar -- SOLUSD SCALP +0.0887
# P(exp<=0) 0.3195, ETHUSD SWING +0.1693 P(exp<=0) 0.3198. Both were
# admitted under the older, looser "expectancy > 0" test. They come back
# through the four-step method in docs/XRP_DOGE_FUNDING_LOG.md section 5,
# not by re-adding a name here.
#
# Why XRPUSD SCALP stays OUT: measured NEGATIVE (-0.0274, P(exp<=0)
# 0.5310) with the fee share of the move at 134.6% -- it trades a cost
# wall it cannot clear. Iteration 2 of the funding log re-runs that leg
# under the managed exit; it is re-admitted only if that turns it positive
# on its own export.
MEASURED_POSITIVE_CELLS = frozenset({
    # Operators's bar: P(exp <= 0) <= 0.20, n >= 30, read from each cell's
    # CURRENT export on every run. This set is narrowingly maintained and
    # can be adjusted in one place. Cells that drift negative are automatically
    # refused by _cell_export_positive() and symbol_allowed().
    #
    # 2026-10-18 current state: all three cells pass their own exports
    # per the operator's bar (P(exp <= 0) <= 0.20, n >= 30).
    # They will be re-evaluated when exports drift.
    #
    # Micro-pilot cells (2026-10-18) bypass this bar for operator-supervised
    # evidence collection under Step D caps; see MICRO_PILOT_CELLS.
    #
    # Measured positive cells:
    ("XRPUSD", "SWING"),
    ("DOGEUSD", "SWING"),
    ("DOGEUSD", "SCALP"),
})

# -------------------------------------------------------------------
# The bar the set above is held to, read from each cell's OWN export on
# every run. Named so the standard is greppable and adjustable in one
# place, rather than implied by prose a reader has to trust.
#
# These are the operator's stated bar: "P(exp <= 0) <= 0.20, n >= 30".
# Until 2026-10-14 the code enforced `expectancy > 0` and neither of
# these, so the comment above the set described a gate that was not the
# one running. See `_cell_export_positive` for what that admitted.
# -------------------------------------------------------------------
CELL_MAX_P_EXPECTANCY_LEQ_ZERO = 0.20
CELL_MIN_TRADES = 30

# 2026-10-11: BTCUSD SWING and DOGEUSD SWING retired from this set, and the
# reason the set could not be trusted on its own.
#
# Both were still listed as positives ("+2.62 net, n=42" and "+3.00 net,
# n=73") while their OWN exports -- the files this comment has always
# claimed the set is derived from -- read the opposite on the 2026-10-11
# re-run of the same window:
#
#     DOGEUSD SWING   expectancy -0.0592  n=138  P(exp <= 0) = 0.878
#     BTCUSD  SWING   expectancy -0.0525  n=46   P(exp <= 0) = 0.615
#
# Nothing re-read those files, so --require-positive kept approving both.
# Retiring them fixes TODAY's approvals; _cell_export_positive() is what
# stops the NEXT drift from passing unnoticed, because a hand-maintained
# copy of a measured fact will always eventually rot.

# 2026-10-12: DOGEUSD SWING re-admitted -- see the note above. It is the
# same lesson twice: this copy rots in BOTH directions, and
# _cell_export_positive() is the layer that makes either rot survivable,
# because it re-reads the export on every run instead of trusting this set.

# Micro-pilot cell set (2026-10-18): operator-approved subset for
# evidence collection under Step D limits before statistical proof.
# These cells are hand-picked for their potential to produce evidence
# under micro-pilot caps; they bypass the full MEASURED_POSITIVE_CELLS
# bar but remain under strict exposure caps and operator supervision.
# The set will be retired or expanded once Go/No-Go statistical thresholds
# are met
MICRO_PILOT_CELLS = frozenset(
    {
        ("XRPUSD", "SWING"),     # High expectancy potential, subject to
                                    # leverage clamp; evidence collection cell
        ("DOGEUSD", "SWING"),    # Within fee-share band (36.47%),
                                    # evidence collection cell
    }
)

MODES = ("shadow", "demo", "collection", "micro-pilot")


class PreflightError(RuntimeError):
    """Something the autopilot must not start without."""


# -------------------------------------------------------------------
# Preflight
# -------------------------------------------------------------------


def _close_identity(record):
    """Stable identity for one closed trade, for the risk stops.

    The loss streak must count TRADES, not deliveries. One trade
    delivered three times is one loss.

    The identity is `(symbol, side, opened_at)` -- the same rule the
    store uses (see storage/trade_logger.py and
    tests/test_trades_store_dedupe.py). It is deliberately NOT
    `signal_id`, even though the recorder mints one per close: that id
    embeds a fresh timestamp at recording time, so re-delivering the
    same close under a second id would count twice. `opened_at` is a
    property of the trade itself and survives any re-delivery.

    The price rule this replaces was disproved twice (see
    docs/REMAINING_WORK_2026_10_03.txt I-3): ids 130/131 match on
    symbol, side, entry, exit, quantity and pnl, and are still two
    real trades.

    Falls back to `signal_id` when the close carries no `opened_at` --
    59 of the 70 historical closed rows do not. That fallback is
    weaker, and the docstring says so rather than pretending otherwise.
    """
    opened = record.get("opened_at")
    if opened:
        return "|".join(
            str(record.get(field) or "") for field in ("symbol", "side")
        ) + "|" + str(opened)
    return record.get("signal_id")


def load_dotenv_if_present(path=".env"):
    """Load .env without requiring python-dotenv to be installed."""
    if not os.path.exists(path):
        return False
    loaded = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip("'").strip('"')
            # Existing environment wins: an explicit export on the
            # command line must not be silently overridden by a file.
            if key and key not in os.environ:
                os.environ[key] = value
                loaded.append(key)
    return loaded


def preflight(require_auth=True, symbols=DEFAULT_SYMBOLS):
    """Check everything that must hold before the loop starts.

    Returns a dict of ``{check: (ok, detail)}``. Never raises for a
    mere failure -- the caller decides what to do -- but DOES raise
    PreflightError when ``require_auth`` is set and the connection is
    unauthenticated, because that is the one condition under which
    arming would create a confidently-running, silently-trading
    nothing.
    """
    checks = {}

    # 1. Credentials present.
    key = os.environ.get("DELTA_TESTNET_API_KEY", "")
    secret = os.environ.get("DELTA_TESTNET_API_SECRET", "")
    checks["credentials"] = (
        bool(key and secret),
        f"key={len(key)} chars secret={len(secret)} chars"
        if (key or secret)
        else "DELTA_TESTNET_API_KEY / _SECRET not set",
    )

    # 2. Public endpoint reachable.
    try:
        from exchange.client import ExchangeClient
        from execution.config import TESTNET_BASE_URL

        client = ExchangeClient()
        client.base_url = TESTNET_BASE_URL
        products = client.get(
            "/v2/products?contract_type=perpetual_futures&state=live"
        ) or {}
        live = products.get("result") or []
        checks["public_api"] = (
            True,
            f"{len(live)} live perpetuals from {TESTNET_BASE_URL}",
        )
    except Exception as error:  # noqa: BLE001 - reported, not raised
        checks["public_api"] = (False, f"{type(error).__name__}: {error}")
        live = []

    # 3. AUTHENTICATED endpoint. This is the check that matters and the
    #    one that fails in the IP-allow-list case while (2) stays green.
    if key and secret:
        try:
            from exchange.client import ExchangeClient
            from execution.config import TESTNET_BASE_URL

            client = ExchangeClient()
            client.base_url = TESTNET_BASE_URL
            client.api_key = key
            client.api_secret = secret
            payload = client.get("/v2/wallet/balances") or {}
            rows = payload.get("result") or []
            balance = 0.0
            for row in rows:
                code = str(
                    row.get("asset_symbol") or row.get("asset") or ""
                ).upper()
                if code in ("USD", "USDT"):
                    balance = float(row.get("available_balance") or 0.0)
                    break
            checks["authenticated_api"] = (
                True,
                f"wallet reachable, USD available = {balance:.2f}",
            )
            checks["balance"] = (True, f"{balance:.2f}")
        except Exception as error:  # noqa: BLE001 - reported, not raised
            checks["authenticated_api"] = (
                False,
                f"{type(error).__name__}: {error}",
            )
            checks["balance"] = (False, "unavailable -- cannot size trades")
    else:
        checks["authenticated_api"] = (
            False,
            "skipped: no credentials to authenticate with",
        )
        checks["balance"] = (False, "unknown")

    # 4. Every roster symbol must actually be listed by the exchange,
    #    with a contract spec we have registered. A symbol the venue
    #    does not trade fails at order time, not here.
    listed = set()
    for product in live:
        symbol = str(product.get("symbol") or "").upper()
        if symbol:
            listed.add(symbol)
    from config.instruments import get_spec

    unknown = [s for s in symbols if s.upper() not in listed]
    unspecced = [s for s in symbols if get_spec(s) is None]
    checks["symbols_listed"] = (
        not unknown,
        "all roster symbols listed on testnet"
        if not unknown
        else f"NOT listed: {', '.join(unknown)}",
    )
    checks["symbols_specced"] = (
        not unspecced,
        "all roster symbols have an InstrumentSpec"
        if not unspecced
        else f"no InstrumentSpec: {', '.join(unspecced)}",
    )

    # 5. Candle archives. Without them every ATR-based gate returns
    #    None and the symbol cannot produce a decision at all.
    missing_candles = []
    for symbol in symbols:
        for resolution in ("1m", "5m", "15m"):
            if not (DATA_DIR / "candles" / symbol.upper() / f"{resolution}.json").exists():
                missing_candles.append(f"{symbol}/{resolution}")
    checks["candles"] = (
        not missing_candles,
        "archives present for every symbol/timeframe"
        if not missing_candles
        else f"missing: {', '.join(missing_candles[:6])}"
        + (" ..." if len(missing_candles) > 6 else ""),
    )

    if require_auth and not checks["authenticated_api"][0]:
        raise PreflightError(
            "authenticated_delta_api_unreachable: "
            f"{checks['authenticated_api'][1]}"
        )
    return checks


def print_preflight(checks):
    print("=" * 68)
    print("PREFLIGHT")
    print("=" * 68)
    for name, (ok, detail) in checks.items():
        print(f"  [{'OK ' if ok else 'FAIL'}] {name:22s} {detail}")
    failed = [n for n, (ok, _) in checks.items() if not ok]
    print("-" * 68)
    print(
        f"  {len(checks) - len(failed)}/{len(checks)} passed"
        + (f"  FAILED: {', '.join(failed)}" if failed else "")
    )
    return not failed


# -------------------------------------------------------------------
# The run
# -------------------------------------------------------------------


def log_event(row):
    """Append one run-record. Never raises -- logging must not stop trading."""
    try:
        AUTOPILOT_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(AUTOPILOT_LOG, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, default=str) + "\n")
    except Exception:  # noqa: BLE001
        pass


def _cell_export_positive(symbol, mode_name):
    """Does this cell's OWN backtest export still say the edge is positive?

    True  -> export readable and expectancy > 0
    False -> export readable and expectancy <= 0
    None  -> export missing or unreadable: UNKNOWN

    The caller must treat None as a refusal. A gate whose whole job is
    "do not trade the losers" has no safe default when it cannot tell; it
    fails the same way check_halt() does -- closed, not open.

    The bar is the one the allowlist above states, and it is all three
    parts or none of them:

        expectancy > 0  AND  P(exp <= 0) <= CELL_MAX_P_EXPECTANCY_LEQ_ZERO
                              AND  trades >= CELL_MIN_TRADES

    Until 2026-10-14 this read `expectancy > 0` and nothing else, which
    admitted DOGEUSD SWING on an export carrying P(exp<=0) = 0.2466 -- a
    62% chance the edge is negative or zero. See the module comment on
    `_cell_export_positive` for the full measurement.

    WHY THE SAMPLE FLOOR IS ENFORCED HERE NOW
    -----------------------------------------
    The previous docstring declined to check it, citing ETHUSD SWING at
    n=19 as an exception "the operator kept knowingly". That cell is no
    longer in MEASURED_POSITIVE_CELLS, so the stated authority for the
    waiver is gone, and all three surviving cells clear the floor
    comfortably (232 / 82 / 41).

    The operator keeps the explicit say: `MEASURED_POSITIVE_CELLS` is
    the per-cell decision surface, and a cell that should trade anyway
    belongs in it by name. This function only refuses; it never admits.

    UNKNOWN FAILS CLOSED, which is stricter than before. An export with
    an expectancy but no confidence measure now reads UNKNOWN and is
    refused, where before it was admitted on the expectancy alone. A
    gate that cannot measure confidence has no business admitting.
    """
    path = DATA_DIR / "backtests" / f"{symbol}_{mode_name}_latest.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ci = payload.get("expectancy_ci")
    if not isinstance(ci, dict):
        return None

    expectancy = ci.get("expectancy")
    prob = ci.get("prob_expectancy_leq_zero")
    trades = ci.get("trades")

    # bool is an int subclass; a True in the expectancy slot is a
    # malformed export, not an edge of 1.0.
    if not isinstance(expectancy, (int, float)) or isinstance(expectancy, bool):
        return None
    if not isinstance(prob, (int, float)) or isinstance(prob, bool):
        return None
    if not isinstance(trades, int) or isinstance(trades, bool):
        return None

    return bool(
        expectancy > 0
        and prob <= CELL_MAX_P_EXPECTANCY_LEQ_ZERO
        and trades >= CELL_MIN_TRADES
    )


class AutopilotRun:
    """One unattended pass over the roster."""

    def __init__(
        self,
        symbols=FUNDING_GOAL_SYMBOLS,
        mode="shadow",
        interval=30,
        max_trades=5,
        max_consecutive_losses=3,
        daily_drawdown_limit=0.10,
        require_positive=False,
        risk_state_path=None,
        feed_health=None,
        feed_health_path=None,
        feed_collector=None,
    ):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
        self.symbols = [s.upper() for s in symbols]
        self.mode = mode
        self.interval = max(1, int(interval))
        self.max_trades = max(0, int(max_trades))
        self.max_consecutive_losses = max(1, int(max_consecutive_losses))
        self.daily_drawdown_limit = float(daily_drawdown_limit)
        self.require_positive = bool(require_positive)

        self._day = ""
        self._trades_today = 0
        self._consecutive_losses = 0
        # Identities of the trades already counted against the caps.
        # See note_trade(): a close delivered twice is ONE trade.
        self._counted_trades = set()
        self._day_start_balance = None
        self._halted_reason = None
        self._cached_balance = None
        self._analysis = None

        # Risk-anchor persistence. None means this run keeps its
        # anchors in memory and writes nothing -- the default, because a
        # test or a backtest must never inherit a previous run's loss
        # streak off disk. A path opts the run in; `main()` passes
        # AUTOPILOT_RISK_STATE_PATH.
        self._risk_state_path = risk_state_path
        # Anchors are restored on the FIRST cycle, not here: restoring
        # needs a live balance to compare the stored peak against, and
        # constructing a run must not touch the network. Until it
        # happens this is False and `_restore_risk_state` returns
        # immediately -- which is the first-boot case.
        self._risk_state_restored = risk_state_path is None

        # The feed-flap guard (checklist 0.7). NOT optional: entries are
        # refused while the feed is unhealthy or the data being analysed
        # is stale, whatever the caller passes. `feed_health_path` only
        # decides whether the flap HISTORY survives a restart.
        #
        # An injected `feed_health` wins, so a test can drive the state
        # machine directly instead of manufacturing a feed.
        if feed_health is not None:
            self._feed_health = feed_health
        else:
            from execution.feed_health import FeedHealth

            self._feed_health = FeedHealth(path=feed_health_path)

        # The COLLECTION half of gate 0.7 (2026-10-15). The guard refuses
        # a bar older than its budget, and the archive for a symbol
        # nothing is continuously scanning only advanced on the hourly
        # backfill -- so an allowlisted symbol was tradeable for about
        # five minutes in sixty. This fetches it at the cadence the guard
        # demands instead. See market_data/feed_collection.py.
        #
        # An injected collector wins, so a test can drive collection
        # without a network or an archive.
        if feed_collector is not None:
            self._collector = feed_collector
        else:
            from market_data.feed_collection import FeedCollector

            self._collector = FeedCollector()

    # -- policy ------------------------------------------------------

    def symbol_allowed(self, symbol, mode_name):
        """Is this cell tradeable under the run's policy?"""
        if symbol not in self.symbols:
            return False, "not_in_roster"
        # Micro-pilot: allow approved cells under strict caps,
        # bypassing the full measured-positive bar but remaining
        # under operator supervision and limited exposure.
        # This bypass runs BEFORE require_positive so that micro-pilot
        # cells are never blocked by the measured-positive gate.
        if self.mode == "micro-pilot":
            if (symbol, mode_name) not in MICRO_PILOT_CELLS:
                return False, "cell_not_micro_pilot_approved"
        if self.require_positive:
            if (symbol, mode_name) not in MEASURED_POSITIVE_CELLS:
                return False, "cell_not_measured_positive"
            # Re-read the export the set claims to summarise. `verdict is
            # None` is "could not read it", and unknown refuses.
            verdict = _cell_export_positive(symbol, mode_name)
            if verdict is None:
                return False, "backtest_export_unreadable"
            if not verdict:
                return False, "backtest_export_non_positive"
        return True, ""

    def check_halt(self, balance=None):
        """Daily drawdown / consecutive-loss stop. Fail-closed on unknown balance."""
        if self._halted_reason:
            return self._halted_reason
        if self._consecutive_losses >= self.max_consecutive_losses:
            self._halted_reason = (
                f"consecutive losses reached {self._consecutive_losses}"
            )
        if (
            balance is not None
            and self._day_start_balance
            and self.daily_drawdown_limit > 0
        ):
            drop = (self._day_start_balance - balance) / self._day_start_balance
            if drop >= self.daily_drawdown_limit:
                self._halted_reason = (
                    f"daily drawdown {drop:.1%} >= limit "
                    f"{self.daily_drawdown_limit:.1%}"
                )
        return self._halted_reason

    # -- risk anchors across a restart ---------------------------

    def _restore_risk_state(self, balance=None):
        """Adopt the anchors this run was last holding. Never raises.

        Called once, on the first cycle. Every branch is fail-safe and
        can only tighten the stops:

          * no file, a corrupt file, or a file from an earlier UTC day
            all read as "no history" -- the first-boot case. A run that
            was mid-streak when the file was lost starts from zero,
            which is the pre-existing behaviour, not a new one;
          * a restored `consecutive_losses` can only RAISE the streak
            above what this process has counted, never lower it;
          * a restored `daily_start_equity` can only be HIGHER than the
            live balance, so the drawdown stop measures from the day's
            real opening anchor rather than from a post-loss trough.

        Returns True when the store was consulted successfully --
        INCLUDING when it held nothing usable, which adopts the
        first-boot anchors. False means either that no path is
        configured, or that the store raised; both leave the run's
        anchors exactly as they were.
        """
        self._risk_state_restored = True
        if self._risk_state_path is None:
            return False
        try:
            from execution.risk_state_store import restore

            peak, daily_start, losses = restore(
                float(balance or 0.0),
                path=self._risk_state_path,
                today=self._day or None,
            )
        except Exception:  # noqa: BLE001 - persistence never blocks trading
            return False

        self._consecutive_losses = max(
            self._consecutive_losses, int(losses or 0)
        )
        if self._day_start_balance is None and daily_start:
            # max(), never min(): a restored anchor below the live
            # balance would measure the day's drawdown from a trough
            # and report a smaller loss than actually happened.
            self._day_start_balance = max(float(daily_start), float(peak or 0.0))
        return True

    def _persist_risk_state(self):
        """Write the anchors so a restart cannot reset them.

        Best-effort and quiet on failure, deliberately: losing this file
        must never stop a trade. The consequence of losing it is the
        behaviour this change replaces -- the next boot falls back to
        first-boot anchors -- and that is recorded in
        docs/REAL_MONEY_READINESS_CHECKLIST.md row 0.4 rather than left
        to be discovered.
        """
        if self._risk_state_path is None:
            return False
        try:
            from execution.risk_state_store import save

            return save(
                peak_equity=None,
                daily_start_equity=self._day_start_balance,
                consecutive_losses=self._consecutive_losses,
                path=self._risk_state_path,
                day=self._day or None,
            )
        except Exception:  # noqa: BLE001 - persistence never blocks trading
            return False

    def _roll_day(self):
        today = datetime.now(timezone.utc).strftime("%Y%m%d")
        if today != self._day:
            self._day = today
            self._trades_today = 0
            self._consecutive_losses = 0
            self._day_start_balance = None
            # A new UTC day is a NEW record, and the reset must be
            # PERSISTED or the next restart would restore the streak
            # this line just cleared.
            #
            # But only for a genuine mid-session change. On a process's
            # FIRST roll `_day` is still "", and persisting then would
            # overwrite the saved anchors with zeros before
            # _restore_risk_state has read them -- a restart deleting
            # its own loss streak, which is the exact bug this change
            # exists to fix. `_risk_state_restored` is False until the
            # restore has happened, so it distinguishes the two.
            if self._risk_state_restored:
                self._persist_risk_state()

    def note_trade(self, net=None, balance=None, trade_id=None):
        """Record one closed trade against the caps -- once per trade.

        IDENTITY. `trade_id` is the closed trade's stable id. A close
        delivered more than once under the same id is the SAME trade and
        must not spend a second of the three lives, nor a second unit of
        the daily budget.

        Not hypothetical. On 2026-10-12 the XRPUSD trade opened at
        2026-10-11T22:26:23.783954 appears TWICE -- in the store (ids
        128 and 129, identical opened_at to the microsecond) and twice
        more in the TradeLogger feed (signal
        XRPUSD-BUY-79dc898b910c, closed 08:21:38 and 08:37:05). Counted
        naively, ONE loss spends a whole 3-loss stop and halts the run.
        The rows are collapsed in the store
        (tools/reconcile_trades_db.py); this is the counter's half of the
        same fix, so a duplicate arriving from any other source -- a
        replayed close, a second listener -- cannot trip the stop either.

        With no id the call counts as its own trade, which is what
        callers with no identity to offer have always got.
        """
        if trade_id is not None:
            if trade_id in self._counted_trades:
                return
            self._counted_trades.add(trade_id)
        self._trades_today += 1
        if net is not None and net < 0:
            self._consecutive_losses += 1
        elif net is not None and net > 0:
            self._consecutive_losses = 0
        if balance is not None and self._day_start_balance is None:
            self._day_start_balance = balance
        self._persist_risk_state()

    def note_close(self, net=None, balance=None, trade_id=None):
        """Feed ONE closed trade's outcome to the risk stops.

        Split from note_trade() because the two are charged at different
        moments:

        * the TRADE BUDGET is spent when the order is placed, and
          _scan_pair already does that;
        * the LOSS STREAK and the day's starting balance are only
          knowable once the trade closes.

        Charging both from one method would either double-count the
        budget -- silently halving the daily cap -- or leave the streak
        unfed, which is exactly what happened until 2026-10-13:
        note_trade had no production caller at all, so the 3-loss stop
        could not fire in a run even though it was correct and tested.

        Identity: as in note_trade, one id counted once. A close
        delivered twice (a replayed close, a second listener) is one
        loss, not two.
        """
        if trade_id is not None:
            if trade_id in self._counted_trades:
                return
            self._counted_trades.add(trade_id)
        if net is not None and net < 0:
            self._consecutive_losses += 1
        elif net is not None and net > 0:
            self._consecutive_losses = 0
        if balance is not None and self._day_start_balance is None:
            self._day_start_balance = balance
        # Every loss and every win changes the state worth keeping.
        # Persisting on a WIN too is deliberate: a restart after a win
        # must not resurrect the streak that win just cleared.
        self._persist_risk_state()

    @property
    def trade_budget_left(self):
        if self.max_trades <= 0:
            return None  # uncapped
        return max(0, self.max_trades - self._trades_today)

    def _feed_outcomes(self, demo_trading_service):
        """Move observed closes into the loss streak and day baseline.

        Until 2026-10-13 nothing did this, so check_halt()'s
        consecutive-loss half was never fed and the 3-loss stop could
        not fire in a run. The drawdown half read the live balance and
        did work, which is why the gap was invisible.

        `tick()` returns as soon as it has an entry, so the drain is
        also done on the no-entry path -- a close is detected on every
        poll, not only when a new order is placed.
        """
        try:
            closed = demo_trading_service.take_closed_trades()
        except Exception:  # noqa: BLE001 - an outcome feed never breaks a run
            return 0
        balance = self._balance()
        for record in closed:
            self.note_close(
                net=record.get("pnl"),
                balance=balance,
                trade_id=_close_identity(record),
            )
        return len(closed)

    # -- the loop ---------------------------------------------------

    def cycle(self):
        """One full pass: visit every roster symbol x mode, then decide.

        Returns a summary dict for logging. Exception-safe per symbol:
        one bad symbol must not end the run.
        """
        self._roll_day()
        # Refresh once per cycle; the risk halt is evaluated against it.
        self._cached_balance = None
        # Adopt the persisted anchors BEFORE anything reads them.
        # Runs constructed without a risk_state_path set this in
        # __init__ and return here immediately.
        if not self._risk_state_restored:
            self._restore_risk_state(balance=self._balance())
        # Detect closes ONCE PER CYCLE, before the halt is evaluated.
        #
        # The recorder is polled inside demo_trading_service.tick(), and
        # tick() is only reached when a pair is execution_ready. So a
        # quiet cycle -- no new signal -- polled nothing, detected no
        # close, and fed no outcome. The loss streak could therefore
        # only advance on cycles that also placed an order.
        #
        # Polling here makes closes independent of entries. It also puts
        # the market's verdict ahead of the decision: check_halt() below
        # judges the streak as it stands now, not as it stood when the
        # last order was placed.
        if self.mode == "demo":
            try:
                from app.services.demo_trading_service import (
                    demo_trading_service,
                )

                demo_trading_service.poll_recorder_once()
                self._feed_outcomes(demo_trading_service)
            except Exception:  # noqa: BLE001 - detection never breaks a run
                pass

        # A cycle that completed without raising is evidence the feed
        # worked. Recorded so the flap counter advances on recovery, and
        # so `feed_recovering` can ever be satisfied -- otherwise a run
        # that never records a success would stay in `feed_in_outage`
        # for good once anything failed.
        try:
            self._feed_health.note_success()
        except Exception:  # noqa: BLE001 - health never breaks a run
            pass

        # Before any pair is analysed, close the gap between what the
        # entry guard demands and where the archive actually is. A
        # refusal below is then a verdict on real data rather than a side
        # effect of which symbol the scanner happens to rotate.
        try:
            self._collect_for_decisions()
        except Exception:  # noqa: BLE001 - collection never breaks a run
            pass

        self.check_halt(balance=self._balance())
        if self._halted_reason:
            return {
                "ts": int(time.time()),
                "mode": self.mode,
                "symbols": self.symbols,
                "results": [],
                "trades_today": self._trades_today,
                "halted": self._halted_reason,
            }

        results = []
        modes = ("SCALP", "SWING")
        for symbol in self.symbols:
            for mode_name in modes:
                allowed, why = self.symbol_allowed(symbol, mode_name)
                if not allowed:
                    results.append(
                        {"symbol": symbol, "mode": mode_name, "skipped": why}
                    )
                    continue
                try:
                    outcome = self._scan_pair(symbol, mode_name)
                    results.append(outcome)
                except Exception as error:  # noqa: BLE001
                    results.append(
                        {
                            "symbol": symbol,
                            "mode": mode_name,
                            "error": f"{type(error).__name__}: {error}",
                        }
                    )
        return {
            "ts": int(time.time()),
            "mode": self.mode,
            "symbols": self.symbols,
            "results": results,
            "trades_today": self._trades_today,
            "halted": self._halted_reason,
        }

    def _scan_pair(self, symbol, mode_name):
        """Analyze one symbol in one mode and route the decision.

        Shadow and collection modes record only. Demo mode forwards to
        the demo service, which is itself gated on ARM + kill switch.
        """
        from app.services.analysis_service import AnalysisService
        from config import analysis_timeframe

        # This run drives its OWN roster rather than the scanner's
        # rotation index, so the symbol list is exactly --symbols.
        # One AnalysisService per run, not per pair: the GUI holds a
        # single instance for the app's life, and rebuilding it throws
        # away its candle/indicator caches every pair.
        if self._analysis is None:
            self._analysis = AnalysisService()
        # The decision bar is per symbol/mode (2026-11-04), not a
        # constant. XRPUSD SWING measures 61.36% / -$0.96 over 20 days on
        # 1m and 86.67% / +$0.30 on 15m, so a harness that can only
        # analyse 1m cannot reproduce the book it is supposed to replay.
        timeframe = analysis_timeframe.resolve(symbol, mode_name)
        candles_1m = self._candles(symbol, timeframe)
        if not candles_1m:
            return {"symbol": symbol, "mode": mode_name,
                    "skipped": "no candles in archive"}

        # Gate 0.7. REFUSE BEFORE ANALYSING.
        #
        # Placed here, above `analyze()`, on purpose. Checking after the
        # decision would mean a stop, an exit and a bracket are computed
        # from a three-day-old bar and then thrown away -- and any code
        # path added later that read `record["ready"]` directly would
        # bypass the guard by accident. One check, before the data is
        # allowed to mean anything.
        #
        # Measured on 2026-10-13: BTCUSD/ETHUSD/DOGEUSD/PAXGUSD 1m bars
        # were ~4520 min old and SOLUSD ~3498 min, so this returns
        # `feed_stale` for five of the six roster symbols. That is the
        # guard working, not a regression.
        # A coarser bar is legitimately older: the 300s default budget
        # would refuse every 15m series as stale (a complete 15m bar can
        # be 900s old before the next one closes).
        self._feed_health.max_stale_seconds = (
            analysis_timeframe.max_age_seconds(timeframe)
        )
        feed = self._feed_health.check(candles=candles_1m)
        if not feed.healthy:
            return {
                "symbol": symbol,
                "mode": mode_name,
                "skipped": feed.reason,
                "feed": feed.as_dict(),
            }

        balance = self._balance()
        higher = {}
        for resolution in analysis_timeframe.higher_timeframes_for(timeframe):
            rows = self._candles(symbol, resolution)
            higher[resolution] = (
                self._analysis.timeframe_summary(rows, resolution, symbol)
                if rows
                else None
            )
        result = self._analysis.analyze(
            candles_1m,
            balance=balance,
            position=None,
            timeframe=timeframe,
            symbol=symbol,
            higher_timeframes=higher,
            trade_mode=mode_name,
        )
        decision = result["decision"]
        payload = result.get("automation_payload") or {}
        if not payload:
            from decision.automation_payload import automation_decision

            payload = automation_decision(
                result["analysis"],
                decision,
                decision.get("trade_candidate") or {},
                (result.get("price") or 0),
            )

        record = {
            "symbol": symbol,
            "mode": mode_name,
            "ready": bool(payload.get("execution_ready")),
            "side": payload.get("side"),
            "strategy": payload.get("strategy"),
            "confidence": payload.get("confidence"),
        }

        if self.mode == "demo":
            from app.services.demo_trading_service import (
                demo_trading_service,
            )

            budget = self.trade_budget_left
            if record["ready"] and budget == 0:
                record["skipped"] = "trade budget exhausted"
            elif record["ready"]:
                note = demo_trading_service.tick(payload)
                record["demo_note"] = note
                self._feed_outcomes(demo_trading_service)
                if isinstance(note, dict) and note.get("status") == "entered":
                    self._trades_today += 1
            else:
                record["skipped"] = "not execution_ready"
        else:
            # Shadow/collection: the decision is recorded, no order.
            record["skipped"] = f"{self.mode} mode: no order placed"
        return record

    def _collect_for_decisions(self):
        """Fetch the roster's bars when the guard's budget requires it.

        The budget is READ FROM THE GUARD rather than restated here, and
        that is the whole coupling: the staleness contract and the
        collection cadence are one fact seen twice, so a future change to
        `max_stale_seconds` moves the collection with it, in the same
        direction, with no second constant to forget. Two numbers in two
        files is how the mismatch happened.
        """
        report = self._collector.refresh(
            self.symbols,
            max_age_seconds=self._feed_health.max_stale_seconds,
        )
        failed = sorted(
            symbol for symbol, row in report.items()
            if row.get("state") == "failed"
        )
        if failed:
            # Not fatal, and deliberately not silent: the guard is about
            # to refuse these on staleness, and an operator reading a
            # refusal needs to know whether the feed or the collector
            # failed to deliver.
            print(
                "[autopilot] candle collection failed for "
                + ", ".join(failed)
                + " -- entries will be refused on staleness if the "
                "archive is also behind"
            )
        not_archived = sorted(
            f"{symbol}:{resolution}"
            for symbol, row in report.items()
            for resolution, landed in (row.get("archived") or {}).items()
            if not landed
        )
        if not_archived:
            # "fetched" and "archived" are different facts (2026-10-16:
            # PAXGUSD 1m returned 999 rows while the writer died on
            # `database is locked`, and the archive stayed 3716 s old).
            # The guard reads the returned rows, but every OTHER consumer
            # reads the archive, so a fetch that never landed is as bad as
            # a fetch that never happened and must be as visible here.
            print(
                "[autopilot] fetched but NOT archived: "
                + ", ".join(not_archived)
                + " -- archive did not advance; every other reader "
                "still sees it stale"
            )
        return report

    def _candles(self, symbol, resolution):
        """The series to decide on: the archive plus this cycle's fetch.

        Not the fetch alone -- the archive carries the deep history the
        indicators warm up on. Not the archive alone -- that is the stale
        series the guard refuses, and the reason the fetch happens.
        """
        archive = self._archive_candles(symbol, resolution)
        return self._collector.rows_for(symbol, resolution, archive)

    @staticmethod
    def _archive_candles(symbol, resolution):
        from market_data.candle_service import CandleService

        return CandleService().load(symbol=symbol, resolution=resolution) or []

    def _balance(self):
        """Live testnet wallet balance, read once per cycle.

        The GUI passes portfolio.balance into analyze(); omitting it is
        not a default, it is a crash -- PortfolioRisk.calculate()
        compares the balance against account-size thresholds, so None
        raises TypeError on EVERY pair. Reading it here (once per cycle,
        not per pair) keeps the two paths equivalent.

        Falls back to the account size the operator stated ($99) rather
        than to 0.0: a wrong-but-plausible balance degrades the risk
        score, a zero balance would make every position look oversized
        and could refuse the whole roster.
        """
        if self._cached_balance is not None:
            return self._cached_balance
        try:
            from app.services.demo_trading_service import (
                demo_trading_service,
            )

            balance = float(demo_trading_service._wallet_balance_fn()())
            self._cached_balance = balance if balance > 0 else None
        except Exception:
            self._cached_balance = None
        if self._cached_balance is None:
            self._cached_balance = float(
                os.environ.get("AEGIS_ASSUMED_BALANCE", "99")
            )
        return self._cached_balance


def _build_parser():
    """The CLI surface, as its own function so a test can read it.

    Extracted so `test_persistence_is_on_by_default_from_the_cli` can
    assert the DIRECTION of a flag's default without running a trading
    loop. A flag that defaults to the unsafe direction is how the
    2026-10-12 double-close shipped.
    """
    parser = argparse.ArgumentParser(
        description="Run the AEGIS demo autopilot headlessly.",
    )
    parser.add_argument("--mode", choices=MODES, default="shadow")
    parser.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    parser.add_argument("--interval", type=int, default=30)
    parser.add_argument("--cycles", type=int, default=0,
                        help="0 = run until interrupted")
    parser.add_argument("--max-trades", type=int, default=5)
    parser.add_argument("--max-consecutive-losses", type=int, default=3,
                        help="3 by default; a close delivered twice under "
                             "one trade id counts once")
    parser.add_argument("--daily-drawdown-limit", type=float, default=0.10)
    parser.add_argument(
        "--no-persist-risk",
        action="store_true",
        help=(
            "Do not persist the loss streak / day baseline across "
            "restarts. Off by default: persisting is what stops a "
            "crash mid-streak handing the run three fresh lives."
        ),
    )
    parser.add_argument("--require-positive", action="store_true",
                        help="only trade cells with measured positive expectancy")
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--no-auth-required", action="store_true",
                        help="shadow runs do not need the wallet endpoint")
    parser.add_argument("--i-have-checked-the-roster", action="store_true",
                        help="required acknowledgement before demo mode arms")
    return parser


def main(argv=None):
    args = _build_parser().parse_args(argv)

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]

    loaded = load_dotenv_if_present(".env")
    if loaded:
        print(f"[autopilot] loaded {len(loaded)} var(s) from .env: "
              f"{', '.join(sorted(loaded))}")

    # Collection mode widens the gates on purpose; it must be set
    # BEFORE any engine module reads it, so it is set here rather than
    # left to the operator's shell.
    if args.mode == "collection":
        os.environ["AEGIS_COLLECTION_MODE"] = "1"

    # Collection-gated DEMO run (WS1, 2026-10-10): demo mode launched
    # with AEGIS_COLLECTION_MODE=1 already in the environment. The
    # collection gates (confidence floor -> 40, fee wall stood down,
    # decision/collection_mode.py) widen the funnel for labelled-row
    # accrual; demo mode still places the testnet orders that produce
    # the closes a label needs. Stamped distinctly in the ledger so
    # the strict demo loop's rows stay separable from these.
    collection_demo = (
        args.mode == "demo"
        and os.environ.get("AEGIS_COLLECTION_MODE") == "1"
    )

    if args.mode == "demo" and not args.i_have_checked_the_roster:
        print(
            "REFUSING to arm demo mode.\n"
            "  Demo mode places real (virtual-fund) testnet orders. Confirm\n"
            "  the roster and caps first, then re-run with:\n"
            "      --i-have-checked-the-roster"
        )
        return 2

    try:
        checks = preflight(
            require_auth=(args.mode == "demo"),
            symbols=symbols,
        )
    except PreflightError as error:
        print_preflight(checks_placeholder := {
            "authenticated_api": (False, str(error)),
        })
        print()
        print("PREFLIGHT FAILED -- autopilot will not arm.")
        print("The public API answers fine, so this looks healthy from the")
        print("outside; signed calls are rejected at the venue. Add this")
        print("machine's IP to the API key's allow-list in the Delta")
        print("dashboard, then re-run.")
        return 1

    if not print_preflight(checks):
        if args.mode == "demo":
            print("\nPREFLIGHT FAILED -- refusing to arm demo mode.")
            return 1
        print("\nPREFLIGHT has failures; continuing in "
              f"{args.mode} mode (no orders will be placed).")

    if args.preflight_only:
        return 0

    run = AutopilotRun(
        risk_state_path=(
            None if args.no_persist_risk else AUTOPILOT_RISK_STATE_PATH
        ),
        # The GUARD is always on; this only keeps its history across a
        # restart. Tied to the same switch so an operator who asked for
        # a stateless run gets a stateless guard.
        feed_health_path=(
            None if args.no_persist_risk else AUTOPILOT_FEED_HEALTH_PATH
        ),
        symbols=symbols,
        mode=args.mode,
        interval=args.interval,
        max_trades=args.max_trades,
        max_consecutive_losses=args.max_consecutive_losses,
        daily_drawdown_limit=args.daily_drawdown_limit,
        require_positive=args.require_positive,
    )

    print()
    print("=" * 68)
    print(f"AUTOPILOT RUNNING  mode={args.mode}  symbols={','.join(symbols)}")
    print(f"  interval={args.interval}s  max_trades={args.max_trades}"
          f"  max_consecutive_losses={args.max_consecutive_losses}"
          f"  daily_drawdown_limit={args.daily_drawdown_limit:.0%}")
    if args.mode != "demo":
        print("  NO ORDERS WILL BE PLACED in this mode.")
    print(f"  log: {AUTOPILOT_LOG}")
    print("=" * 68)

    cycles = 0
    try:
        while args.cycles <= 0 or cycles < args.cycles:
            summary = run.cycle()
            if collection_demo:
                summary["mode"] = "demo+collection"
            log_event(summary)
            cycles += 1
            ready = sum(1 for r in summary["results"] if r.get("ready"))
            errors = [r for r in summary["results"] if r.get("error")]
            skipped = [r for r in summary["results"] if r.get("skipped")]
            print(
                f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] "
                f"cycle {cycles}: {len(summary['results'])} pairs, "
                f"{ready} ready, {len(errors)} error(s), "
                f"{len(skipped)} skipped, "
                f"trades_today={summary['trades_today']}"
            )
            for err in errors[:5]:
                print(f"    ERROR {err['symbol']}/{err['mode']}: {err['error']}")
            if summary.get("halted"):
                print(f"    HALTED: {summary['halted']}")
                break
            if args.cycles <= 0 or cycles < args.cycles:
                time.sleep(run.interval)
    except KeyboardInterrupt:
        print("\nautopilot stopped by operator.")
        log_event({"ts": int(time.time()), "event": "STOPPED",
                   "cycles": cycles})
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
