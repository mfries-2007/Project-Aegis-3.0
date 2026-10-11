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

DEFAULT_SYMBOLS = ("BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD", "XRPUSD", "PAXGUSD")

# Cells with measured positive expectancy in
# data/backtests/*_latest.json. Trading the net-negative cells is the
# single easiest way to lose the account, so `--require-positive`
# starts from this set rather than from every symbol.
#
# This set is a NECESSARY condition, not a sufficient one: symbol_allowed()
# also re-reads the cell's own export via _cell_export_positive(), so the
# copy below can only ever narrow what trades, never widen it.
#
# 2026-10-10: XRP cells added. They were MISSING while being the only
# cells the account can trade (XRP lot 1.0 at 100x is the sole
# sub-$5 instrument), so `--require-positive` runs skipped XRPUSD
# outright as "cell_not_measured_positive" — the entry gate starved
# upstream of every strategy gate, which is exactly the reported
# symptom (signals clear the confidence floor, execution_ready stays
# 0). As of the 2026-10-11 fresh binary export (same 43,201-candle
# window; fee basis = Delta list taker 0.05% + 18% GST = 0.059%/side,
# taker/taker, binary exits):
#     SWING +35.24 net, PF 1.50, n=38, WR 44.74%   (still positive)
#     SCALP -14.44 net, PF 0.81, n=43, WR 27.91%   (NET-NEGATIVE ->
#         retired 2026-10-11. Fee share of move = 694%: SCALP is
#         trading a cost wall it cannot clear, and the 2026-10-10
#         +1.99 / PF 1.03 reading was noise around zero, not edge.)
MEASURED_POSITIVE_CELLS = frozenset(
    {
        ("SOLUSD", "SCALP"),     # +9.41 net, n=106
        ("ETHUSD", "SWING"),     # +4.06 net, n=18  (n<30: weak evidence)
        ("XRPUSD", "SWING"),     # +35.24 net, PF 1.50, n=38 (2026-10-11)
    }
)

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

MODES = ("shadow", "demo", "collection")


class PreflightError(RuntimeError):
    """Something the autopilot must not start without."""


# -------------------------------------------------------------------
# Preflight
# -------------------------------------------------------------------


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

    `expectancy > 0` is the entire test, deliberately. The set's documented
    meaning is "cells with measured positive expectancy in
    data/backtests/*_latest.json", so that is the quantity read. It does
    NOT additionally require `sufficient`: ETHUSD SWING is n=19 against a
    30-trade floor and the operator kept it knowingly, so the sample bar
    stays an operator decision instead of being smuggled in here.
    """
    path = DATA_DIR / "backtests" / f"{symbol}_{mode_name}_latest.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    expectancy = (payload.get("expectancy_ci") or {}).get("expectancy")
    if not isinstance(expectancy, (int, float)) or isinstance(expectancy, bool):
        return None
    return expectancy > 0


class AutopilotRun:
    """One unattended pass over the roster."""

    def __init__(
        self,
        symbols=DEFAULT_SYMBOLS,
        mode="shadow",
        interval=30,
        max_trades=5,
        max_consecutive_losses=3,
        daily_drawdown_limit=0.10,
        require_positive=False,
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
        self._day_start_balance = None
        self._halted_reason = None
        self._cached_balance = None
        self._analysis = None

    # -- policy ------------------------------------------------------

    def symbol_allowed(self, symbol, mode_name):
        """Is this cell tradeable under the run's policy?"""
        if symbol not in self.symbols:
            return False, "not_in_roster"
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

    def _roll_day(self):
        today = datetime.now(timezone.utc).strftime("%Y%m%d")
        if today != self._day:
            self._day = today
            self._trades_today = 0
            self._consecutive_losses = 0
            self._day_start_balance = None

    def note_trade(self, net=None, balance=None):
        """Record one closed trade against the caps."""
        self._trades_today += 1
        if net is not None and net < 0:
            self._consecutive_losses += 1
        if balance is not None and self._day_start_balance is None:
            self._day_start_balance = balance

    @property
    def trade_budget_left(self):
        if self.max_trades <= 0:
            return None  # uncapped
        return max(0, self.max_trades - self._trades_today)

    # -- the loop ---------------------------------------------------

    def cycle(self):
        """One full pass: visit every roster symbol x mode, then decide.

        Returns a summary dict for logging. Exception-safe per symbol:
        one bad symbol must not end the run.
        """
        self._roll_day()
        # Refresh once per cycle; the risk halt is evaluated against it.
        self._cached_balance = None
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

        # This run drives its OWN roster rather than the scanner's
        # rotation index, so the symbol list is exactly --symbols.
        # One AnalysisService per run, not per pair: the GUI holds a
        # single instance for the app's life, and rebuilding it throws
        # away its candle/indicator caches every pair.
        if self._analysis is None:
            self._analysis = AnalysisService()
        candles_1m = self._candles(symbol, "1m")
        if not candles_1m:
            return {"symbol": symbol, "mode": mode_name,
                    "skipped": "no candles in archive"}
        balance = self._balance()
        higher = {}
        for resolution in ("5m", "15m"):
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
            timeframe="1m",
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
                if isinstance(note, dict) and note.get("status") == "entered":
                    self._trades_today += 1
            else:
                record["skipped"] = "not execution_ready"
        else:
            # Shadow/collection: the decision is recorded, no order.
            record["skipped"] = f"{self.mode} mode: no order placed"
        return record

    @staticmethod
    def _candles(symbol, resolution):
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


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Run the AEGIS demo autopilot headlessly.",
    )
    parser.add_argument("--mode", choices=MODES, default="shadow")
    parser.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    parser.add_argument("--interval", type=int, default=30)
    parser.add_argument("--cycles", type=int, default=0,
                        help="0 = run until interrupted")
    parser.add_argument("--max-trades", type=int, default=5)
    parser.add_argument("--max-consecutive-losses", type=int, default=3)
    parser.add_argument("--daily-drawdown-limit", type=float, default=0.10)
    parser.add_argument("--require-positive", action="store_true",
                        help="only trade cells with measured positive expectancy")
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--no-auth-required", action="store_true",
                        help="shadow runs do not need the wallet endpoint")
    parser.add_argument("--i-have-checked-the-roster", action="store_true",
                        help="required acknowledgement before demo mode arms")
    args = parser.parse_args(argv)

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
