"""Offline DOGE SWING dev-vs-holdout transfer diagnosis (2026-10-26).

The D6 candidate passed 5/6 dev bars (netR +0.3033, PF 1.3424, WR
38.9%, share 20.3%) then MISSED its one-shot holdout (netR -0.0366,
PF 0.9494, WR 29.3%, share 261.5% -- gross +0.22 vs fees 0.58). This
script answers WHERE the edge went, entirely offline:

  1. Window regime: dev slice vs holdout slice on the raw 1m candles
     (realized vol, daily drift, range, worst days, crash days) --
     the 'regime change' hypothesis, measured.
  2. Holdout ledger decomposition (41 trades): exit reason, session
     (engine's own SessionEngine map on candle time), side, regime
     tag, duration, R-distribution -- against the D6 dev numbers
     printed in data/reports/doge_dev_D6_2026_10_25.log.
  3. When data/reports/doge_dev_last_run.json holds a D6-ledger
     reproduction (n=72, checked via --expect-dev-n), the same
     decomposition runs on the dev ledger too, so both windows are
     compared trade-for-trade under identical arithmetic.

    python -X utf8 data/reports/doge_transfer_diag.py [--expect-dev-n 72]

NO engine run, NO strategy change: this is the 'check the data and
existing strategy first' step before any repair round is registered.
"""

from __future__ import annotations

import json
import math
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, ".")

from decision.session_engine import SessionEngine  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402
from tools.doge_dev_harness import DEV_END_UTC  # noqa: E402

HOLDOUT_CK = Path("data/reports/doge_holdout_last_run.json")
DEV_CK = Path("data/reports/doge_dev_last_run.json")


def window_stats(candles, label):
    """Realized-vol / drift / range profile of a candle window."""
    times = [c["time"] for c in candles]
    by_day = {}
    for c in candles:
        day = int(c["time"] // 86400)
        b = by_day.setdefault(day, [c["open"], c["high"], c["low"], c["close"]])
        b[1] = max(b[1], c["high"])
        b[2] = min(b[2], c["low"])
        b[3] = c["close"]
    day_rets = []
    day_ranges = []
    for day in sorted(by_day):
        o, h, lo, cl = by_day[day]
        if o > 0:
            day_rets.append((cl - o) / o)
            day_ranges.append((h - lo) / o)
    # 1h realized vol annualized-ish is overkill; report daily numbers.
    rets = day_rets
    vol = statistics.pstdev(rets) if len(rets) > 1 else 0.0
    worst = sorted(rets)[:5]
    best = sorted(rets)[-3:]
    span_days = (times[-1] - times[0]) / 86400.0 if len(times) > 1 else 0
    out = {
        "label": label,
        "candles": len(candles),
        "days": round(span_days, 1),
        "from": _ts(times[0]) if times else "-",
        "to": _ts(times[-1]) if times else "-",
        "daily_ret_mean": round(statistics.mean(rets), 5) if rets else None,
        "daily_ret_sd": round(vol, 5),
        "daily_range_mean": round(statistics.mean(day_ranges), 5) if day_ranges else None,
        "worst_days": [round(x, 4) for x in worst],
        "best_days": [round(x, 4) for x in best],
        "days_down_gt_5pct": sum(1 for r in rets if r < -0.05),
        "days_abs_gt_5pct": sum(1 for r in rets if abs(r) > 0.05),
    }
    return out


def _ts(t):
    import datetime as dt
    return dt.datetime.fromtimestamp(t, tz=dt.UTC).strftime("%Y-%m-%d")


def ledger_decomp(ck, label):
    if isinstance(ck, (str, Path)):
        ck = json.loads(Path(ck).read_text(encoding="utf-8"))
    rep = ck.get("report") or {}
    trades = rep.get("trade_summaries") or []
    n = len(trades)
    if not n:
        return {"label": label, "n": 0}
    rs = [t.get("r_multiple") for t in trades if t.get("r_multiple") is not None]
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    sess = SessionEngine()
    sessions = Counter()
    for t in trades:
        # session at ENTRY time, engine's own map
        import datetime as dt
        opened = t.get("opened_at")
        if isinstance(opened, str):
            opened = dt.datetime.fromisoformat(opened.replace("Z", "+00:00")).timestamp()
        sessions[sess.calculate_at(opened)["session"]] += 1
    exits = Counter(t.get("exit_reason") for t in trades)
    sides = Counter(t.get("side") for t in trades)
    strats = Counter(t.get("strategy") for t in trades)
    regimes = Counter(t.get("regime") for t in trades)
    durations = [t.get("duration_hours") or 0 for t in trades]
    gross = rep.get("gross_pnl")
    fees = rep.get("total_fees")
    net_rs = [
        t["pnl"] / t["risk_amount"]
        for t in trades
        if t.get("risk_amount")
    ]
    return {
        "label": label,
        "n": n,
        "win_rate": round(100.0 * len(wins) / n, 1),
        "netR_mean": round(statistics.mean(net_rs), 4) if net_rs else None,
        "r_mean": round(statistics.mean(rs), 4) if rs else None,
        "avg_winR": round(statistics.mean(wins), 3) if wins else None,
        "avg_lossR": round(statistics.mean(losses), 3) if losses else None,
        "n_wins": len(wins),
        "n_losses": len(losses),
        "gross": round(gross, 4) if gross is not None else None,
        "fees": round(fees, 4) if fees is not None else None,
        "exit_reasons": dict(exits.most_common()),
        "sessions": dict(sessions.most_common()),
        "sides": dict(sides.most_common()),
        "strategies": dict(strats.most_common(8)),
        "regimes": dict(regimes.most_common(8)),
        "avg_duration_h": round(statistics.mean(durations), 1),
        "p_le0_note": "bootstrap in run logs",
    }


def main():
    expect_dev_n = None
    if "--expect-dev-n" in sys.argv:
        expect_dev_n = int(sys.argv[sys.argv.index("--expect-dev-n") + 1])

    candles = CandleService().load(symbol="DOGEUSD", resolution="1m")
    if not candles:
        print("NO CANDLES")
        return 2
    dev_end = DEV_END_UTC.timestamp()
    dev_c = [c for c in candles if c["time"] < dev_end]
    hold_c = [c for c in candles if c["time"] >= dev_end]

    print("=" * 64)
    print("DOGE SWING -- transfer diagnosis (OFFLINE, no engine)")
    print("=" * 64)

    ws_dev = window_stats(dev_c, "DEV")
    ws_hold = window_stats(hold_c, "HOLDOUT")
    print("\n-- window regime --")
    for ws in (ws_dev, ws_hold):
        print(json.dumps(ws, indent=1))

    print("\n-- holdout ledger (frozen D6) --")
    print(json.dumps(ledger_decomp(HOLDOUT_CK, "HOLDOUT"), indent=1))

    if DEV_CK.exists():
        dev_ck = json.loads(DEV_CK.read_text(encoding="utf-8"))
        n_dev = dev_ck.get("n_trades")
        env = dev_ck.get("env") or {}
        print("\n-- dev ledger checkpoint --")
        print(f"n_trades={n_dev} env={json.dumps(env)}")
        if expect_dev_n is None or n_dev == expect_dev_n:
            print(json.dumps(ledger_decomp(DEV_CK, "DEV"), indent=1))
        else:
            print(f"SKIP decomp: checkpoint n={n_dev} != expected D6 n="
                  f"{expect_dev_n} (checkpoint holds a later run's ledger)")

    out = Path("data/reports/doge_transfer_diag.json")
    out.write_text(json.dumps({
        "window_dev": ws_dev,
        "window_holdout": ws_hold,
        "holdout_ledger": ledger_decomp(HOLDOUT_CK, "HOLDOUT"),
    }, indent=2, default=str), encoding="utf-8")
    print(f"\n-> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
