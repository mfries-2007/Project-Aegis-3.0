"""
Live state of the ML advisor, for the terminal panel.

    python -m learning.advisor_state

WHY THIS EXISTS
---------------
The fee tier has a panel section that says whether the measured rate is
drifting from the modelled one. The ML layer had nothing, which is how
83,148 advisories accumulated with a multiplier of 1.0 on every single
row and nobody noticed for months.

A multiplier sitting at 1.0 forever READS like a tuned parameter that
happens to be neutral. It is not. It means the model was consulted and
declined to answer, every time -- a sample-size or threshold problem in
`advisor.py`, not a passing result. An unconsulted model and a
consulted-and-silent one differ only in the log, and the log is the
only place that difference was visible.

LAYERING
--------
`app/` may not import `execution/` -- tests/test_execution_safety.py
forbids it. This module therefore reads `data/` directly and lives in
`learning/`, which `app/` is allowed to import. It deliberately does
NOT call into `tools/advisory_score.py` either: a panel must not import
a command-line script, and this needs to stay importable with no
side effects.

COSTS
-----
One streaming pass over the advisory journal plus one over the trade
journal. The advisory file is ~23MB and grows on every decision, so
nothing here decodes it whole and nothing is cached across calls -- the
panel is refreshed by hand, and a stale cache would be exactly the
failure this section exists to catch.
"""

from __future__ import annotations

import json
from pathlib import Path

ADVISORY_RELATIVE = ("learning", "advisories.jsonl")
DRIFT_RELATIVE = ("learning", "drift_report.json")
JOURNAL_RELATIVE = ("journal", "trades.jsonl")

MIN_TRADES_PER_BUCKET = 20

POSITIVE = {"favour", "favourable", "take", "positive"}
NEGATIVE = {"avoid", "caution", "reduce", "negative"}


def _data_path(*parts):
    from core.paths import DATA_DIR

    return Path(DATA_DIR).joinpath(*parts)


def _scan_advisories(path):
    """One pass: totals, verdict histogram, and whether anything moved."""
    verdicts = {}
    buckets = {}
    total = 0
    moved = 0
    trusted = 0
    with_probability = 0
    unreadable = 0
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                unreadable += 1
                continue
            total += 1
            verdict = str(row.get("verdict") or "<none>")
            verdicts[verdict] = verdicts.get(verdict, 0) + 1
            key = (
                row.get("strategy") or "<none>",
                str(row.get("side") or "<none>").upper(),
            )
            per_bucket = buckets.setdefault(key, {})
            per_bucket[verdict] = per_bucket.get(verdict, 0) + 1
            multiplier = row.get("multiplier")
            if isinstance(multiplier, (int, float)) and multiplier != 1.0:
                moved += 1
            if row.get("model_trusted"):
                trusted += 1
            if isinstance(row.get("probability"), (int, float)):
                with_probability += 1
    return {
        "advisories": total,
        "verdicts": verdicts,
        # Collected here rather than in a second pass: the journal is
        # ~23MB of JSON and decoding it twice took the panel refresh to
        # 22s, which is long enough that an operator stops using it.
        "buckets": buckets,
        "rows_moved": moved,
        "rows_with_probability": with_probability,
        "trusted": trusted,
        "trusted_rate": round(trusted / total, 6) if total else None,
        # "Never advised" needs BOTH conditions. A single trusted row
        # with a neutral multiplier is the model speaking without
        # moving anything, which is not silence.
        "never_advised": total > 0 and moved == 0 and trusted == 0,
        "unreadable": unreadable,
    }


def _drift(path=None):
    path = Path(path) if path is not None else _data_path(*DRIFT_RELATIVE)
    if not path.exists():
        return {"available": False}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"available": False}
    latest = payload.get("latest")
    if not isinstance(latest, dict):
        # A drift report with no `latest` is a report that never ran.
        # Saying STABLE here would be the same lie as a measured zero.
        return {"available": False}
    if latest.get("evaluated") is False:
        # The run happened and decided it had too little data to judge.
        # That is not a clean bill of health and not a drift finding.
        return {"available": False, "reason": "NOT EVALUATED"}

    # `drifted` is a LIST of feature names on the real report
    # (data/learning/drift_report.json), not a boolean. bool() on a
    # non-empty list happens to give the right answer, but it also
    # throws away WHICH features drifted -- which is the only part an
    # operator can act on. Normalise both shapes.
    raw = latest.get("drifted")
    if isinstance(raw, (list, tuple, set)):
        names = sorted(str(name) for name in raw)
    elif raw:
        names = [str(raw)]
    else:
        names = []

    return {
        "available": True,
        "drifted": bool(names),
        "drifted_features": names,
        # The real report's confidence_multiplier is the number that
        # actually gates trades; null_mean/threshold do not exist on it
        # and are read defensively for older reports that had them.
        "confidence_multiplier": latest.get("confidence_multiplier"),
        "eligible_rows": latest.get("eligible_rows"),
        "null_mean": latest.get("null_mean"),
        "threshold": latest.get("threshold"),
        "at": latest.get("at") or latest.get("time"),
    }


def _scored(advisory_buckets, journal_path, min_trades):
    """How much of the advisory stream can be scored at all.

    Counts trades per (strategy, side) bucket and asks how many
    advisory buckets have both a dominant verdict and enough trades
    behind them. Deliberately a COUNT, not a verdict: the panel reports
    whether the question is answerable, and
    `tools/advisory_score.py` is what answers it.
    """
    trade_counts = {}
    if journal_path.exists():
        with open(journal_path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                key = (
                    row.get("strategy") or "<none>",
                    str(row.get("recommendation") or "<none>").upper(),
                )
                trade_counts[key] = trade_counts.get(key, 0) + 1

    scorable = 0
    for key, verdicts in advisory_buckets.items():
        total = sum(verdicts.values())
        top = max(verdicts.values())
        if top / total <= 0.5:
            continue  # a tie is not an opinion
        dominant = max(verdicts, key=verdicts.get)
        if dominant not in POSITIVE and dominant not in NEGATIVE:
            continue  # "no_evidence" is a refusal, not a stance
        if trade_counts.get(key, 0) >= min_trades:
            scorable += 1
    return {
        "scored_buckets": scorable,
        "advisory_buckets": len(advisory_buckets),
        "trade_buckets": len(trade_counts),
    }


def advisory_state(min_trades=MIN_TRADES_PER_BUCKET, advisory_path=None,
                   journal_path=None, drift_path=None):
    """Everything the panel renders, in one dict.

    Never raises for missing or damaged data: an absent journal is a
    normal early state and the panel has to render something.
    """
    adv_path = Path(advisory_path or _data_path(*ADVISORY_RELATIVE))
    journal_path = Path(journal_path or _data_path(*JOURNAL_RELATIVE))

    scan = _scan_advisories(adv_path)
    if scan is None:
        return {"available": False}

    scored = _scored(scan.pop("buckets"), journal_path, min_trades)
    state = dict(scan)
    state.update(scored)
    state["drift"] = _drift(drift_path)
    state["available"] = True
    state["verdict"] = (
        "SCORABLE" if scored["scored_buckets"] else "INCONCLUSIVE"
    )
    state["path"] = str(adv_path)
    return state


def _main():
    state = advisory_state()
    if not state.get("available"):
        print(f"advisor_state: no advisory journal at {state.get('path')}")
        return 2
    print(f"journal        {state['path']}")
    print(f"advisories     {state['advisories']}")
    print("verdicts       " + ", ".join(
        f"{k}={v}" for k, v in sorted(
            state["verdicts"].items(), key=lambda kv: -kv[1]
        )
    ))
    print(f"rows moved     {state['rows_moved']}")
    print(f"trusted rate   {state['trusted_rate']}")
    print(f"with prob.     {state['rows_with_probability']}")
    print(f"scorable       {state['scored_buckets']} of "
          f"{state['advisory_buckets']} advisory buckets "
          f"({state['trade_buckets']} trade buckets)")
    print(f"verdict        {state['verdict']}")
    drift = state["drift"]
    if drift.get("available"):
        print(f"drift          "
              f"{'DRIFTED' if drift.get('drifted') else 'STABLE'}")
    else:
        print("drift          NOT MEASURED (differs from stable)")
    if state["never_advised"]:
        print(
            "\nTHE MODEL HAS NEVER ADVISED: multiplier 1.0 and untrusted on "
            "every row.\nNothing the ML layer has done could have changed a "
            "decision."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
