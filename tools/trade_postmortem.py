"""Per-trade post-mortem: why each closed trade won or lost.

Operator directive (2026-10-27): *"analyse the trades ... where did it
lack, why it ended in loss or why it ended with profit, find every pro
and con ... analyse the trades and find the faults where did it go wrong
and correct them in strategies or whatever it is."*

    python -X utf8 -m tools.trade_postmortem            # all sources
    python -X utf8 -m tools.trade_postmortem --source paper
    python -X utf8 -m tools.trade_postmortem --symbol XRPUSD

WHAT IT DOES
------------
Walks every CLOSED trade the campaign has produced — paper ledger,
forward-replay ledgers, and the newest backtest exports as a reference —
and attributes each one to a single primary cause chosen from a fixed,
measurable taxonomy (no narrative, every label derived from fields the
row actually carries):

  TARGET_HIT       exit at take-profit — the setup did its job
  STOPPED_FAST     stopped in <= 15 min — entered into noise
  STOPPED_LATE     stopped after > 15 min — direction was wrong, not timing
  MANAGED_OUT      trailing / partial exit — exit policy decided
  FEE_PRESSURE     fees >= 30% of the move that paid them
  UNDERWATER_OPEN  entry immediately adverse (first exit before +0.5R)
  FULL_LOSS        -1R or worse

plus a per-trade PRO/CON line, then ranks the faults by count, by
dollars and by R so the NEXT registered round targets the largest one.

WHAT IT DOES NOT DO
-------------------
It never edits a strategy. A correction reaches a cell only the way
every other correction in this campaign does: a named fault becomes a
testable hypothesis, that hypothesis is registered with a prediction
band in the cell's procedure doc, and ONE engine round scores it. That
discipline is what kept the three SWING loops honest, and an automatic
"fix" would destroy it.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, ".")

PAPER = Path("data/paper_trading/trades.jsonl")
FORWARD = [Path("data/reports/forward_doge_trades.jsonl"),
           Path("data/reports/forward_eth_trades.jsonl")]
BACKTESTS = sorted(Path("data/backtests").glob("*_latest.json"))
OUT = Path("data/reports/trade_postmortem_2026_10_27.json")

FAST_STOP_MIN = 15.0
FEE_PRESSURE = 0.30
WATERLINE_R = -0.5

# The campaign's own symbols. Dollar totals are only comparable WITHIN
# one symbol, so the headline ranking is by R (unitless) and dollars are
# printed per source as context.
_ROSTER = {"BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD", "XRPUSD", "PAXGUSD"}

# A paper row whose NOTIONAL exceeds this cannot have come from this
# campaign's capital (the largest registered stake is $100). Two DOGE
# rows from 2026-10-02/03 carry 1.6M and 510k units — legacy sizing-bug
# artefacts — and one of them reports +$3,339, which would swallow every
# real number in the report. Such rows are DATA FAULTS: listed, never
# aggregated.
NOTIONAL_SANITY = 2500.0


# ----------------------------------------------------------------- loaders

def _iso_to_epoch(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return _dt.datetime.fromisoformat(str(value)).timestamp()
    except ValueError:
        return None


def load_paper():
    rows = []
    if not PAPER.exists():
        return rows
    for line in PAPER.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("status") != "CLOSED" or not r.get("closed_at"):
            continue
        entry, exit_ = r.get("entry_price"), r.get("exit_price")
        qty = r.get("quantity") or 0
        stop = r.get("stop_loss")
        risk = abs(entry - stop) * qty if (entry and stop and qty) else None
        pnl = r.get("realized_pnl") or 0.0
        fees = r.get("fees") or 0.0
        opened, closed = _iso_to_epoch(r.get("opened_at")), _iso_to_epoch(r.get("closed_at"))
        # `quantity` in this ledger is BASE UNITS (100 DOGE = 1 lot; the
        # test suite pins stored.quantity == 0.001 for a 1-lot BTC paper
        # order), so notional = quantity x price, with no lot multiply.
        notional = None
        try:
            notional = (qty or 0) * (entry or 0)
        except Exception:  # noqa: BLE001
            notional = None
        rows.append({
            "source": "paper",
            "id": r.get("id"),
            "symbol": r.get("symbol"),
            "mode": (r.get("metadata") or {}).get("session") or r.get("timeframe"),
            "strategy": r.get("strategy"),
            "confidence": (r.get("metadata") or {}).get("confidence"),
            "side": r.get("side"),
            "opened": opened, "closed": closed,
            "hold_min": (closed - opened) / 60.0 if (opened and closed) else None,
            "exit_reason": r.get("close_reason"),
            "pnl": pnl, "fees": fees, "gross": pnl + fees,
            "r": (pnl / risk) if risk else None,
            "risk": risk,                "session": _session_of(opened),
                "notional": notional,
                "suspect": bool(notional and notional > NOTIONAL_SANITY),
            })
    return rows


def load_forward():
    rows = []
    for path in FORWARD:
        if not path.exists():
            continue
        cell = "doge" if "doge" in path.name else "eth"
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            opened, closed = r.get("opened_at"), r.get("closed_at")
            rows.append({
                "source": f"forward_{cell}",
                "id": r.get("_key"),
                "symbol": r.get("symbol"),
                "mode": r.get("mode"),
                "strategy": r.get("strategy"),
                "confidence": r.get("confidence"),
                "side": r.get("side"),
                "opened": opened, "closed": closed,
                "hold_min": (r.get("duration_seconds") or 0) / 60.0,
                "exit_reason": r.get("exit_reason"),
                "pnl": r.get("pnl") or 0.0,
                "fees": (r.get("entry_fee") or 0) + (r.get("exit_fee") or 0),
                "gross": r.get("gross_pnl") or 0.0,
                "r": r.get("r_multiple"),
                "risk": r.get("risk_amount"),
                "session": _session_of(opened),
                "regime": r.get("regime"),
            })
    return rows


def load_backtest(limit=3):
    """Newest backtest exports, as the REFERENCE distribution."""
    rows = []
    for path in BACKTESTS[-limit:]:
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        for t in (d.get("trade_summaries") or []):
            risk = t.get("risk_amount")
            pnl = t.get("pnl")
            rows.append({
                "source": f"backtest:{path.stem}",
                "id": t.get("signal_id") or t.get("id"),
                "symbol": d.get("symbol"),
                "mode": d.get("mode"),
                "strategy": t.get("strategy"),
                "confidence": t.get("confidence"),
                "side": t.get("side"),
                "opened": t.get("opened_at"),
                "closed": t.get("closed_at"),
                "hold_min": t.get("hold_minutes") or t.get("duration_minutes"),
                "exit_reason": t.get("exit_reason"),
                "pnl": pnl, "fees": t.get("total_fees") or t.get("fees") or 0.0,
                "gross": t.get("gross_pnl"),
                "r": (pnl / risk) if (risk and pnl is not None) else t.get("r_multiple"),
                "risk": risk,
                "session": _session_of(t.get("opened_at")),
            })
    return rows


def _session_of(epoch):
    """The engine's own hour buckets (UTC), named for the report."""
    if not epoch:
        return "unknown"
    if isinstance(epoch, (int, float)) and epoch > 1e9:
        hour = _dt.datetime.fromtimestamp(epoch, _dt.timezone.utc).hour
    else:
        try:
            hour = _dt.datetime.fromisoformat(str(epoch)).hour
        except ValueError:
            return "unknown"
    if 0 <= hour < 7:
        return "ASIA"
    if 7 <= hour < 12:
        return "LONDON"
    if 12 <= hour < 16:
        return "LONDON_NEWYORK"
    if 16 <= hour < 21:
        return "NEWYORK"
    return "AFTER_HOURS"


# -------------------------------------------------------------- attribution

def attribute(t):
    """One primary cause per trade, from measurable fields only."""
    reason = str(t.get("exit_reason") or "").upper()
    hold = t.get("hold_min")
    r = t.get("r")
    pnl = t.get("pnl") or 0.0
    fees = abs(t.get("fees") or 0.0)
    gross = t.get("gross")
    if gross is None:
        gross = (pnl + fees) if pnl is not None else None

    if "TAKE" in reason or "TARGET" in reason and "TRAILING" not in reason:
        cause = "TARGET_HIT"
    elif "TRAILING" in reason or "PARTIAL" in reason:
        cause = "MANAGED_OUT"
    elif "STOP" in reason:
        cause = "STOPPED_FAST" if (hold is not None and hold <= FAST_STOP_MIN) else "STOPPED_LATE"
    else:
        cause = "OTHER_EXIT"

    # fee pressure overrides only when the trade still made money --
    # a win the fees ate is a different fault than a plain loss.
    if pnl > 0 and gross and abs(gross) > 0 and fees / abs(gross) >= FEE_PRESSURE:
        cause = "FEE_PRESSURE"
    if r is not None and r <= -1.0 and "STOP" in reason:
        cause = "FULL_LOSS"
    if r is not None and -WATERLINE_R > r > -1.0 and pnl < 0 and "STOP" in reason:
        # stopped after moving against entry but inside the waterline
        cause = "STOPPED_LATE" if (hold and hold > FAST_STOP_MIN) else "STOPPED_FAST"

    return cause


PRO_CON = {
    "TARGET_HIT": ("setup reached its objective", "none — replicate these conditions"),
    "MANAGED_OUT": ("exit policy capped the damage", "target/trail cut the winner early"),
    "STOPPED_FAST": ("loss capped at -1R", "entry fired into noise — timing/trigger, not direction"),
    "STOPPED_LATE": ("loss capped at -1R", "direction wrong — filter/condition, not timing"),
    "FEE_PRESSURE": ("trade was profitable", "costs took >=30% of the move — fill leg / fee tier"),
    "FULL_LOSS": ("none", "full -1R with no partial relief — stop placement or session"),
    "OTHER_EXIT": ("exit was rule-driven", "non-standard exit — check partial/ladder bookkeeping"),
}


def summarise(rows):
    closed = [r for r in rows if r.get("pnl") is not None]
    wins = [r for r in closed if r["pnl"] > 0]
    losses = [r for r in closed if r["pnl"] <= 0]
    rs = [r["r"] for r in closed if r.get("r") is not None]
    return {
        "n": len(closed),
        "wins": len(wins),
        "win_rate": (len(wins) / len(closed) * 100) if closed else 0.0,
        "net_pnl": sum(r["pnl"] for r in closed),
        "fees": sum(abs(r.get("fees") or 0.0) for r in closed),
        "avg_win": statistics.mean([r["pnl"] for r in wins]) if wins else 0.0,
        "avg_loss": statistics.mean([r["pnl"] for r in losses]) if losses else 0.0,
        "avg_r": statistics.mean(rs) if rs else None,
        "causes": Counter(r["_cause"] for r in closed),
        "by_cause_r": {},
        "by_session": Counter(r.get("session") for r in closed),
        "by_strategy": Counter(str(r.get("strategy")) for r in closed),
        "by_confidence": Counter(
            f"{(int(r['confidence']) // 5) * 5}-{(int(r['confidence']) // 5) * 5 + 4}"
            for r in closed if isinstance(r.get("confidence"), (int, float))
        ),
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["all", "paper", "forward", "backtest"], default="all")
    ap.add_argument("--symbol", default=None)
    args = ap.parse_args(argv)

    rows = []
    if args.source in ("all", "paper"):
        rows += load_paper()
    if args.source in ("all", "forward"):
        rows += load_forward()
    if args.source in ("all", "backtest"):
        rows += load_backtest()
    if args.symbol:
        rows = [r for r in rows if str(r.get("symbol")).upper() == args.symbol.upper()]

    # Junk rows (fixtures, GUI proofs, unnamed strategies) are not
    # evidence and must never enter a fault ranking.
    junk = {"TEST", "GUI_PROOF", "S", "", "NONE", "N/A"}
    rows = [
        r for r in rows
        if str(r.get("symbol") or "").upper() in _ROSTER
        and str(r.get("strategy") or "").strip().upper() not in junk
    ]

    for r in rows:
        r["_cause"] = attribute(r)
    clean = [r for r in rows if not r.get("suspect")]
    bad = [r for r in rows if r.get("suspect")]
    if bad:
        print("---- DATA FAULTS (excluded from every aggregate) ----")
        for r in bad:
            print(f"  {r.get('symbol')} {r.get('opened')} qty-notional "
                  f"${(r.get('notional') or 0):,.2f} pnl {r.get('pnl'):+.4f} "
                  f"strategy {r.get('strategy')!r} -> impossible sizing "
                  f"(notional > {NOTIONAL_SANITY:,.0f} = the 25% margin cap "
                  f"bound on the largest registered $100 stake)")
        print(f"  {len(bad)} row(s) excluded; fix the ledger before trusting it.\n")
    rows = clean
    closed = [r for r in rows if r.get("pnl") is not None]
    if not closed:
        print("no closed trades in scope")
        return 1

    summary = summarise(closed)

    # ---- headline -------------------------------------------------------
    print("=" * 72)
    print("TRADE POST-MORTEM")
    print("=" * 72)
    print(f"closed trades   : {summary['n']}")
    print(f"win rate        : {summary['win_rate']:.1f}%  "
          f"(avg win {summary['avg_win']:+.6f} / avg loss {summary['avg_loss']:+.6f})")
    print(f"net / fees      : {summary['net_pnl']:+.6f} / {summary['fees']:.6f}")
    if summary["avg_r"] is not None:
        print(f"avg R           : {summary['avg_r']:+.4f}")
    print(f"sources         : {dict(Counter(r['source'] for r in closed))}")

    # ---- ranked faults --------------------------------------------------
    print()
    print("---- faults ranked by net R (unitless; $ only comparable within one symbol) ----")
    agg = defaultdict(lambda: {"n": 0, "pnl": 0.0, "r": 0.0, "r_n": 0})
    for r in closed:
        a = agg[r["_cause"]]
        a["n"] += 1
        a["pnl"] += r["pnl"]
        if r.get("r") is not None:
            a["r"] += r["r"]
            a["r_n"] += 1
    for cause, a in sorted(agg.items(), key=lambda kv: kv[1]["r"]):
        pro, con = PRO_CON.get(cause, ("", ""))
        share = a["n"] / summary["n"] * 100
        print(f"  {cause:14} {a['n']:>4} ({share:4.1f}%)  $ {a['pnl']:+.6f}  "
              f"R {a['r']:+.3f}  [{a['r_n']} w/ R]")
        print(f"      pro: {pro}")
        print(f"      con: {con}")

    # ---- slices ---------------------------------------------------------
    print()
    for label, key in (("session", "by_session"), ("strategy", "by_strategy"),
                       ("confidence tier", "by_confidence")):
        counts = summary[key]
        if counts:
            print(f"---- by {label} ----")
            for k, v in sorted(counts.items(), key=lambda kv: -kv[1]):
                print(f"  {str(k):22} {v:>4}")
            print()

    # ---- per-trade table (last 40) --------------------------------------
    print("---- per-trade (newest 40) ----")
    print(f"  {'symbol':8} {'strat':16} {'hold':>7} {'exit':16} {'pnl':>10} {'R':>7}  cause")
    for r in sorted(closed, key=lambda r: -(r.get("closed") or 0))[:40]:
        hold = f"{r['hold_min']:.0f}m" if r.get("hold_min") is not None else "-"
        rr = f"{r['r']:+.2f}" if r.get("r") is not None else "-"
        print(f"  {str(r.get('symbol')):8} {str(r.get('strategy'))[:16]:16} "
              f"{hold:>7} {str(r.get('exit_reason'))[:16]:16} {r['pnl']:>10.6f} {rr:>7}  {r['_cause']}")

    # ---- persist --------------------------------------------------------
    payload = {
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        "summary": {k: (dict(v) if isinstance(v, Counter) else v)
                    for k, v in summary.items()},
        "fault_ranking": [
            {"cause": c, "n": a["n"], "net_pnl": a["pnl"], "net_r": a["r"],
             "pro": PRO_CON.get(c, ("", ""))[0], "con": PRO_CON.get(c, ("", ""))[1]}
            for c, a in sorted(agg.items(), key=lambda kv: kv[1]["r"])
        ],
        "trades": closed,
    }
    OUT.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    print()
    print(f"written -> {OUT}")
    print("A fault here becomes a hypothesis in the cell's procedure doc; "
          "only a registered engine round may change a strategy.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
