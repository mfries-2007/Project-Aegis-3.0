"""Reconstruct a run export's exact candle window from the archive.

WHY THIS EXISTS (2026-10-20, §4.2 lines 8/9/11)
-----------------------------------------------
The stress runs (fees x1.5 + 1-tick slippage; 1-candle signal delay)
and the line-11 DSR recompute all need the SAME candles the export was
computed from. Measuring stress on a different window than the export
would answer a question about a cell that does not exist.

An export records `dataset_manifest.candle_count` and `candle_hash`
(the SHA-256 of the candle list exactly as the launcher passed it) but
NOT the window's start/end times, so the window is recovered by
hashing candidate slices of the current archive:

1. the whole archive (when its length still equals candle_count);
2. the first N and the last N bars (append-only / prepend-only
   growth since the run);
3. a BOUNDED interior search in index space, restricted by two
   independent facts about the window:
     - every trade lies inside it, so the start index s obeys
       ``max(closed_idx) - N + 1 <= s <= min(opened_idx)``;
     - the run happened at the registry's ``created_at``, so the
       window's LAST bar closed by then, so
       ``s <= index_of_last_bar_closing_by_created_at``.
   The intersection for the 2026-10-20 XRP cell is ~900 candidates.

Interior candidates are hashed through a SUBSTRING of one prebuilt
serialization rather than re-serializing 43k bars per try (measured:
470 ms per full re-hash vs ~20 ms per substring hash; a ~900-candidate
search is seconds, not minutes). The trick is verified against
`_json_hash` on the whole archive BEFORE it is trusted; a mismatch
fails closed rather than comparing the wrong bytes.

Every candidate is accepted only on an EXACT hash match. If no slice
matches, the answer is (None, reason) — fail-closed, never "close
enough": a near-match window would silently re-measure a different
experiment, which is the 2026-10-13 incident this hash discipline
exists to prevent.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from backtesting.dataset_manifest import _json_hash

# Interior-search bound. The two interval facts above intersect to a
# few hundred candidates for a 30d window whose trades cluster late;
# the cap is the backstop that keeps a pathological export from
# hashing for minutes. At the measured ~20 ms/candidate, 2000 is
# ~40 s worst case — bounded, and only paid when the fast paths miss.
INTERIOR_SEARCH_CAP = 2000

# Clock slop between a registry created_at and the last 1m bar a
# launcher could have loaded (bar time <= load time, plus collection
# lag on either side). 60 s = one bar.
CREATED_AT_SLOP_SECONDS = 60


def _registry_created_at(export):
    """The run's recorded wall-clock time, or None.

    Read from the experiment registry entry the export's
    `experiment_id` names; the export itself does not carry it.
    """
    from core.paths import DATA_DIR
    experiment_id = export.get("experiment_id")
    if not experiment_id:
        return None
    path = DATA_DIR / "backtests" / "experiments" / f"{experiment_id}.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    raw = payload.get("created_at")
    if isinstance(raw, (int, float)):
        return int(raw)
    if isinstance(raw, str):
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp())
    return None


def _element_offsets(serialized, count):
    """Byte offsets of each element's '{"..."}' span inside a
    pre-serialized JSON list of flat scalar dicts.

    Relies on candles being flat dicts (no nested braces) — which the
    archive's schema is (close/high/low/open/time/volume scalars). The
    caller verifies this path against `_json_hash` before trusting it.
    """
    offsets = []
    cursor = 1  # '[' sits at 0; the first element starts at '{'
    for _ in range(count):
        end = serialized.index("}", cursor) + 1  # one past the '}'
        offsets.append((cursor, end))
        if end >= len(serialized) - 1:  # serialized[end] == ']'
            break
        cursor = end + 1  # skip the ',' → next '{'
    return offsets


class _SubstringHasher:
    """Exact `_json_hash` over windows of a pre-serialized bar list."""

    def __init__(self, bars):
        self.bars = bars
        self.serialized = json.dumps(
            bars, ensure_ascii=True, sort_keys=True,
            separators=(",", ":"), default=str,
        )
        self.offsets = _element_offsets(self.serialized, len(bars))
        # Trust gate: the substring path must reproduce the canonical
        # hash of the WHOLE list, or it is comparing other bytes.
        if self._digest(0, len(bars)) != _json_hash(bars):
            raise ValueError(
                "substring hashing does not reproduce _json_hash — "
                "candles are not flat scalar dicts"
            )

    def _digest(self, start, stop):
        first = self.offsets[start][0]
        last = self.offsets[stop - 1][1]
        window_json = "[" + self.serialized[first:last] + "]"
        return hashlib.sha256(window_json.encode("utf-8")).hexdigest()

    def match(self, start, count):
        return self._digest(start, start + count)


def _index_of_bar_closing_by(bars, deadline):
    """Last index whose bar time <= deadline (bars sorted, may gap)."""
    low, high = 0, len(bars) - 1
    answer = -1
    while low <= high:
        mid = (low + high) // 2
        if int(bars[mid].get("time") or 0) <= deadline:
            answer = mid
            low = mid + 1
        else:
            high = mid - 1
    return answer


def interior_candidate_starts(bars, export, count, created_at=None):
    """Candidate start indices for an interior window, best-first.

    Trade bound: the slice must contain every trade timestamp.
    Created-at bound: the slice's last bar must close by
    ``created_at + slop`` (a launcher cannot trade a bar that had not
    closed). Returns the intersection first, then the trade-only
    remainder, capped at INTERIOR_SEARCH_CAP total.
    """
    trades = export.get("trade_summaries") or []
    times = []
    for trade in trades:
        if not isinstance(trade, dict):
            continue
        for key in ("opened_at", "closed_at"):
            value = trade.get(key)
            if isinstance(value, (int, float)) and value:
                times.append(int(value))
    if not times:
        return []
    index_by_time = {
        int(bar.get("time") or 0): i for i, bar in enumerate(bars)
    }
    indices = [index_by_time[t] for t in times if t in index_by_time]
    if len(indices) != len(times):
        # A trade timestamp missing from the archive means the archive
        # no longer covers the run — anchoring would be a guess.
        return []
    low = max(0, max(indices) - count + 1)
    high = min(indices)
    if low > high:
        return []

    preferred = []
    if created_at is not None:
        last_allowed = _index_of_bar_closing_by(
            bars, int(created_at) + CREATED_AT_SLOP_SECONDS
        )
        if last_allowed >= count - 1:
            capped = min(high, last_allowed - count + 1)
            preferred = list(range(low, capped + 1)) if low <= capped else []
    preferred_set = set(preferred)
    remainder = [s for s in range(low, high + 1)
                 if s not in preferred_set]
    return (preferred + remainder)[:INTERIOR_SEARCH_CAP]


def load_export_window(export, resolution="1m", candle_service=None,
                       created_at=None):
    """Return (candles, None) for the export's window, or (None, reason).

    ``candle_service`` and ``created_at`` are injectable for tests;
    production callers pass nothing and get the archive-backed service
    plus the registry's recorded run time.
    """
    if not isinstance(export, dict):
        return None, "export is not a dict"
    manifest = export.get("dataset_manifest") or {}
    try:
        count = int(manifest.get("candle_count") or 0)
    except (TypeError, ValueError):
        count = 0
    want = manifest.get("candle_hash")
    symbol = manifest.get("symbol") or export.get("symbol")
    if not count or not want or not symbol:
        return None, "export carries no dataset_manifest candle identity"

    if candle_service is None:
        from market_data.candle_service import CandleService
        candle_service = CandleService()
    bars = candle_service.load(symbol=symbol, resolution=resolution) or []
    bars = sorted(bars, key=lambda bar: int(bar.get("time") or 0))
    if len(bars) < count:
        return None, (
            f"archive has {len(bars)} {resolution} bars for {symbol}, "
            f"window needs {count}"
        )

    # Fast paths: at most three full re-hashes (~0.5 s each).
    fast = [bars] if len(bars) == count else [bars[:count], bars[-count:]]
    for candidate in fast:
        if _json_hash(candidate) == want:
            return candidate, None
    if len(bars) == count:
        return None, (
            f"the whole {len(bars)}-bar archive does not reproduce "
            f"candle_hash {str(want)[:12]}… — the archive's own bars "
            f"changed since the run; re-run the launcher"
        )

    # Interior search, substring-hashed.
    if created_at is None:
        created_at = _registry_created_at(export)
    starts = interior_candidate_starts(bars, export, count, created_at)
    if not starts:
        return None, (
            "window is interior to the archive and neither the export's "
            "trades nor its registry created_at narrow the start enough "
            "to search — re-run the launcher to refresh the export"
        )
    try:
        hasher = _SubstringHasher(bars)
    except ValueError as error:
        return None, f"interior search unavailable: {error}"
    for start in starts:
        if hasher.match(start, count) == want:
            return bars[start:start + count], None
    return None, (
        f"no slice of {len(bars)} {resolution} bars reproduces "
        f"candle_hash {str(want)[:12]}… within {len(starts)} anchored "
        f"candidate(s) — the archive changed at both ends since the "
        f"run; re-run the launcher to refresh the export"
    )
