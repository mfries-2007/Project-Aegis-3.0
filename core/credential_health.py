"""Is the venue credential working, and how long has it been failing?

BOUNDED SLICE, NOT A DASHBOARD (2026-11-16)
-------------------------------------------
Delta Exchange keys are static. `DELTA_API_KEY` / `DELTA_API_SECRET` are
read once from .env (config/settings.py) and are never issued, expired,
rotated or refreshed inside the process -- there is no token lifetime, no
OAuth grant, no per-session credential. So the only questions that have
an answer are:

    is each key present?
    when did a signed call last succeed?
    how many signed calls have failed in a row since?
    what does core/log_once.py currently hold for that key?

`tools/credential_health.py` prints exactly those four. There are
deliberately no expiry or refresh rows: nothing here expires, so such a
row could only ever read "n/a" while implying a maintenance task that
does not exist.

WHY THE LEDGER IS A FILE
------------------------
The app, the demo service and a one-off probe are separate processes, and
`core/log_once.py` state is per process. A report started in a fresh
interpreter would see an empty log_once state and no memory of the last
success -- it would print "nothing has ever happened" while the app was
failing every tick. So the recorder mirrors the two facts a reader needs
into data/logs/credential_health.json, and the report reads that file.

Recording is never allowed to affect a call: every write is best effort,
every failure is swallowed, and it happens beside a network round-trip
that is already three orders of magnitude more expensive.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import time
from pathlib import Path

from core.paths import DATA_DIR

# The file the recorder writes and the report reads. A module attribute,
# resolved at call time, so tests redirect one name (same convention as
# execution.risk_state_store.RISK_STATE_PATH).
LEDGER_PATH = Path(DATA_DIR) / "logs" / "credential_health.json"

# One entry per credential worth a health row. Adding a venue means adding
# a row here, not a new report: the fields answered are the same four for
# any static key, which is exactly why this stays a slice.
CREDENTIALS = {
    "delta": {
        "key_env": "DELTA_API_KEY",
        "secret_env": "DELTA_API_SECRET",
        # The log_once key the signed-call path reports under. The report
        # shows the state recorded for it, which is the same string the
        # client passes to log_once.warn()/recovered().
        "log_once_key": "exchange:signed-call",
    },
}


def _active_path():
    return LEDGER_PATH


def _blank():
    return {
        "last_success_ts": None,
        "last_failure_ts": None,
        "consecutive_failures": 0,
        "last_error": None,
        "log_once_state": None,
    }


def presence(name, environ=None):
    """Which of the two halves of this credential are set. Never the value.

    `load_dotenv(override=False)` puts .env's values into os.environ, so
    this answers "what would a client sign with", not "what is exported in
    this shell". An export still wins, exactly as it does for settings.
    """
    environ = os.environ if environ is None else environ
    spec = CREDENTIALS[name]
    key = bool((environ.get(spec["key_env"]) or "").strip())
    secret = bool((environ.get(spec["secret_env"]) or "").strip())
    return {
        "key_present": key,
        "secret_present": secret,
        "complete": key and secret,
    }


def _as_ts(value):
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def read(path=None):
    """Every credential's recorded health, with anything unreadable as blank.

    A missing file is the first-boot case, not an error; a corrupt one is
    treated the same way and simply reports nothing recorded yet. A health
    report must never be the reason a call path raises.
    """
    path = Path(path) if path is not None else _active_path()
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        stored = {}
    if not isinstance(stored, dict):
        stored = {}

    rows = {}
    for name in CREDENTIALS:
        record = _blank()
        candidate = stored.get(name)
        if isinstance(candidate, dict):
            record["last_success_ts"] = _as_ts(candidate.get("last_success_ts"))
            record["last_failure_ts"] = _as_ts(candidate.get("last_failure_ts"))
            try:
                record["consecutive_failures"] = max(
                    0, int(candidate.get("consecutive_failures") or 0)
                )
            except (TypeError, ValueError):
                record["consecutive_failures"] = 0
            for key in ("last_error", "log_once_state"):
                value = candidate.get(key)
                record[key] = None if value is None else str(value)
        rows[name] = record
    return rows


def _write(rows, path=None):
    """Replace the ledger atomically. Returns False instead of raising."""
    path = Path(path) if path is not None else _active_path()
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle_fd, temporary = tempfile.mkstemp(
            dir=str(path.parent), prefix=".credential_health", suffix=".tmp"
        )
        with os.fdopen(handle_fd, "w", encoding="utf-8") as handle:
            json.dump(rows, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, path)
        return True
    except Exception:  # noqa: BLE001 - recording must never break a call
        if temporary:
            with contextlib.suppress(OSError):
                os.unlink(temporary)
        return False


def record_success(name, log_once_state=None, path=None):
    """A signed call was accepted: stamp it and clear the failure streak."""
    rows = read(path)
    record = rows.setdefault(name, _blank())
    record["last_success_ts"] = round(time.time(), 3)
    record["consecutive_failures"] = 0
    record["log_once_state"] = str(log_once_state or "ok")[:400]
    return _write(rows, path)


def record_failure(name, error, log_once_state=None, path=None):
    """A signed call was refused at the auth layer: count and describe it."""
    rows = read(path)
    record = rows.setdefault(name, _blank())
    try:
        streak = int(record.get("consecutive_failures") or 0)
    except (TypeError, ValueError):
        streak = 0
    record["consecutive_failures"] = streak + 1
    record["last_failure_ts"] = round(time.time(), 3)
    record["last_error"] = str(error)[:400]
    record["log_once_state"] = (
        str(log_once_state)[:400]
        if log_once_state is not None
        else record["last_error"]
    )
    return _write(rows, path)
