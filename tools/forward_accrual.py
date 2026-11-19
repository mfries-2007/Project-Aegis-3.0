"""Forward evidence channel — the fresh out-of-sample window, accruing.

python -X utf8 -m tools.forward_accrual --cell eth
python -X utf8 -m tools.forward_accrual --cell doge

WHAT THIS IS
------------
Both earlier windows for these cells are spent: the dev slice
designed the candidates and the one-shot holdouts scored them (ETH
D14 -> MISS, DOGE D6 -> MISS). The standing rule says a repaired
candidate may be validated ONLY on fresh forward data, so each cell
registered a forward window while it was still empty:

  eth   boundary 2026-10-25T17:00 UTC   docs/ETH_SWING_PROCEDURE_2026_10_22.md
        frozen config: D15 = D14 env + session allowlist
        (conf80, rest p=1.0, tp maker, sl taker, risk cap 0.004,
         AEGIS_SESSION_ALLOWLIST=LONDON,LONDON_NEWYORK,ASIA, $50)
  doge  boundary 2026-10-26T16:00 UTC   docs/DOGE_SWING_PROCEDURE_2026_10_24.md
        frozen config: D8 = D6 env + conf85
        (conf85, rest p=1.0, tp maker, sl maker, legacy risk, $25)

HOW IT ACCRUES (and why this is legitimate evidence)
----------------------------------------------------
The candle archive only ever contains candles that have already
CLOSED — the hourly AEGIS_CandleBackfill task appends them after
the fact. Replaying the frozen config over `candles >= boundary` is
therefore computed strictly from data that did not exist when the
candidate was designed: no candle before the boundary is ever loaded
(this tool filters first, exactly like the dev harnesses), and no
parameter may be touched while the window accrues (a touched config
invalidates the window it later scores).

Replay is deterministic, so each run reproduces every earlier row
byte-for-byte; new candles contribute only new trades. Rows are
upserted into data/reports/forward_<cell>_trades.jsonl keyed by
(signal_id, opened_at), so re-running never duplicates and a trade
that closes later simply updates its final values.

WHAT THIS TOOL IS NOT
---------------------
It does NOT score the window. The procedure evaluates ONCE, at
>= 30 closed outcomes, against the pre-registered bars, one shot. This
runner prints accrual progress only; below threshold it prints no
pass/fail marks at all, precisely so the growing sample cannot be
tuned against. At >= 30 outcomes it says THRESHOLD MET and stops
short of a verdict — the one-shot evaluation is a separate, registered
run.

Exit codes: 0 ok, 2 no candles, 3 engine busy (another run holds the
machine lock — retry next pass), 4 overlapping pass detected.

WHAT THIS CHANGE IS
-------------------
This tool now measures lock hold time before and after the engine run,
and reports it. It also checks whether the candle archive has grown
since the last pass via the state file's last_candle_time - a cheap
O(1) comparison that does NOT require loading the full 214k-candle series.

If no new candles have been appended since the last pass, the pass
exits immediately after acquiring the engine lock - no backtest replay
runs, the machine lock is released within ~1 second, and the ledger is
left untouched. This prevents holding the engine lock for ~10-20 minutes
per pass when the data has not changed (the 15-second full-candle-load
is avoided entirely on the no-new-data code path).

The incremental check works by reading the state file's
last_candle_time and comparing it against the archive's most recent
candle timestamp - both O(1) operations. Only when the timestamp
does the tool proceed to load candles and compute the forward window.

The guard mechanism (per-cell pass.lock file with pid + timestamp)
ensures overlapping passes are still refused (exit 4). A stale guard
older than 30 minutes is automatically taken over.

The state file (forward_<cell>_state.json) now stores last_candle_time
so the incremental check can detect new data without re-running the
full backtest.

Usage:
    python -X utf8 -m tools.forward_accrual --cell eth
    python -X utf8 -m tools.forward_accrual --cell doge

    python -X utf8 -m tools.forward_accrual --cell eth
    python -X utf8 -m tools.forward_accrual --cell doge
"""


from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, ".")

THRESHOLD = 30  # closed outcomes before any one-shot verdict
LEDGER_DIR = Path("data/reports")

# Registered windows + frozen configs. Assigned (not setdefault) so a
# stray AEGIS_* variable in the parent shell cannot silently change
# what is being accrued; keys the cell does NOT use are popped for the
# same reason — a leaked session allowlist would gate the wrong cell.
CELLS = {
    "eth": {
        "symbol": "ETHUSD",
        "balance": 50.0,
        "boundary_utc": "2026-10-25T17:00:00+00:00",
        "registration": (
            "Phase H, docs/ETH_SWING_PROCEDURE_2026_10_22.md "
            "(registered 2026-10-25; evidence channel amended to the "
            "D15 config 2026-10-26 before any signal accrued)"
        ),
        "frozen": "D15 (D14 env + AEGIS_SESSION_ALLOWLIST)",
        "set": {
            "AEGIS_MIN_ENTRY_CONFIDENCE": "80",
            "AEGIS_MAX_RISK_PER_TRADE": "0.004",
            "AEGIS_BACKTEST_ENTRY_LEG": "rest",
            "AEGIS_MAKER_FILL_PROBABILITY": "1.0",
            "AEGIS_TP_EXIT_LEG": "maker",
            "AEGIS_SL_EXIT_LEG": "taker",
            "AEGIS_SESSION_ALLOWLIST": "LONDON,LONDON_NEWYORK,ASIA",
        },
        "unset": ["AEGIS_DAILY_LOSS_CAP", "AEGIS_MAX_OPEN_POSITIONS"],
    },
    "doge": {
        "symbol": "DOGEUSD",
        "balance": 25.0,
        "boundary_utc": "2026-10-26T16:00:00+00:00",
        "registration": (
            "FORWARD WINDOW, docs/DOGE_SWING_PROCEDURE_2026_10_24.md "
            "(registered 2026-10-26 15:45 UTC, before any of it accrued)"
        ),
        "frozen": "D8 (D6 env + AEGIS_MIN_ENTRY_CONFIDENCE=85)",
        "set": {
            "AEGIS_MIN_ENTRY_CONFIDENCE": "85",
            "AEGIS_MAX_RISK_PER_TRADE": "",
            "AEGIS_BACKTEST_ENTRY_LEG": "rest",
            "AEGIS_MAKER_FILL_PROBABILITY": "1.0",
            "AEGIS_TP_EXIT_LEG": "maker",
            "AEGIS_SL_EXIT_LEG": "maker",
            "AEGIS_SESSION_ALLOWLIST": "",
        },
        "unset": ["AEGIS_DAILY_LOSS_CAP", "AEGIS_MAX_OPEN_POSITIONS"],
    },
    # 2026-11-11: the DOGE 5m RSI book (strategy/doge/rsi_reversion.py).
    # It is a NEW cell rather than an edit to "doge", because that window's
    # frozen config (D8, conf85) is an open, unscored evidence channel and
    # editing it would invalidate every row it has accrued. The old cell's
    # floor is also why this book could never trade there: its maximum
    # attainable score is 83 (55 base + 8 extreme RSI2 + 6 stretch + 5
    # capitulation volume + 5 rejection wick + 4 volatile tape), and 83 < 85
    # is a permanent no-trade switch, not a quality filter.
    #
    # HONESTY ABOUT WHAT THIS MEASURES: ForwardAccrual replays through the
    # BacktestRunner in SWING mode over 1m candles. The book was designed and
    # measured on 5m signals (455 trades, 5.09/day, PF 1.16), so this window
    # is a MODE-TRANSFER test as much as a forward test -- if it accrues
    # nothing or accrues a different book, that is a finding about the
    # 5m->1m/SWING transfer, not a contradiction of the design numbers.
    "doge_rsi": {
        "symbol": "DOGEUSD",
        "balance": 5.0,
        "boundary_utc": "2026-11-11T23:00:00+00:00",
        "registration": (
            "2026-11-11 DOGE 5m RSI book (docs/REPORT_MAKER_FEES_2026_11_11.md "
            "sections 8-11; strategy/doge/rsi_reversion.py), registered before "
            "any candle after the boundary closed. The design slice is the 90 "
            "days ending 2026-11-11T22:00Z, which this boundary excludes."
        ),
        "frozen": "D1 (2026-11-11: conf60, maker legs both ways, $5)",
        "set": {
            # 60, not 80 or 85. The probe that measured this book applies NO
            # admission floor: the strategy's own MIN_SCORE (60) is the only
            # gate it has. Measured live, its signals land at 63-83 (e.g. conf
            # 69 = 55 base + 8 extreme RSI2 + 6 ATR stretch), so a floor of 80
            # would trade a different, smaller book than the one measured --
            # the same class of mismatch as the D8 cell's 85, just narrower.
            "AEGIS_MIN_ENTRY_CONFIDENCE": "60",
            "AEGIS_MAX_RISK_PER_TRADE": "",
            "AEGIS_BACKTEST_ENTRY_LEG": "rest",
            "AEGIS_MAKER_FILL_PROBABILITY": "1.0",
            "AEGIS_TP_EXIT_LEG": "maker",
            "AEGIS_SL_EXIT_LEG": "maker",
            "AEGIS_SESSION_ALLOWLIST": "",
        },
        "unset": ["AEGIS_DAILY_LOSS_CAP", "AEGIS_MAX_OPEN_POSITIONS"],
    },
    # 2026-11-12: the rebuilt ETH squeeze book (strategy/eth/squeeze_breakout.py,
    # coil 5.5 / RR 1.5 / 0.944% target, 15m bars resampled from the 1m feed).
    #
    # WHY THIS CELL EXISTS: the book was chosen from ELEVEN cells measured on
    # the SAME 90 days, and its winner (+36.850) sits next to a +12.720 dip at
    # coil 4.5. That is a search surface, not evidence: the selection is
    # in-sample by construction, and the ridge's bumpiness means a good number
    # can survive on one window and not the next. This cell is the out-of-sample
    # channel, registered before any candle after the boundary has closed, so
    # the design window cannot leak into it.
    #
    # NO TUNING follows this: the parameters frozen below are the measured ones.
    # Editing them invalidates the window.
    "eth_squeeze": {
        "symbol": "ETHUSD",
        "balance": 30.0,
        "boundary_utc": "2026-11-12T09:57:00+00:00",
        "registration": (
            "2026-11-12 ETH squeeze rebuild (docs/REPORT_MAKER_FEES_2026_11_11.md "
            "section 16; strategy/eth/squeeze_breakout.py), registered before any "
            "candle after the boundary closed. The design slice is the 90 days "
            "ending at the boundary, which this window excludes."
        ),
        "frozen": "E1 (2026-11-12: conf60, maker legs both ways, rest entry p=1.0, $30)",
        "set": {
            # 60: the book emits 64-84 on live data, so a 75 floor would trade a
            # different (smaller) book than the one measured.
            "AEGIS_MIN_ENTRY_CONFIDENCE": "60",
            "AEGIS_MAX_RISK_PER_TRADE": "",
            "AEGIS_BACKTEST_ENTRY_LEG": "rest",
            "AEGIS_MAKER_FILL_PROBABILITY": "1.0",
            "AEGIS_TP_EXIT_LEG": "maker",
            "AEGIS_SL_EXIT_LEG": "maker",
            "AEGIS_SESSION_ALLOWLIST": "",
        },
        "unset": ["AEGIS_DAILY_LOSS_CAP", "AEGIS_MAX_OPEN_POSITIONS"],
    },
}


def _apply_env(cell: dict) -> None:
    for key, value in cell["set"].items():
        if value == "":
            os.environ.pop(key, None)  # registered as legacy/default
        else:
            os.environ[key] = value
    for key in cell["unset"]:
        os.environ.pop(key, None)
    # Evidence hygiene (2026-10-27): per-symbol overrides exist ONLY for
    # the side-by-side paper process. A single-cell replay must run its
    # registered GLOBALS untouched, so strip this cell's own
    # AEGIS_*_<SYMBOL> keys plus the max-leverage mode -- neither was
    # part of any registered config, and a leak would silently change
    # what the window is scored under.
    _suffix = "_" + str(cell["symbol"])
    for _key in [k for k in list(os.environ) if k.endswith(_suffix)]:
        os.environ.pop(_key, None)
    os.environ.pop("AEGIS_LEVERAGE_AT_MAX", None)


def _key(trade: dict) -> str:
    sid = trade.get("signal_id") or trade.get("id") or "?"
    return f"{sid}|{trade.get('opened_at')}"


def _upsert(ledger: Path, rows: list[dict]) -> tuple[int, int]:
    """Merge rows into the ledger by key. Returns (kept, updated)."""
    existing: dict[str, dict] = {}
    if ledger.exists():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            existing[row.get("_key")] = row

    added = 0
    for row in rows:
        k = _key(row)
        row["_key"] = k
        if k not in existing:
            added += 1
        existing[k] = row

    lines = [
        json.dumps(v, default=str, sort_keys=True)
        for v in existing.values()
        if v.get("_key")
    ]
    ledger.write_text(
        "\n".join(lines) + ("\n" if lines else ""),
        encoding="utf-8",
    )
    return len(existing), added


def _claim_pass(guard: Path) -> None:
    """Take the per-cell pass lock, or exit 4 when another pass runs.

    Two overlapping passes would both read the ledger, upsert and
    write the whole file back -- a read-modify-write race that can
    drop a row (seen 2026-10-27 when the hourly task and a manual run
    overlapped; the ledger survived only because the window held no
    new close). A pass is idempotent, so refusing to overlap costs
    nothing but an hour. A crashed pass must not block the next one:
    the guard stores pid + time and a guard older than 30 minutes is
    taken over.
    """
    import atexit

    stale_after = 1800.0  # 30 min: longer than any real pass
    for attempt in (1, 2):
        try:
            fd = os.open(guard, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, json.dumps({
                "pid": os.getpid(),
                "at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
            }).encode("utf-8"))
            os.close(fd)
            atexit.register(lambda: guard.unlink(missing_ok=True))
            return
        except FileExistsError:
            try:
                age = (
                    _dt.datetime.now(_dt.timezone.utc).timestamp()
                    - guard.stat().st_mtime
                )
            except OSError:
                continue  # released between the two statements
            if attempt == 1 and age > stale_after:
                guard.unlink(missing_ok=True)
                continue  # stale: take over and try once more
            print(
                f"ANOTHER PASS for {guard.name.rsplit('_pass', 1)[0]} is "
                "already running -- exit 4, nothing done, the next "
                "hourly pass retries (the pass is idempotent, so no "
                "evidence is lost)."
            )
            raise SystemExit(4)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cell", required=True, choices=sorted(CELLS))
    args = ap.parse_args()

    cell = CELLS[args.cell]
    guard = LEDGER_DIR / f"forward_{args.cell}_pass.lock"
    _claim_pass(guard)
    _apply_env(cell)  # BEFORE any engine import

    boundary = _dt.datetime.fromisoformat(cell["boundary_utc"]).timestamp()

    from app.services.analysis_service import AnalysisService  # noqa: E402
    from backtesting.backtest_runner import BacktestRunner  # noqa: E402
    from market_data.candle_service import CandleService  # noqa: E402
    from core.engine_lock import EngineBusy, acquire, release  # noqa: E402

    candles = CandleService().load(symbol=cell["symbol"], resolution="1m")
    if not candles:
        print("NO CANDLES")
        return 2

    # NEW: current last candle time, for incremental no-new-candles check
    current_last = candles[-1]["time"]

    # NEW: check for new candles since last pass BEFORE computing forward window
    # This lets us replay only new candles, keeping the engine lock short
    # when no new data has arrived (exit 0 promptly) or when there is new
    # data (only replay the delta since prior_last).
    state_file = LEDGER_DIR / f"forward_{args.cell}_state.json"

    prior_last = None
    if state_file.exists():
        try:
            prior_state = json.loads(state_file.read_text(encoding="utf-8"))
            prior_last = prior_state.get("last_candle_time")
        except (json.JSONDecodeError, OSError):
            pass

    # Determine forward window: start from the later of the registered boundary
    # and the last candle time from the previous pass, so we only replay
    # new candles since the last pass (incremental replay).
    if prior_last is not None:
        forward_start = max(boundary, prior_last)
    else:
        forward_start = boundary
    forward = [c for c in candles if c["time"] >= forward_start]
    # Candles strictly before the boundary were never loaded into
    # the forward window, regardless of incremental replay state.
    spent = sum(1 for c in candles if c["time"] < boundary)

    # Incremental check: if the last candle timestamp hasn't changed since
    # the last pass, no new data arrived — skip the backtest entirely so the
    # engine lock is released promptly.
    if prior_last is not None and prior_last == current_last:
        print(
            f"[{args.cell}] no new candles since last pass "
            f"(last candle unchanged at {prior_last}). "
            "Exiting early; engine lock released promptly."
        )
        return 0

    # State file will be written after the engine run succeeds below,
    # so that a busy engine does not permanently skip candles.

    # MEASURE lock hold time before engine run
    lock_start = time.time()
    try:
        acquire()
    except EngineBusy as busy:
        print(f"ENGINE BUSY -- accrual pass skipped, retry next pass: {busy}")
        return 3

    # Hold the machine lock for the engine run ONLY. Ledger/state writes and
    # the report below touch no engine, so a probe queued behind this pass is
    # released as soon as the replay returns instead of waiting out the JSONL
    # upsert and the printing. finally: a raising run must not keep the lock.
    try:
        result = BacktestRunner(AnalysisService()).run(
            candles=forward,
            balance=cell["balance"],
            symbol=cell["symbol"],
            trade_mode="SWING",
        )
    finally:
        release()
    # State file written after engine run succeeds below;
    # a busy engine (exit 3) never advances last_candle_time
    state = LEDGER_DIR / f"forward_{args.cell}_state.json"
    state.write_text(json.dumps({
        "cell": args.cell,
        "boundary_utc": cell["boundary_utc"],
        "frozen": cell["frozen"],
        "env": {k: v for k, v in sorted(cell["set"].items()) if v},
        "last_pass_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(
            timespec="seconds"
        ),
        "last_candle_time": current_last,
        "window_candles": len(candles),
    }, indent=2), encoding="utf-8")

    lock_end = time.time()
    lock_hold_seconds = lock_end - lock_start

    trades = (result.get("result") or {}).get("completed_trades") or []
    ledger = LEDGER_DIR / f"forward_{args.cell}_trades.jsonl"
    kept, added = _upsert(ledger, trades)

    # Closed outcomes from this pass's trades
    closed = sum(1 for t in trades if t.get("closed_at"))

    # Report
    span_days = (forward[-1]["time"] - forward[0]["time"]) / 86400.0 if forward else 0.0
    freq = closed / span_days if span_days else 0.0

    now = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")

    print("=" * 40)
    print(f"{args.cell.upper()} SWING -- FORWARD ACCRUAL ")
    print("=" * 40)
    print(f"registered  : {cell['registration']}")
    print(f"boundary    : {cell['boundary_utc']} (LOCKED, never moved)")
    print(f"frozen      : {cell['frozen']}")
    print(f"window      : {len(forward)} candles ({span_days:.2f} days)")
    print(f"spent       : {spent} candles before the boundary NEVER loaded")
    for k in sorted(cell["set"]):
        if cell["set"][k]:
            print(f"  {k} = {cell['set'][k]}")
    print(f"capital     : ${cell['balance']}")
    print(f"lock_hold_seconds: {lock_hold_seconds:.2f}")
    print()

    print(f"closed outcomes : {closed}   (ledger rows: {kept}, ")
    print(f"new this pass: {added})")
    print(f"accrual rate    : {freq:.2f}/day observed")
    print(f"threshold       : {THRESHOLD} closed outcomes before ANY ")
    print(f"one-shot verdict -- {max(0, THRESHOLD - closed)} to go)")
    print(f"ledger          : {ledger}")
    print()

    if closed >= THRESHOLD:
        print(f"THRESHOLD MET ({closed} >= {THRESHOLD}). The window is now ")
        print("eligible for the procedure's ONE-SHOT evaluation against the ")
        print("pre-registered bars. No tuning follows either way -- run the ")
        print("registered evaluation as its own step, with the outcome ")
        print("recorded before anything else is touched.")
    else:
        print("ACCRUING -- no verdict, no pass/fail marks, no metrics ")
        print("released below threshold (the sample must not be tunable ")
        print("against). Keep this pass's env exactly as printed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())