"""One real-money order, one typed confirmation, nothing else.

WHAT THIS IS
------------
The GUI can place a live order, but nothing headless could — and
`OrderManager._require_live_opening_disabled()` refuses every live
opening order anyway until the §J scope and a per-order operator
confirmation exist. This tool is that confirmation surface.

It is deliberately a SINGLE SHOT:

  * it analyses one cell, once, and prints the ticket;
  * if the decision is not `execution_ready`, it exits and places
    nothing — there is no "wait for a signal" loop here;
  * `--place` prints the exact phrase the operator must type, and only
    that phrase authorises this order. The phrase encodes the side,
    lots, entry, stop and target, so it cannot be reused for another
    order;
  * the entry is immediately followed by a real reduce-only stop and
    target. If the stop fails to rest, the position is flattened and
    the tool says so.

WHAT IT REFUSES
---------------
  * any cell outside the amended scope (XRPUSD, DOGEUSD, or ETHUSD in
    SCALP or SWING, Order Block only) — unsupported symbols, modes, and
    strategies are refused by `execution.live_scope`;
  * a live order without AEGIS_EXEC_ARMED=1, AEGIS_LIVE_CONFIRM and the
    live keys (resolved by `execution.config`);
  * more than one lot (`LIVE_MAX_OPEN_LOTS`);
  * a stop the liquidation guard says is outside liquidation at the
    venue's 100x ceiling.

USAGE
-----
    # dry run: print what would be sent, send nothing
    AEGIS_EXEC_ENV=live AEGIS_LIVE_CONFIRM=I_UNDERSTAND \
        python -m tools.live_trade --symbol XRPUSD --mode SWING

    # real order: the shell will ask you to type the ticket phrase
    AEGIS_EXEC_ENV=live AEGIS_LIVE_CONFIRM=I_UNDERSTAND \
    AEGIS_EXEC_ARMED=1 python -m tools.live_trade --symbol XRPUSD \
        --mode SWING --place
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

from dotenv import load_dotenv

from core.paths import DATA_DIR, PROJECT_ROOT

load_dotenv(PROJECT_ROOT / ".env", override=False)

from config.exec_policy import LIVE_MAX_OPEN_LOTS, live_symbol_allowed  # noqa: E402
from config.instruments import get_spec  # noqa: E402
from execution.config import ExecutionConfigError, resolve_environment  # noqa: E402
from execution.live_scope import (  # noqa: E402
    LiveOpeningAuthorization,
    LiveScopeRefused,
    scope_permits,
    ticket_phrase,
)
from execution.live_state import (  # noqa: E402
    _wallet_available_balance,
    open_positions_reader,
)
from execution.order_manager import (  # noqa: E402
    ExecutionError,
    OrderManager,
    OrderRejected,
)
from execution.safety import ExecutionBlocked, ExecutionSafety  # noqa: E402

# Same budget app/services/always_on_scanner.py uses (_DATA_MAX_AGE):
# a decision is only allowed to be as fresh as its newest bar.
MAX_BAR_AGE_SECONDS = 180.0

RECORD_PATH = DATA_DIR / "execution" / "live_trades.jsonl"
GST = 1.18  # Delta India charges 18% GST on fees


def _say(line=""):
    print(line, flush=True)


def _client(environment):
    from exchange.client import ExchangeClient

    client = ExchangeClient()
    client.base_url = environment.base_url
    client.api_key = environment.api_key
    client.api_secret = environment.api_secret
    return client


def _balance(client):
    # `get_balances()` is the project's own wallet read (the same call the
    # go-live runbook proves); `/v2/wallet` answers 404 on this venue.
    payload = client.get_balances() or {}
    rows = payload.get("result") if isinstance(payload, dict) else payload
    return _wallet_available_balance(rows or [])


def _candles(symbol, resolution):
    from market_data.candle_service import CandleService

    return CandleService().load(symbol=symbol, resolution=resolution) or []


_COLLECTOR = None


def _collector():
    """The archive-freshening pass the always-on scanner runs per cycle.

    Built lazily and shared: `FeedCollector` throttles per symbol, so a
    fresh instance on every analysis would refetch the same window and
    sit on the venue's rate limit.
    """
    global _COLLECTOR
    if _COLLECTOR is None:
        from market_data.feed_collection import FeedCollector

        _COLLECTOR = FeedCollector()
    return _COLLECTOR


class StaleArchive(RuntimeError):
    """The newest bar is older than the decision is allowed to be.

    Transient, not fatal: a fetch can be in flight, throttled, or
    failing while the market keeps moving. `--watch` waits it out;
    a single run refuses, because a one-shot run has nothing left to
    wait for.
    """


def _series(symbol, resolution):
    """Archive plus this cycle's fetch, the same shape the scanner decides on."""
    archive = _candles(symbol, resolution)
    try:
        # Never raises; a failure just leaves the archive as-is, and the
        # staleness verdict below still binds.
        _collector().refresh(
            [symbol], max_age_seconds=MAX_BAR_AGE_SECONDS
        )
    except Exception:  # noqa: BLE001 - the age check is the real gate
        pass
    return _collector().rows_for(symbol, resolution, archive)


def check_stale(candles):
    """How old the newest bar is, in seconds.

    An empty series reads as infinite age: the same direction the
    scanner's stale-data guard takes, and the one that keeps a
    long-dead archive from looking like a fresh market.
    """
    if not candles:
        return float("inf")
    newest = 0
    for bar in candles:
        newest = max(newest, int(bar.get("time") or 0))
    if newest == 0:
        return float("inf")
    return time.time() - newest


def _analysis(symbol, mode, balance):
    from app.services.analysis_service import AnalysisService

    service = AnalysisService()
    candles_1m = _series(symbol, "1m")
    if not candles_1m:
        raise SystemExit(f"no 1m candles archived for {symbol}")
    age = check_stale(candles_1m)
    if age > MAX_BAR_AGE_SECONDS:
        raise StaleArchive(
            f"newest 1m bar for {symbol} is {age:.0f}s old "
            f"(budget {MAX_BAR_AGE_SECONDS:.0f}s). Deciding -- let alone "
            "trading -- on a stale archive is how a decision path books "
            "against prices minutes dead. Nothing was sent."
        )
    higher = {}
    for resolution in ("5m", "15m"):
        rows = _series(symbol, resolution)
        higher[resolution] = (
            service.timeframe_summary(rows, resolution, symbol)
            if rows
            else None
        )
    result = service.analyze(
        candles_1m,
        balance=balance,
        position=None,
        timeframe="1m",
        symbol=symbol,
        higher_timeframes=higher,
        trade_mode=mode,
    )
    payload = result.get("automation_payload") or {}
    if not payload:
        from decision.automation_payload import automation_decision

        payload = automation_decision(
            result["analysis"],
            result["decision"],
            (result["decision"].get("trade_candidate") or {}),
            (result.get("price") or 0),
        )
    return result, payload


def _print_ticket(symbol, mode, payload, price, balance):
    spec = get_spec(symbol)
    side = str(payload.get("side") or "").upper()
    entry = float(payload.get("entry") or price or 0.0)
    stop = float(payload.get("stop_loss") or 0.0)
    target = float(payload.get("take_profit") or 0.0)
    lots = 1
    notional = lots * spec.lot_size * entry
    fee = notional * spec.taker_fee_rate * 2 * GST
    stop_pct = abs(entry - stop) / entry * 100 if entry else 0.0

    _say("=" * 70)
    _say("LIVE TICKET — this is a REAL order if you confirm it")
    _say("=" * 70)
    _say(f"  symbol        {symbol}  ({mode})")
    _say(f"  strategy      {payload.get('strategy')}")
    _say(f"  side          {side}")
    _say(f"  lots          {lots}  (lot size {spec.lot_size} "
         f"{spec.contract_unit_currency})")
    _say(f"  entry         {entry:.4f}")
    _say(f"  stop          {stop:.4f}   ({stop_pct:.2f}% away)")
    _say(f"  target        {target:.4f}")
    _say(f"  notional      ${notional:.4f}")
    _say(f"  fee round trip ${fee:.4f}  "
         f"({fee / balance * 100 if balance else 0:.2f}% of wallet)")
    _say(f"  balance       ${balance:.2f}")
    _say(f"  risk if stopped ${abs(entry - stop) * lots * spec.lot_size:.4f}")

    from decision.risk.liquidation import check_entry

    check = check_entry(side, entry, stop, 100.0)
    _say(f"  stop inside liquidation at 100x: "
         f"{'YES' if check.get('passed') else 'NO'}")
    if check.get("liquidation_distance_fraction") is not None:
        _say(f"  liquidation distance at 100x: "
             f"{check['liquidation_distance_fraction'] * 100:.3f}%")
    if not check.get("passed"):
        for reason in check.get("reasons") or []:
            _say(f"    refused: {reason}")
    _say("=" * 70)
    return {
        "side": side,
        "entry": entry,
        "stop": stop,
        "target": target,
        "lots": lots,
        "notional": notional,
        "fee": fee,
        "stop_pct": stop_pct,
        "liquidation_ok": bool(check.get("passed")),
        "liquidation_distance_fraction": check.get(
            "liquidation_distance_fraction"
        ),
    }


def _record(row):
    RECORD_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(RECORD_PATH, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, default=str) + "\n")


def _run_once(symbol, mode, place, tolerate_stale=False):
    """One analysis -> ticket pass.

    Returns 0 when a ticket was printed, 2 when the tick is not
    execution_ready, and 3 when the archive was too stale to decide on.
    The last two both mean "keep waiting" in watch mode.
    """
    _say(f"[live_trade] {datetime.now(timezone.utc).isoformat()} "
         f"{symbol} {mode} "
         f"{'PLACE' if place else 'DRY RUN'}")

    # --- environment -------------------------------------------------
    try:
        environment = resolve_environment("live")
    except ExecutionConfigError as error:
        raise SystemExit(f"REFUSED: {error}")

    if not live_symbol_allowed(symbol):
        raise SystemExit(f"REFUSED: {symbol} is not on the live allowlist")

    client = _client(environment)
    try:
        balance = _balance(client)
    except Exception as error:  # noqa: BLE001
        raise SystemExit(f"REFUSED: could not read the live wallet: {error}")
    _say(f"[live_trade] live wallet available: ${balance:.2f}")
    if balance <= 0:
        raise SystemExit("REFUSED: the live wallet reports no balance")

    # --- decision ----------------------------------------------------
    try:
        result, payload = _analysis(symbol, mode, balance)
    except StaleArchive as error:
        if not tolerate_stale:
            raise SystemExit(f"REFUSED: {error}")
        _say(f"[live_trade] waiting: {error}")
        return 3
    price = float(result.get("price") or 0.0)
    if not payload.get("execution_ready"):
        _say("")
        _say("NOT EXECUTION-READY — no order is possible from this tick.")
        _say(f"  side={payload.get('side')} "
             f"strategy={payload.get('strategy')} "
             f"confidence={payload.get('confidence')}")
        _say("  A live order needs the decision path's own ready flag; "
             "this tool never manufactures one.")
        return 2

    ok, why = scope_permits(symbol, mode, payload.get("strategy"))
    if not ok:
        raise SystemExit(f"REFUSED: {why}")

    ticket = _print_ticket(symbol, mode, payload, price, balance)
    if not ticket["liquidation_ok"]:
        raise SystemExit(
            "REFUSED: the stop is not comfortably inside liquidation at "
            "the 100x ceiling; the liquidation guard vetoes this order."
        )
    if ticket["lots"] > LIVE_MAX_OPEN_LOTS:
        raise SystemExit(
            f"REFUSED: {ticket['lots']} lots exceeds the live opening "
            f"cap of {LIVE_MAX_OPEN_LOTS} lot(s)"
        )

    phrase = ticket_phrase(
        symbol, ticket["side"], ticket["lots"],
        ticket["entry"], ticket["stop"], ticket["target"],
    )
    _say("")
    _say("To send this order, type exactly:")
    _say(f"  {phrase}")
    _say("")

    if not place:
        _say("DRY RUN — nothing sent. Re-run with --place to arm the "
             "confirmation prompt.")
        return 0

    typed = input("> ").strip()
    try:
        authorization = LiveOpeningAuthorization.from_ticket(
            symbol=symbol,
            side=ticket["side"],
            lots=ticket["lots"],
            entry=ticket["entry"],
            stop_loss=ticket["stop"],
            take_profit=ticket["target"],
            trade_mode=mode,
            strategy=payload.get("strategy"),
            confirmation=typed,
        )
    except LiveScopeRefused as error:
        raise SystemExit(f"REFUSED: {error}")

    # --- execution ---------------------------------------------------
    safety = ExecutionSafety(component="tools.live_trade")
    try:
        safety.arm("tools.live_trade --place")
    except ExecutionBlocked as error:
        raise SystemExit(f"REFUSED: {error}")

    manager = OrderManager(safety, env="live", client=client)

    from execution.risk_gate import RiskGate

    gate = RiskGate()
    gate.load_state_from_balance(lambda: balance)
    gate.attach_position_source(open_positions_reader(client))
    gate.refresh_positions()
    manager.attach_risk_gate(gate)

    row = {
        "at": datetime.now(timezone.utc).isoformat(),
        "symbol": symbol,
        "mode": mode,
        "strategy": payload.get("strategy"),
        "confidence": payload.get("confidence"),
        **{k: ticket[k] for k in
           ("side", "lots", "entry", "stop", "target", "notional", "fee")},
        "balance_before": balance,
    }

    entry_result = None
    try:
        entry_result = manager.place_market_order(
            symbol,
            ticket["side"],
            ticket["lots"],
            entry=ticket["entry"],
            stop_loss=ticket["stop"],
            risk_per_trade_pct=0.02,
            live_opening=authorization,
        )
        row["entry_result"] = entry_result
        _say(f"[live_trade] entry sent: {entry_result}")

        bracket = manager.attach_protective_exits(
            symbol,
            entry=ticket["entry"],
            take_profit_price=ticket["target"],
            stop_loss_price=ticket["stop"],
            lots=ticket["lots"],
            side=ticket["side"],
            context={"via": "tools.live_trade"},
        )
        row["bracket"] = bracket
        _say(f"[live_trade] stop + target resting: {bracket}")
    except (OrderRejected, ExecutionError, ExecutionBlocked) as error:
        row["error"] = f"{type(error).__name__}: {error}"
        _say(f"[live_trade] FAILED: {error}")
        if entry_result is not None:
            # An entry that reached the venue without a resting stop is
            # the one state this tool must never leave behind.
            _say("[live_trade] flattening the unprotected entry")
            try:
                row["flatten"] = manager.close_position_market(symbol)
                _say(f"[live_trade] flat: {row['flatten']}")
            except Exception as close_error:  # noqa: BLE001
                row["flatten_error"] = str(close_error)
                _say(f"[live_trade] FLATTEN FAILED: {close_error} — "
                     "close it by hand now")
        _record(row)
        return 1

    try:
        row["balance_after"] = _balance(client)
    except Exception:  # noqa: BLE001
        row["balance_after"] = None
    _record(row)
    _say(f"[live_trade] done. balance_after={row.get('balance_after')}")
    _say(f"[live_trade] receipt: {RECORD_PATH}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", default="XRPUSD")
    parser.add_argument("--mode", default="SWING")
    parser.add_argument("--place", action="store_true",
                        help="send the order after the typed confirmation")
    parser.add_argument("--watch", type=int, default=0, metavar="SECONDS",
                        help="re-analyse every SECONDS until a ready tick "
                             "appears, then print the ticket and stop. "
                             "NEVER places an order -- --place and --watch "
                             "are refused together.")
    args = parser.parse_args(argv)

    symbol = args.symbol.strip().upper()
    mode = args.mode.strip().upper()

    if args.watch > 0 and args.place:
        raise SystemExit(
            "REFUSED: --watch and --place together would make an "
            "unattended order, which is exactly what the per-order "
            "confirmation exists to prevent."
        )

    if args.watch <= 0:
        return _run_once(symbol, mode, args.place)

    _say(f"[live_trade] watching {symbol} {mode} every {args.watch}s "
         f"(analysis only; no order will be sent)")
    while True:
        code = _run_once(symbol, mode, False, tolerate_stale=True)
        if code == 0:
            _say("[live_trade] TICKET READY -- re-run with --place to "
                 "arm the typed confirmation.")
            return 0
        if code not in (2, 3):
            return code
        time.sleep(args.watch)


if __name__ == "__main__":
    raise SystemExit(main())
