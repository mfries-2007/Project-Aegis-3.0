"""Polymarket event-probability snapshot (research notes item #6).

First genuinely exogenous feature family: every AEGIS feature so far is a
transform of the price series (collinear by construction). Prediction-
market probabilities answer a different question — what does the crowd
assign to discrete real-world events (BTC price milestones, rate
decisions, regulatory outcomes) — and land in decision_context.jsonl as
ML features and regime-gate context per the research notes.

Read-only, unauthenticated Gamma API reads (docs.polymarket.com).
NEVER trades Polymarket; different venue, zero synergy with the fee-wall
economics. Output is advisory data for the learning layers; nothing in
the decision path consumes it until the retrain gate sees enough rows.

Usage:
    python -m tools.polymarket_snapshot            # one hourly snapshot
    python -m tools.polymarket_snapshot --limit 8  # more events

Output: one JSONL line per event-market at data/signals/
polymarket_snapshots.jsonl — {"captured_at", "event", "question",
"slug", "yes_price", "no_price", "spread", "liquidity",
"end_date", "active"}.
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

GAMMA_EVENTS_URL = "https://gamma-api.polymarket.com/events"
DEFAULT_TAG = "crypto"
DEFAULT_LIMIT = 6
DEFAULT_OUTPUT = Path("data/signals/polymarket_snapshots.jsonl")
TIMEOUT_SECONDS = 20

# Fields surfaced per market. outcomePrices is a JSON-encoded string in
# the Gamma API ("[\"0.0365\", \"0.9635\"]") aligned with outcomes.
_MARKET_FIELDS = (
    "question",
    "slug",
    "outcomes",
    "outcomePrices",
    "endDate",
    "liquidityNum",
    "active",
)


def fetch_crypto_events(tag=DEFAULT_TAG, limit=DEFAULT_LIMIT, timeout=TIMEOUT_SECONDS):
    """Live open crypto-tagged events ordered by 24h volume."""
    response = requests.get(
        GAMMA_EVENTS_URL,
        params={
            "closed": "false",
            "limit": int(limit),
            "order": "volume24hr",
            "ascending": "false",
            "tag_slug": tag,
        },
        timeout=timeout,
    )
    response.raise_for_status()
    return response.json()


def _parse_market(event, market):
    """One flat record per market; unparseable prices yield the record
    with prices stripped rather than dropping the event entirely."""
    record = {
        "event": (event.get("title") or "")[:120],
        "question": (market.get("question") or "")[:160],
        "slug": market.get("slug"),
        "end_date": market.get("endDate"),
        "liquidity": market.get("liquidityNum"),
        "active": market.get("active"),
    }
    try:
        outcomes = json.loads(market.get("outcomes") or "[]")
        prices = [float(p) for p in json.loads(market.get("outcomePrices") or "[]")]
        if len(outcomes) == 2 and len(prices) == 2:
            yes_idx = outcomes.index("Yes") if "Yes" in outcomes else 0
            record["yes_price"] = prices[yes_idx]
            record["no_price"] = 1.0 - prices[yes_idx]
            record["spread"] = round(abs(prices[0] - prices[1]), 6)
    except (ValueError, TypeError):
        pass
    return record


def snapshot(limit=DEFAULT_LIMIT, tag=DEFAULT_TAG, timeout=TIMEOUT_SECONDS):
    """Fetch + flatten; returns the list of records (empty on no data)."""
    events = fetch_crypto_events(tag=tag, limit=limit, timeout=timeout)
    captured_at = datetime.now(timezone.utc).isoformat()
    records = []
    for event in events:
        for market in event.get("markets") or []:
            if market.get("closed"):
                continue
            record = _parse_market(event, market)
            record["captured_at"] = captured_at
            records.append(record)
    return records


def append_records(records, path=DEFAULT_OUTPUT):
    """Append one JSONL line per record; creates parent dirs."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Snapshot Polymarket crypto event probabilities (read-only)."
    )
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    parser.add_argument("--tag", default=DEFAULT_TAG)
    parser.add_argument(
        "--output", type=Path, default=DEFAULT_OUTPUT,
        help="JSONL output path (default: data/signals/polymarket_snapshots.jsonl)",
    )
    args = parser.parse_args(argv)

    try:
        records = snapshot(limit=args.limit, tag=args.tag)
    except requests.RequestException as exc:
        print(
            f"Polymarket snapshot unavailable "
            f"({exc.__class__.__name__}: {exc})",
            file=sys.stderr,
        )
        return 1

    if not records:
        print("No open crypto events returned; nothing written.")
        return 0

    append_records(records, args.output)
    priced = sum(1 for r in records if "yes_price" in r)
    print(
        f"Captured {len(records)} market records "
        f"({priced} priced) -> {args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
