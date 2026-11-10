"""Every REAL-money trade, written to its own file under data/live_trades/.

Operator executive order, 2026-10-29: *"note every trade properly and
save it in a folder"* — so a live trade is not a row buried in a shared
ledger, it is a document you can open, read and hand to someone.

Layout
------
    data/live_trades/
      README.md               the schema, written once, kept honest
      index.jsonl             append-only ledger of OPEN / CLOSE / VOID
      trades/<trade_id>.json  one complete record per trade, rewritten
                              in place as the trade progresses
      errors.log              append-only: any write that failed, so a
                              silent journal gap is impossible

`trade_id` is ``LIVE-<UTC stamp>-<SYMBOL>-<SIDE>-<LOTS>``, derived from
the open time, so a re-issued id means the same trade was recorded twice
and is visible rather than hidden.

FAILURE POLICY
--------------
A journal write must never take a live order down with it — but it must
never fail silently either. Every public entry point swallows its own
exception and appends the reason to ``errors.log``, then returns None.
Callers therefore never branch on the journal, and an operator who
wonders whether a trade was written has exactly one file to read.

The journal is a RECORD, not a control: nothing here rejects, sizes or
cancels anything, and it is deliberately in the execution layer rather
than the decision layer, which is forbidden to import execution at all.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from core.paths import PROJECT_ROOT

JOURNAL_DIR = PROJECT_ROOT / "data" / "live_trades"
TRADES_DIR = JOURNAL_DIR / "trades"
INDEX_PATH = JOURNAL_DIR / "index.jsonl"
ERRORS_PATH = JOURNAL_DIR / "errors.log"

_LOCK = threading.Lock()

# Mirrors config/exec_policy.py at the moment of the order. Stored ON the
# trade rather than looked up later, because the cap is an operator number
# that changes (1 -> 10 on 2026-10-29) and a record that re-reads the
# current value rewrites history.
_CAP_KEYS = ("LIVE_MAX_OPEN_LOTS", "LIVE_SYMBOL_ALLOWLIST", "LIVE_ALLOWED")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_folder() -> None:
    """Create the folder tree and its README on first use.

    Idempotent and unconditionally re-asserting TRADES_DIR: returning
    early just because JOURNAL_DIR exists would leave `trades/` missing
    (the first real use after a partial creation), and the write would
    fail into errors.log for the whole life of the journal.
    """
    TRADES_DIR.mkdir(parents=True, exist_ok=True)
    readme = JOURNAL_DIR / "README.md"
    if not readme.exists():
        readme.write_text(_README, encoding="utf-8")


def _fail(where: str, error: BaseException) -> None:
    """Never raise into the caller; always leave a trace."""
    try:
        ensure_folder()
        with open(ERRORS_PATH, "a", encoding="utf-8") as fh:
            fh.write(
                f"{_now()}  {where}: {type(error).__name__}: {error}\n"
            )
    except Exception:  # noqa: BLE001 - the error sink must not error
        pass


def _caps_snapshot() -> dict:
    """The live caps IN FORCE, read once per record."""
    try:
        from config import exec_policy

        out = {}
        for key in _CAP_KEYS:
            value = getattr(exec_policy, key, None)
            out[key] = list(value) if isinstance(value, tuple) else value
        return out
    except Exception as error:  # noqa: BLE001
        _fail("caps_snapshot", error)
        return {}


def make_trade_id(opened_at_utc: str, symbol: str, side: str, lots) -> str:
    stamp = (
        opened_at_utc.replace("-", "").replace(":", "")
        .split(".")[0]
        .replace("+0000", "Z")
    )
    if "T" not in stamp:
        stamp = stamp.replace(" ", "T")
    if not stamp.endswith("Z"):
        stamp += "Z"
    return f"LIVE-{stamp}-{symbol}-{side}-{int(lots)}"


def _write_trade(trade: dict) -> None:
    path = TRADES_DIR / f"{trade['trade_id']}.json"
    tmp = path.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(trade, fh, indent=2, sort_keys=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _append_index(row: dict) -> None:
    ensure_folder()
    with open(INDEX_PATH, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


# ---------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------


def record_note(event: str, detail: dict | None = None) -> None:
    """Append a NOTE row to the live ledger.

    For things the autopilot did or refused WITHOUT opening a trade:
    a halt, a scope refusal, a size that could not fund one lot. The
    whole point of this folder is that "why is there no live trade"
    and "what did the live trade do" are answered by the same file, so
    silence has to be written down too.

    A NOTE carries no trade_id; it is a ledger line, never a trade.
    """

    row = {
        "at": _now(),
        "event": "NOTE",
        "note": str(event),
        "detail": dict(detail or {}),
    }
    try:
        _append_index(row)
    except Exception as error:  # noqa: BLE001 - a note never raises
        _fail("record_note", error)


def record_open(ticket: dict, result: dict) -> str | None:
    """Write a brand-new live trade. Returns its trade_id, or None.

    `ticket` is the reviewed ticket (symbol/side/lots/entry/stop/target/
    mode/strategy/confirmation phrase); `result` is what
    ExecutionSafetyService.place_manual_live_order returns — entry and
    bracket order ids, the quote it was submitted against, and the
    balances in force.
    """
    try:
        ensure_folder()
        opened = _now()
        symbol = str(ticket.get("symbol") or "").strip().upper()
        side = str(ticket.get("side") or "").strip().upper()
        lots = int(ticket.get("lots") or 0)
        trade_id = make_trade_id(opened, symbol, side, lots)

        entry_result = result.get("entry") or {}
        bracket = result.get("bracket") or {}
        trade = {
            "trade_id": trade_id,
            "status": "open",
            "opened_at_utc": opened,
            "closed_at_utc": None,
            "symbol": symbol,
            "trade_mode": str(ticket.get("trade_mode") or "").strip().upper(),
            "strategy": str(ticket.get("strategy") or ""),
            "side": side,
            "lots": lots,
            "entry": float(ticket.get("entry") or 0.0),
            "stop_loss": float(ticket.get("stop_loss") or 0.0),
            "take_profit": float(ticket.get("take_profit") or 0.0),
            "quote_at_submit": result.get("quote_at_submit"),
            "balance_before": result.get("balance_before"),
            "approved_balance": result.get("approved_balance"),
            "entry_order_id": entry_result.get("order_id"),
            "stop_order_id": (bracket.get("stop_loss") or {}).get("order_id"),
            "take_profit_order_id": (
                (bracket.get("take_profit") or {}).get("order_id")
            ),
            "confirmation_phrase": ticket.get("confirmation"),
            "source": "terminal_manual_live_order",
            "caps_in_force": _caps_snapshot(),
            "fills": [],
            "exit": None,
            "realized": None,
            "journal": {"opened_written_at": _now()},
        }
        with _LOCK:
            _write_trade(trade)
            _append_index(
                {
                    "at": opened,
                    "event": "OPEN",
                    "trade_id": trade_id,
                    "symbol": symbol,
                    "trade_mode": trade["trade_mode"],
                    "strategy": trade["strategy"],
                    "side": side,
                    "lots": lots,
                    "entry": trade["entry"],
                    "stop_loss": trade["stop_loss"],
                    "take_profit": trade["take_profit"],
                    "entry_order_id": trade["entry_order_id"],
                }
            )
        return trade_id
    except Exception as error:  # noqa: BLE001
        _fail("record_open", error)
        return None


def record_close(
    trade_id: str | None,
    *,
    symbol: str,
    reason: str,
    price: float | None = None,
    quantity: float | None = None,
    pnl: float | None = None,
    fees: float | None = None,
    closed_at_utc: str | None = None,
    order_id=None,
    note: str | None = None,
) -> dict | None:
    """Close a trade by id — or, failing that, the newest open trade on
    `symbol`, which is the usual case when an exit fills and the caller
    only knows the symbol.

    Returns the closed record, or None if nothing could be matched.
    """
    try:
        ensure_folder()
        closed = closed_at_utc or _now()

        path = None
        if trade_id:
            candidate = TRADES_DIR / f"{trade_id}.json"
            if candidate.exists():
                path = candidate
        if path is None:
            for candidate in sorted(
                TRADES_DIR.glob("*.json"), reverse=True
            ):
                try:
                    row = json.loads(candidate.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    continue
                if (
                    row.get("status") == "open"
                    and row.get("symbol") == str(symbol).upper()
                ):
                    path = candidate
                    break
        if path is None:
            return None

        trade = json.loads(path.read_text(encoding="utf-8"))
        trade["status"] = "closed"
        trade["closed_at_utc"] = closed
        trade["exit"] = {
            "reason": reason,
            "price": price,
            "quantity": quantity,
            "closed_at_utc": closed,
            "order_id": order_id,
            "note": note,
        }
        risk = 0.0
        try:
            entry = float(trade.get("entry") or 0.0)
            stop = float(trade.get("stop_loss") or 0.0)
            lots = float(trade.get("lots") or 0.0)
            if entry and stop and lots:
                risk = abs(entry - stop) * lots
        except (TypeError, ValueError):
            risk = 0.0
        realized = None
        if pnl is not None:
            net = float(pnl) - float(fees or 0.0)
            realized = {
                "gross_pnl": float(pnl),
                "fees": float(fees or 0.0),
                "net_pnl": net,
                "risk_amount": risk,
                "r_multiple": (net / risk) if risk else None,
                "win": bool(net > 0),
            }
        trade["realized"] = realized
        trade.setdefault("journal", {})["closed_written_at"] = _now()

        with _LOCK:
            _write_trade(trade)
            _append_index(
                {
                    "at": closed,
                    "event": "CLOSE",
                    "trade_id": trade["trade_id"],
                    "symbol": trade.get("symbol"),
                    "side": trade.get("side"),
                    "lots": trade.get("lots"),
                    "reason": reason,
                    "price": price,
                    "realized": realized,
                }
            )
        return trade
    except Exception as error:  # noqa: BLE001
        _fail("record_close", error)
        return None


def record_vacate(symbol: str, reason: str, detail: dict | None = None):
    """Note that something happened to `symbol` without a sized close —
    a flatten, a rejection after submission, a manual intervention.

    Always appends to the index even when no trade file matches, because
    an event with no file is still an event an operator must see.
    """
    try:
        ensure_folder()
        row = {
            "at": _now(),
            "event": "NOTE",
            "symbol": str(symbol).upper(),
            "reason": reason,
        }
        if detail:
            row["detail"] = detail
        with _LOCK:
            _append_index(row)
        return row
    except Exception as error:  # noqa: BLE001
        _fail("record_vacate", error)
        return None



def record_trail(
    trade_id: str,
    prior_stop,
    prior_take_profit,
    stop_loss,
    take_profit,
    stop_order_id=None,
    take_profit_order_id=None,
    initial_stop_loss=None,
    price=None,
) -> dict | None:
    """Rewrite an open trade's exits after a trailing move.

    Trailing CANCELS both bracket legs and re-attaches them, so without
    this the trade file would keep naming order ids the venue has already
    forgotten - an operator reading the record would be looking for exits
    that no longer exist. One atomic rewrite updates the levels and the
    ids together, and a TRAIL row goes on the ledger so every move is
    visible in chronological order next to the OPEN it belongs to.

    `initial_stop_loss` is written ONCE and never overwritten: it is the
    anchor every later trail measures from, and an anchor that drifted to
    its own progress would silently turn a trailing stop into a stop that
    chases price downwards.

    Same failure policy as every other journal entry point: never raises,
    returns None with the reason in errors.log.
    """
    try:
        with _LOCK:
            path = TRADES_DIR / f"{trade_id}.json"
            trade = json.loads(path.read_text(encoding="utf-8"))
            if trade.get("status") != "open":
                return None
            trade["stop_loss"] = stop_loss
            trade["take_profit"] = take_profit
            if stop_order_id is not None:
                trade["stop_order_id"] = stop_order_id
            if take_profit_order_id is not None:
                trade["take_profit_order_id"] = take_profit_order_id
            if (
                initial_stop_loss is not None
                and trade.get("initial_stop_loss") is None
            ):
                trade["initial_stop_loss"] = initial_stop_loss
            trade.setdefault("trails", []).append(
                {
                    "at": _now(),
                    "price": price,
                    "stop_loss": stop_loss,
                    "take_profit": take_profit,
                }
            )
            _write_trade(trade)
            _append_index(
                {
                    "at": _now(),
                    "event": "TRAIL",
                    "trade_id": trade_id,
                    "detail": {
                        "prior_stop": prior_stop,
                        "prior_take_profit": prior_take_profit,
                        "stop_loss": stop_loss,
                        "take_profit": take_profit,
                        "stop_order_id": stop_order_id,
                        "take_profit_order_id": take_profit_order_id,
                        "price": price,
                    },
                }
            )
            return trade
    except Exception as error:  # noqa: BLE001 - a journal write never raises
        _fail("record_trail", error)
        return None


def open_trades() -> list[dict]:
    """Every trade file still marked open, newest last."""
    try:
        ensure_folder()
        out = []
        for path in sorted(TRADES_DIR.glob("*.json")):
            try:
                row = json.loads(path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            if row.get("status") == "open":
                out.append(row)
        return out
    except Exception as error:  # noqa: BLE001
        _fail("open_trades", error)
        return []


def closed_trades() -> list[dict]:
    """Every trade file marked closed, newest first.

    The read-side twin of :func:`open_trades`, and the GUI's source for
    real-money closes: the closed-trades panel had no live ledger at all
    until this existed, so a real trade closed and the table stayed
    empty -- the same "it traded but the GUI is blind" gap the operator
    hit in demo (checked 2026-10-30). Newest-first by the close stamp, so
    the panel's top row is always what just happened.
    """
    try:
        ensure_folder()
        out = []
        for path in sorted(TRADES_DIR.glob("*.json")):
            try:
                row = json.loads(path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001 - one bad file, not all of them
                continue
            if row.get("status") == "closed":
                out.append(row)
        out.sort(
            key=lambda row: str(row.get("closed_at_utc") or ""),
            reverse=True,
        )
        return out
    except Exception as error:  # noqa: BLE001 - never raise into the GUI
        _fail("closed_trades", error)
        return []


def summary() -> dict:
    """Counts an operator can quote without opening every file."""
    try:
        ensure_folder()
        trades = []
        for path in sorted(TRADES_DIR.glob("*.json")):
            try:
                trades.append(json.loads(path.read_text(encoding="utf-8")))
            except Exception:  # noqa: BLE001
                continue
        closed = [t for t in trades if t.get("status") == "closed"]
        realized = [t["realized"] for t in closed if t.get("realized")]
        net = sum(r.get("net_pnl") or 0.0 for r in realized)
        wins = sum(1 for r in realized if (r.get("net_pnl") or 0) > 0)
        return {
            "folder": str(JOURNAL_DIR),
            "trades": len(trades),
            "open": len(trades) - len(closed),
            "closed": len(closed),
            "realized_net_pnl": round(net, 8),
            "wins": wins,
            "losses": len(realized) - wins,
            "win_rate_pct": (
                round(100.0 * wins / len(realized), 2) if realized else None
            ),
            "journal_errors": (
                ERRORS_PATH.exists()
                and len(ERRORS_PATH.read_text(encoding="utf-8").splitlines())
                or 0
            ),
        }
    except Exception as error:  # noqa: BLE001
        _fail("summary", error)
        return {}


_README = """# data/live_trades — the real-money trade record

One file per trade, written by `execution/live_journal.py` when a live
order is confirmed, and rewritten in place when it closes.

| path | what |
|---|---|
| `trades/<trade_id>.json` | the whole trade: ticket, ids, caps in force, fills, exit, realized PnL and R |
| `index.jsonl` | append-only ledger: OPEN / CLOSE / NOTE, one JSON row each |
| `errors.log` | every write that failed, with timestamp and reason |

`trade_id` = `LIVE-<UTC stamp>-<SYMBOL>-<SIDE>-<LOTS>`.

## Trade file fields

- `status` — `open` then `closed`
- `opened_at_utc` / `closed_at_utc` — UTC ISO-8601
- `symbol`, `trade_mode`, `strategy`, `side`, `lots`
- `entry`, `stop_loss`, `take_profit` — the reviewed ticket prices
- `quote_at_submit` — the live quote the ticket was checked against
  (rejected if more than one venue tick away)
- `balance_before`, `approved_balance` — venue balance and the
  operator-approved allocation actually used for sizing
- `entry_order_id`, `stop_order_id`, `take_profit_order_id`
- `confirmation_phrase` — the exact phrase that authorised this order
- `caps_in_force` — `LIVE_MAX_OPEN_LOTS`, `LIVE_SYMBOL_ALLOWLIST`,
  `LIVE_ALLOWED` **as they were when the order was placed**. Snapshotted
  so a later cap change cannot rewrite what was true then.
- `fills[]` — fill rows as the venue reports them
- `exit` — reason, price, quantity, order id
- `realized` — `gross_pnl`, `fees`, `net_pnl`, `risk_amount`,
  `r_multiple`, `win`

## Rules

1. The journal is a record, never a control — nothing here sizes,
   rejects or cancels.
2. A failed write is appended to `errors.log`, never raised, never
   swallowed without trace.
3. `caps_in_force` is written once and never re-read from config.
"""

__all__ = [
    "ERRORS_PATH",
    "INDEX_PATH",
    "JOURNAL_DIR",
    "TRADES_DIR",
    "ensure_folder",
    "make_trade_id",
    "open_trades",
    "record_close",
    "record_open",
    "record_trail",
    "record_vacate",
    "summary",
]
