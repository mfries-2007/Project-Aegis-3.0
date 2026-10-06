"""
Cached funding rates, so a cost can be priced without a network call.

WHY THIS EXISTS
---------------
`execution/funding.py` does the arithmetic and refuses to invent a rate.
It is not, however, usable from a backtest or a filter as it stands:
`fetch_annualized_funding()` hits Delta's `/v2/products` live, and a
per-trade HTTP call inside a 138,000-candle backtest would dominate the
run by orders of magnitude. A backtest also has to be REPRODUCIBLE, and
one whose funding cost depends on what the exchange was quoting that
afternoon is not reproducible.

So the rates are snapshotted to disk and read from there. This is the
same shape as the measured fee tier (`config/instruments.py`): a cached
measurement with an inspectable source, never a constant.

WHY IT LIVES IN config/ AND NOT execution/
-------------------------------------------
Because `tests/test_execution_safety.py::test_execution_layer_is_
disconnected_from_trade_paths` forbids `backtesting/` (and `strategy/`,
`decision/`, `learning/`, `app/`, `paper_trading/`) from importing the
`execution` package at all. A backtest has to price funding, funding
arithmetic lives in `execution/funding.py`, so the file that lets the
rest of the tree reach it has to sit OUTSIDE `execution/`.

`config/` is the right home for the same reason `config/instruments.py`
holds the measured fee tier: it is a measurement, with a source and a
refresh command, not a behaviour. `execution/funding.py` stays where it
is and is imported here, lazily, inside `price_hold()` and `refresh()`.

THE RULE THIS FILE EXISTS TO KEEP
--------------------------------
``None`` means "we have not measured this" and ``0.0`` means "measured,
and it is free". They are different claims about money and must never be
conflated.

This is not hypothetical: `fetch_annualized_funding` deliberately drops
perpetuals quoting a literal 0.0, because /v2/products also lists spot
pairs whose `annualized_funding` is 0.0 and which have no funding at all.
A spot-derived 0.0 sailing through as a real measurement would turn every
"unknown" into a confident "this trade cost nothing".

So a missing snapshot yields None, and callers must propagate that
rather than defaulting it to zero.

WHERE THE SNAPSHOT COMES FROM
-----------------------------
```bash
python -m config.funding_rates --refresh     # fetch and write
python -m config.funding_rates               # print what is cached
```

Written to `data/execution/funding_rates.json` as
``{"fetched_at": ..., "rates": {SYMBOL: {"annualized_pct": 10.95,
"interval_hours": 8}}}``.

The interval is stored PER SYMBOL and is never assumed. Delta documents
"broadly every 8 hours" but states that "exact intervals may vary
depending on the product, such as 1 hour, 2 hours, or 4 hours", so a
global constant would scale every number here linearly and silently.

WHERE THE COST LANDS
--------------------
Two consumers, two contracts, and the difference is deliberate:

* ``backtesting/backtest_engine.py`` SUBTRACTS funding from ``pnl``.
  A backtest is a forward-looking experiment, so it should carry every
  cost a real trade would carry. Nothing already written is changed.

* ``storage/size_math.compute_correction`` REPORTS funding alongside
  ``pnl`` and adds a ``pnl_after_funding``. Journal rows are history;
  retroactively rewriting a stored ``pnl`` would make every already-
  written number a lie and break reproducibility of the corpus those
  numbers built. This is the same additive contract
  ``execution/realised_fees.py`` uses for ``fees_realised``.

``price_hold`` is the single shared pricing path both go through, so the
None-means-unknown rule is implemented once instead of being
re-derived -- slightly differently -- in each caller.
"""

from __future__ import annotations

import json
from pathlib import Path

from core.paths import DATA_DIR

FUNDING_RATES_PATH = DATA_DIR / "execution" / "funding_rates.json"

# Overrides for the interval only when a snapshot carries none. This is
# the SAME rule execution/funding.py enforces: a missing interval means
# unknown, not 8h. It exists so an operator can pin a schedule without
# re-fetching, and it is an override, never a default.
INTERVAL_ENV = "AEGIS_FUNDING_INTERVAL_HOURS"

VALID_INTERVALS = (1, 2, 4, 8)

_cache = {"signature": None, "rates": {}, "fetched_at": None}


def _signature():
    try:
        stat = FUNDING_RATES_PATH.stat()
        return (stat.st_mtime, stat.st_size)
    except OSError:
        return None


def reset_cache():
    """Test hook."""
    _cache.update({"signature": None, "rates": {}, "fetched_at": None})


def _load():
    """The cached snapshot, re-read only when the file changes."""
    signature = _signature()
    if signature is not None and _cache["signature"] == signature:
        return _cache["rates"]
    rates = {}
    fetched_at = None
    if signature is not None:
        try:
            payload = json.loads(
                FUNDING_RATES_PATH.read_text(encoding="utf-8")
            )
            fetched_at = payload.get("fetched_at")
            for symbol, entry in (payload.get("rates") or {}).items():
                if isinstance(entry, dict):
                    rates[str(symbol).upper()] = entry
                else:
                    # Tolerate the flat "symbol -> percent" shape so a
                    # hand-edited file is not silently ignored.
                    rates[str(symbol).upper()] = {"annualized_pct": entry}
        except Exception:  # noqa: BLE001 - unmeasurable is a normal state
            rates = {}
    _cache.update({
        "signature": signature, "rates": rates, "fetched_at": fetched_at,
    })
    return rates


def _interval_for(entry):
    """The settlement interval for one symbol, or None if unknown."""
    raw = None
    if isinstance(entry, dict):
        raw = entry.get("interval_hours")
    try:
        if raw is None:
            import os

            raw = os.environ.get(INTERVAL_ENV, "")
        interval = float(raw)
    except (TypeError, ValueError):
        return None
    if interval not in VALID_INTERVALS:
        return None
    return interval


def funding_for(symbol):
    """``(annualized_pct, interval_hours)`` for a symbol, or Nones.

    Either element being None means the cost cannot be priced, and the
    caller must say so rather than assume zero.
    """
    entry = _load().get(str(symbol or "").upper())
    if not entry:
        return None, None
    pct = None
    if isinstance(entry, dict):
        pct = entry.get("annualized_pct")
    if pct is None:
        return None, None
    try:
        pct = float(pct)
    except (TypeError, ValueError):
        return None, None
    return pct, _interval_for(entry)


def has_snapshot(symbol=None):
    """Is funding priceable at all? Used to LABEL exports."""
    if symbol is not None:
        pct, interval = funding_for(symbol)
        return pct is not None and interval is not None
    return bool(_load())


def _iso_offset(aware):
    """Render an aware datetime's UTC offset as ``+HH:MM``/``-HH:MM``.

    The write-side counterpart of the naive-stamp rule in ``_as_epoch``.
    ``datetime.isoformat()`` omits the offset for a naive value, so a
    local wall-clock stamp is written as a string that means a different
    instant on every machine and in every season (DST moves it twice a
    year). Appending the offset keeps the SAME instant -- it only stops
    the reader from having to guess which one it was.
    """
    total = int(aware.utcoffset().total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return f"{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"


def iso_local_now():
    """``datetime.now()`` as an ISO stamp that carries its own offset.

    For the writers that legitimately want LOCAL wall-clock (the trade
    journal's ``time``) and must not let a downstream reader
    reinterpret it as UTC.

    The naive body plus an appended offset is deliberate: an aware
    datetime's own ``isoformat()`` would carry the offset too, but
    building the string from the naive body keeps the two halves
    independently inspectable and stops the offset being appended
    twice (an aware isoformat already ends in ``+HH:MM``; appending
    ``_iso_offset`` again produced ``+05:30+05:30``, which no parser
    accepts and which silently un-prices every hold built on it).
    """
    from datetime import datetime

    local = datetime.now().astimezone()
    return (
        local.replace(tzinfo=None).isoformat() + _iso_offset(local)
    )


def _as_epoch(value):
    """Coerce a timestamp to epoch seconds, or None if unusable.

    Journal rows carry ISO strings (``trade_logger`` and
    ``demo_recorder`` both stamp ``opened_at`` with ``_now_iso()``)
    while backtests carry floats. Making every caller do that coercion
    is how one of them ends up comparing a string to a number and
    getting a silently empty hold span -- which reads as zero crossings,
    which reads as "funding was free".
    """
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            from datetime import datetime

            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            # A naive stamp is local wall-clock; the settlement grid is
            # UTC, so it must be localised before it can be compared
            # against it. Converting (not assuming UTC) is the honest
            # reading: the alternative is an offset that silently
            # shifts every boundary by up to a full interval.
            from datetime import timezone

            parsed = parsed.astimezone()
        return parsed.timestamp()
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


def price_hold(
    symbol,
    side,
    notional_usd,
    opened_at,
    closed_at,
):
    """Signed funding for one hold, or an explicit reason it is unknown.

    THE SINGLE PRICING PATH. Every caller -- the backtest engine, the
    journal, the demo recorder -- comes through here, so the None/0
    rule and the interval rule cannot be re-derived slightly
    differently in each file and drift.

    Returns a dict with ``paid`` (signed float, or None when the cost
    could not be priced), ``reason``, ``crossings`` and
    ``interval_hours``. ``paid`` is POSITIVE when this trade paid and
    NEGATIVE when it received, for both sides.

    ``opened_at``/``closed_at`` accept ISO strings or epoch seconds.
    A missing or unparseable endpoint yields ``paid=None`` with a
    reason, never a zero.

    A measured ``paid=0.0`` means the hold crossed no settlement, which
    is a real fact about a real hold. ``None`` means the cost could not
    be priced at all. Callers must keep them apart.
    """
    opened = _as_epoch(opened_at)
    closed = _as_epoch(closed_at)
    pct, interval = funding_for(symbol)

    if pct is None:
        return {
            "paid": None,
            "reason": (
                "funding unmeasured for this symbol; PnL EXCLUDES "
                "funding entirely"
            ),
            "crossings": None,
            "interval_hours": interval,
        }
    if interval is None:
        return {
            "paid": None,
            "reason": (
                "funding rate measured but settlement interval unknown; "
                "the interval scales the cost linearly, so PnL EXCLUDES "
                "funding entirely"
            ),
            "crossings": None,
            "interval_hours": None,
        }
    if opened is None or closed is None:
        missing = "opened_at" if opened is None else "closed_at"
        return {
            "paid": None,
            "reason": (
                f"{missing} missing or unparseable; hold length decides "
                "how many settlements are charged, so PnL EXCLUDES "
                "funding entirely"
            ),
            "crossings": None,
            "interval_hours": interval,
        }

    from execution.funding import funding_cost

    priced = funding_cost(
        side=side,
        annualized_pct=pct,
        interval_hours=interval,
        opened_at=opened,
        closed_at=closed,
        notional_usd=abs(float(notional_usd)),
    )
    return {
        "paid": priced.get("paid"),
        "reason": priced.get("reason"),
        "crossings": priced.get("crossings"),
        "interval_hours": interval,
    }


def _interval_override_set():
    """Is AEGIS_FUNDING_INTERVAL_HOURS set to a usable value?"""
    import os

    try:
        value = float(os.environ.get(INTERVAL_ENV, ""))
    except (TypeError, ValueError):
        return False
    return value > 0


def funding_state():
    """What is cached, and when -- for reports and exports.

    `reason` is None only when rates AND intervals are measured. When
    rates exist but intervals do not, the reason is the exact operator
    action (the env override or a hand edit), because "funding is
    unknown" that does not say what would make it known gets read as
    "someone else's problem".
    """
    rates = _load()
    measured_symbols = [
        symbol
        for symbol, entry in rates.items()
        if isinstance(entry, dict) and entry.get("annualized_pct") is not None
    ]
    missing_intervals = [
        symbol
        for symbol in measured_symbols
        if not (
            isinstance(rates[symbol], dict)
            and rates[symbol].get("interval_hours") is not None
        )
    ]
    if missing_intervals and not _interval_override_set():
        action = (
            "set AEGIS_FUNDING_INTERVAL_HOURS=<1|2|4|8> (the venue does "
            "not publish it; Delta documents 8h for most products, with "
            "1/2/4h variants), or edit data/execution/funding_rates.json "
            "to set interval_hours per symbol"
        )
    else:
        action = None
    return {
        "path": str(FUNDING_RATES_PATH),
        "fetched_at": _cache.get("fetched_at"),
        "symbols": sorted(rates),
        "measured": bool(rates),
        "rates_measured": bool(measured_symbols),
        "intervals_known": not missing_intervals,
        "intervals_missing": len(missing_intervals),
        "reason": (
            action
            or (
                None
                if rates
                else (
                    "no funding snapshot on disk; run "
                    "`python -m config.funding_rates --refresh`. Funding is "
                    "UNKNOWN, not zero -- PnL figures produced without it "
                    "exclude funding entirely."
                )
            )
        ),
    }


def refresh(path=None):
    """Fetch live rates and write the snapshot. Returns the path."""
    from execution.funding import fetch_annualized_funding

    rates = fetch_annualized_funding()
    if not rates:
        raise RuntimeError(
            "fetch_annualized_funding() returned nothing -- the exchange "
            "is unreachable or every row was filtered out. Refusing to "
            "write an empty snapshot, because an empty file reads as "
            "'measured, and free'."
        )
    from datetime import datetime, timezone

    payload = {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "rates": {
            symbol: {
                "annualized_pct": pct,
                # Not known from /v2/products. Left absent on purpose:
                # `execution/funding.py` rejects a missing interval, and
                # a guessed one scales every cost linearly. The operator
                # sets AEGIS_FUNDING_INTERVAL_HOURS or edits this file.
                "interval_hours": None,
            }
            for symbol, pct in rates.items()
        },
    }
    target = Path(path or FUNDING_RATES_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, sort_keys=True),
                      encoding="utf-8")
    reset_cache()
    return target


def _main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(
        description="Show or refresh the cached funding-rate snapshot.",
    )
    parser.add_argument(
        "--refresh", action="store_true",
        help="fetch live rates from Delta and write the snapshot",
    )
    args = parser.parse_args(argv)
    if args.refresh:
        try:
            target = refresh()
        except Exception as error:  # noqa: BLE001
            print("funding_rates: refresh failed:", error)
            return 1
        print("wrote", target)
    state = funding_state()
    print("path    ", state["path"])
    print("fetched ", state["fetched_at"])
    print("symbols ", ", ".join(state["symbols"]) or "(none)")
    if state["reason"]:
        print("reason  ", state["reason"])
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())