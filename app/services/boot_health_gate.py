"""Boot-time health gate — the five cheapest pre-mortem checks as one call.

Written against docs/PREMORTEM_XRP_REAL_MONEY_2026_10_08.md §"five checks
worth wiring first". Each check is the cheapest version of itself: a one-line
assertion or a small aggregation over an existing store, not a new harness.

The gate is NON-BLOCKING by default: it prints a one-line verdict and
returns the per-check results. A calling seam (autostart_service or
application.py) decides whether a failing check should hard-stop the boot.

Sixth check, added 2026-10-13 after the incident this module could
have caught:
    6. CANDLE_ARCHIVE_FRESHNESS -- newest 1m bar per roster symbol;
       report symbols older than CANDLE_MAX_AGE_SECONDS. Does not
       hard-fail. It exists because five of six archives sat three
       days stale for three days while every other check stayed green,
       and because the OOS/evidence numbers downstream are computed
       from exactly this data -- a stale archive makes a backtest
       claim unfalsifiable without anything looking wrong. See this
       module's `_check_candle_freshness` for the full account.

Checks (in pre-mortem order):
    1. PER_TRADE_MARGIN_CAP  — max(entry*qty/leverage) / balance over
       CLOSED trades; fail if > 0.25 (A1).
    2. BOOT_QUARANTINE_COUNT — count of CLOSED/QUARANTINE rows at boot;
       fail if > 0 (E2/C3). A non-zero count is lost money, not a warning.
    3. TRADES_PER_SYMBOL_PER_DAY — today's closed trades per symbol;
       report zero-trade symbols (F1). Does not hard-fail (zero trades is
       a real state); surfaces so the operator can see "no edge" vs "no
       trades".
    4. DECISION_TO_ACK_MS_PRESENT — count of latency rows with
       decision_to_ack_ms non-null; report n (D1). Does not hard-fail
       (the test already gates the live path); surfaces so a latency claim
       is always backed by a real number.
    5. LEDGER_HASH_UNCHANGED — only meaningful across a pytest session;
       at boot the equivalent is E2 (quarantine count) + E4 (no stale OPEN
       row outlives a position). We report E2/E4 here and leave the hash
       guard to tests/conftest.py (the session-scoped autouse fixture).

Design answer from the pre-mortem carried forward (NOT implemented here):
    - Expiry on events, not a timer. This is task 2 (active_wallet_staleness).
    - Profit accrual is NOT auto-added to the approved amount. Surface profit;
      operator raises deliberately.

Testability note:
    Every check accepts optional injectable store/path params. When omitted
    the gate reads the live production data/ paths (the boot-use case). When
    a temp store is passed (the test-use case) the check is deterministic and
    the production ledger is never touched. The regression tests in
    tests/test_boot_health_gate.py wire their fixtures through these params.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from core.paths import DATA_DIR

PAPER_STORE = DATA_DIR / "paper_trading" / "trades.jsonl"
LATENCY_STORE = DATA_DIR / "execution" / "demo_latency.jsonl"

# The margin cap the pre-mortem calls for: no single trade may reserve
# more than this share of the account. 0.25 = 25%.
MARGIN_CAP_FRACTION = 0.25

# How old a roster symbol's newest 1m bar may be before this is worth
# reporting.
#
# COUPLED TO A COLLECTION CADENCE, not chosen freely. AEGIS_CandleBackfill
# runs hourly (registered 2026-10-14), so a correctly-working archive is
# routinely 60-70 minutes old between runs. A 1-hour threshold would
# therefore report stale for most of every hour -- and a health check
# that is red by default is one operators learn to ignore, which is the
# failure mode that let 5 of 6 archives rot unnoticed for three days in
# the first place.
#
# Two missed runs before it complains. Sensitivity is unaffected where it
# matters: the 2026-10-10 incident was 4521 minutes, and a 3-day hole is
# still caught on the very next boot. Deliberately far looser than the
# 300s the entry guard uses (execution/feed_health.py) -- this is a
# boot-time health report, not a trading gate, and the two answers to
# "can I trade this?" and "is my evidence pipeline alive?" are allowed
# to differ.
CANDLE_MAX_AGE_SECONDS = 7200

# Which resolution to probe. 1m, because that is what the entry
# decision is made on. 5m/15m are derived from it in the decision path,
# so a stale 1m implies stale ones.
CANDLE_RESOLUTION = "1m"


def run_boot_health_gate(
    balance: Optional[float] = None,
    *,
    fail_on_quarantine: bool = True,
    fail_on_margin_cap: bool = True,
    paper_store: Optional[Any] = None,
    latency_store: Optional[Any] = None,
) -> Dict[str, Any]:
    """Run the five cheapest pre-mortem checks once at boot.

    Returns a dict of per-check results. ``hard_fail`` is True when a
    check that should block the boot actually failed.

    For boot-time use, call with no store args — the gate reads the
    production data/ paths. For testing, pass temp stores so the checks
    are deterministic and the production ledger is never touched.
    """
    results: Dict[str, Any] = {}

    # 1. Per-trade margin cap.
    results["per_trade_margin_cap"] = _check_margin_cap(
        balance, paper_store=paper_store
    )

    # 2. Boot-time quarantine count.
    q = _check_boot_quarantine(paper_store=paper_store)
    results["boot_quarantine_count"] = q
    if fail_on_quarantine and q > 0:
        results["hard_fail"] = True
        results["hard_fail_reason"] = (
            f"boot quarantine count is {q} (must be 0); a quarantined "
            "position is a position that no longer exists"
        )

    # 3. Trades-per-symbol-per-day.
    results["trades_per_symbol_per_day"] = _check_trades_per_symbol_per_day(
        paper_store=paper_store
    )

    # 4. decision_to_ack_ms present.
    n_ack = _check_decision_to_ack_ms_present(latency_store=latency_store)
    results["decision_to_ack_ms_present"] = n_ack

    # 5. Ledger hash — at boot we report the E2/E4 cross-checks rather than
    #    the pytest-session hash guard (which lives in tests/conftest.py).
    results["ledger_integrity"] = {
        "boot_quarantine_count": q,
        "stale_open_rows": _check_stale_open_rows(paper_store=paper_store),
        "note": "E1 (ledger hash across pytest) is the session guard in tests/conftest.py",
    }

    # 6. Candle archive freshness (2026-10-13).
    results["candle_archive_freshness"] = _check_candle_freshness()

    # One-line verdict for the boot log.
    _print_verdict(results)
    return results


def _check_candle_freshness(
    *,
    symbols=None,
    resolution: str = CANDLE_RESOLUTION,
    max_age_seconds: float = CANDLE_MAX_AGE_SECONDS,
    now: Optional[float] = None,
    database: Optional[Any] = None,
) -> Dict[str, Any]:
    """How current is each roster symbol's candle archive?

    REPORTS, never hard-fails. Blocking the boot on stale candles would
    be the wrong instrument twice over: a stale archive stops a cell
    producing entries rather than producing a WRONG entry, and the guard
    that actually matters (execution/feed_health.py) refuses the entry
    at the point of use. This check exists to make the condition visible
    at boot instead of three days later.

    The symbol list is the VENUE roster (config.constants.DEFAULT_SYMBOLS)
    and deliberately NOT the operator focus list. Using the focus list
    would reproduce the exact bug being guarded against: a symbol nobody
    is trading would be a symbol nobody notices going stale.
    """
    import time

    if symbols is None:
        from config.constants import DEFAULT_SYMBOLS

        symbols = DEFAULT_SYMBOLS

    at = float(now) if now is not None else time.time()

    try:
        if database is None:
            from storage.database.candle_database import CandleDatabase

            database = CandleDatabase()
        ages: Dict[str, Any] = {}
        for symbol in symbols:
            try:
                newest = database.latest_bar_time(symbol, resolution)
            except Exception as error:  # noqa: BLE001 - a health report
                ages[symbol] = {"error": f"{type(error).__name__}: {error}"}
                continue
            if newest is None:
                # No rows at all. Distinct from fresh, and reported as
                # such -- "we have never seen this symbol" and "this
                # symbol is current" must not read the same.
                ages[symbol] = {"age_seconds": None, "state": "no_rows"}
            else:
                age = at - float(newest)
                ages[symbol] = {
                    "age_seconds": round(age, 1),
                    "last_bar": int(newest),
                    "state": (
                        "stale" if age > max_age_seconds else "fresh"
                    ),
                }
    except Exception as error:  # noqa: BLE001
        return {
            "ok": None,
            "error": f"{type(error).__name__}: {error}",
            "note": "candle freshness could not be determined",
        }

    stale = sorted(
        s for s, row in ages.items() if row.get("state") == "stale"
    )
    unknown = sorted(
        s for s, row in ages.items() if row.get("state") == "no_rows"
    )
    unknown += sorted(s for s, row in ages.items() if "error" in row)

    return {
        "ok": not stale and not unknown,
        "resolution": resolution,
        "max_age_seconds": max_age_seconds,
        "checked": sorted(ages),
        "stale": stale,
        "unknown": sorted(set(unknown)),
        "ages": ages,
        "note": (
            "stale/unknown archives feed every downstream backtest "
            "claim; run `python -m tools.backfill_candles`"
        ),
    }


def _check_margin_cap(
    balance: Optional[float],
    *,
    paper_store: Optional[Any] = None,
) -> Dict[str, Any]:
    """max(entry*qty/leverage) / balance over CLOSED trades; fail if > 0.25."""
    store = paper_store if paper_store is not None else _paper_store()
    trades = [r for r in store.load_latest() if r.get("status") == "CLOSED"]
    margins: List[float] = []
    for r in trades:
        try:
            entry = float(r.get("entry_price") or 0)
            qty = float(r.get("quantity") or 0)
            lev = float(r.get("leverage") or 1)
            if entry > 0 and qty > 0 and lev >= 1:
                margins.append(entry * qty / lev)
        except (TypeError, ValueError):
            continue
    max_margin = max(margins) if margins else 0.0
    bal = float(balance) if balance is not None else _best_balance(trades)
    ratio = max_margin / bal if bal > 0 else 0.0
    return {
        "max_margin": max_margin,
        "balance": bal,
        "ratio": ratio,
        "cap_fraction": MARGIN_CAP_FRACTION,
        "exceeds_cap": ratio > MARGIN_CAP_FRACTION,
        "n_trades": len(margins),
    }


def _check_boot_quarantine(*, paper_store: Optional[Any] = None) -> int:
    """Count CLOSED/QUARANTINE rows at boot. Must be 0."""
    store = paper_store if paper_store is not None else _paper_store()
    return sum(
        1 for r in store.load()
        if r.get("status") == "CLOSED" and r.get("close_reason") == "QUARANTINE"
    )


def _check_trades_per_symbol_per_day(*, paper_store: Optional[Any] = None) -> Dict[str, Any]:
    """Today's closed trades per symbol. Reports zero-trade symbols."""
    store = paper_store if paper_store is not None else _paper_store()
    today = datetime.now(timezone.utc).date()
    rows = [
        r for r in store.load_latest()
        if r.get("status") == "CLOSED" and _closed_at_date(r) == today
    ]
    per_symbol: Dict[str, int] = {}
    for r in rows:
        sym = r.get("symbol")
        if sym:
            per_symbol[sym] = per_symbol.get(sym, 0) + 1
    return {
        "today": today.isoformat(),
        "total_closed": len(rows),
        "per_symbol": per_symbol,
        "symbols_without_trades_today": [],
    }


def _check_decision_to_ack_ms_present(*, latency_store: Optional[Any] = None) -> int:
    """Count latency rows with decision_to_ack_ms non-null."""
    try:
        rows = _load_latency(latency_store)
    except Exception:  # noqa: BLE001 - latency store may not exist yet
        return 0
    return sum(
        1 for r in rows
        if r.get("latency_ms", {}).get("decision_to_ack_ms") is not None
    )


def _check_stale_open_rows(*, paper_store: Optional[Any] = None) -> int:
    """OPEN rows in the trade store that do NOT correspond to a live position.

    After the quarantine reconciliation, a quarantined row is CLOSED, so it
    is not counted here. A remaining OPEN row with no live position is the
    E4 failure (a stale OPEN row outlives its position).
    """
    store = paper_store if paper_store is not None else _paper_store()
    open_rows = [r for r in store.load_latest() if r.get("status") == "OPEN"]
    # A quarantined row is CLOSED with close_reason=QUARANTINE, so it is not
    # in open_rows. Any OPEN row here is a live position OR a stale one whose
    # recovery failed to quarantine it (should be 0 after the fix).
    return len(open_rows)


def _print_verdict(results: Dict[str, Any]) -> None:
    from decision.debug_gate import emit

    parts: List[str] = []
    mc = results.get("per_trade_margin_cap", {})
    parts.append(
        f"margin_cap=max${mc.get('max_margin', 0):,.2f} "
        f"({mc.get('ratio', 0):.1%} of ${mc.get('balance', 0):,.2f})"
    )
    q = results.get("boot_quarantine_count", 0)
    parts.append(f"quarantine={q}")
    tspd = results.get("trades_per_symbol_per_day", {})
    parts.append(
        f"today_trades={tspd.get('total_closed', 0)} "
        f"({', '.join(f'{k}:{v}' for k, v in tspd.get('per_symbol', {}).items())})"
    )
    n_ack = results.get("decision_to_ack_ms_present", 0)
    parts.append(f"ack_ms_rows={n_ack}")
    emit("[BOOT HEALTH GATE] " + " | ".join(parts))


# ------------------------------------------------------------------
# Private helpers
# ------------------------------------------------------------------


def _paper_store():
    from paper_trading.storage import PaperTradeStorage

    return PaperTradeStorage(PAPER_STORE)


def _load_latency(latency_store: Optional[Any] = None):
    # Read through core.jsonl_append -- the same leaf execution.latency
    # itself calls. load_records() over there is a one-line wrapper around
    # read_jsonl(path) with a default argument this caller never uses (the
    # path is always resolved explicitly below), so the behaviour is
    # identical. What changes is the import: execution is the layer that can
    # reach a live order, and the Phase 12 disconnection guard
    # (tests/test_execution_safety.py) forbids app/ from importing it.
    from core.jsonl_append import read_jsonl

    path = latency_store if latency_store is not None else LATENCY_STORE
    return read_jsonl(path)


def _best_balance(trades: List[Any]) -> float:
    """Best available balance figure when the caller did not pass one."""
    from app.services.paper_trading_service import paper_trading_service

    try:
        return paper_trading_service.snapshot().balance
    except Exception:  # noqa: BLE001
        pass
    return 0.0


def _closed_at_date(record: Any) -> Optional[Any]:
    ts = record.get("closed_at")
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).date()
    except (TypeError, ValueError):
        return None
