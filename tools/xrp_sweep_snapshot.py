"""Snapshot of every XRP sweep artifact on disk, read back through its real shape."""
import json
from pathlib import Path

SWEEP_DIR = Path("data/backtests/xrp_sweep")


def aperture(path: Path) -> dict:
    blob = json.loads(path.read_text(encoding="utf-8"))
    m = blob.get("metrics", {})
    return {
        "path": str(path),
        "date": blob.get("date"),
        "symbol": blob.get("symbol"),
        "mode": blob.get("mode"),
        "stamp_utc": blob.get("stamp_utc"),
        "candidate_path": blob.get("candidate_path"),
        "exit_model": m.get("exit_model"),
        "total_trades": m.get("total_trades"),
        "net_pnl": m.get("net_pnl"),
        "profit_factor": m.get("profit_factor"),
        "fee_share": m.get("fee_share_of_move"),
        "max_dd": m.get("max_drawdown"),
        "expectancy": m.get("expectancy"),
        "expectancy_ci_lower": m.get("expectancy_ci_lower"),
        "expectancy_ci_upper": m.get("expectancy_ci_upper"),
        "prob_expectancy_leq_zero": m.get("prob_expectancy_leq_zero"),
        "strategies": m.get("strategies"),
        "previous_path": blob.get("previous_path"),
        "baseline_path": blob.get("baseline_path"),
        "has_prev_deltas": "previous_deltas" in blob,
        "has_bl_deltas": "baseline_deltas" in blob,
        "prev_delta_count": len(blob.get("previous_deltas", [])),
        "bl_delta_count": len(blob.get("baseline_deltas", [])),
    }


if __name__ == "__main__":
    for p in sorted(SWEEP_DIR.glob("*.json")):
        r = aperture(p)
        print()
        print("===", r["path"], "===")
        for k in [
            "date",
            "symbol",
            "mode",
            "stamp_utc",
            "exit_model",
            "candidate_path",
            "total_trades",
            "net_pnl",
            "profit_factor",
            "fee_share",
            "max_dd",
            "expectancy",
            "expectancy_ci_lower",
            "expectancy_ci_upper",
            "prob_expectancy_leq_zero",
            "previous_path",
            "baseline_path",
            "has_prev_deltas",
            "has_bl_deltas",
            "prev_delta_count",
            "bl_delta_count",
        ]:
            print(f"  {k:20s}", r[k])
        print("  strategies:")
        for name, stats in (r["strategies"] or {}).items():
            print("     ", name, stats)
