"""Round analysis: parse the four exports, print loss contributors."""
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent / "data" / "backtests"


def load(name):
    path = BASE / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def main():
    for name in (
        "BTCUSD_SWING_latest.json",
        "BTCUSD_SCALP_latest.json",
        "ETHUSD_SWING_latest.json",
        "ETHUSD_SCALP_latest.json",
    ):
        data = load(name)
        if data is None:
            print(f"--- {name}: not written yet ---")
            continue
        summary = data.get("summary") or {}
        print(f"=== {name} ===")
        print(
            f"  {summary.get('total_trades')} trades | win "
            f"{summary.get('win_rate')}% | net {summary.get('net_pnl')} | "
            f"fees {summary.get('total_fees')} | gross {summary.get('gross_pnl')} | "
            f"fee/net-basis {round(abs((summary.get('total_fees') or 0) / max(abs(summary.get('gross_pnl') or 0), 1e-9)) * 100, 1)}% of |gross|"
        )
        print(
            f"  long {summary.get('long_trades')}t/{summary.get('long_win_rate')}% "
            f"short {summary.get('short_trades')}t/{summary.get('short_win_rate')}% | "
            f"avgR {summary.get('average_r')} | maxDD {summary.get('max_drawdown')}"
        )
        for row in (data.get("strategy_ranking") or [])[:5]:
            print(
                f"    {row['rank']:>2} {row['strategy']:<18} "
                f"{row['trades']:>4}t win {row['win_rate']:.1f}% "
                f"pnl {row['pnl']:.3f} pf {row['profit_factor']:.3f} "
                f"avgR {row['average_r']:.3f}"
            )
        print()


if __name__ == "__main__":
    main()
