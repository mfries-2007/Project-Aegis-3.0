"""Verify a saved backtest run export against its OWN trade ledger.

WHY THIS EXISTS
---------------
On 2026-09-27 an export was written with `total_trades=0` and an empty
`trade_summaries` list while the engine log showed 9 trades. The file
looked like a legitimate zero-trade run. On 2026-10-02 four round legs
were rejected by a guard that tested a field nobody populated. Both
shapes had the same weakness: the file was checked against something
OTHER than itself.

This checks the opposite direction. Every headline number in the export
is recomputed from the ledger the export carries, every ledger row's
balance chain has to link, the CI block has to describe the same trade
count as the summary, and (when given a run log) the log has to agree
with the file it produced. A run whose summary and ledger disagree fails
loudly here instead of looking plausible.

It cannot tell you whether the strategy has an edge. It tells you
whether the artefact is internally coherent and honest about what
produced it.

Usage:
    python -X utf8 -m tools.verify_run_export data/backtests/DOGEUSD_SWING_latest.json
    python -X utf8 -m tools.verify_run_export <export> --candles 43201 --log run.log

Exit code is the number of failed checks: 0 means every claim held.
"""

import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys

CHECKS = 0
FAILURES = []
DRIFT = []

# TWO QUESTIONS, DELIBERATELY SEPARATED.
#
# SELF-CONSISTENCY asks whether the file contradicts ITSELF: does the
# summary describe the ledger it ships, does the balance chain link, do
# the ranking blocks come from the same rows. A wrong answer here means
# the artefact is not a measurement at all, and no caller should record
# it as one.
#
# PROVENANCE asks whether the file was written from the tree as it
# stands now. A wrong answer is real but different in kind: the artefact
# is coherent and declares its own revision, it just ran on code that
# has since moved. This tree is shared and multi-hour rounds span
# commits (AGENTS.md), so treating drift as a contradiction would
# refuse every leg of every round -- and a gate that cries wolf on
# ordinary drift is a gate that gets muted, at which point it stops
# catching the thing it exists for.
#
# So the two are counted separately, drift is PRINTED either way, and a
# caller that can only record a measurement says so explicitly
# (`require_current_revision` / `--allow-revision-drift`).
PROVENANCE_CHECKS = (
    "manifest.code_revision == HEAD",
    "code_fingerprint == the tree as it stands now",
)
ALLOW_REVISION_DRIFT = False


def check(name, ok, detail=""):
    global CHECKS
    CHECKS += 1
    suffix = f"  | {detail}" if detail else ""
    if ok:
        print("PASS  " + name + suffix)
        return True
    if name in PROVENANCE_CHECKS and ALLOW_REVISION_DRIFT:
        DRIFT.append(name)
        print("DRIFT " + name + suffix)
        return False
    print("FAIL  " + name + suffix)
    FAILURES.append(name)
    return False


def close(a, b, tol=1e-6):
    """Relative comparison that also tolerates both values being 0."""
    try:
        a = float(a)
        b = float(b)
    except (TypeError, ValueError):
        return False
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


def parse_log(path):
    """Key/value lines and the CI line, as the launcher printed them."""
    text = open(path, encoding="utf-8", errors="replace").read()

    def value(key):
        mt = re.search(rf"^{re.escape(key)}\s*=\s*(\S+)\s*$", text, re.M)
        return mt.group(1) if mt else None

    ci = re.search(
        r"expectancy (-?[\d.]+) \| 95% CI \[(-?[\d.]+), (-?[\d.]+)\] \| "
        r"P\(exp <= 0\) = ([\d.]+)",
        text,
    )
    return text, value, ci


def main(argv=None):
    # Re-runnable: a round runner verifies several exports in ONE
    # process, and these are module globals, so a second call would
    # otherwise inherit the first call's failures and report a clean
    # leg as broken.
    global CHECKS, ALLOW_REVISION_DRIFT
    CHECKS = 0
    FAILURES.clear()
    DRIFT.clear()
    parser = argparse.ArgumentParser()
    parser.add_argument("export")
    parser.add_argument(
        "--allow-revision-drift", action="store_true",
        help=(
            "count only self-consistency failures as failures: revision "
            "drift is still printed as DRIFT, but the exit code stays 0"
        ),
    )
    parser.add_argument("--candles", type=int, default=None,
                        help="expected candle window length")
    parser.add_argument("--log", default=None,
                        help="run log to cross-check the export against")
    args = parser.parse_args(argv)
    ALLOW_REVISION_DRIFT = args.allow_revision_drift

    d = json.load(open(args.export, encoding="utf-8"))
    s = d.get("summary") or {}
    ts = d.get("trade_summaries") or []
    n = len(ts)
    symbol = d.get("symbol")
    mode = d.get("mode")
    print(f"export  : {args.export}")
    print(f"run     : {symbol} {mode} | {n} trades | fingerprint "
          f"{(d.get('code_fingerprint') or {}).get('fingerprint')}")
    print(f"created : {s.get('starting_balance')} -> {s.get('ending_balance')}")
    print()
    if not ts:
        check("export carries a trade ledger", False, "trade_summaries is empty")

    # --- the summary must describe the ledger it ships ---------------
    nulls = [k for k in ("win_rate", "total_trades", "expectancy", "profit_factor",
                         "net_pnl", "gross_pnl", "total_fees", "max_drawdown")
             if s.get(k) is None]
    check("summary has no null headline fields", not nulls, nulls)
    check("summary.total_trades == len(trade_summaries)", s.get("total_trades") == n,
          f"{s.get('total_trades')} vs {n}")
    check("wins + losses + breakeven == total",
          (s.get("wins", 0) + s.get("losses", 0) + s.get("breakeven", 0)) == n,
          (s.get("wins"), s.get("losses"), s.get("breakeven")))
    check("symbol and mode recorded", bool(symbol) and bool(mode), (symbol, mode))

    if n:
        pnl = [t["pnl"] for t in ts]
        wins = [p for p in pnl if p > 0]
        r = [t["r_multiple"] for t in ts]
        check("wins recomputed from ledger", s.get("wins") == len(wins),
              f"{s.get('wins')} vs {len(wins)}")
        check("win_rate recomputed from ledger",
              close(s.get("win_rate"), round(100.0 * len(wins) / n, 2), 1e-4),
              s.get("win_rate"))
        check("net_pnl == sum(ledger pnl)", close(s.get("net_pnl"), sum(pnl)),
              (s.get("net_pnl"), sum(pnl)))
        check("gross_pnl == sum(ledger gross_pnl)",
              close(s.get("gross_pnl"), sum(t["gross_pnl"] for t in ts)),
              (s.get("gross_pnl"), sum(t["gross_pnl"] for t in ts)))
        check("total_fees == sum(ledger total_fees)",
              close(s.get("total_fees"), sum(t["total_fees"] for t in ts)),
              (s.get("total_fees"), sum(t["total_fees"] for t in ts)))
        check("expectancy == mean(ledger pnl)", close(s.get("expectancy"), sum(pnl) / n),
              (s.get("expectancy"), sum(pnl) / n))
        check("total_r == sum(ledger r_multiple)", close(s.get("total_r"), sum(r)),
              (s.get("total_r"), sum(r)))
        # average_r is REPORTED to 4 dp by the engine, so compare at the
        # precision the field carries. A 1e-6 tolerance here flags a
        # correctly rounded 0.5366 against a true 0.53658 as a failure,
        # and a gate that cries wolf on rounded arithmetic is a gate that
        # gets muted.
        check("average_r == mean(ledger r_multiple)",
              close(s.get("average_r"), sum(r) / n, 5e-5),
              (s.get("average_r"), sum(r) / n))
        gw = sum(p for p in pnl if p > 0)
        gl = abs(sum(p for p in pnl if p <= 0))
        if gl > 0:
            check("profit_factor == gross_win/gross_loss from ledger",
                  close(s.get("profit_factor"), gw / gl, 1e-4),
                  (s.get("profit_factor"), gw / gl))
        # Ledger arithmetic: a row that does not link is a spliced fragment.
        check("balance chain links trade i -> i+1",
              all(close(ts[i]["balance_after"], ts[i + 1]["balance_before"], 1e-9)
                  for i in range(n - 1)))
        check("balance_before[0] == starting_balance",
              close(ts[0]["balance_before"], s.get("starting_balance"), 1e-9),
              (ts[0]["balance_before"], s.get("starting_balance")))
        check("balance_after[-1] == ending_balance",
              close(ts[-1]["balance_after"], s.get("ending_balance"), 1e-9),
              (ts[-1]["balance_after"], s.get("ending_balance")))
        check("net_pnl == ending - starting",
              close(s.get("net_pnl"), s.get("ending_balance", 0) - s.get("starting_balance", 0), 1e-9))
        opens = [t.get("opened_at") for t in ts]
        closes = [t.get("closed_at") for t in ts]
        # Multi-slot (MAX_OPEN_POSITIONS >= 2, the default since D9
        # 2026-10-23) closes positions in CLOSE order, so while two
        # positions overlap closed_at is non-decreasing but opened_at
        # legitimately is not. The 2026-10-24 BTC export had 17 such
        # inversions and every one was an overlapping pair (closed_at
        # perfectly sorted, no trade closing before it opened) -- correct
        # multi-slot bookkeeping failing an assertion written for the
        # single-slot assumption. The invariants that actually hold, and
        # that still catch a spliced or re-ordered ledger, are
        # close-time ordering and close >= open.
        check("ledger is ordered by close time", closes == sorted(closes))
        check("no trade closes before it opens",
              all(o is not None and c is not None and c >= o
                  for o, c in zip(opens, closes)))

        # --- ranking blocks must be derived from the same ledger ----
        by_strat = {}
        for t in ts:
            row = by_strat.setdefault(t.get("strategy"), {"n": 0, "pnl": 0.0})
            row["n"] += 1
            row["pnl"] += t["pnl"]
        seen = 0
        rank_ok = True
        for row in d.get("strategy_ranking") or []:
            agg = by_strat.get(row.get("strategy"))
            seen += agg["n"] if agg else 0
            if not agg or agg["n"] != row.get("trades") or not close(agg["pnl"], row.get("pnl")):
                rank_ok = False
        check("strategy_ranking matches the ledger per strategy",
              rank_ok and seen == n, f"ranked trades={seen} ledger={n}")
        best = max(ts, key=lambda t: t["pnl"])
        top = (d.get("trade_ranking") or {}).get("best") or []
        check("trade_ranking.best[0] == ledger max pnl",
              bool(top) and close(top[0]["pnl"], best["pnl"]),
              top[0]["pnl"] if top else None)

    # --- the CI block must describe the same run --------------------
    ci = d.get("expectancy_ci") or {}
    check("expectancy_ci.trades == total_trades", ci.get("trades") == n, ci.get("trades"))
    check("expectancy_ci.expectancy == summary.expectancy",
          close(ci.get("expectancy"), s.get("expectancy")),
          (ci.get("expectancy"), s.get("expectancy")))
    check("CI brackets the point estimate",
          ci.get("ci_lower") is not None and ci.get("ci_lower") <= s.get("expectancy", 0) <= ci.get("ci_upper", -1),
          (ci.get("ci_lower"), ci.get("ci_upper")))

    # --- the claim must be registered, with the p-value -------------
    exp_id = d.get("experiment_id")
    reg_path = os.path.join("data", "backtests", "experiments", f"{exp_id}.json")
    entry = json.load(open(reg_path, encoding="utf-8")) if exp_id and os.path.exists(reg_path) else None
    check("experiment registry entry exists for experiment_id", entry is not None, exp_id)
    if entry:
        rs = entry.get("result_summary") or {}
        pv = (rs.get("p_values") or {}).get("net_expectancy_positive")
        check("registry p_value == export CI P(expectancy <= 0)",
              close(pv, ci.get("prob_expectancy_leq_zero")), (pv, ci.get("prob_expectancy_leq_zero")))
        check("registry summary mirrors the export summary",
              rs.get("total_trades") == n and close(rs.get("expectancy"), s.get("expectancy")),
              (rs.get("total_trades"), rs.get("expectancy")))

    # --- what the run was made under --------------------------------
    cm = d.get("cost_model") or {}
    check("cost_model records both legs", bool(cm.get("entry_leg")) and bool(cm.get("exit_leg")),
          (cm.get("entry_leg"), cm.get("exit_leg")))
    check("cost_model names where it resolved from",
          bool(cm.get("leg_type_source")) and bool(cm.get("fee_instrument_source")),
          (cm.get("leg_type_source"), cm.get("fee_instrument_source")))
    check("exit_policy recorded", bool(d.get("exit_policy")))

    m = d.get("dataset_manifest") or {}
    check("dataset_manifest records symbol and resolution",
          m.get("symbol") == symbol and bool(m.get("resolution")), (m.get("symbol"), m.get("resolution")))
    check("dataset_manifest carries dataset hashes",
          bool(m.get("candle_hash")) and bool(m.get("manifest_hash")))
    if args.candles is not None:
        check("candles == expected window length", d.get("candles") == args.candles, d.get("candles"))
        check("manifest.candle_count == expected window length",
              m.get("candle_count") == args.candles, m.get("candle_count"))
    if entry:
        check("registry dataset_manifest == export dataset_manifest",
              (entry.get("dataset_manifest") or {}).get("candle_hash") == m.get("candle_hash"))

    head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                          cwd=os.getcwd()).stdout.strip()
    if head:
        check("manifest.code_revision == HEAD", m.get("code_revision") == head,
              ((m.get("code_revision") or "")[:8], head[:8]))

    # --- is this artefact reproducible from THIS tree? --------------
    #
    # The fingerprint covers a source hash, not just HEAD: two rounds on
    # different working trees report the same commit. So "clean
    # revision" is not enough -- this compares against the tree as it
    # stands right now, and says so when the answer is no.
    try:
        from core.code_fingerprint import code_fingerprint
        live = code_fingerprint()["fingerprint"]
        recorded = (d.get("code_fingerprint") or {}).get("fingerprint")
        check("code_fingerprint == the tree as it stands now",
              recorded == live,
              f"{recorded} vs live {live}" + ("" if recorded == live else
                    "  <- artefact predates a change to the decision path"))
        check("export states whether the tree was dirty",
              "dirty" in (d.get("code_fingerprint") or {}),
              (d.get("code_fingerprint") or {}).get("dirty"))
    except Exception as exc:  # noqa: BLE001 - reporting must not crash the check
        check("code_fingerprint recomputed", False, repr(exc))

    # --- instrument spec must be the configured one -----------------
    if symbol:
        try:
            from config.instruments import get_spec
            spec = get_spec(symbol)
            inst = d.get("instrument") or {}
            check("instrument spec matches config.instruments",
                  close(inst.get("lot_size"), spec.lot_size, 1e-9)
                  and close(inst.get("tick_size"), spec.tick_size, 1e-9), inst)
        except Exception as exc:  # noqa: BLE001
            check("instrument spec compared against config", False, repr(exc))

    # --- research capture must be present, not hollow ---------------
    res = d.get("research") or {}
    check("research.baselines captured",
          set(res.get("baselines") or {}) >= {"buy_and_hold", "no_trade", "simple_trend", "random_entry"},
          sorted(res.get("baselines") or {}))
    check("research bootstrap + sensitivity + regime_adjusted captured",
          all(k in res for k in ("bootstrap", "sensitivity", "regime_adjusted")), sorted(res))
    check("research block is not hollow", len(json.dumps(res)) > 2000, len(json.dumps(res)))

    # --- the dated archive must hold these exact bytes -------------
    archive = None
    outdir = os.path.join("data", "backtests", "output")
    target = os.path.abspath(args.export)
    if os.path.isdir(outdir):
        blob = open(target, "rb").read()
        for root, _dirs, files in os.walk(outdir):
            for fn in files:
                p = os.path.join(root, fn)
                if os.path.abspath(p) != target and os.path.getsize(p) == len(blob):
                    if open(p, "rb").read() == blob:
                        archive = p
                        break
            if archive:
                break
    check("dated archive holds identical bytes", archive is not None, archive)

    # --- the run log is an independent record of the same run -------
    if args.log:
        if os.path.exists(args.log):
            text, logged, ci_line = parse_log(args.log)
            check("log: cost model line present", "cost model:" in text)
            for key, field in (("total_trades", "total_trades"), ("wins", "wins"),
                               ("losses", "losses"), ("win_rate", "win_rate"),
                               ("total_pnl", "net_pnl"), ("total_r", "total_r"),
                               ("average_r", "average_r"), ("profit_factor", "profit_factor"),
                               ("expectancy", "expectancy"), ("max_drawdown", "max_drawdown")):
                shown = logged(key)
                ok = shown is not None and close(float(shown), s.get(field), 1e-6)
                check(f"log {key} == export summary.{field}", ok, (shown, s.get(field)))
            # The log prints 4 decimals; compare at the precision it claims.
            check("log CI line == export expectancy_ci",
                  bool(ci_line) and all(
                      abs(float(ci_line.group(i)) - ci[key]) <= 5e-5
                      for i, key in ((1, "expectancy"), (2, "ci_lower"),
                                     (3, "ci_upper"), (4, "prob_expectancy_leq_zero"))),
                  ci_line.groups() if ci_line else None)
            check("log names the export path it wrote",
                  os.path.basename(args.export) in text)
        else:
            check("run log readable", False, args.log)

    print()
    if DRIFT:
        # "REVISION DRIFT (...)": a prefix of its own, so a caller parsing
        # the "DRIFT <check name>" per-check lines cannot swallow the
        # footer and report it as a failed check.
        print("REVISION DRIFT ("
              + str(len(DRIFT)) + " recorded, not fatal): " + ", ".join(DRIFT))
        print("  these say the artefact ran on a revision that has since moved.")
    if FAILURES:
        print(f"FAILURES ({len(FAILURES)} of {CHECKS}): " + ", ".join(FAILURES))
    elif DRIFT:
        print("SELF-CONSISTENT: " + str(CHECKS) + " checks, "
              + str(len(DRIFT)) + " revision drift (allowed)")
    else:
        print("ALL " + str(CHECKS) + " CHECKS PASSED")
    print("note: internal coherence only - it says nothing about whether the edge is real.")
    return len(FAILURES)


def verify_export_file(path, candles=None, log=None, require_current_revision=True):
    """Library entry point: (ok, detail) for one export file.

    Wraps main() so a round runner can require exactly the checks the
    CLI runs without scraping its stdout. `detail` carries the check
    count, the failed check names and the raw output, so the caller can
    put the REASON in its own log instead of a wall of PASS lines.

    `detail["failures"]` is every failed check. `detail["self_consistency_failures"]`
    and `detail["provenance_failures"]` split it: a round runner that
    records measurements gates on the first and reports the second.
    With `require_current_revision=False` the provenance checks are
    still RUN and still reported -- they are only kept out of `ok` and
    out of the exit code.
    """
    path = str(path)
    if not os.path.exists(path):
        # A caller that hands us a path is asking "may this be recorded?".
        # "The file is not there" is an answer, not a crash -- the round
        # runner already refuses missing exports, and a library that
        # raises on the same input is a trap for the next caller.
        return False, {
            "checks": None,
            "failures": [f"export file not found: {path}"],
            "output": "",
        }
    argv = [str(path)]
    if candles is not None:
        argv += ["--candles", str(int(candles))]
    if log:
        argv += ["--log", str(log)]
    if not require_current_revision:
        argv.append("--allow-revision-drift")
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        failures = main(argv)
    text = buffer.getvalue()
    failed = [line[6:].strip() for line in text.splitlines()
              if line.startswith("FAIL  ")]
    drift = [line[6:].strip() for line in text.splitlines()
             if line.startswith("DRIFT ")]
    match = re.search(r"ALL (\d+) CHECKS PASSED", text)
    if match is None:
        match = re.search(r"SELF-CONSISTENT: (\d+) checks", text)
    # The check name is everything before the "  | detail" separator, so
    # the split does not depend on the detail text having no spaces in it.
    # `.strip()` matters: the separator is two spaces then a pipe, so a
    # name that is compared without stripping never matches the tuple it
    # is supposed to match -- which silently emptied the provenance list.
    def _names(lines):
        return [line.split("|", 1)[0].strip() for line in lines]

    provenance = [n for n in _names(failed + drift) if n in PROVENANCE_CHECKS]
    consistency = [n for n in _names(failed) if n not in PROVENANCE_CHECKS]
    detail = {
        "checks": int(match.group(1)) if match else None,
        "failures": _names(failed + drift),
        "self_consistency_failures": consistency,
        "provenance_failures": provenance,
        "output": text,
    }
    return failures == 0, detail


if __name__ == "__main__":
    sys.exit(main())
