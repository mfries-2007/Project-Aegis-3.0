"""Latency budget — the gate that turns a latency number into a verdict.

A p95 on its own is trivia. What matters operationally is: **is the
order arriving inside the window where the signal is still worth
taking?** An edge measured on 1m candles is substantially gone after a
few hundred milliseconds, and entirely gone once the next candle opens.
So the gate is expressed as a budget with named bands rather than a
single warning line.

The thresholds are PRE-REGISTERED and derived from the instrument, not
tuned to whatever the data happens to show:

    OK        <= 250ms   entry still lands inside the decision candle
    WARN      <= 1000ms  next-candle entry; degraded but tradable
    BREACH    > 1000ms   the signal has aged past its own timeframe

Why the numbers: AEGIS decides on 1m candles. The decision uses the
just-closed candle, so the useful window is the remainder of that
candle plus a little slippage. 250ms is comfortably inside it; 1s is
the point at which you are knowingly trading a stale signal.

What the gate does NOT do: block trades. Latency is a fact about the
venue and our plumbing, not a reason to refuse a signal — refusing on
latency would silently turn a fast market into no market. It warns,
records, and is auditable.
"""

from __future__ import annotations

import os

# Pre-registered bands (ms). See module docstring for the derivation.
OK_MS = 250.0
WARN_MS = 1000.0

STATUS_OK = "OK"
STATUS_WARN = "WARN"
STATUS_BREACH = "BREACH"
STATUS_UNKNOWN = "UNKNOWN"

# Env override so a different venue can be re-budgeted without a code
# change. Unset means the pre-registered numbers stand.
BUDGET_ENV = "AEGIS_LATENCY_BUDGET_MS"


def budget_ms():
    """The warn threshold, honouring an explicit operator override."""
    raw = os.environ.get(BUDGET_ENV, "").strip()
    if raw:
        try:
            value = float(raw)
            if value > 0:
                return value
        except ValueError:
            pass
    return WARN_MS


def classify(decision_to_ack_ms, warn_ms=None):
    """Band one latency measurement. None in, None out."""
    if decision_to_ack_ms is None:
        return STATUS_UNKNOWN
    try:
        value = float(decision_to_ack_ms)
    except (TypeError, ValueError):
        return STATUS_UNKNOWN

    limit = budget_ms() if warn_ms is None else float(warn_ms)
    if value <= OK_MS:
        return STATUS_OK
    if value <= limit:
        return STATUS_WARN
    return STATUS_BREACH


def evaluate(records):
    """Gate a batch of latency records.

    Judged on p95, not the mean: latency is a tail problem, and a
    system whose median is 90ms but whose p95 is 3s loses edges in
    exactly the conditions where it trades most.
    """
    values = [
        float(r["latency_ms"]["decision_to_ack_ms"])
        for r in records or []
        if isinstance(r.get("latency_ms"), dict)
        and r["latency_ms"].get("decision_to_ack_ms") is not None
    ]
    if not values:
        return {
            "status": STATUS_UNKNOWN,
            "samples": 0,
            "p95_ms": None,
            "budget_ms": budget_ms(),
            "ok_ms": OK_MS,
            "message": "no latency samples yet",
        }

    values.sort()
    n = len(values)
    p95 = values[min(n - 1, int(n * 0.95))]
    status = classify(p95)

    breaches = sum(
        1 for v in values if classify(v) == STATUS_BREACH
    )
    warns = sum(1 for v in values if classify(v) == STATUS_WARN)

    message = {
        STATUS_OK: "decision->ack inside the decision candle",
        STATUS_WARN: "p95 breaches the OK band: next-candle entry",
        STATUS_BREACH: "p95 past budget: signal aged past its timeframe",
    }[status]

    return {
        "status": status,
        "samples": n,
        "p50_ms": round(values[n // 2], 2),
        "p95_ms": round(p95, 2),
        "max_ms": round(values[-1], 2),
        "budget_ms": budget_ms(),
        "ok_ms": OK_MS,
        "breaches": breaches,
        "warns": warns,
        "breach_pct": round(100.0 * breaches / n, 1),
        "message": message,
    }