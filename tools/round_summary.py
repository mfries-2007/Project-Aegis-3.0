"""
Summarize the 4-launcher backtest round from data/backtests/*_latest.json.

Reads the compact run exports written by the launchers (one per
symbol|mode) and prints a single evidence block: per-run summaries,
per-strategy tables, and round-level aggregates for the readiness doc.
Run any time; missing exports are reported, never invented.

    python -m tools.round_summary
"""

import json
import time

from core.paths import DATA_DIR

ROUND_FILES = {
    ("BTCUSD", "SCALP"): "BTCUSD_SCALP_latest.json",
    ("BTCUSD", "SWING"): "BTCUSD_SWING_latest.json",
    ("ETHUSD", "SCALP"): "ETHUSD_SCALP_latest.json",
    ("ETHUSD", "SWING"): "ETHUSD_SWING_latest.json",
}

_BACKTEST_DIR = DATA_DIR / "backtests"


def _load(symbol, mode):
    path = _BACKTEST_DIR / ROUND_FILES[(symbol, mode)]
    if not path.exists():
        return None, None
    with open(path, encoding="utf-8") as handle:
        return json.load(handle), path.stat().st_mtime


def _fmt(value, pattern="{:.2f}", dash="--"):
    if value is None:
        return dash
    try:
        return pattern.format(float(value))
    except (TypeError, ValueError):
        return str(value)


def _pct(value):
    return _fmt(value, "{:.1f}%")


def _money(value):
    return _fmt(value, "${:.2f}")


def _age(mtime):
    if not mtime:
        return ""
    minutes = (time.time() - mtime) / 60
    if minutes < 90:
        return f" [export {minutes:.0f} min old]"
    return f" [export {minutes / 60:.1f} h old]"


def summarize_run(export, mtime=None):
    """One symbol|mode block: headline numbers + strategy table."""
    if export is None:
        return "  (export missing - launcher has not run yet)"
    summary = export.get("summary") or {}
    lines = [
        f"  [{export.get('symbol')}|{export.get('mode')}]"
        f" candles={_fmt(export.get('candles'), '{:.0f}')}"
        f"{_age(mtime)}",
        f"  trades={_fmt(summary.get('total_trades'), '{:.0f}')}"
        f"  win_rate={_pct(summary.get('win_rate'))}"
        f"  net_pnl={_money(summary.get('net_pnl'))}"
        f"  fees={_money(summary.get('total_fees'))}"
        f"  gross={_money(summary.get('gross_pnl'))}"
        f"  PF={_fmt(summary.get('profit_factor'))}"
        f"  avg_R={_fmt(summary.get('average_r'))}"
        f"  maxDD={_pct(summary.get('max_drawdown'))}",
        (
            f"  long:  n={_fmt(summary.get('long_trades'), '{:.0f}')}"
            f"  wr={_pct(summary.get('long_win_rate'))}"
            f"  pnl={_money(summary.get('long_pnl'))}"
            f"  |  short: n={_fmt(summary.get('short_trades'), '{:.0f}')}"
            f"  wr={_pct(summary.get('short_win_rate'))}"
            f"  pnl={_money(summary.get('short_pnl'))}"
        ),
    ]
    ranking = export.get("strategy_ranking") or []
    if ranking:
        lines.append("  strategy ranking (worst avg-R impact first):")
        for row in ranking:
            lines.append(
                f"    #{row.get('rank')} {_fmt(row.get('strategy')):18}"
                f" trades={_fmt(row.get('trades'), '{:.0f}')}"
                f" wr={_pct(row.get('win_rate'))}"
                f" avgR={_fmt(row.get('average_r'))}"
                f" pnl={_money(row.get('pnl'))}"
                f" PF={_fmt(row.get('profit_factor'))}"
            )
    return "\n".join(lines)


def build_round_summary():
    """Full round text; also returned as a string for the doc update."""
    exports = {
        (symbol, mode): _load(symbol, mode)
        for (symbol, mode) in ROUND_FILES
    }
    runs = []
    lines = ["=== 4-launcher backtest round ==="]
    for (symbol, mode), (export, mtime) in exports.items():
        runs.append(export)
        lines.append(f"{symbol} {mode}:")
        lines.append(summarize_run(export, mtime))

    completed = [e for e in runs if e]
    if completed:
        total_trades = sum(
            (e.get("summary") or {}).get("total_trades") or 0 for e in completed
        )
        total_net = sum(
            (e.get("summary") or {}).get("net_pnl") or 0 for e in completed
        )
        total_fees = sum(
            (e.get("summary") or {}).get("total_fees") or 0 for e in completed
        )
        wins = sum((e.get("summary") or {}).get("wins") or 0 for e in completed)
        losses = sum((e.get("summary") or {}).get("losses") or 0 for e in completed)
        decided = wins + losses
        wr = (wins / decided * 100) if decided else None
        lines.append("ROUND TOTALS:")
        lines.append(
            f"  runs={len(completed)}/4  trades={total_trades}"
            f"  wins={wins}  losses={losses}"
            f"  win_rate={_pct(wr)}"
            f"  net_pnl={_money(total_net)}"
            f"  fees={_money(total_fees)}"
        )
        lines.append(f"(exports: {_BACKTEST_DIR})")
    else:
        lines.append("No exports found yet.")
    return "\n".join(lines), exports


def main():
    text, _ = build_round_summary()
    print(text)


if __name__ == "__main__":
    main()
