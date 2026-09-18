"""
Nightly memory for AEGIS learning.

The evidence table answers "how does each strategy|regime group look
right now". Memory answers the questions evidence cannot:

- trend: is this strategy improving or decaying versus previous nights,
- history: what did the numbers look like last week, last month,
- verdict: should this strategy keep trading, keep accumulating
  sample, or be paused.

One JSON snapshot is appended per nightly run (app shutdown or
``python -m learning memory``) to ``data/learning/memory.json``. The
latest snapshot's verdicts are read by ``config.strategy_config`` to
pause strategies whose evidence is bad across regimes, so bad
strategies stop generating trades just to be validated.

Verdict rules (strategy-level, across all regimes):

- keep:       at least RESUME_MIN_TRADES trades and positive expectancy,
- pause:      at least PAUSE_MIN_TRADES trades, negative expectancy,
              observed in at least PAUSE_MIN_REGIMES distinct regimes,
- accumulate: everything else (too little sample to judge).

Read-only with respect to trades: memory never edits records, it only
summarises them.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

MEMORY_PATH = DATA_DIR / "learning" / "memory.json"

MAX_SNAPSHOTS = 90

# Pause a strategy only when the case is unambiguous: enough trades,
# clearly negative expectancy, and the losses are not a single-regime
# fluke. Below these bars the verdict is "accumulate", never "pause".
PAUSE_MIN_TRADES = 30
PAUSE_MIN_REGIMES = 2

# Resuming (verdict "keep") uses the stricter validation bar so a
# paused strategy only returns on genuinely good evidence.
RESUME_MIN_TRADES = 50


def build_memory(records, memory_path=None):
    """
    Build a memory snapshot from learning records.

    Trends (``changes``) compare against the latest snapshot already on
    disk, so the first-ever run reports no changes.
    """

    previous = _latest_snapshot(memory_path or MEMORY_PATH)
    verdicts = strategy_verdicts(records)

    total_pnl = sum(float(r.get("pnl") or 0.0) for r in records)
    count = len(records)
    snapshot = {
        "generated_at": datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ),
        "trades": count,
        "net_pnl": round(total_pnl, 8),
        "expectancy": round(total_pnl / count, 8) if count else 0.0,
        "strategies": verdicts,
        "changes": _trend(previous, verdicts),
        "verdict_changes": _verdict_changes(previous, verdicts),
        "paused": sorted(
            name
            for name, verdict in verdicts.items()
            if verdict["verdict"] == "pause"
        ),
    }
    return snapshot


def strategy_verdicts(records):
    """Group records per strategy and assign keep/pause/accumulate."""

    from learning.evidence import _metrics

    by_strategy = {}
    for record in records:
        name = str(record.get("strategy") or "unknown")
        by_strategy.setdefault(name, []).append(record)

    verdicts = {}
    for name, rows in sorted(by_strategy.items()):
        metrics = _metrics(rows)
        regimes_used = sorted(
            {str(r.get("regime") or "unknown") for r in rows}
        )
        verdicts[name] = {
            **metrics,
            "regimes": len(regimes_used),
            "regimes_used": regimes_used,
            "verdict": _verdict(metrics, len(regimes_used)),
        }
    return verdicts


def _verdict(metrics, regime_count):
    if (
        metrics["trades"] >= RESUME_MIN_TRADES
        and metrics["expectancy"] > 0
    ):
        return "keep"
    if (
        metrics["trades"] >= PAUSE_MIN_TRADES
        and metrics["expectancy"] < 0
        and regime_count >= PAUSE_MIN_REGIMES
    ):
        return "pause"
    return "accumulate"


def _verdict_changes(previous, current_verdicts):
    """Strategies whose verdict changed since the previous snapshot."""

    changes = []
    for name, current in current_verdicts.items():
        before = (previous or {}).get("strategies", {}).get(name)
        if not before:
            continue
        old = before.get("verdict")
        new = current["verdict"]
        if old != new:
            changes.append(f"{name}: {old} -> {new}")
    return changes


def _trend(previous, current_verdicts):
    """Per-strategy deltas versus the previous snapshot."""

    changes = {}
    for name, current in current_verdicts.items():
        before = (previous or {}).get("strategies", {}).get(name)
        if not before:
            continue
        new_trades = current["trades"] - before["trades"]
        if new_trades <= 0:
            continue
        changes[name] = {
            "new_trades": new_trades,
            "win_rate_delta": round(
                current["win_rate"] - before["win_rate"], 2
            ),
            "expectancy_delta": round(
                current["expectancy"] - before["expectancy"], 8
            ),
        }
    return changes


def save_memory(snapshot, memory_path=None):
    """Append a snapshot, keeping the most recent MAX_SNAPSHOTS."""

    memory_path = Path(memory_path or MEMORY_PATH)
    memory_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(memory_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    snapshots = data.get("snapshots", [])
    snapshots.append(snapshot)
    data["snapshots"] = snapshots[-MAX_SNAPSHOTS:]
    memory_path.write_text(
        json.dumps(data, indent=2, sort_keys=True), encoding="utf-8"
    )
    return memory_path


def load_memory(memory_path=None):
    """Return all stored snapshots (empty list when none exist)."""

    try:
        data = json.loads(
            Path(memory_path or MEMORY_PATH).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return []
    return data.get("snapshots", [])


def _latest_snapshot(memory_path=None):
    snapshots = load_memory(memory_path)
    return snapshots[-1] if snapshots else None


def print_memory(snapshot):
    """Human-readable summary of one snapshot."""

    print(
        f"Memory snapshot {snapshot['generated_at']} — "
        f"{snapshot['trades']} trades, "
        f"expectancy {snapshot['expectancy']:.4f}"
    )
    print()
    print(
        f"{'strategy':<20} {'trades':>6} {'win%':>6} "
        f"{'expect':>9} {'regimes':>7}  verdict"
    )
    for name, verdict in snapshot["strategies"].items():
        print(
            f"{name:<20} {verdict['trades']:>6} "
            f"{verdict['win_rate']:>6.1f} {verdict['expectancy']:>9.4f} "
            f"{verdict['regimes']:>7}  {verdict['verdict']}"
        )
    if snapshot["paused"]:
        print()
        print(f"PAUSED (live trading): {', '.join(snapshot['paused'])}")
    if snapshot["changes"]:
        print()
        print("Since last snapshot:")
        for name, change in snapshot["changes"].items():
            print(
                f"  {name}: +{change['new_trades']} trades, "
                f"win rate {change['win_rate_delta']:+.1f}, "
                f"expectancy {change['expectancy_delta']:+.4f}"
            )
    if snapshot.get("verdict_changes"):
        print()
        print("Verdict changes:")
        for change in snapshot["verdict_changes"]:
            print(f"  {change}")
