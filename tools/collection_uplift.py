"""Measure collection mode's real effect on candidate admission.

Answers one question with numbers instead of assertion: how many
symbol x mode pairs produce a VALID strategy candidate with collection
mode off, versus on?

Run:  python -X utf8 -m tools.collection_uplift
"""

import json
import os
import subprocess
import sys

# Put the PROJECT ROOT on sys.path, not just tools/. Running this file
# as a script puts tools/ (the script's own directory) on sys.path and
# nothing else, so `import market_data` and `import app` both failed
# with ModuleNotFoundError. The A/B harness then reported 0/0/0 for
# BOTH arms -- which reads exactly like "collection mode changed
# nothing" and is in fact "the measurement never ran". Insisting the
# module form (-m tools.collection_uplift) is a convention, not a
# guarantee, so make the script work either way.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

# The child reads a CANDIDATE SNAPSHOT written by the parent, not the
# live archive. Reading the archive inside each child made the A/B
# meaningless: two identical OFF runs disagreed by up to 10 confidence
# points because config/memory files other threads mutate between
# processes. A measurement that cannot reproduce its own baseline is
# measuring drift, not the variable under test.
CHILD = r"""
import json, sys
from app.services.analysis_service import AnalysisService

snapshot = json.load(open(sys.argv[1], encoding="utf-8"))
a = AnalysisService()
rows = []
for sym in ("BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD", "XRPUSD", "PAXGUSD"):
    for mode in ("SCALP", "SWING"):
        entry = snapshot.get(sym) or {}
        c = entry.get("1m") or []
        if not c:
            rows.append({"sym": sym, "mode": mode, "strategy_valid": False,
                         "candidate_valid": False, "has_strategy": False,
                         "confidence": None, "skipped": "no candles"})
            continue
        higher = {}
        for r in ("5m", "15m"):
            raw = entry.get(r) or []
            higher[r] = a.timeframe_summary(raw, r, sym) if raw else None
        d = a.analyze(c, balance=107.06, position=None, timeframe="1m",
                      symbol=sym, higher_timeframes=higher,
                      trade_mode=mode)["decision"]
        tc = d.get("trade_candidate") or {}
        flt = d.get("filter") or {}
        rows.append({
            "sym": sym, "mode": mode,
            "strategy_valid": bool(flt.get("strategy_valid")),
            "candidate_valid": bool(tc.get("valid")),
            "has_strategy": bool(tc.get("strategy")),
            "confidence": tc.get("confidence"),
            "filter": flt,
            "tc_reason": tc.get("reason"),
            "tc_keys": sorted(tc.keys()),
            "decision_keys": sorted(d.keys()),
        })
print("RESULT " + json.dumps(rows))
"""

WINDOW = 400


def _snapshot():
    """Freeze the candles once so both arms analyse identical input."""
    from market_data.candle_service import CandleService

    cs = CandleService()
    out = {}
    for sym in ("BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD", "XRPUSD", "PAXGUSD"):
        per = {}
        for resolution in ("1m", "5m", "15m"):
            rows = cs.load(symbol=sym, resolution=resolution) or []
            keep = WINDOW if resolution == "1m" else WINDOW // (5 if resolution == "5m" else 15)
            per[resolution] = rows[-keep:] if rows else []
        out[sym] = per
    return out


def _run(mode, snapshot_path):
    env = dict(os.environ)
    env.pop("AEGIS_COLLECTION_MODE", None)
    if mode:
        env["AEGIS_COLLECTION_MODE"] = mode
    child_env = dict(env)
    # PYTHONPATH so the child can import the project regardless of how
    # the parent was invoked. Same defect as above, one process down.
    existing = child_env.get("PYTHONPATH", "")
    child_env["PYTHONPATH"] = (
        _ROOT + (os.pathsep + existing if existing else "")
    )
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", CHILD, snapshot_path],
        capture_output=True, text=True, env=child_env,
    )
    for line in proc.stdout.splitlines():
        if line.startswith("RESULT "):
            return json.loads(line[len("RESULT "):])
    raise RuntimeError(
        "child produced no result:\n" + proc.stdout[-2000:] + proc.stderr[-2000:]
    )


def main():
    import tempfile

    snapshot = _snapshot()
    handle = tempfile.NamedTemporaryFile(
        "w", suffix=".json", delete=False, encoding="utf-8"
    )
    json.dump(snapshot, handle)
    handle.close()
    off = _run(None, handle.name)
    on = _run("1", handle.name)

    # Prove the harness can reproduce its own baseline before trusting
    # any delta it reports.
    repeat = _run(None, handle.name)
    drift = [
        (x["sym"], x["mode"], x["confidence"], y["confidence"])
        for x, y in zip(off, repeat) if x["confidence"] != y["confidence"]
    ]
    print(f"baseline self-consistency: "
          f"{'DETERMINISTIC' if not drift else 'NON-DETERMINISTIC ' + str(drift)}")
    print()

    def tally(rows):
        return {
            "strategy_valid": sum(1 for r in rows if r["strategy_valid"]),
            "candidate_valid": sum(1 for r in rows if r["candidate_valid"]),
            "has_strategy": sum(1 for r in rows if r["has_strategy"]),
        }

    print("=" * 62)
    print("COLLECTION MODE A/B  (6 symbols x 2 modes = 12 pairs)")
    print("=" * 62)
    print(f"{'':22s} {'OFF':>10s} {'ON':>10s} {'DELTA':>10s}")
    for key in ("has_strategy", "strategy_valid", "candidate_valid"):
        a, b = tally(off)[key], tally(on)[key]
        print(f"{key:22s} {a:>10d} {b:>10d} {b - a:>+10d}")

    changed = [
        (a, b) for a, b in zip(off, on)
        if a["strategy_valid"] != b["strategy_valid"]
        or a["confidence"] != b["confidence"]
    ]
    print()
    print("pairs whose admission or confidence changed:")
    for a, b in changed:
        print(
            f"  {a['sym']:8s} {a['mode']:6s} "
            f"strategy_valid {a['strategy_valid']} -> {b['strategy_valid']}"
            f"   confidence {a['confidence']} -> {b['confidence']}"
        )
    if not changed:
        print("  (none -- collection mode changed nothing)")

    # WHY. A tally of zero is unfalsifiable on its own: it cannot
    # distinguish "no gate is binding" from "everything died at a
    # gate nobody can name". Print the engine's own rejection reason
    # for each pair so the next blocker is identified rather than
    # guessed at.
    print()
    print("=" * 62)
    print("REJECTION REASONS (ON arm)")
    print("=" * 62)
    for r in on:
        if r.get("candidate_valid"):
            verdict = "VALID"
        else:
            verdict = str(r.get("tc_reason") or r.get("skipped") or "?")
        print(f"  {r['sym']:8s} {r['mode']:6s} conf={r.get('confidence')} "
              f"strat_valid={r['strategy_valid']} cand={r['candidate_valid']} "
              f":: {verdict}")
        print(f"           filter={json.dumps(r.get('filter'))[:300]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
