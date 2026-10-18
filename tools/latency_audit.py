"""
Is the demo latency telemetry fit to answer the latency question?

    python tools/latency_audit.py

WHY THIS IS NOT A LATENCY REPORT
--------------------------------
A file full of numbers is not a measurement. `data/execution/
demo_latency.jsonl` held 208 records whose `ack_to_fill_ms` included 82
negative values around -1.2e9 ms (about -15 days) -- physically
impossible, because a fill cannot precede the acknowledgement of the
order that caused it -- and whose `decision_to_ack_ms`, the segment the
module's own docstring calls "the one to watch", was never measured at
all.

Any number computed from that file is a number about a bug. So this tool
does NOT report latency. It reports whether the file can support a
latency claim, and if not, which defect is responsible.

THE FOUR DEFECTS, AND WHY EACH IS NAMED SEPARATELY
---------------------------------------------------
1. IMPOSSIBLE SEGMENT. A negative duration is not a slow trade, it is a
   mismatched fill. Counted, never averaged.

2. STALE ORDER-ID REUSE. The root cause of the -1.2e9 ms rows, and the
   one worth acting on. A testnet account accumulates fills
   indefinitely; the recorder used to match "first fill with the right
   side", which resolved to one ancient fill (order_id 111, from ~12
   days earlier) and re-used it for 200 records across three days. The
   repair matches by order_id, which is only as good as the order_id --
   so this tool reports the DISTRIBUTION of order ids, and names the
   modal id when one id dominates. A single id carrying most of the
   journal means the join key is not a join key.

3. MISSING HEADLINE SEGMENT. `decision_to_ack_ms` is null because
   `decided_at_epoch_ms` never reaches the trace: every writer of that
   segment is gated on it, so a null stamp silently removes the number
   the module says matters most. Coverage is reported per segment so a
   null reads as MISSING rather than as zero.

4. THE IMPOSSIBLE-VALUE GUARD. `mark_fill` refuses to write a negative
   gap and labels it `impossible_value`. If that label never appears in
   the journal while negative values do, the guard is not running on
   this path -- the fix is in the file and not in the data.

THE VERDICT IS ABOUT THE DATA, NOT THE STRATEGY
------------------------------------------------
FIT means every segment the question needs has real coverage and no
impossible values. UNFIT names the defect. Neither says anything about
whether the demo autopilot is fast, because that question cannot be
answered from this file at all until the defects are closed.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

# Running this as `python tools/latency_audit.py` puts tools/ on the path,
# not the project root, so `core.paths` would not import. Same bootstrap
# as the other tools/ scripts.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# The segment `execution/latency.py` itself calls "the one to watch".
HEADLINE_SEGMENT = "decision_to_ack_ms"

# Segments a latency claim needs. `decision_to_fill_ms` is excluded on
# purpose: it is a convenience total, and requiring it would fail a file
# that legitimately never observed a poll-time fill.
REQUIRED_SEGMENTS = (
    "decision_to_tick_ms",
    "pretrade_guards_ms",
    "submit_roundtrip_ms",
    HEADLINE_SEGMENT,
)

# One order id carrying more than this share of the journal means the id
# is not identifying an order. The real journal sat at 200/208.
STALE_ID_SHARE = 0.50


def _segments(row):
    """Segments live nested under `latency_ms`, not at the top level."""
    value = row.get("latency_ms")
    return value if isinstance(value, dict) else {}


def load_rows(path):
    rows = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def coverage(rows):
    """Per-segment counts: measured, missing, impossible.

    Missing and impossible are counted SEPARATELY and never summed. A
    segment with no value and a segment with a negative value are
    different failures with different fixes, and a single "bad rows"
    number would hide which one you have.

    Reports REQUIRED_SEGMENTS *plus* every segment actually present in
    the data. Restricting the table to the required four showed only the
    segments that were fine and omitted `ack_to_fill_ms` -- which is
    where all 82 impossible values actually lived. A coverage table that
    hides the broken segment is worse than no table.
    """
    names = list(REQUIRED_SEGMENTS)
    for row in rows:
        for name in _segments(row):
            if name not in names:
                names.append(name)
    result = {}
    for name in names:
        measured = missing = impossible = 0
        for row in rows:
            value = _segments(row).get(name)
            if isinstance(value, (int, float)) and not isinstance(
                value, bool
            ):
                if value < 0:
                    impossible += 1
                else:
                    measured += 1
            else:
                missing += 1
        result[name] = {
            "measured": measured,
            "missing": missing,
            "impossible": impossible,
            "coverage": (measured / len(rows)) if rows else None,
        }
    return result


def order_id_distribution(rows):
    """The join key, and whether it identifies anything."""
    ids = Counter(
        str(row.get("order_id")) for row in rows
    )
    if not ids:
        return {
            "distinct": 0, "modal": None, "modal_count": 0,
            "modal_share": None, "reused": False, "rows_without_id": 0,
        }
    modal_id, modal_count = ids.most_common(1)[0]
    share = modal_count / len(rows)
    return {
        "distinct": len(ids),
        "modal": modal_id,
        "modal_count": modal_count,
        "modal_share": round(share, 4),
        "reused": share > STALE_ID_SHARE,
        # 'None' is itself a finding: an absent id disables the exact
        # match the recorder relies on and forces the time-bound fallback.
        "rows_without_id": ids.get("None", 0),
    }


def impossible_values(rows):
    """Every impossible segment value actually present, by segment."""
    found = {}
    for row in rows:
        for name, value in _segments(row).items():
            if (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and value < 0
            ):
                bucket = found.setdefault(name, [])
                bucket.append({
                    "at": row.get("at"),
                    "order_id": row.get("order_id"),
                    "value": value,
                })
    return found


def guard_fired(rows):
    """Did the impossible-value guard actually run on this data?"""
    labels = Counter(row.get("fill_time_source") for row in rows)
    return {
        "impossible_value_rows": labels.get("impossible_value", 0),
        "exchange_created_at_rows": labels.get("exchange_created_at", 0),
        "observed_on_poll_rows": labels.get("observed_on_poll", 0),
    }


def audit(rows):
    """Everything the tool reports, as one dict."""
    cov = coverage(rows)
    bad = impossible_values(rows)
    ids = order_id_distribution(rows)
    guard = guard_fired(rows)
    total_impossible = sum(len(v) for v in bad.values())

    problems = []
    if ids["reused"]:
        problems.append(
            f"order_id {ids['modal']} appears on {ids['modal_count']} of "
            f"{len(rows)} rows ({ids['modal_share']:.0%}); the fill match "
            f"key is not identifying an order"
        )
    if total_impossible:
        worst = max(bad, key=lambda k: len(bad[k]))
        problems.append(
            f"{total_impossible} impossible segment values, worst in "
            f"{worst} (minimum {min(v['value'] for v in bad[worst]):,.0f} "
            f"ms)"
        )
    if total_impossible and not guard["impossible_value_rows"]:
        problems.append(
            "impossible values are present but no row carries "
            "fill_time_source='impossible_value', so the refusal guard "
            "in mark_fill() is not running on the path that wrote them"
        )
    missing_headline = cov[HEADLINE_SEGMENT]
    if missing_headline["missing"] == len(rows) and rows:
        problems.append(
            f"{HEADLINE_SEGMENT} was never measured on any row: "
            "decided_at_epoch_ms is not reaching the latency trace"
        )
    if ids["rows_without_id"] == len(rows) and rows:
        problems.append(
            "no row carries an order_id, so the recorder cannot exact-"
            "match a fill and falls back to side + time bound"
        )

    if not rows:
        verdict = "NO_DATA"
    elif total_impossible or ids["reused"] or problems:
        verdict = "UNFIT"
    else:
        verdict = "FIT"

    return {
        "records": len(rows),
        "verdict": verdict,
        "coverage": cov,
        "impossible_by_segment": {k: len(v) for k, v in bad.items()},
        "impossible_examples": {k: v[:3] for k, v in bad.items()},
        "order_ids": ids,
        "guard": guard,
        "problems": problems,
    }


def render(result):
    lines = [
        f"records       {result['records']}",
        f"VERDICT       {result['verdict']}",
    ]
    for name, stats in result["coverage"].items():
        cov = stats["coverage"]
        lines.append(
            f"  {name:<22} measured={stats['measured']:<5} "
            f"missing={stats['missing']:<5} "
            f"impossible={stats['impossible']:<5} "
            f"coverage={'n/a' if cov is None else format(cov, '.0%')}"
        )
    ids = result["order_ids"]
    lines.append(
        f"order ids     distinct={ids['distinct']} "
        f"modal={ids['modal']} x{ids['modal_count']} "
        f"({'REUSED' if ids['reused'] else 'ok'})"
    )
    guard = result["guard"]
    lines.append(
        f"guard         impossible_value={guard['impossible_value_rows']} "
        f"exchange_created_at={guard['exchange_created_at_rows']} "
        f"observed_on_poll={guard['observed_on_poll_rows']}"
    )
    if result["problems"]:
        lines.append("problems:")
        for problem in result["problems"]:
            lines.append("  - " + problem)
    if result["verdict"] == "UNFIT":
        lines.append(
            "\nThis file cannot support a latency claim. Fix the "
            "problems above,\nthen re-run: until then any latency number "
            "computed from it\nis a number about a bug."
        )
    return "\n".join(lines)


def main(argv=None):
    from core.revision_lock import revision_lock

    lock = revision_lock("latency_audit")
    lock.start()
    parser = argparse.ArgumentParser(
        description="Is the demo latency telemetry fit to use?"
    )
    parser.add_argument("--path", default=None)
    args = parser.parse_args(argv)

    if args.path:
        path = Path(args.path)
    else:
        from core.paths import DATA_DIR

        path = Path(DATA_DIR) / "execution" / "demo_latency.jsonl"

    if not path.exists():
        print(f"latency_audit: no latency journal at {path}")
        return 2

    result = audit(load_rows(path))
    result["path"] = str(path)
    print(render(result))
    # The audit reads code (latency.py, demo_recorder.py) and a journal
    # other writers append to. If the tree moved while it ran, the
    # findings describe no single revision and must not be read as one.
    for line in lock.report():
        print(line)
    # FIT exits 0. UNFIT exits 1: this is a real, actionable finding, not
    # an absence of data. NO_DATA exits 2.
    return {"FIT": 0, "UNFIT": 1}.get(result["verdict"], 2)


if __name__ == "__main__":
    raise SystemExit(main())
