"""Open paper positions as the correlation tax's exposure source.

The tax needs to know what is ACTUALLY open across symbols right now.
The paper engine (paper_trading/engine.py) is the live cross-symbol
position producer, and it persists every state change by appending the
full position record to data/paper_trading/trades.jsonl — so the LAST
record per symbol is the authoritative current state, the same
last-record-wins semantics the engine's own recovery uses
(PaperTradeStorage.load_latest).

Only paper positions are read deliberately: the single-symbol trade
manager's own active trade is always the decision's own symbol, which
`same_side_exposure` filters out as self — it can never be a correlated
peer.

Fail-open: a missing, empty, malformed, or unreadable store means "no
known exposure" — the tax never fires on bad data and never raises.
Bounded work: only the file tail is read; positions are keyed by symbol,
so the tail carries the current state of every symbol that trades.
"""

from __future__ import annotations

import json
from pathlib import Path

from core.paths import DATA_DIR

PAPER_TRADES_PATH = DATA_DIR / "paper_trading" / "trades.jsonl"

# Per-call stat+read was measured inside the backtest hot path
# (tools/profile_backtest_slice.py, 2026-10-01): one decide() per candle
# paid a stat + 256 KB tail read for data that changes at most once per
# paper tick — 2,131 file reads in a 3,000-candle slice. mtime-keyed
# memoization: backtests (which never touch the file) pay exactly one
# stat per run, live ticks stay fresh because any engine append bumps
# the mtime and invalidates the cache. pycache mtime granularity is
# coarse on some filesystems, but paper fills arrive seconds-to-minutes
# apart, far above that floor.
_cache = {"mtime": None, "size": None, "positions": []}

# Tail window: far more than one engine's per-symbol latest records.
_TAIL_BYTES = 262_144


def open_paper_positions(path=None):
    """[{symbol, side}, ...] for every currently open paper position.

    Last record per symbol wins (append-log semantics). Malformed lines
    are skipped. Never raises.
    """
    path = Path(path) if path else PAPER_TRADES_PATH
    if not path.exists():
        _cache.update(mtime=None, size=None, positions=[])
        return []
    try:
        stat = path.stat()
        signature = (stat.st_mtime, stat.st_size)
        if (
            _cache["mtime"] == stat.st_mtime
            and _cache["size"] == stat.st_size
            and path == PAPER_TRADES_PATH
        ):
            return _cache["positions"]
        size = stat.st_size
        with path.open("rb") as stream:
            if size > _TAIL_BYTES:
                stream.seek(-_TAIL_BYTES, 2)
                stream.readline()  # discard the partial first line
            raw = stream.read()
    except OSError:
        return []

    latest = {}
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and record.get("symbol"):
            latest[str(record["symbol"]).strip().upper()] = record

    positions = []
    for symbol, record in latest.items():
        status = str(record.get("status") or "").strip().upper()
        side = str(record.get("side") or "").strip().upper()
        if status == "OPEN" and side in ("BUY", "SELL"):
            positions.append({"symbol": symbol, "side": side})

    if path == PAPER_TRADES_PATH:
        _cache.update(
            mtime=signature[0],
            size=signature[1],
            positions=positions,
        )
    return positions
