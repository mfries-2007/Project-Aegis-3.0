"""Round folders + trade ranking for backtest exports.

Every backtest export lands in TWO places:

- data/backtests/<SYMBOL>_<MODE>_latest.json  (unchanged: "latest"
  pointers the scorecard and verdict tools already read)
- data/backtests/output/<round folder>/<SYMBOL>_<MODE>_latest.json
  (the operator's archive: ONE folder per ROUND — every leg of an
  N-leg round sits together, never one folder per leg)

Round folder format (operator spec, 2026-10-02 — serial FIRST so a
plain filename sort orders rounds by number):

    n dd-mm-yy HHMM to HHMM

- n is the ROUND SERIAL: 1, 2, 3 ... counting every round from the
  very start (monotonic, persisted in data/backtests/output/
  .round_state.json). It leads the name so '10 ...' sorts after
  '9 ...' without zero-padding games.
- the two stamps are the round's START and END wall-clock (local).
  While the round runs the end stamp trails the current time; when
  the runner finishes it calls end_round(), which renames the folder
  (and the progress mirror) to the final window.

Round identity binds on the RUNNER'S LOCKFILE (backtest_output/
round.lock, written by run_round.sh and removed by its EXIT trap) —
NOT on pid liveness: the runner is a Git-bash process whose pid is
not a Windows pid. While the lock exists, every leg joins the same
round; once it is gone, the next export starts a fresh round.

The ProgressTracker mirrors the same folder name under
data/backtests/progress/, so one round = one folder in BOTH trees.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from core.paths import DATA_DIR

OUTPUT_ROOT = DATA_DIR / "backtests" / "output"
PROGRESS_ROOT = DATA_DIR / "backtests" / "progress"
ROUND_STATE = OUTPUT_ROOT / ".round_state.json"
RUNNER_LOCK = DATA_DIR.parent / "backtest_output" / "round.lock"
RANK_N = 10

# A round lock older than this is a crashed runner whose EXIT trap
# never ran; the next export starts a fresh round instead of joining.
LOCK_MAX_AGE = timedelta(hours=12)


def _stamp(moment: datetime) -> str:
    return moment.strftime("%H%M")


def _folder_name(start: datetime, end: datetime, serial: int) -> str:
    """Serial-first (2026-10-02): '7 30-09-26 2115 to 2205' — the
    round number leads so name-sort == number-sort."""
    end_display = end if end >= start else start
    return (
        f"{serial} {start.strftime('%d-%m-%y')} "
        f"{_stamp(start)} to {_stamp(end_display)}"
    )


def _read_state() -> dict:
    try:
        return json.loads(ROUND_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_state(state: dict) -> None:
    try:
        OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
        ROUND_STATE.write_text(
            json.dumps(state, indent=2, sort_keys=True), encoding="utf-8"
        )
    except OSError:
        pass


def _lock_active() -> bool:
    """True while the round runner holds its lock (fresh mtime)."""
    try:
        age = datetime.now() - datetime.fromtimestamp(
            RUNNER_LOCK.stat().st_mtime
        )
        return age < LOCK_MAX_AGE
    except OSError:
        return False


def _active_state() -> dict | None:
    """The round to join, if one is open and still alive: a round
    opened under the runner lock dies with the lock; a standalone
    round stays until end_round() clears it."""
    state = _read_state()
    active = state.get("active")
    if not active:
        return None
    if active.get("locked") and not _lock_active():
        state["active"] = None
        _write_state(state)
        return None
    return active


def _reclaim_incomplete_round(last_serial: int) -> int | None:
    """Case-B rule (operator spec, 2026-10-01): an ABORTED round hands
    its serial to the NEXT round — the folder is rewritten with the new
    round's start/end times and exports, the round number stays the
    same.

    "Aborted" = a round folder still carrying its provisional name
    (start stamp == end stamp — end_round() never renamed it) with no
    completion marker. The stale partial exports are PRESERVED by
    moving the folder under output/_abandoned/ (nothing is deleted;
    the 2026-09-26 operator order stands). Completed rounds are immune:
    end_round() stamps _complete.json into the folder, and closed
    folders carry a real end stamp anyway (grandfathers pre-marker
    folders).

    The reclaim targets the HIGHEST stale serial <= last_serial: when
    an aborted round is followed by a later COMPLETED round (7 aborted,
    8 completes), the next round after 8 must still sweep 7 — so it
    takes serial 7 and renormalizes last_serial to 7. Multiple stale
    folders are all preserved; the newest one defines the reused
    number.

    Returns the serial to reuse, or None to advance normally.
    """
    try:
        candidates = [
            p
            for p in OUTPUT_ROOT.iterdir()
            if p.is_dir() and p is not (OUTPUT_ROOT / "_abandoned")
        ]
    except OSError:
        return None
    stale: list[int] = []
    for folder in candidates:
        name = folder.name
        # Provisional round names only: 'n dd-mm-yy HHMM to HHMM'.
        head, _, rest = name.partition(" ")
        if not head.isdigit():
            continue
        date_part, _, stamps = rest.strip().partition(" ")
        if (
            len(date_part) != 8
            or date_part[2] != "-"
            or date_part[5] != "-"
        ):
            continue
        parts = stamps.split(" to ")
        if len(parts) != 2 or parts[0][:4] != parts[1][:4]:
            continue  # real end stamp — round closed normally
        if (folder / "_complete.json").exists():
            continue
        try:
            serial = int(head)
        except ValueError:
            continue
        if serial > last_serial:
            continue  # from a rolled-back counter; leave it alone
        try:
            abandoned = OUTPUT_ROOT / "_abandoned"
            abandoned.mkdir(parents=True, exist_ok=True)
            folder.rename(abandoned / name)
            stale.append(serial)
        except OSError:
            continue
    if not stale:
        return None
    return max(stale)


def begin_round() -> dict:
    """Open the round if none is running; otherwise join the active
    one. The runner calls this once at round start (round_control
    CLI); every leg reaches the same state through round_dir().

    Records whether the runner lock was held at open — a round opened
    under the lock dies when the lock disappears (crashed runner), a
    standalone round lives until end_round() clears it."""
    state = _read_state()
    active = state.get("active")
    if active:
        if active.get("locked") and not _lock_active():
            active = None  # runner died: its round is replaceable
        else:
            return active
    now = datetime.now()
    serial = int(state.get("last_serial", 0)) + 1
    # Case-B serial reuse: when a previous round aborted, ITS number is
    # handed to THIS round instead of being consumed (the counter is
    # renormalized down with it).
    reclaimed = _reclaim_incomplete_round(serial - 1)
    if reclaimed is not None:
        serial = reclaimed
    active = {
        "serial": serial,
        "start": now.isoformat(timespec="seconds"),
        "folder": None,
        "locked": _lock_active(),
    }
    state["last_serial"] = serial
    state["active"] = active
    _write_state(state)
    return active


def register_participant(pid: int | None = None) -> dict:
    """Announce a leg process (kept for API compatibility; joining is
    lock-based, so this simply returns the round to join)."""
    active = _active_state()
    return active if active else begin_round()


def _resolve_round() -> tuple[dict, dict]:
    """The active-round state plus its parent state dict, opening a
    round when none is running (standalone exports still archive).

    Join rule: an open round is joined when its runner lock is held —
    OR when it was opened standalone (no lock at open time) and has
    not been closed. Without the second clause every round_dir() call
    with no runner would open a fresh round and serials would churn.
    begin_round() re-reads and rewrites the state file; the state dict
    returned here is re-read AFTER that call, otherwise the caller's
    stale pre-begin dict gets re-written over it and last_serial is
    lost (serials would never advance — folders would collide).
    """
    state = _read_state()
    active = state.get("active")
    if active:
        opened_under_lock = bool(active.get("locked"))
        if _lock_active() or not opened_under_lock:
            return state, active
        begin_round()
    else:
        begin_round()
    state = _read_state()
    return state, state.get("active")


def round_dir(moment=None) -> Path:
    """The active round's archive folder, created on first call.

    Named with the round START and the current time as the provisional
    end; end_round() renames it (and the progress mirror) to the final
    window when the runner finishes.
    """
    state, active = _resolve_round()
    folder = active.get("folder")
    if folder:
        return OUTPUT_ROOT / folder
    start = datetime.fromisoformat(str(active["start"]))
    name = _folder_name(
        start, moment or datetime.now(), int(active["serial"])
    )
    active["folder"] = name
    state["active"] = active
    _write_state(state)
    path = OUTPUT_ROOT / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def active_round_dir() -> Path | None:
    """The running round's folder, if its runner still holds the lock
    — else None (readers must not fabricate a folder)."""
    active = _active_state()
    if not active:
        return None
    folder = active.get("folder")
    if folder:
        return OUTPUT_ROOT / folder
    return round_dir()


def end_round() -> Path | None:
    """Close the round: stamp the END time into the folder name in
    BOTH trees (output and progress). Idempotent — safe to call more
    than once; the rename applies on the first call only.
    """
    state = _read_state()
    active = state.get("active")
    if not active:
        return None
    folder = active.get("folder")
    state["active"] = None
    _write_state(state)
    if not folder:
        return None
    start = datetime.fromisoformat(str(active["start"]))
    final = _folder_name(start, datetime.now(), int(active["serial"]))
    renamed = None
    for root in (OUTPUT_ROOT, PROGRESS_ROOT):
        src = root / folder
        dst = root / final
        if not src.exists():
            continue
        if final != folder and not dst.exists():
            try:
                src.rename(dst)
                renamed = renamed or dst
            except OSError:
                renamed = renamed or src
        else:
            renamed = renamed or dst
    # Completion marker: proves this serial's folder is a CLOSED round
    # (the Case-B reclaim must never touch it, even when a round starts
    # and ends within the same wall-clock minute and its stamps match).
    if renamed is not None:
        try:
            (renamed / "_complete.json").write_text(
                json.dumps(
                    {
                        "serial": int(active["serial"]),
                        "start": active["start"],
                        "completed": datetime.now().isoformat(
                            timespec="seconds"
                        ),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except OSError:
            pass
    return renamed


def is_round_running() -> bool:
    """True while a scheduled/manual backtest round holds the lock —
    including live legs heartbeating progress right now (the lock file
    can go stale mid-leg if the shell died; a fresh progress heartbeat
    means a leg is still consuming the CPU the round owns).

    Long-running research jobs (Kronos oracle etc.) call this BEFORE
    starting so they never steal the machine from a round (the
    2026-09-27 overnight oracle ran 16.3h against the scheduled round).
    """
    if _lock_active():
        return True
    from backtesting.progress import load_progress_files

    for entry in load_progress_files():
        if entry.get("status") == "running" and not entry.get(
            "stale"
        ):
            # Fresh heartbeat: a leg is alive right now.
            if entry.get("age_seconds", 1e18) < 180:
                return True
    return False


def trade_ranking(trades, n=RANK_N) -> dict:
    """Best/worst trades and the exit-reason pnl split from trade_summaries."""
    rows = [
        {
            "trade_number": t.get("trade_number"),
            "strategy": t.get("strategy"),
            "side": t.get("side"),
            "pnl": t.get("pnl"),
            "r_multiple": t.get("r_multiple"),
            "exit_reason": t.get("exit_reason"),
            "regime": t.get("regime"),
            "confidence": t.get("confidence"),
        }
        for t in (trades or [])
        if isinstance(t, dict)
    ]
    ranked = sorted(
        rows, key=lambda r: (r.get("pnl") or 0.0), reverse=True
    )
    by_reason: dict[str, dict] = {}
    for r in rows:
        key = str(r.get("exit_reason") or "unknown")
        bucket = by_reason.setdefault(
            key, {"count": 0, "pnl": 0.0}
        )
        bucket["count"] += 1
        bucket["pnl"] += r.get("pnl") or 0.0
    return {
        "best": ranked[:n],
        "worst": list(reversed(ranked))[:n],
        "by_exit_reason": by_reason,
    }


def archive_export(export: dict, destination: Path) -> Path:
    """Write the export into the round's folder (best-effort)."""
    try:
        archive = round_dir() / destination.name
        archive.parent.mkdir(parents=True, exist_ok=True)
        archive.write_text(
            json.dumps(export, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        return archive
    except OSError:
        return destination


if __name__ == "__main__":
    # Round-control CLI for the bash runner: run_round.sh calls
    #   python -m backtesting.dated_export begin   (after its lock)
    #   python -m backtesting.dated_export end     (before its final log)
    # so the folder window spans the WHOLE round, not the first leg.
    import sys

    action = (sys.argv[1] if len(sys.argv) > 1 else "").lower()
    if action == "begin":
        begin_round()
        print(round_dir())
    elif action == "end":
        print(end_round())
    else:
        print("usage: python -m backtesting.dated_export [begin|end]")
