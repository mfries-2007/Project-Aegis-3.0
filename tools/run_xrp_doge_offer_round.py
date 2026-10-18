"""Queue the XRP + DOGE round behind the machine engine lock, then run it.

WHY A QUEUE AT ALL
------------------
This box runs ONE backtest engine at a time (`core/engine_lock`). The
four XRP/DOGE legs have to be re-run under the corrected cost model
(maker entry + Scalper Offer free exit), but another agent's round may
already hold the lock. The wrong response is to run anyway -- that is
the 2026-10-03 double round, two engines for 11h49m at a third of the
logged candle rate. The right response is to queue: wait for the lock,
then run the legs sequentially inside it.

`tools/run_round_legs.py` already does this for BTC/ETH SWING, but its
LEGS list is BTC/ETH and its `run_leg` re-implements the price. This
script instead calls the FOUR EXISTING LAUNCHERS, so the legs run the
same code path a person would invoke by hand -- including each
launcher's own cost-model wiring. A separate runner that re-derived the
brokerage would be a fifth opinion about the fee schedule.

IT VERIFIES THE THING THAT WAS BROKEN
-------------------------------------
The 2026-10-12 finding: three of the four saved exports were missing
the offer. DOGEUSD SCALP had no `cost_model` block at all, so nothing
in the file said which schedule produced it, and `scalper_offer` was
false on the other three. A re-run that produces better numbers but
still writes no cost_model block would be indistinguishable from the
broken state. So after each leg this asserts the export DECLARES
offer + maker entry, and exits non-zero if it does not.

    python -X utf8 -m tools.run_xrp_doge_offer_round
    python -X utf8 -m tools.run_xrp_doge_offer_round --wait 3600
    python -X utf8 -m tools.run_xrp_doge_offer_round --no-wait
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.engine_lock import EngineBusy, acquire, release  # noqa: E402

LOG_PATH = ROOT / "backtest_output" / "xrp_doge_offer_round.log"

# THE SCHEDULE IS ASSERTED HERE, IN ONE PLACE, ON PURPOSE.
#
# This round exists to measure the maker-entry + Scalper Offer band. The
# launchers deliberately do NOT set it (they resolve it from the
# environment and record what resolved), so an operator can run them
# conservatively by default. A measurement round has to state its own
# assumptions, which is what this dict is.
#
# It is an ASSUMPTION, not a fact, and the two things it assumes are
# both falsifiable in the live account:
#
#   AEGIS_SCALPER_OFFER=1        the account is ENROLLED in the promo.
#                                A lapsed promo makes every number below
#                                optimistic by the whole exit leg.
#   AEGIS_BACKTEST_ENTRY_LEG=maker  maker entries actually FILL. If
#                                AEGIS_MAKER_ENTRY is not filling in
#                                live, the real ledger pays taker on the
#                                entry and this band is 2.5x too cheap.
#
# If either is untrue, the results are a scenario, not a forecast -- and
# the export still records the schedule, so the assumption is auditable
# after the fact rather than buried here.
ASSUMED_SCHEDULE = {
    "AEGIS_SCALPER_OFFER": "1",
    "AEGIS_BACKTEST_ENTRY_LEG": "maker",
    "AEGIS_BACKTEST_EXIT_LEG": "taker",
}

# The four legs, in the order that fails fastest: SCALP legs are short,
# SWING legs are where the real signal lives, and a SWING leg is what
# the go-live gate reads. Each entry is (label, module, export file).
LEGS = (
    ("DOGEUSD SCALP", "backtesting.backtest_launcher.launch_doge_scalp",
     "DOGEUSD_SCALP_latest.json"),
    ("XRPUSD SCALP", "backtesting.backtest_launcher.launch_xrp_scalp_1m_30d",
     "XRPUSD_SCALP_latest.json"),
    ("DOGEUSD SWING", "backtesting.backtest_launcher.launch_doge_swing",
     "DOGEUSD_SWING_latest.json"),
    ("XRPUSD SWING", "backtesting.backtest_launcher.launch_xrp_swing_1m_30d",
     "XRPUSD_SWING_latest.json"),
)

EXPORT_DIR = ROOT / "data" / "backtests"


def log(message):
    line = f"[{time.strftime('%H:%M:%S')}] {message}"
    print(line, flush=True)
    with open(LOG_PATH, "a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def _verify_schedule(path):
    """Assert the export declares the schedule this round is testing.

    Returns (ok, detail). A missing cost_model block is a FAILURE, not a
    warning: that is exactly the state DOGEUSD SCALP was found in, and a
    file that does not state its schedule cannot be compared to one that
    does.
    """
    export = json.loads(path.read_text(encoding="utf-8"))
    block = export.get("cost_model")
    if not block:
        return False, "no cost_model block -- file does not state its schedule"
    summary = export.get("summary") or {}
    detail = {
        "entry_leg": block.get("entry_leg"),
        "exit_leg": block.get("exit_leg"),
        "scalper_offer": block.get("scalper_offer"),
        "round_trip_rate": block.get("round_trip_rate"),
        "trades": summary.get("total_trades"),
        "win_rate": summary.get("win_rate"),
        "net_pnl": summary.get("net_pnl"),
        "expectancy": summary.get("expectancy"),
        "profit_factor": summary.get("profit_factor"),
        "total_fees": summary.get("total_fees"),
    }
    if block.get("scalper_offer") is not True:
        return False, f"offer NOT recorded: {detail}"
    if str(block.get("entry_leg")).lower() not in ("maker", "rest"):
        return False, f"entry leg not maker: {detail}"
    return True, detail


def verify_export(name):
    """The round's gate: schedule recorded AND the export is self-consistent.

    Two independent failures have been seen in saved exports, and this
    runner has to refuse both:

      1. the file does not state the schedule that produced it (the
         2026-10-12 finding: no `cost_model` block at all), and
      2. the file's summary contradicts its own trade ledger (the
         2026-09-27 hollow export, and the fixture-shape files after it).

    (2) is delegated to `tools.verify_run_export`, which recomputes every
    headline number from the ledger and checks the registry, manifest,
    CI block and code fingerprint. A leg that fails either one is NOT
    recorded as a round result -- a wrong number that is written down is
    worse than a missing one.

    Returns (ok, detail); `detail` is a dict for the leg log line when it
    passes, or a string reason when it does not.
    """
    path = EXPORT_DIR / name
    if not path.exists():
        return False, "export missing"

    ok, detail = _verify_schedule(path)
    if not ok:
        return False, detail

    from tools.verify_run_export import verify_export_file

    # SELF-CONSISTENCY is the hard gate: a file whose summary contradicts
    # its own ledger is not a measurement and is not recorded.
    #
    # REVISION DRIFT is not. All four legs run sequentially under one lock
    # over hours, and this tree is shared -- three commits landed between
    # this round's legs today. Requiring the export's revision to equal
    # HEAD at verification time would therefore refuse EVERY leg of every
    # round, and a gate that fires on ordinary drift is a gate that gets
    # muted, after which it no longer catches the contradiction it exists
    # for. So drift is measured and PRINTED into the leg line and the
    # round summary; the export carries its own fingerprint, which is what
    # makes the drift auditable after the fact.
    ok, check = verify_export_file(path, require_current_revision=False)
    if not ok:
        return False, (
            "export contradicts itself (" + str(len(check["self_consistency_failures"]))
            + " failed check(s)): " + "; ".join(check["self_consistency_failures"][:4])
        )
    detail["self_consistency"] = f"PASS ({check['checks']} checks)"
    detail["revision"] = (
        "current" if not check["provenance_failures"]
        else "DRIFT: " + "; ".join(check["provenance_failures"])
    )
    return True, detail


def run_leg(label, module_name, export_name):
    """Import and run one launcher in-process, capturing its stdout."""
    log(f"--- {label}: starting")
    started = time.monotonic()
    try:
        module = __import__(module_name, fromlist=["main"])
    except Exception as error:  # noqa: BLE001 - report, do not abort the round
        log(f"--- {label}: IMPORT FAILED {error!r}")
        return False, None
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            module.main()
    except EngineBusy as busy:
        log(f"--- {label}: ENGINE BUSY {busy}")
        return False, None
    except Exception as error:  # noqa: BLE001 - one bad leg must not stop the round
        log(f"--- {label}: FAILED after {time.monotonic() - started:.0f}s: {error!r}")
        return False, None
    elapsed = time.monotonic() - started
    ok, detail = verify_export(export_name)
    if isinstance(detail, dict):
        log(
            f"--- {label}: {elapsed:.0f}s  "
            f"trades={detail['trades']} WR={detail['win_rate']} "
            f"net={detail['net_pnl']} PF={detail['profit_factor']} "
            f"fees={detail['total_fees']} round_trip={detail['round_trip_rate']}"
        )
    log(
        f"--- {label}: wiring {'OK' if ok else 'FAIL'} "
        f"({detail if not isinstance(detail, dict) else 'offer+maker recorded, ' + detail['self_consistency']})"
    )
    if isinstance(detail, dict):
        log(f"--- {label}: revision {detail['revision']}")
    return ok, (detail["revision"] if isinstance(detail, dict) else None)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--wait",
        type=float,
        default=21600.0,
        help="seconds to wait for the engine lock (default 6h; 0 = do not wait)",
    )
    parser.add_argument(
        "--no-wait", action="store_true", help="fail immediately if busy",
    )
    args = parser.parse_args(argv)

    wait_seconds = 0.0 if args.no_wait else args.wait
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

    for name, value in ASSUMED_SCHEDULE.items():
        os.environ[name] = value
    log(
        "ASSUMING enrolled + maker fills: "
        + ", ".join(f"{k}={v}" for k, v in ASSUMED_SCHEDULE.items())
    )
    log(
        "  both are falsifiable in the live account; if the promo has "
        "lapsed or maker entries are not filling, this band is optimistic"
    )
    log(f"QUEUED: {len(LEGS)} legs, waiting up to {wait_seconds:.0f}s for the engine lock")

    try:
        acquire(wait=wait_seconds > 0, timeout=wait_seconds or None)
    except EngineBusy as busy:
        log(f"COULD NOT ACQUIRE LOCK: {busy}")
        return 2

    log("LOCK ACQUIRED - running legs sequentially")
    results = {}
    revisions = {}
    try:
        for label, module_name, export_name in LEGS:
            ok, revision = run_leg(label, module_name, export_name)
            results[label] = ok
            revisions[label] = revision
    finally:
        release()
        log("LOCK RELEASED")

    log("=== ROUND SUMMARY ===")
    for label, ok in results.items():
        log(f"  {label:<14} {'PASS' if ok else 'FAIL'}")
    failed = [label for label, ok in results.items() if not ok]
    drifted = [label for label, rev in revisions.items()
               if rev and rev != "current"]
    if drifted:
        # Not a failure, and deliberately not silent either: these legs
        # ran on a revision that has since moved, so their numbers belong
        # to THAT revision and the export says which.
        log(f"REVISION DRIFT on {len(drifted)} leg(s): {', '.join(drifted)}")
        log("  each export records its own fingerprint; compare legs only "
            "within one revision")
    if failed:
        log(f"FAILED: {', '.join(failed)}")
        return 1
    log("all legs re-run under maker entry + Scalper Offer, and recorded it")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
