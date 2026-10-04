"""Decision-to-fill latency — the demo autopilot's precision metric.

Why this exists
---------------
The demo autopilot is the path intended to replace paper trading, so
the one number that matters is not "did it win" but **"how long after
we knew did the order reach the exchange?"** A strategy with a good
edge and a 4-second order latency is a different product from one
with a 400ms latency, and until now nothing in the codebase recorded
the difference. A trade log that says an order was placed at 14:03:22
cannot answer that.

THE SEGMENTS
------------
Each stage is stamped with `time.perf_counter()` (monotonic, immune
to wall-clock steps), and the decision origin is a wall-clock epoch ms
that survives a restart and an out-of-process fill:

    t_decided   decision finalised          (decision_engine, wall clock)
    t_tick      autopilot received it       (demo_trading_service.tick)
    t_guards    after pre-trade reads/gates (position read, caps)
    t_ack       exchange acknowledged order (place_market_order returned)
    t_fill      fill observed               (demo_recorder poll)

    decision_to_tick_ms   = t_tick   - t_decided
    pretrade_guards_ms    = t_guards - t_tick
    submit_roundtrip_ms   = t_ack    - t_guards   <- network + exchange
    decision_to_ack_ms    = t_ack    - t_decided  <- THE headline number
    ack_to_fill_ms        = t_fill   - t_ack      <- queue/settle time

`decision_to_ack_ms` is the one to watch. `submit_roundtrip_ms` is the
part we control least (exchange + venue distance) and is usually the
bulk of the total; `pretrade_guards_ms` is ours and is pure waste if
large, because it is a position read on every single tick before we
even know whether we will trade.

HONEST LIMITS
-------------
- ack is not fill. A limit/maker order can rest for a long time after
  acknowledgement; `ack_to_fill_ms` is reported separately and is null
  until the recorder observes the fill.
- These are wall-clock measurements on one machine. They include our
  own overhead and the exchange's, and they are not exchange-internal
  timestamps. Good enough to tell 400ms from 4s, which is the
  decision actually being made.
- Nothing here changes trading behaviour. It is measurement only, and
  every failure path is swallowed: a latency bug must never stop an
  order.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

LATENCY_PATH = DATA_DIR / "execution" / "demo_latency.jsonl"

# A fill cannot precede the order that caused it. Anything past this
# much negative is not a slow fill, it is a mismatched pair - the two
# timestamps come from different trades. The journal held 82 such rows
# around -1.2e9 ms, every one of them WRITTEN, because nothing between
# the subtraction and the file checked the sign.
MAX_PLAUSIBLE_LATENCY_MS = 60_000.0

# Segments kept per record; anything missing stays null rather than
# being invented, so a missing fill is visibly missing.
SEGMENTS = (
    "decision_to_tick_ms",
    "pretrade_guards_ms",
    "submit_roundtrip_ms",
    "decision_to_ack_ms",
    "ack_to_fill_ms",
    "decision_to_fill_ms",
)


class LatencyTrace:
    """One decision-to-order trace. Start it, fill segments as you go.

    Used as a context manager where possible so a thrown exception
    still records what DID happen - a failed order's latency is
    exactly the number an operator wants when the venue is unwell.
    """

    def __init__(self, symbol=None, side=None, strategy=None,
                 decided_at_epoch_ms=None):
        self.symbol = symbol
        self.side = side
        self.strategy = strategy
        self.decided_at_epoch_ms = decided_at_epoch_ms
        self.segments = {}
        self.order_id = None
        self.error = None
        self._tick = None
        self._guards = None
        self._ack = None
        self._fill = None
        self._ack_epoch_ms = None
        self.fill_time_source = None
        self.fill_time_reason = None
        self._t0 = time.perf_counter()

    # -- stage stamps ------------------------------------------------

    def mark_tick(self):
        """Autopilot received the decision."""
        self._tick = time.perf_counter()
        if self.decided_at_epoch_ms:
            self.segments["decision_to_tick_ms"] = _wall_delta(
                self.decided_at_epoch_ms
            )
        return self

    def mark_guards_done(self):
        """Pre-trade reads and gates finished; about to submit."""
        self._guards = time.perf_counter()
        if self._tick is not None:
            self.segments["pretrade_guards_ms"] = (
                self._guards - self._tick
            ) * 1000.0
        return self

    def mark_ack(self, order_id=None):
        """Exchange acknowledged the order."""
        self._ack = time.perf_counter()
        self._ack_epoch_ms = time.time() * 1000.0
        if order_id is not None:
            self.order_id = order_id
        if self._guards is not None:
            self.segments["submit_roundtrip_ms"] = (
                self._ack - self._guards
            ) * 1000.0
        if self.decided_at_epoch_ms:
            self.segments["decision_to_ack_ms"] = _wall_delta(
                self.decided_at_epoch_ms
            )
        return self

    def mark_fill(self, exchange_created_at=None):
        """The order filled.

        `exchange_created_at` is the fill row's own timestamp from
        /v2/fills, which is the exchange's clock and is what we want
        whenever it exists. Without it we fall back to the moment WE
        noticed the fill on a poll — a strictly worse number that also
        contains our poll interval, so it is recorded with
        `fill_time_source` set accordingly rather than being passed off
        as the exchange's timing.
        """
        self._fill = time.perf_counter()

        if exchange_created_at:
            fill_epoch_ms = _parse_epoch_ms(exchange_created_at)
            if fill_epoch_ms is not None:
                self.fill_time_source = "exchange_created_at"
                if self._ack_epoch_ms is not None:
                    gap = fill_epoch_ms - self._ack_epoch_ms
                    # Refuse rather than publish. A negative or
                    # absurd gap means this fill belongs to a
                    # DIFFERENT order, and writing it corrupts the
                    # median an operator reads to judge the venue.
                    if gap < -MAX_PLAUSIBLE_LATENCY_MS:
                        self.fill_time_source = "impossible_value"
                        self.fill_time_reason = (
                            "exchange fill predates its own "
                            "acknowledgement by %d ms; the fill row is "
                            "not this order's" % round(-gap)
                        )
                        return self
                    self.segments["ack_to_fill_ms"] = gap
                if self.decided_at_epoch_ms:
                    self.segments["decision_to_fill_ms"] = (
                        fill_epoch_ms - float(self.decided_at_epoch_ms)
                    )
                return self

        self.fill_time_source = "observed_on_poll"
        if self._ack is not None:
            self.segments["ack_to_fill_ms"] = (
                self._fill - self._ack
            ) * 1000.0
        if self.decided_at_epoch_ms:
            self.segments["decision_to_fill_ms"] = _wall_delta(
                self.decided_at_epoch_ms
            )
        return self

    # -- output ------------------------------------------------------

    def as_record(self):
        record = {
            "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "symbol": self.symbol,
            "side": self.side,
            "strategy": self.strategy,
            "order_id": self.order_id,
            "decided_at_epoch_ms": self.decided_at_epoch_ms,
            "fill_time_source": self.fill_time_source,
            # Why a fill time was refused. None when it was accepted,
            # so "we measured nonsense" and "we never measured" stay
            # two distinct states in the journal rather than one null.
            "fill_time_reason": self.fill_time_reason,
            "latency_ms": {
                key: _round(self.segments.get(key)) for key in SEGMENTS
            },
        }
        if self.error:
            record["error"] = str(self.error)
        return record


def _parse_epoch_ms(value):
    """ISO-8601 -> epoch ms, or None if unparseable.

    Delta's fill timestamps are UTC ISO strings; a naive local-time
    parse would silently shift them, so they are forced to UTC.
    """
    if value is None:
        return None
    if isinstance(value, (int, float)):
        # Numeric epoch: seconds if small, milliseconds if large.
        number = float(value)
        return number * 1000.0 if number < 1e11 else number
    try:
        text = str(value).strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp() * 1000.0
    except (TypeError, ValueError):
        return None


def _wall_delta(decided_at_epoch_ms):
    """ms from a wall-clock decision stamp to now."""
    return (time.time() * 1000.0) - float(decided_at_epoch_ms)


def _round(value):
    if value is None:
        return None
    return round(float(value), 2)


def trace_from_decision(decision, symbol=None):
    """Start a trace from a decision payload, reading its origin stamp."""
    return LatencyTrace(
        symbol=symbol or decision.get("symbol"),
        side=str(decision.get("side") or decision.get("direction") or "").upper()
        or None,
        strategy=decision.get("strategy"),
        decided_at_epoch_ms=decision.get("decided_at_epoch_ms"),
    )


def append_latency(record, path=LATENCY_PATH):
    """Append one record. Never raises: latency must not break trading.

    Delegates to core.jsonl_append, which owns the torn-line guard:
    a writer killed mid-line leaves a fragment with no trailing
    newline, and a naive append concatenates onto it — losing the torn
    line AND the good record after it. Caught by
    tests/test_latency.py.
    """
    from core.jsonl_append import append_jsonl

    return append_jsonl(record, path)


def save(trace, path=LATENCY_PATH):
    return append_latency(trace.as_record(), path=path)


def load_records(path=LATENCY_PATH):
    """Every latency row, torn lines skipped (append-only file)."""
    from core.jsonl_append import read_jsonl

    return read_jsonl(path)


def summarise(records=None, path=LATENCY_PATH):
    """Percentiles per segment. p50/p95/max, because latency is a tail
    problem: a 4s p95 behind a 200ms p50 is what loses an edge."""
    records = load_records(path) if records is None else records
    out = {}
    for key in SEGMENTS:
        values = [
            float(r["latency_ms"][key])
            for r in records
            if isinstance(r.get("latency_ms"), dict)
            and r["latency_ms"].get(key) is not None
        ]
        if not values:
            out[key] = None
            continue
        values.sort()
        n = len(values)
        out[key] = {
            "count": n,
            "min_ms": round(values[0], 2),
            "p50_ms": round(values[n // 2], 2),
            "p95_ms": round(values[min(n - 1, int(n * 0.95))], 2),
            "max_ms": round(values[-1], 2),
            "mean_ms": round(sum(values) / n, 2),
        }
    return {"records": len(records), "segments": out}